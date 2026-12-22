"""One action persists both ends and opens BACnet, never a half-saved connection."""
import asyncio
import socket
import pytest
from pydantic import ValidationError
from fastapi.testclient import TestClient
from workbench.api import create_app
from workbench.models import default_profile, Network, Read
from workbench.networking import ConnectionApply, Destination, Destinations, save_and_connect
from workbench.protocol import Runtime
from workbench.settings import Settings
from workbench.store import Store
from workbench.errors import WorkbenchError


def port():
    with socket.socket(socket.AF_INET,socket.SOCK_DGRAM) as s:
        s.bind(('127.0.0.1',0));return s.getsockname()[1]


def setup():
    p=default_profile('client');p.network.address=f'127.0.0.1:{port()}'
    s=Store(':memory:',p);return s,Runtime(s,'client'),Destinations(s)


def plan(s,address='127.0.0.1:47808',key=None,revision=None):
    rev,p=s.profile()
    return ConnectionApply(expected_revision=rev,network=p.network,
       destination=Destination(name='本館',address=address),connection_id=key,expected_connection_revision=revision)


async def test_combined_save_connect_persists_both_and_does_not_restart_same_link():
    store,runtime,dest=setup()
    try:
        result=await save_and_connect(runtime,dest,plan(store))
        assert result['status']['phase']=='running'
        connection=result['connection'];app=runtime.app
        assert connection['network']==store.profile()[1].network.model_dump(mode='json')
        updated=await save_and_connect(runtime,dest,plan(store,'localhost:47809',connection['id'],1))
        assert runtime.app is app
        assert updated['connection']['revision']==2
        assert dest.items()[0]['address']=='localhost:47809'
        assert len(dest.items())==1
        assert store.audit.verify()['valid']
    finally:
        await runtime.stop();store.close()


async def test_bind_failure_keeps_previous_connection_and_profile():
    store,runtime,dest=setup()
    try:
        saved=await save_and_connect(runtime,dest,plan(store));before=store.profile();connections=dest.items()
        request=plan(store,key=saved['connection']['id'],revision=1)
        request.network=Network(address='192.0.2.231:47808')
        with pytest.raises(WorkbenchError,match='network|bind|address|assign|restored'):
            await save_and_connect(runtime,dest,request)
        assert store.profile()==before
        assert dest.items()==connections
        assert runtime.status()['phase']=='running'
    finally:
        await runtime.stop();store.close()


async def test_stale_saved_connection_does_not_interrupt_wire():
    store,runtime,dest=setup()
    try:
        saved=await save_and_connect(runtime,dest,plan(store));app=runtime.app
        request=plan(store,key=saved['connection']['id'],revision=1)
        dest.save(Destination(name='Changed',address='127.0.0.1'),saved['connection']['id'],1)
        with pytest.raises(WorkbenchError) as exc:await save_and_connect(runtime,dest,request)
        assert exc.value.code=='revision_conflict'
        assert runtime.app is app
    finally:
        await runtime.stop();store.close()


async def test_destination_conflict_during_rebind_rolls_back_wire_and_profile(monkeypatch):
    store,runtime,dest=setup()
    try:
        saved=await save_and_connect(runtime,dest,plan(store));before=store.profile()
        request=plan(store,key=saved['connection']['id'],revision=1)
        request.network=request.network.model_copy(update={'address':f'127.0.0.1:{port()}'})
        original=runtime._start_locked;once=True
        async def concurrent(profile):
            nonlocal once
            if once:
                once=False;dest.save(Destination(name='Other browser',address='127.0.0.1'),saved['connection']['id'],1)
            return await original(profile)
        monkeypatch.setattr(runtime,'_start_locked',concurrent)
        with pytest.raises(WorkbenchError):await save_and_connect(runtime,dest,request)
        assert store.profile()==before
        assert dest.items()[0]['name']=='Other browser'
        assert runtime.status()['phase']=='running'
        assert runtime.profile.network==before[1].network
    finally:
        await runtime.stop();store.close()


def test_combined_endpoint_rejects_duplicate_or_mismatched_definitions():
    with pytest.raises(ValidationError):
        ConnectionApply(expected_revision=1,network=Network(),destination=Destination(name='x',transport='mstp',address='4'))
    with pytest.raises(ValidationError):
        ConnectionApply(expected_revision=1,network=Network(),destination=Destination(name='x',address='127.0.0.1'),connection_id='a'*32)


def test_http_save_and_connect_needs_no_separate_save_or_start():
    store,runtime,dest=setup()
    try:
        settings=Settings(role='client',allowed_hosts=('testserver',))
        with TestClient(create_app(settings,store)) as client:
            request=plan(store).model_dump(mode='json')
            response=client.post('/api/connections/apply',json=request,headers={'X-Workbench-Request':'1'})
            assert response.status_code==200,response.text()
            assert client.get('/ready').status_code==200
            row=client.get('/api/connections').json()['items'][0]
            assert row['network']['address']==client.get('/api/network').json()['network']['address']
            assert len(client.get('/api/connections').json()['items'])==1
    finally:store.close()


async def test_saved_connection_switches_two_real_peers():
    store,client,dest=setup();servers=[]
    try:
        for i in range(2):
            p=default_profile('server');p.device.instance=900001+i;p.network.address=f'127.0.0.1:{port()}'
            p.objects[0].properties['present-value']=20.0+i
            ss=Store(':memory:',p);server=Runtime(ss,'server');servers.append(server);await server.start()
            request=plan(store,p.network.address);request.network=request.network.model_copy(update={'address':f'127.0.0.1:{port()}'})
            result=await save_and_connect(client,dest,request)
            assert await client.read(Read(address=result['connection']['address'],object_id='analog-input,1'))==20.0+i
        first=dest.items()[0]
        request=ConnectionApply(expected_revision=store.profile()[0],connection_id=first['id'],expected_connection_revision=first['revision'],network=Network.model_validate(first['network']),destination=Destination.model_validate({k:v for k,v in first.items() if k not in {'id','revision'}}))
        result=await save_and_connect(client,dest,request)
        assert await client.read(Read(address=result['connection']['address'],object_id='analog-input,1'))==20.0
    finally:
        await client.stop();store.close()
        for s in servers:await s.stop();s.store.close()
