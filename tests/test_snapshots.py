import hashlib
import json
import pytest
from workbench.audit import canonical
from workbench.models import default_profile,Profile
from workbench.managed_objects import prepare_storage
from workbench.snapshots import Snapshot,Restore,export_snapshot,restore_snapshot
from workbench.store import Store
from workbench.protocol import Runtime
from workbench.errors import WorkbenchError


def setup_store():
    p=default_profile("server").model_dump()
    p["files"]=[{"instance":1,"name":"File","max_bytes":1024}]
    store=Store(":memory:",Profile.model_validate(p));prepare_storage(store)
    store.db.execute("INSERT INTO file_data VALUES('file,1',?)",(b'original bytes',))
    return store


async def test_snapshot_roundtrip_preserves_audit():
    store=setup_store();runtime=Runtime(store,"server")
    store.event("prior-history",{})
    snapshot=Snapshot.model_validate(export_snapshot(store))
    assert "password" not in json.dumps(snapshot.model_dump())
    store.db.execute("UPDATE file_data SET data=?",(b'changed',))
    result=await restore_snapshot(runtime,Restore(snapshot=snapshot,expected_revision=1,confirm="RESTORE"))
    assert result["restored"] and result["revision"]==2
    assert store.db.execute("SELECT data FROM file_data").fetchone()[0]==b'original bytes'
    assert any(e["kind"]=="prior-history" for e in store.events())
    assert store.audit.verify()["valid"]
    store.close()


async def test_restore_checksum_and_revision_are_atomic():
    store=setup_store();runtime=Runtime(store,"server")
    snapshot=Snapshot.model_validate(export_snapshot(store))
    bad=snapshot.model_copy(update={"sha256":"0"*64})
    with pytest.raises(WorkbenchError):
        await restore_snapshot(runtime,Restore(snapshot=bad,expected_revision=1,confirm="RESTORE"))
    with pytest.raises(WorkbenchError):
        await restore_snapshot(runtime,Restore(snapshot=snapshot,expected_revision=2,confirm="RESTORE"))
    assert store.profile()[0]==1
    assert store.db.execute("SELECT data FROM file_data").fetchone()[0]==b'original bytes'
    assert not store.events()
    store.close()


async def test_unknown_file_state_rejected_even_with_valid_digest():
    store=setup_store();runtime=Runtime(store,"server")
    data=export_snapshot(store);data["files"]["../../etc/passwd"]="00"
    data["sha256"]=hashlib.sha256(canonical({k:v for k,v in data.items() if k!="sha256"})).hexdigest()
    with pytest.raises(WorkbenchError):
        await restore_snapshot(runtime,Restore(snapshot=Snapshot.model_validate(data),expected_revision=1,confirm="RESTORE"))
    assert store.profile()[0]==1
    store.close()


def test_snapshot_browser_transport_preserves_numeric_values():
    """Execute the real JS request builder and restore through the HTTP API."""
    import math
    import subprocess
    from pathlib import Path
    from fastapi.testclient import TestClient
    from workbench.api import create_app
    from workbench.settings import Settings
    p=default_profile("server")
    p.objects[0].properties.update({"negative-zero":-0.0,"large-counter":9007199254740993,
                                    "small-number":1e-7,"caption":"日本語"})
    store=Store(":memory:",p)
    helper=Path("workbench/static/snapshot_transport.js").resolve()
    script="const fs=require('node:fs');const {restoreBody}=require(process.argv[1]);process.stdout.write(restoreBody(fs.readFileSync(0,'utf8'),1));"
    try:
        with TestClient(create_app(Settings(allowed_hosts=("testserver",)),store)) as client:
            response=client.get("/api/backup/export")
            assert response.status_code==200
            # Prove that ordinary JS reserialization really breaks this checksum.
            reserialized=subprocess.run(["node","-e","process.stdout.write(JSON.stringify(JSON.parse(require('node:fs').readFileSync(0,'utf8'))))"],
                                         input=response.content,capture_output=True,check=True).stdout
            with pytest.raises(WorkbenchError,match="digest"):
                from workbench.snapshots import validate_snapshot
                validate_snapshot(Snapshot.model_validate_json(reserialized))
            raw_body=subprocess.run(["node","-e",script,str(helper)],input=response.content,capture_output=True,check=True).stdout
            restored=client.post("/api/backup/restore",content=raw_body,
                                 headers={"Content-Type":"application/json","X-Workbench-Request":"1"})
            assert restored.status_code==200,restored.text
            assert restored.json()["restored"] is True
            current=store.profile()[1].objects[0].properties
            assert current["large-counter"]==9007199254740993
            assert math.copysign(1,current["negative-zero"])==-1
            assert current["small-number"]==1e-7
            assert current["caption"]=="日本語"
            assert store.audit.verify()["valid"]
    finally:
        store.close()


def trend_store():
    p=default_profile("server").model_dump()
    p["trends"]=[{"instance":1,"name":"History","source_object":"analog-input,1","mode":"triggered","buffer_size":16}]
    store=Store(":memory:",Profile.model_validate(p))
    prepare_storage(store)
    return store


@pytest.mark.parametrize("last_notify",[None,0,4294967295])
async def test_snapshot_accepts_optional_notification_counter(last_notify):
    store=trend_store()
    try:
        saved={"totalRecordCount":5,"lastNotifyRecord":last_notify}
        store.db.execute("INSERT INTO trend_state VALUES(?,?)",("trend-log,1",json.dumps(saved)))
        snapshot=Snapshot.model_validate(export_snapshot(store))
        result=await restore_snapshot(Runtime(store,"server"),Restore(snapshot=snapshot,expected_revision=1,confirm="RESTORE"))
        assert result["restored"]
        assert json.loads(store.db.execute("SELECT state FROM trend_state").fetchone()[0])==saved
    finally:
        store.close()


@pytest.mark.parametrize("bad",[
    {"totalRecordCount":None}, {"totalRecordCount":-1}, {"lastNotifyRecord":4294967296},
    {"unexpectedCounter":1}, {"totalRecordCount":True}, {"totalRecordCount":"1"},
])
async def test_snapshot_invalid_counters_leave_state_unchanged(bad):
    from pydantic import ValidationError
    store=trend_store()
    try:
        data=export_snapshot(store);data["trend_state"]["trend-log,1"]=bad
        data["sha256"]=hashlib.sha256(canonical({k:v for k,v in data.items() if k!="sha256"})).hexdigest()
        with pytest.raises((WorkbenchError,ValidationError)):
            await restore_snapshot(Runtime(store,"server"),Restore(snapshot=Snapshot.model_validate(data),expected_revision=1,confirm="RESTORE"))
        assert store.profile()[0]==1
        assert store.db.execute("SELECT count(*) FROM trend_state").fetchone()[0]==0
        assert store.audit.verify()["valid"]
    finally:
        store.close()


async def test_live_trend_snapshot_restore_and_read_range(tmp_path):
    import asyncio
    import socket
    from bacpypes3.primitivedata import ObjectIdentifier, Real
    from workbench.operations import Operations
    from workbench.operational_models import TrendRead
    p=default_profile("server").model_dump()
    with socket.socket(socket.AF_INET,socket.SOCK_DGRAM) as sock:
        sock.bind(("127.0.0.1",0));p["network"]["address"]=f"127.0.0.1:{sock.getsockname()[1]}"
    p["trends"]=[{"instance":1,"name":"Stored history","source_object":"analog-input,1","mode":"triggered","buffer_size":16}]
    store=Store(tmp_path/"trend-snapshot.db",Profile.model_validate(p))
    runtime=Runtime(store,"server")
    try:
        await runtime.start();await asyncio.sleep(.05)
        log=runtime.app.get_object_id(ObjectIdentifier("trend-log,1"))
        log.record(Real(20.25));log.record(Real(21.5))
        before=int(log.totalRecordCount)
        snapshot=Snapshot.model_validate(export_snapshot(store))
        assert "lastNotifyRecord" not in snapshot.trend_state["trend-log,1"]
        log.record(Real(99.0))
        await runtime.stop()
        assert (await restore_snapshot(runtime,Restore(snapshot=snapshot,expected_revision=1,confirm="RESTORE")))["restored"]
        assert json.loads(store.db.execute("SELECT state FROM trend_state").fetchone()[0])["totalRecordCount"]==before
        assert store.db.execute("SELECT count(*) FROM trend_records").fetchone()[0]==before
        await runtime.start();await asyncio.sleep(.05)
        log=runtime.app.get_object_id(ObjectIdentifier("trend-log,1"))
        # Restart appends the stack's log-interrupted status record, not a sample.
        assert int(log.totalRecordCount)==before+1
        assert log.logBuffer[-1].logDatum.logStatus[2]==1
        result=await Operations(runtime).trend_read(TrendRead(address=p["network"]["address"],object_id="trend-log,1",count=16))
        values=[row["log-datum"].get("real-value") for row in result["records"]]
        assert 20.25 in values and 21.5 in values and 99.0 not in values
    finally:
        await runtime.stop();store.close()
