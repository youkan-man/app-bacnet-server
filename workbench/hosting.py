"""Independent hosted Device lifecycles; browser selection never changes global state."""
from __future__ import annotations

import asyncio
import ipaddress
import json
import re
import uuid
from pathlib import Path
from typing import Any

from pydantic import Field, field_validator
from .errors import WorkbenchError
from .models import Model, Profile, Device, Point, bounded_json
from .networking import NetworkApply
from .protocol import Runtime
from .store import Store


class HostedCreate(Model):
    name: str = Field(min_length=1, max_length=128)
    instance: int = Field(ge=0, le=4_194_302)
    template_id: str = "default"
    start_on_boot: bool = False
    @field_validator("name")
    @classmethod
    def clean_name(cls,value):
        value=value.strip()
        if not value or "\x00" in value:raise ValueError("A non-empty device name is required")
        return value

    # The binding is inherited once from the selected device; individual operation
    # screens never ask for another network. IP ports are allocated from the profile set.


class HostedUpdate(Model):
    expected_revision: int = Field(ge=1)
    profile: Profile
    start_on_boot: bool = False


class PointUpdate(Model):
    expected_revision: int = Field(ge=1)
    point: Point
    original_identifier: str | None = Field(default=None, max_length=96)


class LocalValue(Model):
    object_id: str = Field(min_length=3, max_length=96)
    value: Any
    priority: int | None = Field(default=None, ge=1, le=16)


    @field_validator("value")
    @classmethod
    def json_value(cls,value):
        return bounded_json(value)


class Hosting:
    """One Runtime and Store per Device, including the pre-existing default store.

    The root registry owns membership/autostart. Each Device owns profile/records/
    file data/audit/certificates. Membership removal archives state rather than
    deleting unrelated persisted data. No shared 'active device' exists on the server.
    """
    def __init__(self, store: Store, default: Runtime, settings):
        self.root, self.settings = store, settings
        self.lock = asyncio.Lock()
        self.runtimes = {"default": default}
        store.db.execute("""CREATE TABLE IF NOT EXISTS hosted_devices(
            id TEXT PRIMARY KEY, start_on_boot INTEGER NOT NULL DEFAULT 0,
            archived INTEGER NOT NULL DEFAULT 0)""")
        store.db.execute("INSERT OR IGNORE INTO hosted_devices(id,start_on_boot) VALUES('default',?)",
                         (int(settings.autostart),))
        self.memory = str(store.path) == ":memory:"
        self.directory = Path(settings.state_dir) / "devices"
        for key, in store.db.execute("SELECT id FROM hosted_devices WHERE archived=0 AND id!='default'"):
            self._validate_key(key)
            if self.memory:
                continue
            path = self.directory / key / "workbench.sqlite3"
            if not path.is_file():
                raise RuntimeError(f"Hosted device data is missing: {key}")
            child = Store(path, Profile())
            self.runtimes[key] = Runtime(child, "server", path.parent / "sc", settings.mstp_helper)

    @staticmethod
    def _validate_key(key):
        if key != "default" and not re.fullmatch(r"[0-9a-f]{32}", key):
            raise WorkbenchError("host_not_found", "Hosted device was not found", 404)

    def get(self, key="default") -> Runtime:
        self._validate_key(key)
        if key not in self.runtimes:
            raise WorkbenchError("host_not_found", "Hosted device was removed; select another device", 404)
        return self.runtimes[key]

    def document(self, key):
        runtime = self.get(key)
        revision, profile = runtime.store.profile()
        auto = self.root.db.execute("SELECT start_on_boot FROM hosted_devices WHERE id=? AND archived=0", (key,)).fetchone()
        return {"id":key, "revision":revision, "profile":profile.model_dump(mode="json"),
                "start_on_boot":bool(auto[0]), "status":runtime.status(), "primary":key=="default"}

    def items(self):
        return [self.document(key) for key in self.runtimes]

    @staticmethod
    def endpoint(profile):
        n = profile.network
        if n.transport == "mstp":
            return ("mstp", str(Path(n.mstp.device).resolve()))
        if n.transport == "sc":
            return ("sc", n.address.lower())
        if n.transport == "ipv6":
            match=re.fullmatch(r"\[([^]]+)\](?::(\d+))?",n.address)
            return ("ipv6",str(ipaddress.IPv6Address(match[1])),int(match[2] or 47808))
        match=re.fullmatch(r"([^/:]+)(?:/\d+)?(?::(\d+))?",n.address)
        return ("ipv4",str(ipaddress.IPv4Address(match[1])),int(match[2] or 47808))

    def validate(self, profile, exclude=None, opening=False):
        candidate=self.endpoint(profile)
        for key, runtime in self.runtimes.items():
            if key==exclude:
                continue
            other=runtime.store.profile()[1]
            if other.device.instance==profile.device.instance:
                raise WorkbenchError("duplicate_device_instance","Another hosted device has this Device ID",409)
            if not opening or runtime.app is None:
                continue
            current=self.endpoint(runtime.profile)
            conflict=candidate==current
            if candidate[0]==current[0]=="ipv4" and candidate[2]==current[2]:
                conflict=conflict or "0.0.0.0" in (candidate[1],current[1])
            if candidate[0]==current[0]=="sc":
                conflict=conflict or profile.network.secure_connect.device_uuid==runtime.profile.network.secure_connect.device_uuid
            if conflict:
                raise WorkbenchError("binding_in_use","Another hosted device owns this communication endpoint",409)

    async def boot(self):
        for key, auto in self.root.db.execute("SELECT id,start_on_boot FROM hosted_devices WHERE archived=0").fetchall():
            if auto:
                try:
                    await self.start(key)
                except WorkbenchError:
                    pass  # Its error is visible; other devices and HTTP remain available.

    async def close(self):
        errors=[]
        for key, runtime in list(self.runtimes.items()):
            try:
                await runtime.stop()
            except Exception as exc:
                errors.append(exc)
            finally:
                if key!="default":runtime.store.close()
        self.runtimes={}
        if errors:raise errors[0]

    async def create(self, request:HostedCreate):
        async with self.lock:
            if len(self.runtimes)>=32:
                raise WorkbenchError("host_limit","Maximum 32 hosted devices",409)
            source=self.get(request.template_id).store.profile()[1]
            network=source.network.model_copy(deep=True)
            profiles=[r.store.profile()[1] for r in self.runtimes.values()]
            if network.transport in {"ipv4","ipv6"}:
                used={self.endpoint(p)[-1] for p in profiles if p.network.transport==network.transport}
                port=next((p for p in range(47808,65536) if p not in used),None)
                if port is None:
                    raise WorkbenchError("endpoint_limit","No unused configured UDP port",409)
                if network.transport=="ipv4":
                    network.address=re.sub(r":\d+$","",network.address)+f":{port}"
                else:
                    network.address=network.address.split("]")[0]+f"]:{port}"
                    network.ipv6_vmac="0x"+uuid.uuid4().hex[:6]
            elif network.transport=="sc":
                network.address="0x02"+uuid.uuid4().hex[:10]
                network.secure_connect.device_uuid=uuid.uuid4()
            profile=Profile(device=Device(instance=request.instance,name=request.name,
                vendor_id=source.device.vendor_id,accept_network_writes=source.device.accept_network_writes),
                network=network,vendors=source.vendors)
            self.validate(profile)
            key=uuid.uuid4().hex
            path=":memory:" if self.memory else self.directory / key / "workbench.sqlite3"
            child=Store(path,profile)
            runtime=Runtime(child,"server",None if self.memory else self.directory/key/"sc",self.settings.mstp_helper)
            try:
                self.root.db.execute("BEGIN IMMEDIATE")
                self.root.db.execute("INSERT INTO hosted_devices(id,start_on_boot) VALUES(?,?)",(key,int(request.start_on_boot)))
                self.root._append("hosting.created",{"id":key,"instance":profile.device.instance,"name":profile.device.name})
                self.root.db.execute("COMMIT")
            except BaseException:
                self.root.db.execute("ROLLBACK")
                child.close()
                raise
            self.runtimes[key]=runtime
            return self.document(key)

    async def start(self,key):
        async with self.lock:
            runtime=self.get(key)
            self.validate(runtime.store.profile()[1],key,opening=True)
            return await runtime.start()

    async def stop(self,key):
        async with self.lock:
            return await self.get(key).stop()

    async def save(self,key,profile,expected_revision,start_on_boot=None):
        async with self.lock:
            runtime=self.get(key)
            self.validate(profile,key)
            revision=await runtime.save(profile,expected_revision)
            if start_on_boot is not None:
                self.root.db.execute("UPDATE hosted_devices SET start_on_boot=? WHERE id=?",(int(start_on_boot),key))
            return revision

    async def reconfigure(self,key,request):
        async with self.lock:
            runtime=self.get(key)
            candidate=Profile.model_validate({**runtime.store.profile()[1].model_dump(mode="json"),
                                              "network":request.network.model_dump(mode="json")})
            self.validate(candidate,key,opening=request.start)
            return await runtime.reconfigure(request)

    async def remove(self,key,expected):
        async with self.lock:
            if key=="default":
                raise WorkbenchError("primary_device","The primary device owns the existing store; stop it instead",409)
            runtime=self.get(key)
            if runtime.store.profile()[0]!=expected:
                raise WorkbenchError("revision_conflict","Reload the device before removing it",409)
            await runtime.stop()
            self.root.db.execute("BEGIN IMMEDIATE")
            try:
                self.root.db.execute("UPDATE hosted_devices SET archived=1,start_on_boot=0 WHERE id=?",(key,))
                self.root._append("hosting.removed",{"id":key,"state_retained":True})
                self.root.db.execute("COMMIT")
            except BaseException:
                self.root.db.execute("ROLLBACK");raise
            runtime.store.close()
            del self.runtimes[key]
            return {"removed":True,"state_retained":True}

    async def point(self,key,request:PointUpdate):
        async with self.lock:
            runtime=self.get(key)
            revision,profile=runtime.store.profile()
            if revision!=request.expected_revision:
                raise WorkbenchError("revision_conflict","Reload the device before editing objects",409)
            items=[p.model_dump() for p in profile.objects]
            original=request.original_identifier
            if original is not None:
                if not any(p["identifier"]==original for p in items):
                    raise WorkbenchError("point_not_found","Configured object was not found",404)
                items=[p for p in items if p["identifier"]!=original]
            items.append(request.point.model_dump())
            candidate=Profile.model_validate({**profile.model_dump(),"objects":items})
            self.validate(candidate,key)
            revision=await runtime.save(candidate,revision)
            return {"revision":revision,"point":request.point.model_dump()}

    async def remove_point(self,key,identifier,expected):
        async with self.lock:
            runtime=self.get(key)
            revision,profile=runtime.store.profile()
            if revision!=expected:
                raise WorkbenchError("revision_conflict","Reload before editing objects",409)
            if not any(p.identifier==identifier for p in profile.objects):
                raise WorkbenchError("point_not_found","Configured object was not found",404)
            candidate=Profile.model_validate({**profile.model_dump(),
                "objects":[p.model_dump() for p in profile.objects if p.identifier!=identifier]})
            revision=await runtime.save(candidate,revision)
            return {"revision":revision,"removed":True}

    async def read_property(self,key,request):
        from .encoding import json_value
        runtime=self.get(key)
        app=runtime._live()
        try:
            info=await app.get_vendor_info(vendor_identifier=runtime.profile.device.vendor_id)
            objid=await app.parse_object_identifier(request.object_id,vendor_info=info)
            prop=await app.parse_property_reference(str(request.property_id),vendor_info=info)
            obj=app.get_object_id(objid)
            if obj is None:
                raise WorkbenchError("unknown_object","Object was not found",404)
            index=request.array_index if request.array_index is not None else prop.propertyArrayIndex
            value=await obj.read_property(prop.propertyIdentifier,index)
            return {"value":json_value(value)}
        except WorkbenchError:
            raise
        except Exception as exc:
            raise WorkbenchError("property_read_failed",str(exc)[:256],422) from exc

    async def value(self,key,request:LocalValue):
        from bacpypes3.primitivedata import ObjectIdentifier, Null
        from bacpypes3.local.cmd import Commandable
        bounded_json(request.value)
        if request.priority==6:
            raise WorkbenchError("reserved_priority","Priority 6 is reserved",422)
        runtime=self.get(key)
        async with runtime._lifecycle:
            app=runtime._live()
            info=await app.get_vendor_info(vendor_identifier=runtime.profile.device.vendor_id)
            object_id=await app.parse_object_identifier(request.object_id,vendor_info=info)
            obj=app.get_object_id(object_id)
            if obj is None or not hasattr(obj,"presentValue"):
                raise WorkbenchError("point_not_found","Object has no editable present value",404)
            datatype=obj.get_property_type("presentValue")
            try:
                typed=Null(()) if request.value is None else datatype(request.value)
                if isinstance(obj,Commandable):
                    await obj.write_property("presentValue",typed,priority=request.priority or 16)
                else:
                    if request.value is None or request.priority is not None:
                        raise ValueError("A non-commandable object requires a concrete value without priority")
                    obj.presentValue=typed
            except (ValueError,TypeError) as exc:
                raise WorkbenchError("invalid_value",str(exc),422) from exc
            from .encoding import json_value
            value=json_value(obj.presentValue)
            runtime.store.event("hosting.value_changed",{"object_id":str(object_id),"value":value,"priority":request.priority})
            return {"object_id":str(object_id),"value":value}
