"""Real native token state machine + byte-only pseudo-terminal wire, never IP."""
import asyncio
import os
from pathlib import Path
import pty
import struct
import subprocess
import sys

import pytest
from pydantic import ValidationError
from bacpypes3.pdu import PDU, LocalBroadcast
from workbench.errors import WorkbenchError
from workbench.models import Profile, Network, default_profile, Read, Write, Discover, Subscription, Point
from workbench.protocol import Runtime
from workbench.store import Store
from workbench.mstp import station, MAX_NPDU

sys.path.insert(0, str(Path(__file__).parents[1] / 'scripts'))
from mstp_test_bus import SerialBus


@pytest.fixture
def helper():
    value = Path(os.environ.get('WORKBENCH_TEST_MSTP_HELPER','/usr/local/bin/bacnet-mstp-bridge'))
    if not value.is_file():
        if os.getenv('WORKBENCH_REQUIRE_MSTP_TESTS') == '1':
            pytest.fail('Build native/bacnet-mstp-bridge before native tests')
        pytest.skip('Native helper not built; set WORKBENCH_TEST_MSTP_HELPER to run PTY wire tests')
    return value


def profile(role, path, mac):
    p = default_profile(role).model_dump()
    p['device']['accept_network_writes'] = role == 'server'
    p['network'].update(transport='mstp', address=str(mac), allow_broadcast=True,
                        mstp={'device': path, 'max_master':2, 'max_info_frames':4}, timeout_seconds=8)
    return Profile.model_validate(p)


@pytest.fixture
async def peers(helper):
    bus = SerialBus().start()
    runtimes=[]
    try:
        for i, role in enumerate(('server','client')):
            store = Store(':memory:', profile(role, bus.devices[i], i+1))
            runtime = Runtime(store, role, mstp_helper=helper)
            runtimes.append(runtime)
            await runtime.start()
        yield *runtimes, bus
    finally:
        for runtime in reversed(runtimes):
            await runtime.stop()
            runtime.store.close()
        bus.close()


@pytest.mark.parametrize('address',['0','1','127','254'])
def test_unicast_mac_parsing(address):
    assert station(address).addrAddr == bytes([int(address)])


@pytest.mark.parametrize('address',['255','256','-1','1:2','0x01','127.0.0.1','1;touch x','１','01\n'])
def test_invalid_mstp_target(address):
    with pytest.raises(WorkbenchError):
        station(address)


@pytest.mark.parametrize('override',[
    {'address':'128'}, {'address':'2','mstp':{'device':'/dev/ttyUSB0','max_master':1}},
    {'mstp':None}, {'mstp':{'device':'/tmp/device'}}, {'mstp':{'device':'/dev/../etc/passwd'}},
    {'mstp':{'device':'/dev/ttyUSB0','baud':12345}},
    {'mode':'foreign','bbmd_address':'127.0.0.1'},
])
def test_invalid_profile(override):
    data={'transport':'mstp','address':'1','mstp':{'device':'/dev/ttyUSB0'}}
    with pytest.raises(ValidationError):
        Network(**(data|override))


def test_serial_profile_cannot_be_silently_used_for_ip():
    with pytest.raises(ValidationError):
        Network(mstp={'device':'/dev/ttyUSB0'})
    assert Network(transport='mstp',address='0',mstp={'device':'/dev/serial/by-id/usb-A','baud':76800}).mstp.baud == 76800


async def test_missing_helper_does_not_fall_back_to_udp(tmp_path):
    master, slave=pty.openpty()
    store=Store(':memory:',profile('server',os.ttyname(slave),1))
    r=Runtime(store,'server',mstp_helper=tmp_path/'absent')
    try:
        with pytest.raises(WorkbenchError,match='not installed'):
            await r.start()
        assert r.phase=='error' and r.app is None
        assert not r.transport_ready()
    finally:
        await r.stop();store.close();os.close(master);os.close(slave)


def header_crc(raw):
    crc=0xff
    for value in raw:
        crc ^= value
        for _ in range(8):
            crc=(crc>>1)^0x81 if crc&1 else crc>>1
    return crc


def data_crc(raw):
    crc=0xffff
    for value in raw:
        crc ^= value
        for _ in range(8):
            crc=(crc>>1)^0x8408 if crc&1 else crc>>1
    return crc


async def test_native_token_discovery_read_write_cov(peers):
    server,client,bus=peers
    observed=[];layer=next(iter(server.app.link_layers.values()));original=layer.response
    async def observe(pdu):
        observed.append(pdu.pduDestination)
        await original(pdu)
    layer.response=observe
    replies=await client.discover_devices(Discover(address='*',timeout=2))
    assert any(isinstance(destination,LocalBroadcast) for destination in observed)
    assert replies[0]['address']=='1' and replies[0]['instance']==100001
    assert replies[0]['max_apdu']==480
    assert client.status()['wire_mode']=='BACnet MS/TP'
    assert await client.read(Read(address='1',object_id='network-port,1',property_id='network-type'))=='mstp'
    assert await client.read(Read(address='1',object_id='network-port,1',property_id=64))==2
    client.arm()
    base=dict(address='1',object_id='analog-output,1',priority=8,confirm='WRITE')
    await client.write(Write(**base,value=25.5))
    assert await client.read(Read(address='1',object_id='analog-output,1'))==25.5
    sub=await client.subscribe(Subscription(address='1',object_id='analog-output,1',lifetime=30))
    await client.write(Write(**base,value=26.5))
    for _ in range(100):
        if any(e['kind']=='cov.notification' and e['data']['value']==26.5 for e in client.store.recent()):break
        await asyncio.sleep(.02)
    else:pytest.fail('No actual COV APDU over MS/TP')
    await client.unsubscribe(sub['id'])
    await client.write(Write(**base,value=None))
    assert await client.read(Read(address='1',object_id='analog-output,1'))==21.0
    frames=list(bus.frames)
    assert {0,1,2,5,6} <= {f['type'] for f in frames}  # Token, PFM, reply PFM, DER, DNER.
    assert all(header_crc(f['raw'][2:8])==0x55 for f in frames)
    assert all(data_crc(f['raw'][8:])==0xf0b8 for f in frames if f['length'])
    for runtime in (server,client):
        link=next(iter(runtime.app.link_layers.values()))
        stats=await link.statistics()
        assert stats['received_valid_frames']>0 and stats['bad_crc']==0
        assert link.dropped_pdus==0
    # Hardware settings cannot be "changed" by writing only the descriptive object.
    with pytest.raises(WorkbenchError):
        await client.write(Write(address='1',object_id='network-port,1',property_id='link-speed',value=9600.0,confirm='WRITE'))


async def test_large_segmented_response_stays_within_serial_mtu(peers):
    server,client,bus=peers
    from workbench.extensions import build_point
    for i in range(200):
        server.app.add_object(build_point(server.profile,Point(identifier=f'analog-value,{i}',name=f'Large {i}',properties={'present-value':float(i),'units':'no-units','cov-increment':1.0})))
    await client.discover_devices(Discover(address='1',timeout=1))
    result=await client.read(Read(address='1',object_id='device,100001',property_id='object-list'))
    assert len(result)==206 and 'analog-value,199' in result
    assert max(f['length'] for f in bus.frames)<=MAX_NPDU
    assert sum(f['source']==1 and f['length']>450 for f in bus.frames)>=2


async def test_duplicate_serial_owner_and_reopen(helper):
    master,slave=pty.openpty();path=os.ttyname(slave)
    p=profile('server',path,1)
    a=Runtime(Store(':memory:',p),'server',mstp_helper=helper)
    b=Runtime(Store(':memory:',p),'server',mstp_helper=helper)
    try:
        await a.start();link=next(iter(a.app.link_layers.values()))
        with pytest.raises(WorkbenchError):await b.start()
        assert b.app is None and b.phase=='error'
        assert a.transport_ready()
        await a.stop()
        assert link.process.returncode is not None
        assert all(t.done() for t in link._tasks)
        await b.start();assert b.transport_ready()
    finally:
        await a.stop();await b.stop();a.store.close();b.store.close();os.close(master);os.close(slave)


async def test_helper_failure_is_unready_not_fake_success(peers):
    server,client,bus=peers
    link=next(iter(client.app.link_layers.values()))
    link.process.kill();await link.process.wait()
    for _ in range(100):
        if link.last_error:break
        await asyncio.sleep(.01)
    assert not client.transport_ready()
    with pytest.raises(WorkbenchError) as error:
        await client.read(Read(address='1',object_id='analog-output,1'))
    assert error.value.status==503
    assert any(e['kind']=='mstp.transport_failed' for e in client.store.recent())


async def test_malformed_serial_crc_is_rejected(peers):
    server,client,bus=peers
    await client.discover_devices(Discover(address='1',timeout=2))
    # Stop forwarding while injecting a single malformed frame into server RX.
    # It is NOT an application response or a replacement for the native stack.
    bus.drop=True
    stats=await next(iter(server.app.link_layers.values())).statistics()
    malformed=b'\x55\xff'+bytes([6,1,2,0,2,0])+b'\x01\x00\x00\x00'
    os.write(bus.ends[0][0],malformed)
    await asyncio.sleep(.15)
    after=await next(iter(server.app.link_layers.values())).statistics()
    assert after['received_invalid_frames']>stats['received_invalid_frames']
    bus.drop=False
    assert await client.read(Read(address='1',object_id='analog-output,1'))==21.0


@pytest.mark.parametrize('payload',[b'\xff\x00\x00',b'\x01\xff\xff',b'\x01\x00\x07'+b'\x00'*7])
def test_native_rejects_malformed_ipc(helper,payload):
    master,slave=pty.openpty()
    try:
        proc=subprocess.run([str(helper),os.ttyname(slave),'1','38400','2','1'],input=payload,capture_output=True,timeout=4)
        assert proc.returncode!=0
        assert proc.stdout.startswith(b'\x00\x00\x03\x01\x01\xf5')
    finally:os.close(master);os.close(slave)


def test_native_rejects_non_tty_without_touching_file(helper,tmp_path):
    path=tmp_path/'not-a-device';path.write_bytes(b'keep this')
    proc=subprocess.run([str(helper),str(path),'1','38400','2','1'],input=b'',capture_output=True,timeout=3)
    assert proc.returncode==4 and proc.stdout==b''
    assert path.read_bytes()==b'keep this'

async def test_serial_hangup_becomes_unready_and_exit_is_reaped(helper):
    master,slave=pty.openpty()
    r=Runtime(Store(':memory:',profile('server',os.ttyname(slave),1)),'server',mstp_helper=helper)
    try:
        await r.start();link=next(iter(r.app.link_layers.values()))
        os.close(master);master=None
        for _ in range(200):
            if not r.transport_ready():break
            await asyncio.sleep(.01)
        assert not r.transport_ready()
        await r.stop()
        assert link.process.returncode is not None
        assert not link._pending and all(t.done() for t in link._tasks)
    finally:
        await r.stop();r.store.close();os.close(slave)
        if master is not None:os.close(master)


async def test_native_stop_restores_original_tty_settings(helper):
    import termios
    master,slave=pty.openpty()
    original=termios.tcgetattr(slave)
    r=Runtime(Store(':memory:',profile('server',os.ttyname(slave),1)),'server',mstp_helper=helper)
    try:
        await r.start()
        assert termios.tcgetattr(slave)!=original
        await r.stop()
        assert termios.tcgetattr(slave)==original
    finally:
        await r.stop();r.store.close();os.close(master);os.close(slave)
