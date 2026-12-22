"""Dynamic destinations and BACnet rebind do not alter the Web listener."""
import asyncio
import json
import socket
from dataclasses import fields

import pytest
from fastapi.testclient import TestClient
from pydantic import ValidationError

from workbench.api import create_app
from workbench.errors import WorkbenchError
from workbench.models import Network, default_profile, Read, Discover
from workbench.networking import Destination, Destinations, NetworkApply, endpoint, interfaces
from workbench.protocol import Runtime
from workbench.settings import Settings
from workbench.store import Store

H={"X-Workbench-Request":"1"}

def port():
    with socket.socket(socket.AF_INET,socket.SOCK_DGRAM) as sock:
        sock.bind(("127.0.0.1",0))
        return sock.getsockname()[1]

def profile(role,instance=None,value=None):
    p=default_profile(role)
    p.network.address=f"127.0.0.1:{port()}"
    if instance is not None:p.device.instance=instance
    if value is not None:p.objects[0].properties["present-value"]=value
    return p

def test_defaults_are_not_loopback_restricted():
    settings=Settings()
    assert settings.host=="0.0.0.0" and settings.allowed_hosts==("*",)
    assert default_profile("client").network.address=="0.0.0.0:47809"
    assert default_profile("server").network.address=="0.0.0.0:47808"
    assert default_profile("client").network.allowed_networks==[]
    assert "users_file" not in {f.name for f in fields(Settings)}

@pytest.mark.parametrize("bad",[
    "https://device.example:47808","device.example/path","user@device.example",
    "device.example:0","device.example:65536","device.example:","bad host","999.999.1.1",
    "::1","[::1]:47808","device.example?x=1","a..b","-bad.example"
])
def test_bad_ipv4_destinations_rejected(bad):
    with pytest.raises(ValueError):endpoint(bad,"ipv4")

@pytest.mark.parametrize("transport,address,host,port_number",[
    ("ipv4","plant.example:47809","plant.example",47809),
    ("ipv4","192.0.2.1","192.0.2.1",47808),
    ("ipv6","[::1]:47810","::1",47810),
    ("ipv6","plant.example","plant.example",47808),
])
def test_destination_syntax(transport,address,host,port_number):
    assert endpoint(address,transport)==(host,port_number)

def test_address_book_is_persistent_revisioned_and_not_profile(tmp_path):
    path=tmp_path/"state.db";p=profile("client")
    s=Store(path,p);book=Destinations(s)
    saved=book.save(Destination(name="本館",address="plant.example:47808",instance=100))
    with pytest.raises(WorkbenchError):
        book.save(Destination(name="wrong",address="192.0.2.8"),saved["id"],99)
    changed=book.save(Destination(name="別棟",address="192.0.2.8"),saved["id"],1)
    assert changed["revision"]==2 and s.profile()[0]==1
    assert s.audit.verify()["valid"];s.close()
    s=Store(path,p);book=Destinations(s)
    assert book.items()==[changed]
    with pytest.raises(WorkbenchError):book.delete(saved["id"],1)
    assert book.delete(saved["id"],2)["deleted"]
    assert book.items()==[];s.close()

def test_lan_host_same_origin_api_without_credentials():
    store=Store(":memory:",profile("client"))
    with TestClient(create_app(Settings(),store),base_url="http://192.0.2.10:8081") as web:
        assert web.get("/").status_code==200
        assert web.get("/api/network").json()["http"]["host"]=="0.0.0.0"
        r=web.post("/api/connections",headers={**H,"Origin":"http://192.0.2.10:8081"},
                   json={"name":"LAN target","address":"192.0.2.50:47808"})
        assert r.status_code==200 and "set-cookie" not in r.headers
        assert web.get("/api/auth/me").status_code==404
        assert web.post("/api/connections",headers={**H,"Origin":"http://other.example"},
                        json={"name":"foreign origin","address":"192.0.2.1"}).status_code==403
        assert web.get("/health",headers={"Host":"user@host"}).status_code==400
    store.close()

async def test_unrestricted_target_and_explicit_cidr_policy():
    store=Store(":memory:",profile("client"));r=Runtime(store,"client")
    assert str(r.target("192.0.2.5:47808"))=="192.0.2.5"
    store.save_profile(store.profile()[1].model_copy(update={"network":Network(allowed_networks=["127.0.0.0/8"])}),1)
    with pytest.raises(WorkbenchError) as denied:r.target("192.0.2.5")
    assert denied.value.code=="destination_denied"
    with pytest.raises(WorkbenchError):r.target("255.255.255.255")
    store.close()

async def test_switch_remote_targets_without_restarting_client():
    peers=[]
    try:
        for role,instance,value in [("server",101,21.25),("server",102,32.5),("client",103,None)]:
            s=Store(":memory:",profile(role,instance,value));r=Runtime(s,role);peers.append(r);await r.start()
        a,b,c=peers;app=c.app;started=c.started
        for peer,value in [(a,21.25),(b,32.5),(a,21.25)]:
            # DNS is resolved per request rather than freezing the first target.
            address=peer.profile.network.address.replace("127.0.0.1","localhost")
            assert await c.read(Read(address=address,object_id="analog-input,1"))==value
        assert c.app is app and c.started==started
    finally:
        for r in reversed(peers):await r.stop();r.store.close()
        await asyncio.sleep(.05)

async def test_reconfigure_commit_conflict_and_rollback(tmp_path):
    s=Store(tmp_path/"state.db",profile("client"));r=Runtime(s,"client")
    try:
        await r.start();r.arm()
        old=s.profile()[1].network
        new=Network(address=f"127.0.0.2:{port()}",timeout_seconds=.5)
        result=await r.reconfigure(NetworkApply(expected_revision=1,network=new,start=True,confirm="APPLY NETWORK"))
        assert result["revision"]==2 and r.transport_ready() and not r.write_armed
        assert r.profile.network.address==new.address and s.profile()[1].network==new
        with pytest.raises(WorkbenchError) as conflict:
            await r.reconfigure(NetworkApply(expected_revision=1,network=old,start=True,confirm="APPLY NETWORK"))
        assert conflict.value.code=="revision_conflict" and r.transport_ready()
        bad=Network(address=f"198.51.100.254:{port()}",timeout_seconds=.5)
        with pytest.raises(WorkbenchError) as failed:
            await r.reconfigure(NetworkApply(expected_revision=2,network=bad,start=True,confirm="APPLY NETWORK"))
        assert failed.value.code=="network_apply_failed"
        assert "restored" in str(failed.value)
        assert r.transport_ready() and r.profile.network.address==new.address
        assert s.profile()[0]==2 and s.profile()[1].network==new
        assert s.audit.verify()["valid"]
    finally:await r.stop();s.close()

async def test_reconfigure_drains_existing_request_without_repeating_it():
    s=Store(":memory:",profile("client"));r=Runtime(s,"client")
    entered=asyncio.Event();release=asyncio.Event();calls=[]
    async def request():
        entered.set();await release.wait();calls.append("once");return "done"
    try:
        await r.start()
        active=asyncio.create_task(r._execute("test.delayed",{},request))
        await entered.wait()
        change=asyncio.create_task(r.reconfigure(NetworkApply(expected_revision=1,
            network=Network(address=f"127.0.0.2:{port()}"),confirm="APPLY NETWORK")))
        await asyncio.sleep(.05)
        with pytest.raises(WorkbenchError) as busy:r._live()
        assert busy.value.code=="network_reconfiguring"
        release.set()
        assert await active=="done";await change
        assert calls==["once"] and r.transport_ready()
    finally:await r.stop();s.close()

def test_http_survives_apply_failure_and_can_retry():
    s=Store(":memory:",profile("client"))
    with TestClient(create_app(Settings(host="0.0.0.0",port=8081),s)) as web:
        initial=web.get("/api/network").json()
        network={**initial["network"],"address":f"127.0.0.2:{port()}","timeout_seconds":.5}
        body={"network":network,"expected_revision":1,"start":True,"confirm":"APPLY NETWORK"}
        result=web.put("/api/network",headers=H,json=body)
        assert result.status_code==200,result.text
        body["expected_revision"]=2;body["network"]["address"]=f"198.51.100.254:{port()}"
        assert web.put("/api/network",headers=H,json=body).status_code==422
        current=web.get("/api/network").json()
        assert current["http"]=={"host":"0.0.0.0","port":8081}
        assert current["revision"]==2 and current["status"]["transport_ready"]
        assert web.get("/health").status_code==200
    s.close()
