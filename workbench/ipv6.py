"""BACnet/IPv6 normal-node adapter with explicit unicast VMAC resolution.

The upstream library provides BVLL/UDP codecs; this module binds them to its
application stack and adds the IP-to-VMAC lookup required by the operator API.
"""
import asyncio
import ipaddress
import re
import socket
import struct

from bacpypes3.comm import bind
from bacpypes3.ipv6 import IPv6DatagramServer
from bacpypes3.ipv6.bvll import BVLLCodec, VirtualAddressResolution
from bacpypes3.ipv6.service import BIPNormal, BVLLServiceElement
from bacpypes3.local.device import DeviceObject
from bacpypes3.local.networkport import NetworkPortObject
from bacpypes3.pdu import IPv6Address, VirtualAddress, LocalBroadcast
from bacpypes3.primitivedata import ObjectType
from bacpypes3.basetypes import NetworkType
from bacpypes3.vendor import get_vendor_info
from .errors import WorkbenchError


def literal(value: str, interface: int = 0):
    match = re.fullmatch(r"\[([0-9a-fA-F:]+)\](?::([0-9]{1,5}))?",value)
    if not match:
        raise ValueError("Use literal [IPv6]:UDP-port without a DNS name or scope suffix")
    ip=ipaddress.IPv6Address(match.group(1));port=int(match.group(2) or 47808)
    if ip.is_multicast or ip.is_unspecified or not 1<=port<=65535:
        raise ValueError("Invalid IPv6 unicast endpoint")
    if ip.is_link_local and interface==0:
        raise ValueError("A link-local IPv6 address requires ipv6_interface")
    return IPv6Address((str(ip),port,0,interface))


class Resolver(BVLLServiceElement):
    def __init__(self):
        super().__init__()
        self.pending={}

    async def resolve_ip(self,address,timeout):
        cached=self.elementService.vmac_addr_table[address]
        if cached:
            return cached
        if address in self.pending:
            return await asyncio.wait_for(asyncio.shield(self.pending[address]),timeout)
        if len(self.pending)>=64:
            raise WorkbenchError("resolution_limit","Too many pending IPv6 resolutions",429)
        future=asyncio.get_running_loop().create_future()
        self.pending[address]=future
        try:
            await self.request(VirtualAddressResolution(
                source_virtual_address=self.elementService.virtual_address,destination=address))
            return await asyncio.wait_for(future,timeout)
        finally:
            self.pending.pop(address,None)

    async def VirtualAddressResolutionACK(self,pdu):
        if pdu.bvlciDestinationVirtualAddress!=self.elementService.virtual_address:
            return
        future=self.pending.get(pdu.pduSource)
        if future is None or future.done():
            return
        self.elementService.vmac_addr_table[pdu.pduSource]=pdu.bvlciSourceVirtualAddress
        future.set_result(pdu.bvlciSourceVirtualAddress)

    async def AddressResolutionACK(self,pdu):
        if pdu.bvlciSourceVirtualAddress in self.virtual_address_resolution:
            self.elementService.vmac_addr_table[pdu.bvlciSourceVirtualAddress]=pdu.pduSource
        await super().AddressResolutionACK(pdu)

    def close(self):
        for pending in (self.pending,self.virtual_address_resolution):
            for future in list(pending.values()):
                future.cancel()
            pending.clear()


class IPv6Link(BIPNormal):
    def __init__(self,network):
        self.interface=socket.if_nametoindex(network.ipv6_interface) if network.ipv6_interface else 0
        address=literal(network.address,self.interface)
        super().__init__(virtual_address=VirtualAddress(network.ipv6_vmac))
        sock=socket.socket(socket.AF_INET6,socket.SOCK_DGRAM)
        try:
            sock.setsockopt(socket.IPPROTO_IPV6,socket.IPV6_V6ONLY,1)
            if network.allow_broadcast:
                sock.setsockopt(socket.IPPROTO_IPV6,socket.IPV6_MULTICAST_IF,self.interface)
                sock.setsockopt(socket.IPPROTO_IPV6,socket.IPV6_JOIN_GROUP,
                    struct.pack("16sI",socket.inet_pton(socket.AF_INET6,"ff02::bac0"),self.interface))
            sock.bind(address.addrTuple)
            sock.setblocking(False)
            self.server=IPv6DatagramServer(address,bind_socket=sock)
        except BaseException:
            sock.close();raise
        self.codec=BVLLCodec();self.resolver=Resolver()
        bind(self,self.codec,self.server);bind(self.resolver,self)
        self.address=address
        self.vmac_addr_table[self.virtual_address]=address

    def close(self):
        self.resolver.close();self.server.close()


class IPv6ApplicationMixin:
    def add_object(self,obj):
        if not isinstance(obj,NetworkPortObject) or obj.networkType!=NetworkType.ipv6:
            return super().add_object(obj)
        if obj.objectName in self.objectName or obj.objectIdentifier in self.objectIdentifier:
            raise ValueError("Duplicate IPv6 Network Port")
        network=self._ipv6_network
        link=IPv6Link(network)
        self.objectName[obj.objectName]=obj
        self.objectIdentifier[obj.objectIdentifier]=obj
        obj._app=self
        self.link_layers[obj.objectIdentifier]=link
        self.nsap.bind(link,net=network.network_number or None,address=link.virtual_address)


def build_ipv6_application(cls,profile):
    vendor=get_vendor_info(profile.device.vendor_id)
    device_cls=vendor.registered_object_classes.get(ObjectType.device,DeviceObject)
    device=device_cls(objectIdentifier=("device",profile.device.instance),objectName=profile.device.name)
    app=cls.from_object_list([device]);app._ipv6_network=profile.network
    try:
        interface=socket.if_nametoindex(profile.network.ipv6_interface) if profile.network.ipv6_interface else 0
        address=literal(profile.network.address,interface)
        port=NetworkPortObject(address,objectIdentifier=("network-port",1),objectName="NetworkPort-1",
            networkNumber=profile.network.network_number,
            macAddress=VirtualAddress(profile.network.ipv6_vmac).addrAddr)
        app.add_object(port)
        return app
    except BaseException:
        app.close();raise
