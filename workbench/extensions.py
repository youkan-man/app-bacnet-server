"""Declarative vendor extensions. No evaluated expressions or uploaded code."""
from __future__ import annotations

import hashlib
import json

from bacpypes3.local import local_vendor_info
from bacpypes3.local.cmd import Commandable
from bacpypes3.local import multistate as _multistate  # register local implementations
from bacpypes3.local import schedule as _schedule
from bacpypes3.primitivedata import (
    ObjectType, PropertyIdentifier, Real, Double, Integer, Unsigned, Boolean,
    CharacterString, OctetString, Date, Time, ObjectIdentifier, attr_to_asn1,
)
from bacpypes3.json import json_to_sequence
from bacpypes3.vendor import VendorInfo, get_vendor_info

from .models import Point, Profile
from .errors import WorkbenchError

DATATYPES = {
    "real": Real, "double": Double, "integer": Integer, "unsigned": Unsigned,
    "boolean": Boolean, "string": CharacterString, "octets": OctetString,
    "date": Date, "time": Time, "object-identifier": ObjectIdentifier,
}
_fingerprints: dict[int, str] = {}
_commandable_classes: dict[type, type] = {}


def register_vendors(profile: Profile) -> None:
    for definition in profile.vendors:
        fingerprint = hashlib.sha256(definition.model_dump_json().encode()).hexdigest()
        if definition.vendor_id in _fingerprints:
            if _fingerprints[definition.vendor_id] != fingerprint:
                raise WorkbenchError("vendor_schema_changed",
                    "A registered vendor schema changed; restart the process to apply it", 409)
            continue
        existing = get_vendor_info(definition.vendor_id)
        if existing.vendor_identifier != 0:
            raise WorkbenchError("vendor_collision", "Vendor ID is already registered", 409)
        for prop in definition.properties:
            if "-" in prop.name or prop.name in PropertyIdentifier._enum_map or hasattr(PropertyIdentifier, prop.name):
                raise ValueError(f"Vendor property name collides with a standard/reserved name: {prop.name}")
        for obj in definition.objects:
            if "-" in obj.name or obj.name in ObjectType._enum_map or hasattr(ObjectType, obj.name):
                raise ValueError(f"Vendor object name collides with a standard/reserved name: {obj.name}")
        types = type(f"Vendor{definition.vendor_id}ObjectType", (ObjectType,),
                     {obj.name: obj.identifier for obj in definition.objects})
        properties = type(f"Vendor{definition.vendor_id}PropertyIdentifier", (PropertyIdentifier,),
                          {prop.name: prop.identifier for prop in definition.properties})
        info = VendorInfo(definition.vendor_id, types, properties)
        property_types = {prop.name: DATATYPES[prop.datatype] for prop in definition.properties}
        for obj in definition.objects:
            base = local_vendor_info.get_object_class(ObjectType(obj.base))
            type(f"Vendor{definition.vendor_id}_{obj.name}", (base,), {
                "__module__": __name__,
                "_vendor_id": definition.vendor_id,
                "objectType": types(obj.identifier),
                "__annotations__": {"objectType": types, **{
                    name: property_types[name] for name in obj.properties}},
            })
        # Registration is immutable for the lifetime of a process, avoiding stale codecs.
        _fingerprints[definition.vendor_id] = fingerprint


def point_class(profile: Profile, point: Point) -> type:
    info = get_vendor_info(profile.device.vendor_id)
    kind = info.object_type(point.identifier.split(",")[0])
    cls = info.registered_object_classes.get(kind) or local_vendor_info.get_object_class(kind)
    if cls is None:
        raise ValueError(f"Unknown object type: {point.identifier}")
    if point.commandable and not issubclass(cls, Commandable):
        if "presentValue" not in cls._elements:
            raise ValueError("Commandable objects require presentValue")
        if cls not in _commandable_classes:
            _commandable_classes[cls] = type(
                "WorkbenchCommandable" + cls.__name__, (Commandable, cls),
                {"__module__": __name__, "_vendor_id": None,
                 "__annotations__": {"objectIdentifier": cls._object_identifier_class,
                                     "objectType": cls._elements["objectType"]}},
            )
        cls = _commandable_classes[cls]
    return cls


def build_point(profile: Profile, point: Point):
    cls = point_class(profile, point)
    info = get_vendor_info(profile.device.vendor_id)
    kind, instance = point.identifier.split(",")
    # Normalize extension aliases at the configuration boundary; wire identifiers
    # carry numeric object types, not vendor-specific human-readable aliases.
    identifier = f"{int(info.object_type(kind))},{int(instance)}"
    document = {"object-identifier": identifier, "object-name": point.name, **point.properties}
    # JSON has one numeric spelling; the upstream JSON codec requires float for REAL.
    for name, datatype in cls._elements.items():
        key = attr_to_asn1(name)
        if key in document and isinstance(document[key], (int, float)) and not isinstance(document[key], bool):
            if issubclass(datatype, (Real, Double)):
                document[key] = float(document[key])
    remaining = dict(document)
    obj = json_to_sequence(remaining, cls)
    if remaining:
        raise ValueError("Unknown or unsupported properties: " + ", ".join(remaining))
    return obj
