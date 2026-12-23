"""Narrow compatibility fix for the pinned BACpypes3 0.2.2 UDP transport.

Its self-unicast shortcut treats *every* 127/8 address on the same port as
itself. Distinct loopback interfaces are distinct BACnet/IP endpoints; packets
for those peers must go over UDP, not be answered by the sender's own Device.
"""
from bacpypes3.pdu import IPv4Address, LocalStation


def use_exact_ipv4_self_endpoint(server):
    original = server.indication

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

    server.indication = indication
