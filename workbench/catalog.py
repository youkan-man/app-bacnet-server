"""The installed stack is the schema authority, not a hand-maintained list."""
from importlib.metadata import version
from bacpypes3.app import Application
from bacpypes3.apdu import confirmed_request_types, unconfirmed_request_types
from bacpypes3.local import local_vendor_info
from bacpypes3.primitivedata import ObjectType, attr_to_asn1
from bacpypes3.vendor import ASHRAE_vendor_info

SAFE_SERVICES = frozenset({
    "ReadPropertyRequest", "ReadPropertyMultipleRequest", "ReadRangeRequest",
    "AtomicReadFileRequest", "GetAlarmSummaryRequest", "GetEnrollmentSummaryRequest",
    "GetEventInformationRequest", "DirectoryQueryRequest", "WhoIsRequest", "WhoHasRequest",
})
MONITOR_SERVICES = frozenset({
    "SubscribeCOVRequest", "SubscribeCOVPropertyRequest", "SubscribeCOVPropertyMultipleRequest",
    "ConfirmedCOVNotificationRequest", "ConfirmedCOVNotificationMultipleRequest",
    "UnconfirmedCOVNotificationRequest", "UnconfirmedCOVNotificationMultipleRequest",
    "IAmRequest", "IHaveRequest", "ConfirmedEventNotificationRequest", "UnconfirmedEventNotificationRequest",
})
SERVICE_TYPES = {cls.__name__: cls for cls in [
    *confirmed_request_types.values(), *unconfirmed_request_types.values()
]}


def catalog() -> dict:
    from .protocol import GuardedApplication
    services = []
    for confirmed, registry in ((True, confirmed_request_types), (False, unconfirmed_request_types)):
        for code, cls in sorted(registry.items()):
            services.append({
                "name": cls.__name__, "code": code, "confirmed": confirmed,
                "client_encoder": True,
                "server_handler": hasattr(GuardedApplication, "do_" + cls.__name__),
                "requires_write_arm": cls.__name__ not in SAFE_SERVICES,
                "fields": [{"name": attr_to_asn1(n), "datatype": t.__name__}
                           for n, t in cls._elements.items()],
                "verification": "See executable tests and docs/COVERAGE.md",
            })
    objects = []
    for code, standard in sorted(ASHRAE_vendor_info.registered_object_classes.items()):
        cls = local_vendor_info.registered_object_classes.get(code, standard)
        if int(code)==6:
            from .managed_objects import CalendarObject
            cls=CalendarObject
        objects.append({
            "code": int(code), "name": str(ObjectType(code)),
            "implementation": "local-behavior" if cls is not standard else "property-schema",
            "class": cls.__name__,
            "properties": [{"name": attr_to_asn1(n), "datatype": t.__name__}
                           for n, t in cls._elements.items()],
        })
    return {
        "stack": {"name": "BACpypes3", "version": version("bacpypes3")},
        "baseline": {"standard": "ANSI/ASHRAE 135-2024", "full_conformance": False,
                     "btl_certified": False, "revision": "Reported by the live Device object"},
        "services": services, "objects": objects,
        "transports": [
            {"name": "BACnet/IP IPv4", "status": "implemented"},
            {"name": "Foreign Device / BBMD", "status": "loopback registration and distribution tested; multi-subnet hardware validation pending"},
            {"name": "BACnet/SC", "status": "TLS 1.3 node, mutual trust, CSR/activation and hub failover tested"},
            {"name": "BACnet/IP IPv6", "status": "normal node, VMAC resolution, unicast discovery/read/write tested; multicast LAN validation pending"},
            {"name": "MS/TP", "status": "native Linux serial link, token/CRC, discovery/read/write/COV and segmentation tested over PTYs; RS-485 hardware qualification pending"},
            {"name": "Ethernet / ARCNET / LonTalk / PTP", "status": "not-integrated"},
        ],
    }
