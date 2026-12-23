"""Actual IPv4 broadcast Who-Is/I-Am, with no pre-registered remote address."""
import asyncio
import socket

import pytest
from workbench.models import default_profile, Discover, Read
from workbench.networking import Destinations
from workbench.protocol import Runtime
from workbench.store import Store


def free_udp_port():
    with socket.socket(socket.AF_INET, socket.SOCK_DGRAM) as sock:
        sock.bind(('127.0.0.1', 0))
        return sock.getsockname()[1]


async def test_discover_unknown_device_by_broadcast_and_read_learned_address():
    port=free_udp_port()
    server_profile,client_profile=default_profile('server'),default_profile('client')
    server_profile.network.address=f'127.0.0.2/8:{port}'
    client_profile.network.address=f'127.0.0.1/8:{port}'
    client_profile.network.allow_broadcast=True
    # Discovery's response window must not be cut short by the APDU timeout.
    client_profile.network.timeout_seconds=.5
    stores=[Store(':memory:', p) for p in (server_profile,client_profile)]
    server,client=Runtime(stores[0],'server'),Runtime(stores[1],'client')
    observer=socket.socket(socket.AF_INET,socket.SOCK_DGRAM)
    observer.setsockopt(socket.SOL_SOCKET,socket.SO_REUSEADDR,1)
    observer.setsockopt(socket.SOL_SOCKET,socket.SO_REUSEPORT,1)
    observer.bind(('127.255.255.255',port));observer.setblocking(False)
    try:
        await server.start();await client.start()
        assert Destinations(stores[1]).items()==[]
        replies=await client.discover_devices(Discover(timeout=.7))
        found=next(r for r in replies if r['instance']==server_profile.device.instance)
        assert found['address'].startswith('127.0.0.2')
        assert await client.read(Read(address=found['address'],object_id='analog-input,1'))==pytest.approx(22.4)
        packets=[]
        while True:
            try:packets.append(observer.recvfrom(4096)[0])
            except BlockingIOError:break
        # BVLL Original-Broadcast-NPDU; unconfirmed Who-Is service = 0x08.
        assert any(p[:2]==b'\x81\x0b' and p[-2:]==b'\x10\x08' for p in packets)
        assert Destinations(stores[1]).items()==[]  # discovery itself never saves fake peers
        filtered=await client.discover_devices(Discover(low=100001,high=100001,timeout=.5))
        assert {r['instance'] for r in filtered}=={100001}
        empty=await client.discover_devices(Discover(low=4000000,high=4000000,timeout=.5))
        assert empty==[]
    finally:
        observer.close();await client.stop();await server.stop()
        for store in stores:store.close()
        await asyncio.sleep(.05)


def test_existing_client_bind_is_never_migrated_implicitly(tmp_path):
    previous=default_profile('client');previous.network.address='127.0.0.1:47809'
    path=tmp_path/'state.db';store=Store(path,previous);store.close()
    store=Store(path,default_profile('client'))
    try:assert store.profile()[1].network.address=='127.0.0.1:47809'
    finally:store.close()
    assert default_profile('client').network.address=='0.0.0.0:47808'
