import asyncio
import socket
import pytest
from workbench.models import default_profile,Network,Discover,Read,Write
from workbench.protocol import Runtime
from workbench.store import Store
from workbench.errors import WorkbenchError


def port6():
    with socket.socket(socket.AF_INET6,socket.SOCK_DGRAM) as sock:
        sock.bind(('::1',0));return sock.getsockname()[1]


async def test_real_ipv6_resolution_discovery_read_write():
    peers=[]
    try:
        for i,role in enumerate(('server','client')):
            profile=default_profile(role)
            profile.network=Network(transport='ipv6',address=f'[::1]:{port6()}',allowed_networks=['::1/128'],ipv6_vmac=f'0x01000{i+1}')
            profile.device.accept_network_writes=role=='server'
            store=Store(':memory:',profile);runtime=Runtime(store,role);peers.append(runtime)
            await runtime.start()
        server,client=peers;address=server.profile.network.address
        devices=await client.discover_devices(Discover(address=address,timeout=0.5))
        assert devices[0]['instance']==100001
        assert devices[0]['address']==address
        assert abs(await client.read(Read(address=address,object_id='analog-input,1'))-22.4)<0.001
        client.arm()
        await client.write(Write(address=address,object_id='analog-output,1',value=25.,priority=8,confirm='WRITE'))
        assert await client.read(Read(address=address,object_id='analog-output,1'))==25.
        with pytest.raises(WorkbenchError) as denied:
            await client.read(Read(address='[2001:db8::1]:47808',object_id='device,1'))
        assert denied.value.code=='destination_denied'
    finally:
        for runtime in reversed(peers):
            await runtime.stop();runtime.store.close()
        await asyncio.sleep(.1)


def test_ipv6_explicit_multicast_interface():
    with pytest.raises(ValueError):
        Network(transport='ipv6',address='[::1]:47808',allowed_networks=['::1/128'],allow_broadcast=True)
    with pytest.raises(ValueError):
        Network(transport='ipv6',address='[::1]:47808',allowed_networks=['127.0.0.0/8'])
    with pytest.raises(ValueError):
        Network(mode='foreign',bbmd_address='192.0.2.4',allowed_networks=['127.0.0.0/8'])
