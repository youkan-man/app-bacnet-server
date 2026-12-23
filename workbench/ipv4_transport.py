"""Narrow compatibility fixes for the pinned BACpypes3 0.2.2 UDP transport.

Distinct loopback endpoints must not hit its broad self-unicast shortcut.
On Windows, its shared unicast/broadcast socket labels every incoming packet
as LocalBroadcast. Restore Original-Unicast-NPDU's local destination so the
application layer does not silently discard confirmed requests as broadcasts.
Original-Broadcast-NPDU and forwarded broadcasts retain their semantics.
"""
from bacpypes3.pdu import IPv4Address, LocalStation


def use_exact_ipv4_self_endpoint(server):
    original = server.indication
    original_confirmation = server.confirmation

    async def indication(pdu):
        destination = pdu.pduDestination
        if isinstance(destination, (IPv4Address, LocalStation)):
            peer = destination.addrTuple if isinstance(destination, IPv4Address) else IPv4Address(destination).addrTuple
            if (peer != server.local_address and peer[0].startswith("127.")
                    and peer[1] == server.local_address[1]):
                await server.ready()
                await server._local_transport_ready.wait()
                server.local_transport.sendto(pdu.pduData, peer)
                return
        await original(pdu)

    async def confirmation(pdu):
        if (getattr(server, "_shared_broadcast_transport", False)
                and len(pdu.pduData) >= 4 and pdu.pduData[:2] == b"\x81\x0a"):
            # BVLC 0x0a explicitly identifies unicast even when Windows receives
            # it through the same socket used for subnet broadcasts. The normal
            # BVLL decoder still validates the full frame and its length.
            pdu.pduDestination = IPv4Address(server.local_address)
        await original_confirmation(pdu)

    server.indication = indication
    server.confirmation = confirmation
