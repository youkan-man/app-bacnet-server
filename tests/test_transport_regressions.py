import asyncio
import socket
import pytest
from workbench.models import default_profile,Network,Discover,Read,Write,Subscription,Point
from workbench.protocol import Runtime
from workbench.store import Store


def port():
    with socket.socket(socket.AF_INET,socket.SOCK_DGRAM) as s:s.bind(('127.0.0.1',0));return s.getsockname()[1]


async def test_bbmd_foreign_registration_and_broadcast_distribution():
    peers=[]
    try:
        sp=default_profile('server');sp.network=Network(address=f'127.0.0.1:{port()}',mode='bbmd',allow_broadcast=True)
        cp=default_profile('client');cp.network=Network(address=f'127.0.0.1:{port()}',mode='foreign',bbmd_address=sp.network.address,foreign_ttl=30,allow_broadcast=True)
        for profile,role in [(sp,'server'),(cp,'client')]:
            runtime=Runtime(Store(':memory:',profile),role);peers.append(runtime);await runtime.start()
        server,client=peers
        layer=next(iter(client.app.link_layers.values()))
        for _ in range(40):
            if layer.bbmdRegistrationStatus==0:break
            await asyncio.sleep(.05)
        assert layer.bbmdRegistrationStatus==0
        bbmd=next(iter(server.app.link_layers.values()))
        assert len(bbmd.bbmdFDT)==1
        devices=await client.discover_devices(Discover(address='*',timeout=.5))
        assert any(d['instance']==100001 for d in devices)
        assert await client.read(Read(address=sp.network.address,object_id='analog-output,1'))==21.
    finally:
        for r in reversed(peers):await r.stop();r.store.close()
        await asyncio.sleep(.05)


async def test_segmented_large_object_list():
    peers=[]
    try:
        sp=default_profile('server');sp.network.address=f'127.0.0.1:{port()}'
        sp.objects.extend(Point(identifier=f'analog-value,{i}',name=f'Large list {i}',properties={'present-value':float(i),'units':'no-units','cov-increment':1.0}) for i in range(250))
        cp=default_profile('client');cp.network.address=f'127.0.0.1:{port()}'
        for profile,role in [(sp,'server'),(cp,'client')]:
            r=Runtime(Store(':memory:',profile),role);peers.append(r);await r.start()
        server,client=peers
        await client.discover_devices(Discover(address=sp.network.address,timeout=.5))
        values=await client.read(Read(address=sp.network.address,object_id='device,100001',property_id='object-list'))
        assert len(values)==256
        assert 'analog-value,249' in values
    finally:
        for r in reversed(peers):await r.stop();r.store.close()
        await asyncio.sleep(.05)


@pytest.mark.slow
async def test_cov_refresh_survives_original_lifetime():
    peers=[]
    try:
        sp=default_profile('server');sp.network.address=f'127.0.0.1:{port()}';sp.device.accept_network_writes=True
        cp=default_profile('client');cp.network.address=f'127.0.0.1:{port()}'
        for profile,role in [(sp,'server'),(cp,'client')]:
            r=Runtime(Store(':memory:',profile),role);peers.append(r);await r.start()
        server,client=peers
        calls=[];handler=server.app.do_SubscribeCOVRequest
        async def observed(apdu):
            calls.append(apdu.lifetime)
            return await handler(apdu)
        server.app.do_SubscribeCOVRequest=observed
        sub=await client.subscribe(Subscription(address=sp.network.address,object_id='analog-output,1',lifetime=30))
        await asyncio.sleep(30.5)
        assert sum(value==30 for value in calls)>=2
        client.arm()
        await client.write(Write(address=sp.network.address,object_id='analog-output,1',value=27.5,priority=8,confirm='WRITE'))
        for _ in range(40):
            if any(e['kind']=='cov.notification' and e['data']['value']==27.5 for e in client.store.recent()):break
            await asyncio.sleep(.05)
        else:pytest.fail('No notification after original COV lifetime')
        await client.unsubscribe(sub['id'])
        assert calls[-1] is None
    finally:
        for r in reversed(peers):await r.stop();r.store.close()
        await asyncio.sleep(.05)
