"""Transactional Workbench snapshots, not the BACnet device Backup/Restore protocol.

Includes persisted configuration, file contents and encoded trend records. Excludes
accounts, session cookies, private keys and audit signing keys. Audit history is
retained locally and is never rolled back by a restore.
"""
import hashlib
import hmac
import json
from typing import Any, Literal
from pydantic import BaseModel, ConfigDict, Field, StrictInt
from bacpypes3.local.logbuffer import SQLiteLogBuffer
from .audit import canonical
from .managed_objects import prepare_storage
from .models import Profile
from .errors import WorkbenchError

MAX_SNAPSHOT_BYTES=24*1024*1024


class Snapshot(BaseModel):
    model_config=ConfigDict(extra="forbid")
    format: Literal["bacnet-workbench-snapshot-v1"]
    profile: dict[str,Any]
    files: dict[str,str]
    trends: dict[str,list[str]]
    trend_state: dict[str,dict[str,StrictInt | None]]
    sha256: str = Field(pattern=r"^[0-9a-f]{64}$")


class Restore(BaseModel):
    model_config=ConfigDict(extra="forbid")
    snapshot: Snapshot
    expected_revision: int = Field(ge=1)
    confirm: Literal["RESTORE"]


def export_snapshot(store):
    prepare_storage(store)
    with store._lock:
        store.db.execute("BEGIN")
        try:
            _,profile=store.profile()
            file_ids={f"file,{f.instance}" for f in profile.files}
            trend_ids={f"trend-log,{t.instance}" for t in profile.trends}
            files={k:bytes(v).hex() for k,v in store.db.execute("SELECT object_id,data FROM file_data") if k in file_ids}
            trends={k:[] for k in trend_ids}
            for k,raw in store.db.execute("SELECT object_id,record FROM trend_records ORDER BY seq"):
                if k in trends:trends[k].append(bytes(raw).hex())
            states={k:json.loads(raw) for k,raw in store.db.execute("SELECT object_id,state FROM trend_state") if k in trend_ids}
            data={"format":"bacnet-workbench-snapshot-v1","profile":profile.model_dump(mode="json"),
                  "files":files,"trends":trends,"trend_state":states}
            raw=canonical(data)
            if len(raw)>MAX_SNAPSHOT_BYTES:
                raise WorkbenchError("snapshot_limit","Snapshot exceeds 24 MiB",413)
            data["sha256"]=hashlib.sha256(raw).hexdigest()
            store.db.execute("COMMIT")
            return data
        except BaseException:
            store.db.execute("ROLLBACK");raise


def validate_snapshot(snapshot: Snapshot):
    data=snapshot.model_dump(mode="json",exclude={"sha256"})
    raw=canonical(data)
    if len(raw)>MAX_SNAPSHOT_BYTES or not hmac.compare_digest(hashlib.sha256(raw).hexdigest(),snapshot.sha256):
        raise WorkbenchError("snapshot_integrity","Snapshot digest or size is invalid",422)
    profile=Profile.model_validate(snapshot.profile)
    files={f"file,{f.instance}":f for f in profile.files}
    trends={f"trend-log,{t.instance}":t for t in profile.trends}
    if not set(snapshot.files)<=set(files) or not set(snapshot.trends)<=set(trends) or not set(snapshot.trend_state)<=set(trends):
        raise WorkbenchError("snapshot_objects","Snapshot contains unconfigured object state",422)
    decoded_files={}
    decoded_trends={}
    try:
        for key,value in snapshot.files.items():
            decoded_files[key]=bytes.fromhex(value)
            if len(decoded_files[key])>files[key].max_bytes:raise ValueError("File capacity exceeded")
        for key,values in snapshot.trends.items():
            if len(values)>trends[key].buffer_size:raise ValueError("Trend capacity exceeded")
            decoded_trends[key]=[]
            for value in values:
                if len(value)>8192:raise ValueError("Log record too large")
                record=bytes.fromhex(value)
                SQLiteLogBuffer.decode_record(record) # no pickle, paths or executable state
                decoded_trends[key].append(record)
        for state in snapshot.trend_state.values():
            if not set(state)<= {"totalRecordCount","lastNotifyRecord"}:
                raise ValueError("Unknown log counter")
            for key,value in state.items():
                # Old snapshots contain null for this optional BACnet property.
                # Preserve its absence, never invent a notification sequence.
                if key=="lastNotifyRecord" and value is None:
                    continue
                if value is None or not 0<=value<=4294967295:
                    raise ValueError("Invalid log counter")
    except Exception as error:
        raise WorkbenchError("snapshot_data","Snapshot state is invalid",422) from error
    return profile,decoded_files,decoded_trends


async def restore_snapshot(runtime, request: Restore):
    profile,files,trends=validate_snapshot(request.snapshot)
    async with runtime._lifecycle:
        if runtime.app or runtime.phase in {"starting","stopping"}:
            raise WorkbenchError("stop_before_restore","Stop the runtime before restoring",409)
        store=runtime.store
        prepare_storage(store)
        with store._lock:
            store.db.execute("BEGIN IMMEDIATE")
            try:
                cursor=store.db.execute("UPDATE profile SET document=?,revision=revision+1 WHERE singleton=1 AND revision=?",
                                         (profile.model_dump_json(),request.expected_revision))
                if cursor.rowcount!=1:
                    raise WorkbenchError("revision_conflict","Reload the profile revision before restoring",409)
                for table in ("file_data","trend_records","trend_state"):
                    store.db.execute("DELETE FROM "+table)
                store.db.executemany("INSERT INTO file_data VALUES(?,?)",files.items())
                for key,rows in trends.items():
                    store.db.executemany("INSERT INTO trend_records(object_id,record) VALUES(?,?)",((key,row) for row in rows))
                store.db.executemany("INSERT INTO trend_state VALUES(?,?)",((key,json.dumps(value)) for key,value in request.snapshot.trend_state.items()))
                store._append("snapshot.restored",{"sha256":request.snapshot.sha256,"revision":request.expected_revision+1})
                store.db.execute("COMMIT")
            except BaseException:
                store.db.execute("ROLLBACK");raise
        runtime.profile=None
        return {"revision":request.expected_revision+1,"restored":True,"audit_history_replaced":False}
