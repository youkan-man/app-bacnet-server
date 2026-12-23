"""Actual independent server Devices plus browser-scoped management APIs."""
import asyncio
from pathlib import Path
import socket
import pytest
import httpx
from fastapi.testclient import TestClient
from workbench.api import create_app
from workbench.settings import Settings
from workbench.models import default_profile, Discover, Read, Write, Subscription
from workbench.store import Store
from workbench.protocol import Runtime

HEADERS={"X-Workbench-Request":"1"}

def port():
    with socket.socket(socket.AF_INET,socket.SOCK_DGRAM) as sock:
        sock.bind(("127.0.0.1",0));return sock.getsockname()[1]

@pytest.fixture
async def console(tmp_path):
    profile=default_profile("server")
    profile.network.address=f"127.0.0.1:{port()}"
    profile.device.accept_network_writes=True
    database=Store(tmp_path/"workbench.sqlite3",profile)
    settings=Settings(state_dir=tmp_path,allowed_hosts=("test",))
    app=create_app(settings,database)
    async with app.router.lifespan_context(app):
        async with httpx.AsyncClient(transport=httpx.ASGITransport(app=app),base_url="http://test",headers=HEADERS) as api:
            yield api,app,database
    database.close()

async def create(api,name="Air handler",instance=200001):
    response=await api.post("/api/hosting",json={"name":name,"instance":instance})
    assert response.status_code==200,response.text
    row=response.json();key=row["id"]
    profile=row["profile"];profile["network"]["address"]=f"127.0.0.1:{port()}"
    response=await api.put("/api/hosting/"+key,json={"profile":profile,"expected_revision":row["revision"],"start_on_boot":False})
    assert response.status_code==200,response.text
    return response.json()

async def test_multiple_hosts_publish_real_bacnet_and_stop_independently(console):
    api,app,store=console
    a=await create(api,"Supply AHU",220001)
    b=await create(api,"Return AHU",220002)
    addresses=[]
    for row,value in [(a,31.5),(b,22.0)]:
        key=row["id"]
        response=await api.put(f"/api/hosting/{key}/objects",json={"expected_revision":row["revision"],"point":{
            "identifier":"analog-value,1","name":"Temperature","commandable":True,
            "properties":{"present-value":value,"relinquish-default":value,"units":"degrees-celsius","cov-increment":.1}}})
        assert response.status_code==200,response.text
        started=await api.post(f"/api/hosting/{key}/start",json={})
        assert started.status_code==200,started.text
        addresses.append(row["profile"]["network"]["address"])
    cp=default_profile("client");cp.network.address=f"127.0.0.1:{port()}"
    cs=Store(":memory:",cp);client=Runtime(cs,"client")
    try:
        await client.start()
        for row,address,value in zip([a,b],addresses,[31.5,22.0]):
            discovered=await client.discover_devices(Discover(address=address,timeout=.5))
            assert any(d["instance"]==row["profile"]["device"]["instance"] for d in discovered)
            assert await client.read(Read(address=address,object_id="analog-value,1"))==value
        client.arm()
        await client.write(Write(address=addresses[0],object_id="analog-value,1",value=28.0,priority=8,confirm="WRITE"))
        assert await client.read(Read(address=addresses[1],object_id="analog-value,1"))==22.0
        await api.post(f"/api/hosting/{a['id']}/stop",json={})
        assert app.state.hosting.get(a['id']).app is None
        assert await client.read(Read(address=addresses[1],object_id="analog-value,1"))==22.0
        assert (await api.get("/health")).status_code==200
    finally:
        await client.stop();cs.close()

async def test_device_headers_are_browser_local_and_not_a_global_selection(console):
    api,app,store=console
    a,b=await create(api,"Alpha",230001),await create(api,"Beta",230002)
    for row in (a,b):
        head={"X-Workbench-Device":row["id"]}
        assert (await api.get("/api/profile",headers=head)).json()["profile"]["device"]["name"]==row["profile"]["device"]["name"]
        result=await api.post("/api/runtime/start",json={},headers=head)
        assert result.status_code==200,result.text
    assert app.state.runtime.app is None
    result=await api.post("/api/runtime/stop",json={"confirm":"STOP"},headers={"X-Workbench-Device":a["id"]})
    assert result.status_code==200
    assert (await api.get("/api/status",headers={"X-Workbench-Device":b["id"]})).json()["phase"]=="running"
    assert (await api.get("/api/profile")).json()["profile"]["device"]["instance"]==100001
    for key in ("../../tmp","x","0"*32):
        assert (await api.get("/api/status",headers={"X-Workbench-Device":key})).status_code==404

async def test_duplicate_ids_bindings_and_revision_guards(console):
    api,app,store=console
    a=await create(api)
    response=await api.post("/api/hosting",json={"name":"duplicate","instance":200001})
    assert response.status_code==409
    b=await create(api,"Second",200002)
    p=b["profile"];p["network"]=a["profile"]["network"]
    response=await api.put(f"/api/hosting/{b['id']}",json={"profile":p,"expected_revision":b["revision"]})
    assert response.status_code==200
    assert (await api.post(f"/api/hosting/{a['id']}/start",json={})).status_code==200
    denied=await api.post(f"/api/hosting/{b['id']}/start",json={})
    assert denied.status_code==409 and denied.json()["error"]["code"]=="binding_in_use"
    assert (await api.put(f"/api/hosting/{a['id']}",json={"profile":a["profile"],"expected_revision":a["revision"]})).status_code==200
    assert (await api.delete(f"/api/hosting/{b['id']}?expected_revision=1")).status_code==409

async def test_configured_objects_and_local_values_are_real_and_persisted(console):
    api,app,store=console
    h=await create(api);key=h['id']
    body={"expected_revision":h["revision"],"point":{"identifier":"analog-input,3","name":"Sensor","properties":{"present-value":20.0,"units":"degrees-celsius"}}}
    response=await api.put(f"/api/hosting/{key}/objects",json=body)
    assert response.status_code==200,response.text
    revision=response.json()["revision"]
    assert (await api.put(f"/api/hosting/{key}/objects",json=body)).status_code==409
    assert (await api.post(f"/api/hosting/{key}/start",json={})).status_code==200
    changed=await api.put(f"/api/hosting/{key}/value",json={"object_id":"analog-input,3","value":27.5})
    assert changed.status_code==200,changed.text
    read=await api.post(f"/api/hosting/{key}/properties/read",json={"address":"ignored","object_id":"analog-input,3","property_id":"present-value"})
    assert read.json()["value"]==27.5
    await api.post(f"/api/hosting/{key}/stop",json={})
    # Configuration is persistent; runtime sensor values intentionally reset on restart.
    await api.post(f"/api/hosting/{key}/start",json={})
    read=await api.post(f"/api/hosting/{key}/properties/read",json={"address":"ignored","object_id":"analog-input,3"})
    assert read.json()["value"]==20.0
    await api.post(f"/api/hosting/{key}/stop",json={})
    assert (await api.delete(f"/api/hosting/{key}/objects/analog-input,3?expected_revision={revision}")).status_code==200
    assert app.state.hosting.get(key).store.profile()[1].objects==[]

async def test_remove_host_stops_only_its_runtime_and_keeps_state(console):
    api,app,root=console
    h=await create(api);key=h['id']
    await api.post(f"/api/hosting/{key}/start",json={})
    response=await api.delete(f"/api/hosting/{key}?expected_revision={h['revision']}")
    assert response.status_code==200,response.text
    assert response.json()["state_retained"]
    assert len((await api.get("/api/hosting")).json()["items"])==1
    assert (app.state.hosting.directory/key/"workbench.sqlite3").is_file()
    assert (await api.get("/api/status",headers={"X-Workbench-Device":key})).status_code==404
    assert root.audit.verify()["valid"]

async def test_saved_hosts_restore_and_autostart_independently(tmp_path):
    rootpath=tmp_path/"workbench.sqlite3";p=default_profile("server");p.network.address=f"127.0.0.1:{port()}"
    settings=Settings(state_dir=tmp_path,allowed_hosts=("test",))
    store=Store(rootpath,p);app=create_app(settings,store)
    async with app.router.lifespan_context(app):
        async with httpx.AsyncClient(transport=httpx.ASGITransport(app=app),base_url="http://test",headers=HEADERS) as api:
            row=await create(api);key=row["id"]
            response=await api.put(f"/api/hosting/{key}",json={"profile":row["profile"],"expected_revision":row["revision"],"start_on_boot":True})
            assert response.status_code==200,response.text
    store.close()
    store=Store(rootpath,p);app=create_app(settings,store)
    try:
        async with app.router.lifespan_context(app):
            assert app.state.hosting.get(key).status()["transport_ready"]
            assert app.state.hosting.get("default").app is None
    finally:store.close()


def test_hosting_is_server_function_not_a_client_copy():
    store=Store(":memory:",default_profile("client"))
    try:
        with TestClient(create_app(Settings(role="client",allowed_hosts=("testserver",)),store)) as client:
            assert client.get("/api/hosting").status_code==404
            assert client.post("/api/hosting",json={"name":"wrong","instance":1},headers=HEADERS).status_code==404
    finally:store.close()

async def test_add_edit_delete_objects_and_add_device_without_stopping_publication(console):
    api, app, store = console
    assert (await api.post('/api/runtime/start', json={})).status_code == 200
    runtime = app.state.hosting.get('default')
    application, started = runtime.app, runtime.started
    output = application.get_object_id(__import__('bacpypes3.primitivedata', fromlist=['ObjectIdentifier']).ObjectIdentifier('analog-output,1'))
    assert (await api.put('/api/hosting/default/value', json={'object_id':'analog-output,1','value':29.5,'priority':8})).status_code == 200
    cp=default_profile('client');cp.network.address=f'127.0.0.1:{port()}'
    cs=Store(':memory:',cp);client=Runtime(cs,'client');await client.start()
    address=runtime.profile.network.address
    try:
        revision=store.profile()[0]
        point={'identifier':'analog-value,90','name':'Live added','commandable':True,
               'properties':{'present-value':14.0,'relinquish-default':14.0,'units':'degrees-celsius','cov-increment':.1}}
        created=await api.put('/api/hosting/default/objects',json={'expected_revision':revision,'point':point})
        assert created.status_code==200,created.text
        assert runtime.app is application and runtime.started==started and runtime.transport_ready()
        assert await client.read(Read(address=address,object_id='analog-value,90'))==14.0
        assert await client.read(Read(address=address,object_id='analog-output,1'))==29.5
        assert runtime.app.get_object_id(output.objectIdentifier) is output
        # No write-unlock request and no deadline, including a stale legacy timer.
        client.armed_until=-1
        await client.write(Write(address=address,object_id='analog-value,90',value=18.0,priority=8))
        assert await client.read(Read(address=address,object_id='analog-value,90'))==18.0
        point['properties']['present-value']=16.0;point['properties']['relinquish-default']=16.0
        changed=await api.put('/api/hosting/default/objects',json={'expected_revision':created.json()['revision'],'point':point,'original_identifier':'analog-value,90'})
        assert changed.status_code==200,changed.text
        assert await client.read(Read(address=address,object_id='analog-value,90'))==16.0
        # A new Device can be created and published while the first one stays online.
        other=await create(api,'Added during publication',220009)
        assert (await api.post(f"/api/hosting/{other['id']}/start",json={})).status_code==200
        assert runtime.app is application and runtime.started==started
        assert await client.read(Read(address=address,object_id='analog-output,1'))==29.5
        deleted=await api.delete('/api/hosting/default/objects/analog-value,90?expected_revision='+str(changed.json()['revision']))
        assert deleted.status_code==200,deleted.text
        assert runtime.app is application and runtime.started==started
        object_list=await client.read(Read(address=address,object_id='device,100001',property_id='object-list'))
        assert 'analog-value,90' not in object_list
        assert all(p.identifier!='analog-value,90' for p in store.profile()[1].objects)
    finally:
        await client.stop();cs.close()

async def test_live_profile_persistence_failure_keeps_objects_and_metadata(console, monkeypatch):
    from workbench.models import Point
    from workbench.errors import WorkbenchError
    api, app, store=console
    await api.post('/api/runtime/start',json={})
    runtime=app.state.hosting.get('default');application=runtime.app
    identifiers=dict(application.objectIdentifier);names=dict(application.objectName)
    revision,profile=store.profile();profile.device.name='Must roll back'
    profile.objects.append(Point(identifier='analog-value,90',name='Uncommitted',properties={'present-value':1.0,'units':'no-units'}))
    def fail(*args):raise WorkbenchError('storage_failed','test injected write failure',500)
    monkeypatch.setattr(store,'save_profile',fail)
    with pytest.raises(WorkbenchError):await runtime.save(profile,revision)
    assert application.objectIdentifier==identifiers and application.objectName==names
    assert str(application.device_object.objectName)=='Workbench Server'
    assert store.profile()[0]==revision
    assert runtime.transport_ready()
    await asyncio.sleep(.05)

async def test_no_arbitrary_32_host_cap(console):
    api, app, store=console
    for i in range(33):
        response=await api.post('/api/hosting',json={'name':f'Device {i}','instance':330000+i})
        assert response.status_code==200,response.text
    assert len(app.state.hosting.runtimes)==34
