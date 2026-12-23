"""Live BACnet adapter and lifecycle. Never substitutes simulated responses."""
from __future__ import annotations

import asyncio
import ipaddress
import time
import uuid
from argparse import Namespace
from collections import OrderedDict
from typing import Any

from bacpypes3.app import Application
from bacpypes3.apdu import (
    ConfirmedRequestPDU, Error, ErrorRejectAbortNack, ErrorSequence, SimpleAckPDU,
    WhoIsRequest, WritePropertyRequest, WritePropertyMultipleRequest,
)
from bacpypes3.basetypes import ErrorType, PropertyReference, PropertyValue, WriteAccessSpecification
from bacpypes3.constructeddata import Array, Sequence
from bacpypes3.json import json_to_sequence
from bacpypes3.pdu import Address, IPv4Address, LocalBroadcast, RemoteStation
from bacpypes3.primitivedata import Null, ObjectIdentifier, Unsigned
from bacpypes3.settings import settings as bacpypes_settings

from .event_services import EventServices
from .object_services import ObjectServices
from .managed_objects import build_managed
from .secure_connect import Credentials, build_sc_application
from .ipv6 import IPv6ApplicationMixin, build_ipv6_application, literal as ipv6_literal
from .mstp import MSTPApplicationMixin, build_mstp_application, station as mstp_station
from pathlib import Path
from .catalog import SAFE_SERVICES, MONITOR_SERVICES, SERVICE_TYPES
from .encoding import json_value
from .errors import WorkbenchError
from .extensions import register_vendors, build_point
from .models import Profile, Read, Write, Discover, Subscription, ServiceRequest
from .store import Store

PROTOCOL_ERRORS = (ErrorRejectAbortNack, ErrorSequence)


def _who_is(target, request):
    apdu = WhoIsRequest(destination=target)
    if request.low is not None:
        apdu.deviceInstanceRangeLowLimit = request.low
        apdu.deviceInstanceRangeHighLimit = request.high
    return apdu


class GuardedApplication(ObjectServices, EventServices, MSTPApplicationMixin, IPv6ApplicationMixin, Application):
    """Observe real services; property/service implementations decide writability."""
    event_sink = None

    def __init__(self, *args, **kwargs):
        super().__init__(*args, **kwargs)
        self._directed_discoveries = set()

    async def do_IAmRequest(self, apdu):
        await super().do_IAmRequest(apdu)
        for collect in self._directed_discoveries:
            collect(apdu)

    async def discover_at_router(self, target, request):
        # BACpypes' station Who-Is future completes on the first matching
        # station, dropping routed I-Ams. Send one unicast and collect only
        # replies arriving via that exact IP and port during this request.
        replies = {}

        def collect(iam):
            source = iam.pduSource
            peer = source.addrRoute if isinstance(source, RemoteStation) else source
            if peer != target:
                return
            instance = int(iam.iAmDeviceIdentifier[1])
            if request.low is not None and not request.low <= instance <= request.high:
                return
            replies[(source, instance)] = iam

        self._directed_discoveries.add(collect)
        try:
            await self.request(_who_is(target, request))
            await asyncio.sleep(request.timeout)
        finally:
            self._directed_discoveries.discard(collect)
        return list(replies.values())

    async def indication(self, apdu):
        name = type(apdu).__name__
        if name not in SAFE_SERVICES | MONITOR_SERVICES and self.event_sink:
            self.event_sink("wire.mutation.received", {"service": name, "source": str(apdu.pduSource)})
        await super().indication(apdu)


class Runtime:
    def __init__(self, store: Store, role: str, sc_credentials_dir=None, mstp_helper=Path("/usr/local/bin/bacnet-mstp-bridge")):
        self.store, self.role = store, role
        self.credentials = Credentials(sc_credentials_dir)
        self.mstp_helper = Path(mstp_helper)
        self.app: GuardedApplication | None = None
        self.profile: Profile | None = None
        self.phase = "stopped"
        self.last_error: str | None = None
        self.started = 0.0
        self._lifecycle = asyncio.Lock()
        self._requests = asyncio.Semaphore(4)
        self.subscriptions: OrderedDict[str, dict] = OrderedDict()
        self._tasks: dict[str, asyncio.Task] = {}
        self.devices: OrderedDict[str, dict] = OrderedDict()
        self.stats = {"requests": 0, "failures": 0, "notifications": 0}
        self._process_identifier = 1
        self._reconfiguring = False
        self._generation = 0
        self._active_operations: set[asyncio.Task] = set()

    @property
    def write_armed(self) -> bool:
        # Compatibility field for older clients; BACnet writes have no timed UI lease.
        return True

    def status(self) -> dict:
        _, saved = self.store.profile()
        profile = self.profile if self.app else saved
        return {
            "role": self.role, "phase": self.phase, "reconfiguring": self._reconfiguring, "wire_mode": "BACnet/SC" if profile.network.transport=="sc" else "BACnet/IPv6" if profile.network.transport=="ipv6" else "BACnet MS/TP" if profile.network.transport=="mstp" else "BACnet/IP",
            "transport_ready": self.transport_ready(),
            "secure_connect": self.sc_status(),
            "mstp": next((layer.status() for layer in self.app.link_layers.values() if hasattr(layer,"statistics")), None) if self.app else None,
            "device": profile.device.model_dump(), "network": profile.network.model_dump(mode="json"),
            "write_armed": self.write_armed,
            "arm_seconds_remaining": None, "write_policy": "protocol",
            "uptime_seconds": int(time.monotonic() - self.started) if self.app else 0,
            "last_error": self.last_error, "stats": dict(self.stats),
            "device_count": len(self.devices),
            "object_count": len(self.app.objectIdentifier) if self.app else 0,
            "subscription_count": len(self._tasks),
        }

    def transport_ready(self) -> bool:
        if not self.app or self.phase!="running":
            return False
        return all((not hasattr(layer,"connector") or layer.connector.connected.is_set())
                   and (not hasattr(layer,"is_ready") or layer.is_ready)
                   and (not hasattr(layer,"bbmdRegistrationStatus") or layer.bbmdRegistrationStatus==0)
                   for layer in self.app.link_layers.values())

    def sc_status(self):
        if not self.app or not self.profile or self.profile.network.transport!="sc":
            return None
        port=next(iter(self.app.link_layers))
        network=self.app.get_object_id(port)
        return {"hub_state":str(network.scHubConnectorState),"vmac":str(network.address),
                "primary_hub":self.profile.network.secure_connect.primary_hub,
                "failover_hub":self.profile.network.secure_connect.failover_hub}

    def _live(self) -> GuardedApplication:
        if self._reconfiguring:
            raise WorkbenchError("network_reconfiguring", "BACnet network is being changed; retry after it completes", 409, "not_sent")
        if self.app is None or self.phase != "running":
            raise WorkbenchError("not_running", "Start the BACnet runtime first", 409)
        if not self.transport_ready():
            raise WorkbenchError("transport_not_ready","BACnet transport is reconnecting",503)
        return self.app

    def target(self, value: str | None, broadcast: bool = False):
        profile = self.profile or self.store.profile()[1]
        if value in (None, "*"):
            if not broadcast or not profile.network.allow_broadcast:
                raise WorkbenchError("broadcast_disabled", "Specify an address or enable broadcast in the profile", 403)
            return LocalBroadcast()
        if profile.network.transport=="mstp":
            return mstp_station(value)
        if profile.network.transport=="sc":
            from bacpypes3.pdu import SecureConnectAddress
            import re
            if not re.fullmatch(r"0x[0-9A-Fa-f]{12}",value) or value.lower() in {"0x000000000000","0xffffffffffff"}:
                raise WorkbenchError("invalid_vmac", "Use a non-reserved 0x + 12 hex digit VMAC",422)
            return SecureConnectAddress(value)
        if profile.network.transport=="ipv6":
            import socket
            try:
                interface=socket.if_nametoindex(profile.network.ipv6_interface) if profile.network.ipv6_interface else 0
                address=ipv6_literal(value,interface)
            except (ValueError,OSError) as exc:
                raise WorkbenchError("invalid_ipv6",str(exc),422) from exc
            ip=ipaddress.IPv6Address(address.addrTuple[0])
            if profile.network.allowed_networks and not any(ip in ipaddress.ip_network(n) for n in profile.network.allowed_networks):
                raise WorkbenchError("destination_denied","Destination is outside configured IPv6 networks",403)
            return address
        if "@" in value:
            from .networking import routed_ipv4
            try:
                network, mac, router = routed_ipv4(value)
            except ValueError as exc:
                raise WorkbenchError("invalid_address", str(exc), 422) from exc
            # Apply the same unicast and CIDR policy even for saved routes.
            return RemoteStation(network, mac, route=self.target(router))
        if "/" in value or value.count(":") > 1:
            raise WorkbenchError("unsupported_address", "Use IPv4[:port] or network:MAC@IPv4[:port]", 422)
        try:
            ip = ipaddress.IPv4Address(value.split(":")[0])
            port = int(value.split(":")[1]) if ":" in value else 47808
            if not 1 <= port <= 65535 or ip.is_multicast or ip.is_unspecified:
                raise ValueError("invalid endpoint")
        except ValueError as exc:
            raise WorkbenchError("invalid_address", "Invalid BACnet IPv4 destination", 422) from exc
        allowed = [ipaddress.ip_network(cidr) for cidr in profile.network.allowed_networks]
        from .networking import interfaces
        local_networks = [ipaddress.ip_network(f"{row['address']}/{row['prefix']}", strict=False)
                          for row in interfaces() if row["family"] == "ipv4"]
        is_broadcast = ip == ipaddress.IPv4Address("255.255.255.255") or any(
            n.version == 4 and n.prefixlen < 31 and ip == n.broadcast_address for n in [*allowed, *local_networks])
        if is_broadcast and not (broadcast and profile.network.allow_broadcast):
            raise WorkbenchError("broadcast_disabled", "Broadcast requires explicit discovery permission", 403)
        if allowed and not any(ip in network for network in allowed):
            raise WorkbenchError("destination_denied", "Destination is outside configured allowed networks", 403)
        return Address(value)

    async def resolve_target(self,value,broadcast=False):
        from .networking import resolve_endpoint
        app = self._live()
        generation = self._generation
        if self.profile.network.transport == "ipv4" and value and "@" in value:
            target = self.target(value, broadcast)
        elif value not in (None, "*") and self.profile.network.transport in {"ipv4","ipv6"}:
            try:
                candidates=await resolve_endpoint(value,self.profile.network.transport,self.profile.network.timeout_seconds)
            except ValueError as exc:
                raise WorkbenchError("invalid_address",str(exc),422) from exc
            target=None
            error=None
            for candidate in candidates:
                try:
                    target=self.target(candidate,broadcast)
                    break
                except WorkbenchError as exc:
                    error=exc
            if target is None:
                raise error or WorkbenchError("destination_denied","No permitted DNS address",403)
        else:
            target=self.target(value,broadcast)
        if self.profile and self.profile.network.transport=="ipv6" and not isinstance(target,LocalBroadcast):
            layer=next(iter(app.link_layers.values()))
            try:
                target=await layer.resolver.resolve_ip(target,self.profile.network.timeout_seconds)
            except asyncio.TimeoutError as exc:
                raise WorkbenchError("ipv6_resolution_timeout","IPv6 VMAC resolution timed out",504,"no_response") from exc
        if generation != self._generation or app is not self._live():
            raise WorkbenchError("network_changed","BACnet network changed during address resolution",409,"not_sent")
        return target

    async def start(self) -> dict:
        async with self._lifecycle:
            return await self._start_locked()

    async def _start_locked(self, profile=None) -> dict:
        if self.app:
            return self.status()
        self._generation += 1
        self.phase, self.last_error = "starting", None
        profile = profile or self.store.profile()[1]
        app = None
        try:
            register_vendors(profile)
            points = [build_point(profile, point) for point in profile.objects] if self.role == "server" else []
            if self.role == "server":
                points.extend(build_managed(profile,self.store))
            args = Namespace(
                vendoridentifier=profile.device.vendor_id, instance=profile.device.instance,
                name=profile.device.name, address=profile.network.address,
                network=profile.network.network_number,
                foreign=profile.network.bbmd_address if profile.network.mode == "foreign" else None,
                ttl=profile.network.foreign_ttl,
                bbmd=profile.network.bbmd_peers if profile.network.mode == "bbmd" else None,
            )
            if profile.network.transport=="mstp":
                app=build_mstp_application(GuardedApplication,profile,self.mstp_helper)
            elif profile.network.transport=="sc":
                app=build_sc_application(GuardedApplication,profile,self.credentials)
            elif profile.network.transport=="ipv6":
                app=build_ipv6_application(GuardedApplication,profile)
            else:
                # Keep the next hop in RemoteStation keys from startup. Never
                # toggle this global setting around individual transactions.
                bacpypes_settings.route_aware = True
                app=GuardedApplication.from_args(args)
                from .ipv4_transport import use_exact_ipv4_self_endpoint
                for layer in app.link_layers.values():
                    use_exact_ipv4_self_endpoint(layer.server)
                    # A wildcard or host-only address has no directed subnet
                    # broadcast in BACpypes. Send from the same local socket.
                    if (profile.network.allow_broadcast and profile.network.mode == "normal"
                            and layer.server.broadcast_address is None):
                        host, port = layer.server.local_address
                        broadcast = "127.255.255.255" if host.startswith("127.") else "255.255.255.255"
                        layer.server.broadcast_address = (broadcast, port)
            app.event_sink = self.store.event
            app.workbench_profile=profile
            app._created_objects=set()
            app.device_object.vendorIdentifier = profile.device.vendor_id
            app.device_object.description = profile.device.description
            app.device_object.modelName = "BACnet Workbench"
            app.device_object.applicationSoftwareVersion = "0.4.0"
            for point in points:
                app.add_object(point)
            async with asyncio.timeout(profile.network.timeout_seconds):
                for layer in app.link_layers.values():
                    if hasattr(layer,"statistics"):
                        await layer.ready()
                    elif hasattr(layer,"connector"):
                        await layer.connector.ready()
                    else:
                        await layer.server.ready()
                        if hasattr(layer,"_registration_event"):
                            await layer._registration_event.wait()
            self.app, self.profile = app, profile
            self.phase, self.started = "running", time.monotonic()
            self.store.event("runtime.started", {"role": self.role, "address": profile.network.address})
            return self.status()
        except BaseException as exc:
            if app:
                try:
                    await self._release_objects(app)
                finally:
                    await self._close_application(app)
            self.phase, self.last_error = "error", str(exc)[:512]
            self.store.event("runtime.failed", {"message": self.last_error})
            if isinstance(exc, asyncio.CancelledError):
                raise
            if isinstance(exc, WorkbenchError):
                raise
            raise WorkbenchError("startup_failed", self.last_error or type(exc).__name__, 422) from exc

    @staticmethod
    async def _close_application(app):
        try:
            for layer in list(app.link_layers.values()):
                if hasattr(layer,"aclose"):
                    await layer.aclose()
        finally:
            app.close()

    @staticmethod
    async def _release_objects(app):
        """Release in-memory object timers/tasks without deleting persisted data."""
        tasks = set()
        for obj in list(app.objectIdentifier.values()):
            if obj is app.device_object or obj.objectIdentifier in app.link_layers:
                continue
            tasks.update(getattr(obj, "_tasks", ()))
            task = getattr(obj, "_cov_task", None)
            if task is not None:
                tasks.add(task)
            app.delete_object(obj)  # Calls each object's _pre_delete lifecycle hook.
        if tasks:
            await asyncio.wait_for(asyncio.gather(*tasks, return_exceptions=True), 5)

    async def stop(self) -> dict:
        async with self._lifecycle:
            return await self._stop_locked()

    async def _stop_locked(self) -> dict:
        self._generation += 1
        self.phase = "stopping"
        tasks = list(self._tasks.values())
        for task in tasks:
            task.cancel()
        if tasks:
            try:
                await asyncio.wait_for(asyncio.gather(*tasks, return_exceptions=True), 5)
            except asyncio.TimeoutError:
                pass
        self._tasks.clear()
        if self.app:
            try:
                await self._release_objects(self.app)
            finally:
                await self._close_application(self.app)
                self.app = None
        self.phase = "stopped"
        self.store.event("runtime.stopped", {})
        return self.status()

    async def reconfigure(self, request, persist=None):
        async with self._lifecycle:
            revision, original = self.store.profile()
            if revision != request.expected_revision:
                raise WorkbenchError("revision_conflict","Reload network settings before applying",409)
            candidate=Profile.model_validate({**original.model_dump(mode="json"),
                                             "network":request.network.model_dump(mode="json")})
            was_running=self.app is not None
            if candidate.network == original.network and (was_running == request.start):
                if persist is not None:
                    revision = persist(candidate, revision)
                return {"revision":revision,"network":candidate.network.model_dump(mode="json"),"status":self.status(),"changed":False}
            self._reconfiguring=True
            try:
                # Do not interrupt an in-flight write or silently resend it on a new endpoint.
                pending=[t for t in self._active_operations if not t.done()]
                if pending:
                    done,remaining=await asyncio.wait(pending,timeout=original.network.timeout_seconds+1)
                    if remaining:
                        raise WorkbenchError("network_busy","Outstanding BACnet requests have not completed",409)
                try:
                    await self._stop_locked()
                    self.devices.clear()
                    self.subscriptions.clear()
                    if request.start:
                        await self._start_locked(candidate)
                    new_revision=(persist(candidate,revision) if persist is not None else self.store.save_profile(candidate,revision))
                except BaseException as failure:
                    if self.app is not None:
                        await self._stop_locked()
                    rollback="previous settings retained; runtime remains stopped"
                    if was_running:
                        try:
                            await self._start_locked(original)
                            rollback="previous settings and BACnet connection restored"
                        except Exception as restore_error:
                            rollback="previous settings retained, but reconnect failed: "+str(restore_error)
                    self.store.event("network.apply_failed",{"error":str(failure)[:512],"rollback":rollback})
                    if isinstance(failure,asyncio.CancelledError):
                        raise
                    raise WorkbenchError("network_apply_failed",f"{failure}; {rollback}",422) from failure
                self.store.event("network.applied",{"revision":new_revision,"transport":candidate.network.transport,
                                                  "address":candidate.network.address,"started":request.start})
            finally:
                self._reconfiguring=False
            return {"revision":new_revision,"network":candidate.network.model_dump(mode="json"),
                    "status":self.status(),"changed":True}

    async def save(self, profile: Profile, expected_revision: int) -> int:
        """Apply a profile without a user-imposed stop-before-edit gate.

        Ordinary object/device edits retain the transport, unchanged live objects,
        their current values and subscriptions. Transport/managed-behaviour changes
        re-open only this runtime, with rollback if opening/persistence fails.
        """
        async with self._lifecycle:
            revision, original = self.store.profile()
            if revision != expected_revision:
                raise WorkbenchError("revision_conflict", "Reload the profile before saving", 409)
            if self.app is None:
                return self.store.save_profile(profile, revision)
            stable = ("network", "vendors", "schedules", "calendars", "files", "trends", "alarms")
            if (profile.device.vendor_id == original.device.vendor_id and
                    all(getattr(profile, key) == getattr(original, key) for key in stable)):
                return self._save_live_objects(profile, original, revision)
            self._reconfiguring = True
            try:
                pending=[t for t in self._active_operations if not t.done()]
                if pending:
                    await asyncio.gather(*pending, return_exceptions=True)
                try:
                    await self._stop_locked()
                    await self._start_locked(profile)
                    return self.store.save_profile(profile, revision)
                except BaseException as failure:
                    if self.app is not None:
                        await self._stop_locked()
                    try:
                        await self._start_locked(original)
                        recovery = "previous settings and transport restored"
                    except Exception as restore_error:
                        recovery = "previous settings retained; reconnect failed: " + str(restore_error)
                    if isinstance(failure, asyncio.CancelledError):
                        raise
                    raise WorkbenchError("profile_apply_failed", f"{failure}; {recovery}", 422) from failure
            finally:
                self._reconfiguring = False

    def _save_live_objects(self, profile, original, revision):
        """Stage the registry synchronously; no request observes half-applied edits.

        Old object resources are released only after the SQLite commit. On a
        validation/CAS/storage failure the original registries and metadata survive.
        """
        from bacpypes3.vendor import get_vendor_info
        app = self.app
        info = get_vendor_info(original.device.vendor_id)
        def oid(point):
            kind, instance = point.identifier.split(",")
            return ObjectIdentifier((int(info.object_type(kind)), int(instance)))
        old = {oid(p): p for p in original.objects} if self.role == "server" else {}
        new = {oid(p): p for p in profile.objects} if self.role == "server" else {}
        removed = {key for key in old if key not in new or old[key] != new[key]}
        retired = [app.objectIdentifier[key] for key in removed if key in app.objectIdentifier]
        additions = []
        try:
            additions = [build_point(profile, p) for key, p in new.items() if key not in old or old[key] != p]
            ids = {key for key in app.objectIdentifier if key not in removed}
            names = {obj.objectName for key, obj in app.objectIdentifier.items()
                     if key not in removed and obj is not app.device_object}
            if profile.device.name in names:
                raise ValueError("Duplicate object name: " + profile.device.name)
            names.add(profile.device.name)
            for obj in additions:
                if obj.objectIdentifier in ids or obj.objectName in names:
                    raise ValueError("Duplicate object identifier or name: " + str(obj.objectIdentifier))
                ids.add(obj.objectIdentifier); names.add(obj.objectName)
        except (ValueError, TypeError, RuntimeError) as exc:
            raise WorkbenchError("invalid_object", str(exc), 422) from exc
        identifiers, names = dict(app.objectIdentifier), dict(app.objectName)
        device = app.device_object
        metadata = (device.objectIdentifier, device.objectName, device.description,
                    device.databaseRevision)
        try:
            for obj in retired:
                app.objectIdentifier.pop(obj.objectIdentifier, None)
                app.objectName.pop(obj.objectName, None)
            device.objectIdentifier = ObjectIdentifier((8, profile.device.instance))
            device.objectName = profile.device.name
            device.description = profile.device.description
            for obj in additions:
                app.add_object(obj)
            device.databaseRevision = (int(device.databaseRevision) + 1) % 4294967296
            updated = self.store.save_profile(profile, revision)
        except BaseException:
            # No await has occurred: newly constructed objects have not started
            # their deferred _post_init tasks and existing object timers are intact.
            device._app = None
            device.objectIdentifier, device.objectName, device.description, device.databaseRevision = metadata
            device._app = app
            app.objectIdentifier.clear(); app.objectIdentifier.update(identifiers)
            app.objectName.clear(); app.objectName.update(names)
            for obj in additions:
                obj._app = None
            raise
        for obj in retired:
            cleanup = getattr(obj, "_pre_delete", None)
            if cleanup:
                cleanup()
            obj._app = None
            app._created_objects.discard(obj.objectIdentifier)
        self.profile = profile
        app.workbench_profile = profile
        return updated

    def arm(self, seconds: int | None = None) -> dict:
        """Deprecated compatibility operation; there is no write lease to acquire."""
        return self.status()

    def disarm(self) -> dict:
        """Deprecated compatibility operation; writes follow BACnet object rules."""
        return self.status()

    def require_write(self) -> None:
        # Compatibility for operations modules: only actual runtime readiness applies.
        self._live()

    async def _execute(self, name: str, details: dict, operation, mutation: bool = False, timeout: float | None = None):
        self._live()
        if mutation:
            self.require_write()
        self.stats["requests"] += 1
        task=asyncio.current_task()
        generation=self._generation
        self._active_operations.add(task)
        try:
            async with asyncio.timeout(timeout if timeout is not None else self.profile.network.timeout_seconds):
                async with self._requests:
                    if generation != self._generation or self._reconfiguring:
                        raise WorkbenchError("network_changed","Network changed before request transmission",409,"not_sent")
                    if mutation:
                        self.require_write()
                    result = await operation()
                    if isinstance(result, PROTOCOL_ERRORS):
                        raise result
                    if isinstance(result, str) and result in {"-no object class-", "-no property type-"}:
                        raise WorkbenchError("unknown_datatype", result, 422)
            value = json_value(result)
            outcome = "acknowledged" if mutation else "received"
            if isinstance(value, dict) and value.get("response_expected") is False:
                outcome = "sent_unconfirmed"
            self.store.event(name, {**details, "outcome": outcome, "value": value})
            return value
        except asyncio.TimeoutError as exc:
            self.stats["failures"] += 1
            outcome = "unknown" if mutation else "no_response"
            self.store.event(name + ".failed", {**details, "outcome": outcome, "error": "timeout"})
            raise WorkbenchError("bacnet_timeout", "BACnet operation timed out", 504, outcome) from exc
        except PROTOCOL_ERRORS as exc:
            self.stats["failures"] += 1
            self.store.event(name + ".failed", {**details, "outcome": "rejected_or_partial", "error": str(exc)[:512]})
            raise WorkbenchError("bacnet_error", str(exc), 502, "rejected_or_partial") from exc
        except WorkbenchError:
            raise
        except Exception as exc:
            self.stats["failures"] += 1
            self.store.event(name + ".failed", {**details, "error": str(exc)[:512]})
            raise WorkbenchError("invalid_operation", str(exc)[:512], 422) from exc
        finally:
            self._active_operations.discard(task)

    def display_peer(self,source):
        if isinstance(source, RemoteStation) and isinstance(source.addrRoute, IPv4Address):
            mac = source.addrAddr
            station = str(mac[0]) if len(mac) == 1 else "0x" + mac.hex()
            return f"{source.addrNet}:{station}@{source.addrRoute}"
        if self.profile.network.transport=="ipv6":
            layer=next(iter(self.app.link_layers.values()))
            peer=layer.vmac_addr_table[source]
            return f"[{peer.addrTuple[0]}]:{peer.addrTuple[1]}" if peer else str(source)
        return str(source)

    def _local_discovery_peer(self):
        # A local test server owns UDP 47808. A client on a different port
        # broadcasts to its own port, and Windows need not loop broadcasts
        # back to a socket bound to a specific interface.
        network = self.profile.network
        if (self.role != "client" or network.transport != "ipv4"
                or network.mode != "normal" or not network.allow_broadcast):
            return None
        local = IPv4Address(network.address)
        if local.addrPort == 47808:
            return None
        host = "127.0.0.1" if local.ip.is_unspecified else str(local.ip)
        try:
            return self.target(f"{host}:47808")
        except WorkbenchError as exc:
            if exc.code in {"destination_denied", "broadcast_disabled"}:
                return None
            raise

    async def discover_devices(self, request: Discover) -> list[dict]:
        app = self._live()
        target = await self.resolve_target(request.address, broadcast=True)
        async def perform():
            if isinstance(target, IPv4Address) and not app._is_ipv4_broadcast(target):
                replies = await app.discover_at_router(target, request)
            else:
                peer = self._local_discovery_peer() if isinstance(target, LocalBroadcast) else None
                # Register the native broadcast collector before either reply
                # can arrive. Both sends share its limits, timeout and deduplication.
                pending = app.who_is(request.low, request.high, address=target, timeout=request.timeout)
                if peer is not None:
                    await app.request(_who_is(peer, request))
                replies = await pending
            result = []
            for reply in replies:
                await app.device_info_cache.set_device_info(reply)
                row = {
                    "address": self.display_peer(reply.pduSource), "instance": int(reply.iAmDeviceIdentifier[1]),
                    "vendor_id": int(reply.vendorID),
                    "max_apdu": int(reply.maxAPDULengthAccepted),
                    "segmentation": str(reply.segmentationSupported),
                }
                key = row["address"] + "/" + str(row["instance"])
                self.devices[key] = row
                self.devices.move_to_end(key)
                result.append(row)
            return result
        return await self._execute("discovery", {"address": str(target)}, perform, timeout=request.timeout + 1.0)

    async def read(self, request: Read):
        app, target = self._live(), await self.resolve_target(request.address)
        return await self._execute("property.read", request.model_dump(),
            lambda: app.read_property(target, request.object_id, request.property_id, request.array_index))

    async def read_multiple(self, address: str, references: list[dict]):
        if not 1 <= len(references) <= 64:
            raise WorkbenchError("invalid_batch", "Batch size must be 1..64", 422)
        app, target = self._live(), await self.resolve_target(address)
        parameters = []
        for item in references:
            obj = str(item.get("object_id", ""))
            properties = item.get("properties")
            if not isinstance(properties, list) or not 1 <= len(properties) <= 64:
                raise WorkbenchError("invalid_properties", "Each object requires 1..64 properties", 422)
            if not all(isinstance(p, (str, int)) and not isinstance(p, bool) for p in properties):
                raise WorkbenchError("invalid_properties", "Property references must be strings or integers", 422)
            parameters.append((obj, properties))
        async def perform():
            rows = await app.read_property_multiple(target, parameters)
            if isinstance(rows, PROTOCOL_ERRORS):
                raise rows
            return [{"object_id": str(o), "property_id": str(p), "array_index": i,
                     "value": json_value(v), "error": isinstance(v, ErrorType)}
                    for o, p, i, v in rows]
        return await self._execute("property.read_multiple", {"address": address}, perform)

    async def _write_parts(self, request: Write, target):
        app = self._live()
        info = await app.get_vendor_info(device_address=target)
        objid = await app.parse_object_identifier(request.object_id, vendor_info=info)
        prop = await app.parse_property_reference(str(request.property_id), vendor_info=info)
        index = request.array_index
        if prop.propertyArrayIndex is not None:
            if index is not None:
                raise ValueError("Array index specified twice")
            index = int(prop.propertyArrayIndex)
        cls = info.get_object_class(objid[0])
        datatype = cls.get_property_type(prop.propertyIdentifier) if cls else None
        if datatype is None:
            raise WorkbenchError("unknown_datatype", "Load the vendor schema for this object/property", 422)
        if issubclass(datatype, Array) and index is not None:
            datatype = Unsigned if index == 0 else datatype._subtype
        if request.value is None:
            if request.priority is None:
                raise ValueError("Relinquishing requires a priority")
            value = Null(())
        elif issubclass(datatype, Sequence):
            raw = dict(request.value)
            value = json_to_sequence(raw, datatype)
            if raw:
                raise ValueError("Unknown structured value fields")
        else:
            value = datatype(request.value)
        return objid, prop.propertyIdentifier, index, value

    async def _write_apdu(self, request: Write, target):
        objid, prop, index, value = await self._write_parts(request, target)
        apdu = WritePropertyRequest(
            objectIdentifier=objid, propertyIdentifier=prop,
            propertyValue=value, destination=target,
        )
        if index is not None:
            apdu.propertyArrayIndex = index
        if request.priority is not None:
            apdu.priority = request.priority
        return apdu

    async def write(self, request: Write):
        app, target = self._live(), await self.resolve_target(request.address)
        async def perform():
            apdu = await self._write_apdu(request, target)
            result = await app.request(apdu)
            if isinstance(result, PROTOCOL_ERRORS):
                raise result
            if not isinstance(result, SimpleAckPDU):
                raise WorkbenchError("unexpected_ack", "Expected a BACnet SimpleACK", 502, "unknown")
            return {"acknowledged": True}
        return await self._execute("property.write", request.model_dump(exclude={"confirm"}),
                                   perform, mutation=True)

    async def write_multiple(self, requests: list[Write]):
        if not 1 <= len(requests) <= 64 or len({r.address for r in requests}) != 1:
            raise WorkbenchError("invalid_batch", "Use 1..64 writes to one address", 422)
        app, target = self._live(), await self.resolve_target(requests[0].address)
        async def perform():
            grouped = {}
            for request in requests:
                objid, prop, index, value = await self._write_parts(request, target)
                # PropertyValue uses context tag 2, unlike WriteProperty's tag 3.
                # Supply the typed value so the codec creates the correct wrapper.
                kwargs = {"propertyIdentifier": prop, "propertyValue": value}
                if index is not None:
                    kwargs["propertyArrayIndex"] = index
                if request.priority is not None:
                    kwargs["priority"] = request.priority
                grouped.setdefault(objid, []).append(PropertyValue(**kwargs))
            specs = [WriteAccessSpecification(objectIdentifier=obj, listOfProperties=props)
                     for obj, props in grouped.items()]
            result = await app.request(WritePropertyMultipleRequest(
                listOfWriteAccessSpecifications=specs, destination=target))
            if isinstance(result, PROTOCOL_ERRORS):
                raise result
            if not isinstance(result, SimpleAckPDU):
                raise WorkbenchError("unexpected_ack", "Expected a BACnet SimpleACK", 502, "unknown")
            return {"acknowledged": True, "count": len(requests)}
        return await self._execute("property.write_multiple",
            {"address": requests[0].address, "count": len(requests)}, perform, mutation=True)

    async def service(self, request: ServiceRequest):
        app, target = self._live(), await self.resolve_target(request.address)
        cls = SERVICE_TYPES.get(request.service)
        if cls is None:
            raise WorkbenchError("unknown_service", "Unknown service request class", 422)
        mutation = request.service not in SAFE_SERVICES
        if mutation and request.confirm != "SEND":
            raise WorkbenchError("confirmation_required", "This service requires SEND confirmation", 422)
        async def perform():
            remaining = dict(request.parameters)
            apdu = json_to_sequence(remaining, cls)
            if remaining:
                raise ValueError("Unknown service fields: " + ", ".join(remaining))
            apdu.pduDestination = target
            result = await app.request(apdu)
            if isinstance(result, PROTOCOL_ERRORS):
                raise result
            if not isinstance(apdu, ConfirmedRequestPDU):
                return {"sent": True, "acknowledged": False, "response_expected": False}
            return {"acknowledged": True, "response_type": type(result).__name__,
                    "response": json_value(result)}
        return await self._execute("service." + request.service,
            {"address": request.address}, perform, mutation=mutation)

    def local_objects(self) -> list[dict]:
        app = self._live()
        rows = []
        for obj in app.objectIdentifier.values():
            rows.append({
                "identifier": str(obj.objectIdentifier), "name": str(obj.objectName),
                "value": json_value(getattr(obj, "presentValue", None)),
                "units": json_value(getattr(obj, "units", None)),
                "status_flags": json_value(getattr(obj, "statusFlags", None)),
                "priority_array": json_value(getattr(obj, "priorityArray", None)),
                "relinquish_default": json_value(getattr(obj, "relinquishDefault", None)),
                "implementation": type(obj).__name__,
            })
        return rows

    async def subscribe(self, request: Subscription) -> dict:
        app, target = self._live(), await self.resolve_target(request.address)
        subscription_id = uuid.uuid4().hex
        process_id = self._process_identifier
        self._process_identifier = self._process_identifier % 4_294_967_294 + 1
        info = await app.get_vendor_info(device_address=target)
        objid = await app.parse_object_identifier(request.object_id, vendor_info=info)
        meta = {"id": subscription_id, **request.model_dump(),
                "process_id": process_id, "status": "subscribing", "last_value": None, "error": None}
        self.subscriptions[subscription_id] = meta
        while len(self.subscriptions) > 256:
            oldest = next((k for k in self.subscriptions if k not in self._tasks), None)
            if oldest is None:
                break
            self.subscriptions.pop(oldest)
        ready = asyncio.Event()
        async def monitor():
            try:
                async with app.change_of_value(target, objid, process_id, request.confirmed,
                                                request.lifetime) as context:
                    meta["status"] = "active"
                    self.store.event("cov.subscribed", dict(meta))
                    ready.set()
                    try:
                        while True:
                            prop, value = await context.get_value()
                            value = json_value(value)
                            if str(prop) == "present-value":
                                meta["last_value"] = value
                            self.stats["notifications"] += 1
                            self.store.event("cov.notification", {
                                "id": subscription_id, "address": request.address,
                                "object_id": request.object_id, "property_id": str(prop), "value": value,
                            })
                    except asyncio.CancelledError:
                        # Exit normally: BACpypes only sends the BACnet cancellation
                        # on a normal context exit. Task cancellation alone abandons it.
                        meta["status"]="cancelling"
                meta["status"]="cancelled"
            except asyncio.CancelledError:
                meta["status"] = "cancellation_unknown"
                raise
            except (*PROTOCOL_ERRORS, Exception) as exc:
                meta["status"], meta["error"] = "failed", str(exc)[:512]
                self.store.event("cov.failed", {"id": subscription_id, "error": meta["error"]})
            finally:
                ready.set()
                self._tasks.pop(subscription_id, None)
        task = asyncio.create_task(monitor(), name="cov-" + subscription_id)
        self._tasks[subscription_id] = task
        try:
            await asyncio.wait_for(ready.wait(), self.profile.network.timeout_seconds)
        except asyncio.TimeoutError:
            task.cancel()
            await asyncio.gather(task, return_exceptions=True)
            raise WorkbenchError("cov_timeout", "COV subscription timed out", 504)
        if meta["status"] != "active":
            raise WorkbenchError("cov_failed", meta["error"] or "COV subscription failed", 502)
        return dict(meta)

    async def unsubscribe(self, subscription_id: str) -> dict:
        if subscription_id not in self.subscriptions:
            raise WorkbenchError("subscription_not_found", "Subscription not found", 404)
        task = self._tasks.get(subscription_id)
        if task:
            task.cancel()
            try:
                await asyncio.wait_for(asyncio.gather(task, return_exceptions=True), 5)
            except asyncio.TimeoutError:
                self.store.event("cov.cancel_timeout", {"id": subscription_id})
        meta=self.subscriptions[subscription_id]
        self.store.event("cov."+meta["status"], {"id": subscription_id})
        if meta["status"]!="cancelled":
            raise WorkbenchError("cov_cancel_unconfirmed","Remote COV cancellation was not confirmed",502,"unknown")
        return dict(meta)
