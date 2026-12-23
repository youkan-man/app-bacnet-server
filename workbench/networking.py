"""HTTP exposure, local BACnet bindings and remote destinations are distinct."""
from __future__ import annotations

import asyncio
import ipaddress
import re
import socket
from typing import Literal
from uuid import uuid4

import ifaddr
from pydantic import Field, model_validator
from .errors import WorkbenchError
from .models import Model, Network


def endpoint(value: str, transport: str) -> tuple[str, int]:
    """Parse a literal IP or DNS host, without URLs, paths or embedded credentials."""
    if not value or value != value.strip() or any(c in value for c in "/\\@?#% \t\r\n\x00"):
        raise ValueError("Use IP or DNS name[:UDP-port], not a URL or path")
    if value.startswith("["):
        match = re.fullmatch(r"\[([0-9a-fA-F:]+)\](?::([0-9]{1,5}))?", value)
        if not match or transport != "ipv6":
            raise ValueError("Bracketed IPv6 addresses require IPv6 transport")
        host, raw_port = match.group(1), match.group(2)
        ipaddress.IPv6Address(host)
    else:
        if value.count(":") > 1:
            raise ValueError("Enclose IPv6 addresses in brackets")
        host, _, raw_port = value.partition(":")
        if ":" in value and not raw_port:
            raise ValueError("Specify a valid UDP port")
        try:
            ip = ipaddress.ip_address(host)
        except ValueError:
            host = host.encode("idna").decode("ascii").lower()
            if len(host) > 253 or not all(re.fullmatch(r"[a-z0-9](?:[a-z0-9-]{0,61}[a-z0-9])?", x)
                                          for x in host.rstrip(".").split(".")):
                raise ValueError("Invalid DNS hostname")
            if all(c in "0123456789." for c in host):
                raise ValueError("Invalid IP address")
        else:
            if ip.version != (6 if transport == "ipv6" else 4):
                raise ValueError("IP family does not match BACnet transport")
    port = int(raw_port or 47808)
    if not 1 <= port <= 65535:
        raise ValueError("UDP port must be 1..65535")
    return host, port


def routed_ipv4(value: str) -> tuple[int, bytes, str]:
    """Parse a BACnet remote station and its explicit IPv4 next hop."""
    match = re.fullmatch(
        r"([0-9]{1,5}):(0x(?:[0-9a-fA-F]{2}){1,6}|[0-9]{1,3})@([0-9.]+(?::[0-9]{1,5})?)",
        value,
    )
    if not match:
        raise ValueError("Use network:MAC@IPv4[:port] for a routed BACnet station")
    network, station, router = match.groups()
    if not 1 <= int(network) <= 65534:
        raise ValueError("BACnet network must be 1..65534")
    mac = bytes.fromhex(station[2:]) if station.startswith("0x") else bytes([int(station)])
    host, port = endpoint(router, "ipv4")
    ip = ipaddress.IPv4Address(host)
    if ip.is_multicast or ip.is_unspecified or int(ip) == 0xFFFFFFFF:
        raise ValueError("The router must be a unicast IPv4 endpoint")
    return int(network), mac, f"{ip}:{port}"


async def resolve_endpoint(value: str, transport: str, timeout: float) -> list[str]:
    host, port = endpoint(value, transport)
    try:
        addresses = [ipaddress.ip_address(host)]
    except ValueError:
        try:
            async with asyncio.timeout(timeout):
                rows = await asyncio.get_running_loop().getaddrinfo(
                    host, port, family=socket.AF_INET6 if transport=="ipv6" else socket.AF_INET,
                    type=socket.SOCK_DGRAM, proto=socket.IPPROTO_UDP)
        except (OSError, asyncio.TimeoutError) as exc:
            raise WorkbenchError("dns_resolution_failed", "BACnet destination DNS lookup failed", 502, "not_sent") from exc
        addresses = sorted({ipaddress.ip_address(row[4][0]) for row in rows}, key=int)[:32]
    if not addresses:
        raise WorkbenchError("dns_no_address", "DNS returned no address for this transport", 422)
    return [f"[{ip}]:{port}" if ip.version == 6 else f"{ip}:{port}" for ip in addresses]


def interfaces() -> list[dict]:
    """Only observe addresses visible inside this application's network namespace."""
    rows=[]
    for adapter in ifaddr.get_adapters():
        for addr in adapter.ips:
            value=addr.ip[0] if isinstance(addr.ip,tuple) else addr.ip
            ip=ipaddress.ip_address(value)
            if ip.is_unspecified or ip.is_multicast:
                continue
            rows.append({"name":adapter.nice_name,"address":str(ip),"prefix":addr.network_prefix,
                         "family":"ipv6" if ip.version==6 else "ipv4","loopback":ip.is_loopback})
    return sorted(rows,key=lambda x:(x["loopback"],x["name"],x["family"],x["address"]))


class NetworkApply(Model):
    expected_revision: int = Field(ge=1)
    network: Network
    start: bool = True
    confirm: Literal["APPLY NETWORK"]


class Destination(Model):
    name: str = Field(min_length=1,max_length=128)
    transport: Literal["ipv4","ipv6","sc","mstp"] = "ipv4"
    address: str = Field(min_length=1,max_length=256)
    instance: int | None = Field(default=None,ge=0,le=4_194_302)
    network: Network | None = None

    @model_validator(mode="after")
    def valid(self):
        if self.network is not None and self.network.transport != self.transport:
            raise ValueError("Local and remote transport must match")
        if self.name != self.name.strip() or any(ord(c)<32 for c in self.name):
            raise ValueError("Use a non-empty destination name without control characters")
        if self.transport == "ipv4" and "@" in self.address:
            routed_ipv4(self.address)
        elif self.transport in {"ipv4","ipv6"}:
            endpoint(self.address,self.transport)
        elif self.transport=="sc":
            if not re.fullmatch(r"0x[0-9a-fA-F]{12}",self.address) or self.address.lower() in {"0x000000000000","0xffffffffffff"}:
                raise ValueError("Use a non-reserved SC VMAC")
        elif not self.address.isascii() or not self.address.isdecimal() or not 0<=int(self.address)<=127:
            raise ValueError("Use a master MAC in 0..127")
        return self


class DestinationUpdate(Model):
    expected_revision: int = Field(ge=1)
    destination: Destination


class Destinations:
    """Shared persisted address book; selecting a target is local to the browser."""
    def __init__(self,store):
        self.store=store
        store.db.execute("""CREATE TABLE IF NOT EXISTS destinations (
            id TEXT PRIMARY KEY, revision INTEGER NOT NULL, document TEXT NOT NULL)""")

    def items(self):
        import json
        with self.store._lock:
            return [{"id":key,"revision":revision,**json.loads(document)} for key,revision,document
                    in self.store.db.execute("SELECT id,revision,document FROM destinations ORDER BY rowid")]

    def save(self,value:Destination,key=None,expected=None):
        store=self.store
        with store._lock:
            store.db.execute("BEGIN IMMEDIATE")
            try:
                if key is None:
                    if store.db.execute("SELECT count(*) FROM destinations").fetchone()[0]>=128:
                        raise WorkbenchError("destination_limit","Maximum 128 saved destinations",409)
                    key=uuid4().hex
                    revision=1
                    store.db.execute("INSERT INTO destinations VALUES(?,?,?)",(key,revision,value.model_dump_json()))
                else:
                    revision=expected+1
                    cur=store.db.execute("UPDATE destinations SET revision=?,document=? WHERE id=? AND revision=?",
                                         (revision,value.model_dump_json(),key,expected))
                    if cur.rowcount!=1:
                        raise WorkbenchError("revision_conflict","Reload the saved destination",409)
                store._append("destination.saved",{"id":key,"revision":revision,"name":value.name})
                store.db.execute("COMMIT")
            except BaseException:
                store.db.execute("ROLLBACK");raise
        return {"id":key,"revision":revision,**value.model_dump()}

    def delete(self,key,expected):
        with self.store._lock:
            self.store.db.execute("BEGIN IMMEDIATE")
            try:
                cur=self.store.db.execute("DELETE FROM destinations WHERE id=? AND revision=?",(key,expected))
                if cur.rowcount!=1:
                    raise WorkbenchError("revision_conflict","Reload the saved destination",409)
                self.store._append("destination.deleted",{"id":key})
                self.store.db.execute("COMMIT")
            except BaseException:
                self.store.db.execute("ROLLBACK");raise
        return {"deleted":True}


class ConnectionApply(Model):
    """One editor owns both saved identity and the local BACnet transport."""
    expected_revision: int = Field(ge=1)
    connection_id: str | None = Field(default=None, pattern=r"^[0-9a-f]{32}$")
    expected_connection_revision: int | None = Field(default=None, ge=1)
    destination: Destination
    network: Network

    @model_validator(mode="after")
    def consistent(self):
        if (self.connection_id is None) != (self.expected_connection_revision is None):
            raise ValueError("Both saved connection identity and revision are required")
        if self.destination.transport != self.network.transport:
            raise ValueError("Local and remote transport must match")
        if self.destination.network is not None and self.destination.network != self.network:
            raise ValueError("Only one local network definition is permitted")
        return self


async def save_and_connect(runtime, destinations: Destinations, request: ConnectionApply):
    """Open transport first; commit profile/address book together or restore prior state.

    The selection belongs to each browser. This operation does not set a global
    active remote device, probe hardware, replay writes, or fake a remote handshake.
    """
    store=destinations.store
    if runtime.role != "client" or store is not runtime.store:
        raise WorkbenchError("client_only","Saved peer connections belong to the client application",404)
    value=Destination.model_validate({**request.destination.model_dump(mode="json"),
                                     "network":request.network.model_dump(mode="json")})
    key=request.connection_id or uuid4().hex
    output={}

    def check():
        if request.connection_id:
            row=store.db.execute("SELECT revision FROM destinations WHERE id=?",(key,)).fetchone()
            if not row or row[0]!=request.expected_connection_revision:
                raise WorkbenchError("revision_conflict","Reload the connection before saving",409)
        elif store.db.execute("SELECT count(*) FROM destinations").fetchone()[0]>=128:
            raise WorkbenchError("destination_limit","Maximum 128 saved connections",409)

    # Fail obvious stale requests without interrupting the running link. The same
    # condition is rechecked inside the commit to cover changes while start awaits.
    with store._lock:
        check()

    def persist(profile, revision):
        with store._lock:
            store.db.execute("BEGIN IMMEDIATE")
            try:
                check()
                cur=store.db.execute("UPDATE profile SET document=?,revision=revision+1 WHERE singleton=1 AND revision=?",
                                     (profile.model_dump_json(),revision))
                if cur.rowcount!=1:
                    raise WorkbenchError("revision_conflict","Reload local connection settings",409)
                dest_revision=(request.expected_connection_revision or 0)+1
                if request.connection_id:
                    store.db.execute("UPDATE destinations SET revision=?,document=? WHERE id=?",
                                     (dest_revision,value.model_dump_json(),key))
                else:
                    store.db.execute("INSERT INTO destinations VALUES(?,?,?)",
                                     (key,dest_revision,value.model_dump_json()))
                store._append("connection.applied",{"id":key,"revision":dest_revision,
                                                   "profile_revision":revision+1,"name":value.name})
                store.db.execute("COMMIT")
                output.update(id=key,revision=dest_revision,**value.model_dump(mode="json"))
                return revision+1
            except BaseException:
                store.db.execute("ROLLBACK")
                raise

    result=await runtime.reconfigure(NetworkApply(expected_revision=request.expected_revision,
                      network=request.network,start=True,confirm="APPLY NETWORK"),persist=persist)
    return {**result,"connection":output}
