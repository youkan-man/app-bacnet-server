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
