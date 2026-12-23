"""Configuration and request contracts; no network or persistence imports."""
from __future__ import annotations

import ipaddress
import json
import math
import re
from typing import Any, Literal

from pydantic import BaseModel, ConfigDict, Field, field_validator, model_validator, ValidationInfo

MAX_INSTANCE = 4_194_302  # 4_194_303 is the reserved wildcard.
NAME = r"^[a-zA-Z][a-zA-Z0-9_-]{0,63}$"


def bounded_json(value: Any, depth: int = 0) -> Any:
    """Reject non-JSON, non-finite, excessively deep or large configuration."""
    if depth > 12:
        raise ValueError("JSON nesting exceeds 12 levels")
    if value is None or isinstance(value, (bool, int)):
        return value
    if isinstance(value, float):
        if not math.isfinite(value):
            raise ValueError("Non-finite numbers are not supported")
        return value
    if isinstance(value, str):
        if len(value) > 16_384 or "\x00" in value:
            raise ValueError("String exceeds the limit or contains NUL")
        return value
    if isinstance(value, list):
        if len(value) > 4096:
            raise ValueError("Array exceeds 4096 elements")
        for item in value:
            bounded_json(item, depth + 1)
        return value
    if isinstance(value, dict):
        if len(value) > 256:
            raise ValueError("Object exceeds 256 fields")
        for key, item in value.items():
            if not isinstance(key, str) or not key or len(key) > 128:
                raise ValueError("Invalid JSON key")
            bounded_json(item, depth + 1)
        return value
    raise ValueError("Expected JSON data")


class Model(BaseModel):
    model_config = ConfigDict(extra="forbid", allow_inf_nan=False)


class Device(Model):
    accept_network_writes: bool = Field(default=True, deprecated=True, exclude=True)  # Legacy input only; no blanket write gate.
    instance: int = Field(default=100001, ge=0, le=MAX_INSTANCE)
    name: str = Field(default="BACnet Workbench", min_length=1, max_length=128)
    vendor_id: int = Field(default=999, ge=1, le=65535)
    description: str = Field(default="Engineering test device", max_length=1024)


from .secure_connect import SecureConnectConfig
from .mstp_models import MSTPConfig


class Network(Model):
    transport: Literal["ipv4", "ipv6", "sc", "mstp"] = "ipv4"
    mstp: MSTPConfig | None = None
    secure_connect: SecureConnectConfig | None = None
    ipv6_vmac: str = Field(default="0x010001", pattern=r"^0x[0-9a-fA-F]{6}$")
    ipv6_interface: str | None = Field(default=None, pattern=r"^[a-zA-Z0-9_.-]{1,32}$")
    address: str = Field(default="0.0.0.0:47808", min_length=1, max_length=128)
    mode: Literal["normal", "foreign", "bbmd"] = "normal"
    bbmd_address: str | None = Field(default=None, max_length=256)
    bbmd_peers: list[str] = Field(default_factory=list, max_length=32)
    foreign_ttl: int = Field(default=60, ge=30, le=3600)
    network_number: int = Field(default=0, ge=0, le=65534)
    allowed_networks: list[str] = Field(default_factory=list, max_length=32)
    allow_broadcast: bool = False
    timeout_seconds: float = Field(default=5.0, ge=0.5, le=30.0)

    @field_validator("allowed_networks")
    @classmethod
    def cidrs(cls, values: list[str]) -> list[str]:
        result = []
        for value in values:
            network = ipaddress.ip_network(value, strict=True)
            result.append(str(network))
        return result

    @field_validator("address", "bbmd_address")
    @classmethod
    def binding(cls, value: str | None, info: ValidationInfo) -> str | None:
        if value is None:
            return value
        if info.field_name == "address" and info.data.get("transport") == "mstp":
            if not value.isascii() or not value.isdecimal() or not 0 <= int(value) <= 127:
                raise ValueError("Local MS/TP master MAC must be decimal 0..127")
            return str(int(value))
        if re.fullmatch(r"0x[0-9A-Fa-f]{12}",value):
            if value.lower() in {"0x000000000000","0xffffffffffff"}:
                raise ValueError("Reserved SC VMAC")
            return value.lower()
        if value.startswith("["):
            match=re.fullmatch(r"\[([0-9a-fA-F:]+)\](?::([0-9]{1,5}))?",value)
            if not match or not 1<=int(match.group(2) or 47808)<=65535:
                raise ValueError("Use literal [IPv6]:UDP-port")
            ip=ipaddress.IPv6Address(match.group(1))
            if ip.is_unspecified or ip.is_multicast:
                raise ValueError("Use an IPv6 unicast address")
            return value
        # Explicit literal IPv4 only: no DNS, URL, routed-address or interface guessing.
        match = re.fullmatch(r"(\d+\.\d+\.\d+\.\d+)(?:/(\d{1,2}))?(?::(\d{1,5}))?", value)
        if not match:
            raise ValueError("Use literal IPv4[/prefix][:UDP-port]")
        ipaddress.IPv4Address(match.group(1))
        if match.group(2) and not 0 <= int(match.group(2)) <= 32:
            raise ValueError("IPv4 prefix must be 0..32")
        if match.group(3) and not 1 <= int(match.group(3)) <= 65535:
            raise ValueError("UDP port must be 1..65535")
        return value

    @field_validator("bbmd_peers")
    @classmethod
    def peers(cls, values: list[str]) -> list[str]:
        for value in values:
            if not re.fullmatch(r"\d+\.\d+\.\d+\.\d+(?::\d{1,5})?", value):
                raise ValueError("Use literal IPv4[:UDP-port] for BBMD peers")
            ipaddress.IPv4Address(value.split(":")[0])
            if ":" in value and not 1 <= int(value.split(":")[1]) <= 65535:
                raise ValueError("Invalid BBMD UDP port")
        return values

    @model_validator(mode="after")
    def bbmd_requirements(self) -> "Network":
        if self.transport != "mstp" and self.mstp is not None:
            raise ValueError("MS/TP settings require transport=mstp")
        if self.transport == "mstp":
            if self.mstp is None or self.mode != "normal" or self.secure_connect or self.bbmd_address or self.bbmd_peers:
                raise ValueError("MS/TP requires a serial configuration and no IP/SC/BBMD mode")
            if not self.address.isdecimal() or int(self.address) > self.mstp.max_master:
                raise ValueError("Local MS/TP MAC must not exceed Max_Master")
        elif self.transport=="sc":
            if self.secure_connect is None or not self.address.startswith("0x") or self.mode!="normal" or self.bbmd_address or self.bbmd_peers:
                raise ValueError("SC requires a VMAC, secure_connect configuration, and normal mode without BBMD")
        elif self.transport=="ipv6":
            if not self.address.startswith("[") or self.secure_connect or self.mode!="normal" or self.bbmd_address or self.bbmd_peers:
                raise ValueError("IPv6 normal mode requires [IPv6]:port and no IPv4 BBMD/SC settings")
            if any(ipaddress.ip_network(n).version!=6 for n in self.allowed_networks):
                raise ValueError("IPv6 transport requires IPv6 allowed networks")
            if self.ipv6_vmac.lower() in {"0x000000","0xffffff"}:
                raise ValueError("Reserved IPv6 VMAC")
            if self.allow_broadcast and not self.ipv6_interface:
                raise ValueError("IPv6 multicast requires an explicit interface")
        elif self.secure_connect is not None or self.address.startswith(("0x","[")) or any(ipaddress.ip_network(n).version!=4 for n in self.allowed_networks):
            raise ValueError("IPv4 transport cannot use SC configuration or IPv6 networks")
        if self.mode == "foreign" and not self.bbmd_address:
            raise ValueError("Foreign device mode requires bbmd_address")
        if self.mode == "bbmd" and not self.allow_broadcast:
            raise ValueError("BBMD mode requires explicit broadcast permission")
        if self.transport=="ipv4":
            for address in ([self.bbmd_address] if self.bbmd_address else [])+self.bbmd_peers:
                if address.startswith(("0x","[")) or "/" in address:
                    raise ValueError("BBMD destinations must be literal IPv4[:port]")
                ip=ipaddress.IPv4Address(address.split(":")[0])
                if ip.is_multicast or ip.is_unspecified or (self.allowed_networks and not any(ip in ipaddress.ip_network(n) for n in self.allowed_networks)):
                    raise ValueError("BBMD destination is outside allowed networks")
        return self


class Point(Model):
    identifier: str = Field(min_length=3, max_length=96)
    name: str = Field(min_length=1, max_length=128)
    commandable: bool = False
    properties: dict[str, Any] = Field(default_factory=dict)

    @field_validator("identifier")
    @classmethod
    def object_id(cls, value: str) -> str:
        parts = value.split(",")
        if len(parts) != 2 or not re.fullmatch(r"[A-Za-z0-9_-]+", parts[0]):
            raise ValueError("Object identifier must be type,instance")
        if not parts[1].isdigit() or not 0 <= int(parts[1]) <= MAX_INSTANCE:
            raise ValueError("Object instance is outside 0..4194302")
        if parts[0] in {"device", "network-port", "networkPort", "8", "56"}:
            raise ValueError("Device and Network Port are owned by the runtime")
        return value

    @field_validator("properties")
    @classmethod
    def properties_json(cls, value: dict[str, Any]) -> dict[str, Any]:
        bounded_json(value)
        for key in value:
            if not re.fullmatch(NAME, key) or key in {
                "objectIdentifier", "object-identifier", "objectName", "object-name",
                "objectType", "object-type", "priorityArray", "priority-array",
                "vendorIdentifier", "vendor-identifier",
            }:
                raise ValueError(f"Property cannot be configured here: {key}")
        if len(json.dumps(value)) > 65536:
            raise ValueError("Point properties exceed 64 KiB")
        return value


class VendorProperty(Model):
    name: str = Field(pattern=NAME)
    identifier: int = Field(ge=512, le=4_194_303)
    datatype: Literal["real", "double", "integer", "unsigned", "boolean", "string",
                      "octets", "date", "time", "object-identifier"]


class VendorObject(Model):
    name: str = Field(pattern=NAME)
    identifier: int = Field(ge=128, le=1023)
    base: Literal["analog-value", "binary-value", "multi-state-value"] = "analog-value"
    properties: list[str] = Field(default_factory=list, max_length=64)


class Vendor(Model):
    vendor_id: int = Field(ge=1, le=65535)
    properties: list[VendorProperty] = Field(default_factory=list, max_length=64)
    objects: list[VendorObject] = Field(default_factory=list, max_length=32)

    @model_validator(mode="after")
    def unique_schema(self) -> "Vendor":
        if self.vendor_id == 999:
            raise ValueError("Use a separate vendor ID for extensions; 999 is the sample stack")
        for items in (self.properties, self.objects):
            if len({item.name for item in items}) != len(items) or len({item.identifier for item in items}) != len(items):
                raise ValueError("Vendor names and numeric identifiers must be unique")
        names = {prop.name for prop in self.properties}
        for obj in self.objects:
            if not set(obj.properties) <= names:
                raise ValueError("Vendor object refers to an unknown property")
        return self


from .operational_models import ScheduleSpec, CalendarSpec, FileSpec, TrendSpec, AlarmSpec


class Profile(Model):
    schema_version: Literal[1] = 1
    schedules: list[ScheduleSpec] = Field(default_factory=list,max_length=32)
    calendars: list[CalendarSpec] = Field(default_factory=list,max_length=32)
    files: list[FileSpec] = Field(default_factory=list,max_length=32)
    trends: list[TrendSpec] = Field(default_factory=list,max_length=16)
    alarms: list[AlarmSpec] = Field(default_factory=list,max_length=64)
    device: Device = Field(default_factory=Device)
    network: Network = Field(default_factory=Network)
    objects: list[Point] = Field(default_factory=list)
    vendors: list[Vendor] = Field(default_factory=list, max_length=16)

    @model_validator(mode="after")
    def identities(self) -> "Profile":
        if len({p.identifier for p in self.objects}) != len(self.objects):
            raise ValueError("Duplicate object identifiers")
        if len({p.name for p in self.objects}) != len(self.objects):
            raise ValueError("Duplicate object names")
        if self.device.name in {p.name for p in self.objects} or "NetworkPort-1" in {p.name for p in self.objects}:
            raise ValueError("Object name collides with a runtime-owned object")
        configured = [(p.identifier,p.name) for p in self.objects]
        for kind, items in [("schedule",self.schedules),("calendar",self.calendars),("file",self.files),
                            ("trend-log",self.trends),("analog-value",self.alarms)]:
            configured.extend((f"{kind},{p.instance}",p.name) for p in items)
        if len({key for key,_ in configured}) != len(configured) or len({name for _,name in configured}) != len(configured):
            raise ValueError("Behavioral objects must have unique identifiers and names")
        if sum(f.max_bytes for f in self.files)>8388608 or sum(t.buffer_size for t in self.trends)>20000:
            raise ValueError("File or trend aggregate storage budget exceeded")
        ids = [vendor.vendor_id for vendor in self.vendors]
        if len(set(ids)) != len(ids):
            raise ValueError("Duplicate vendor schemas")
        if self.device.vendor_id != 999 and self.device.vendor_id not in ids:
            raise ValueError("Non-sample device vendor requires an explicit vendor schema")
        return self


class Read(Model):
    address: str = Field(min_length=1, max_length=256)
    object_id: str = Field(min_length=3, max_length=96)
    property_id: str | int = "present-value"
    array_index: int | None = Field(default=None, ge=0, le=4_294_967_295)


class Write(Read):
    value: Any = None  # JSON null relinquishes a command at the specified priority.
    priority: int | None = Field(default=None, ge=1, le=16)
    confirm: Literal["WRITE"] = "WRITE"

    @field_validator("value")
    @classmethod
    def value_json(cls, value: Any) -> Any:
        return bounded_json(value)

    @field_validator("priority")
    @classmethod
    def priority_reserved(cls, value: int | None) -> int | None:
        if value == 6:
            raise ValueError("Priority 6 is reserved for minimum on/off algorithms")
        return value


class Discover(Model):
    address: str | None = Field(default=None, max_length=256)
    low: int | None = Field(default=None, ge=0, le=MAX_INSTANCE)
    high: int | None = Field(default=None, ge=0, le=MAX_INSTANCE)
    timeout: float = Field(default=2.0, ge=0.5, le=10.0)

    @model_validator(mode="after")
    def limits(self) -> "Discover":
        if (self.low is None) != (self.high is None):
            raise ValueError("Specify both low and high limits")
        if self.low is not None and self.low > self.high:
            raise ValueError("Low limit must not exceed high limit")
        return self


class Subscription(Model):
    address: str = Field(min_length=1, max_length=256)
    object_id: str = Field(min_length=3, max_length=96)
    lifetime: int = Field(default=120, ge=0, le=4_294_967_295)
    confirmed: bool = True


class ServiceRequest(Model):
    address: str = Field(min_length=1, max_length=256)
    service: str = Field(pattern=r"^[A-Za-z][A-Za-z0-9]{0,80}Request$")
    parameters: dict[str, Any] = Field(default_factory=dict)
    confirm: str | None = None

    @field_validator("parameters")
    @classmethod
    def parameters_json(cls, value: dict[str, Any]) -> dict[str, Any]:
        return bounded_json(value)


def default_profile(role: str) -> Profile:
    client = role == "client"
    return Profile(
        device=Device(instance=100002 if client else 100001,
                      name="Workbench Client" if client else "Workbench Server"),
        network=Network(address="0.0.0.0:47808", allow_broadcast=client),
        objects=[] if client else [
            Point(identifier="analog-input,1", name="Zone temperature",
                  properties={"present-value": 22.4, "units": "degrees-celsius",
                              "cov-increment": 0.2, "out-of-service": False}),
            Point(identifier="analog-output,1", name="Temperature setpoint", commandable=True,
                  properties={"present-value": 21.0, "relinquish-default": 21.0,
                              "units": "degrees-celsius", "cov-increment": 0.1}),
            Point(identifier="binary-value,1", name="Plant enable", commandable=True,
                  properties={"present-value": "inactive", "relinquish-default": "inactive"}),
            Point(identifier="multi-state-value,1", name="Operating mode", commandable=True,
                  properties={"present-value": 1, "relinquish-default": 1,
                              "number-of-states": 3, "state-text": ["Off", "Heating", "Cooling"]}),
        ],
    )
