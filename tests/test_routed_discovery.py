"""Exercise real UDP discovery and the saved, explicit BACnet/IP next hop."""
import asyncio
import socket

import pytest
from bacpypes3.apdu import IAmRequest, ReadPropertyACK, ReadPropertyRequest
from bacpypes3.npdu import NPDU
from bacpypes3.pdu import PDU, RemoteStation
from bacpypes3.primitivedata import Real

from workbench.errors import WorkbenchError
from workbench.models import Discover, Read, default_profile
from workbench.networking import Destination, Destinations
from workbench.protocol import Runtime
from workbench.store import Store


def endpoint():
    sock = socket.socket(socket.AF_INET, socket.SOCK_DGRAM)
    sock.bind(("127.0.0.1", 0))
    sock.setblocking(False)
    return sock


def reply(sock, peer, apdu, source=None):
    packet = NPDU(apdu.encode().encode())
    packet.npduSADR = source
    payload = packet.encode().pduData
    sock.sendto(b"\x81\x0a" + (len(payload) + 4).to_bytes(2, "big") + payload, peer)


def announce(sock, peer, instance, source=None):
    iam = IAmRequest(iAmDeviceIdentifier=("device", instance),
                     maxAPDULengthAccepted=1024, segmentationSupported="segmented-both",
                     vendorID=999)
    reply(sock, peer, iam, source)


async def receive(sock):
    packet, peer = await asyncio.wait_for(asyncio.get_running_loop().sock_recvfrom(sock, 2048), 2)
    assert packet[:2] == b"\x81\x0a"
    return NPDU.decode(PDU(packet[4:])), peer


async def test_directed_discovery_and_saved_route_after_restart():
    profile = default_profile("client")
    with endpoint() as probe:
        profile.network.address = f"127.0.0.1:{probe.getsockname()[1]}"
    profile.network.allow_broadcast = False
    store = Store(":memory:", profile)
    client = Runtime(store, "client")
    try:
        await client.start()
        with endpoint() as router, endpoint() as unrelated:
            target = f"127.0.0.1:{router.getsockname()[1]}"
            first = RemoteStation(2000, b"\x00\x00\x02")
            second = RemoteStation(2001, b"\x01")
            pending = asyncio.create_task(client.discover_devices(
                Discover(address=target, low=1, high=999, timeout=0.5)))
            npdu, peer = await receive(router)
            assert npdu.npduDADR is None and npdu.pduData[:2] == b"\x10\x08"
            announce(router, peer, 900)
            announce(unrelated, peer, 3, RemoteStation(2222, b"\x01"))
            announce(router, peer, 1000, RemoteStation(2000, b"\x04"))
            announce(router, peer, 1, first)
            announce(router, peer, 2, second)
            announce(router, peer, 1, first)
            rows = await pending
            assert len(rows) == 3
            addresses = {row["instance"]: row["address"] for row in rows}
            assert addresses == {900: target, 1: "2000:0x000002@" + target, 2: "2001:1@" + target}
            assert not client.app._directed_discoveries
            Destinations(store).save(Destination(name="Meter", address=addresses[1], instance=1))
            await client.stop()
            await client.start()
            saved = Destinations(store).items()[0]["address"]
            read = asyncio.create_task(client.read(Read(address=saved, object_id="analog-input,1")))
            npdu, peer = await receive(router)
            assert npdu.npduDADR == first
            assert npdu.pduData[3] == ReadPropertyRequest.service_choice
            ack = ReadPropertyACK(objectIdentifier=("analog-input", 1),
                                  propertyIdentifier="present-value", propertyValue=Real(21.5))
            ack.apduInvokeID = npdu.pduData[2]
            ack.apduSeg = ack.apduMor = False
            reply(router, peer, ack, first)
            assert await read == 21.5
    finally:
        await client.stop()
        store.close()


@pytest.mark.parametrize("address", [
    "0:1@127.0.0.1", "65535:1@127.0.0.1", "2:*@127.0.0.1",
    "2:0x000@127.0.0.1", "2:256@127.0.0.1", "2:1@127.0.0.1:0",
    "2:1@255.255.255.255", "2:1@host.invalid", "2:1@127.0.0.1@127.0.0.2",
])
def test_reject_invalid_saved_routes(address):
    with pytest.raises(ValueError):
        Destination(name="Meter", address=address)


def test_routed_read_cannot_bypass_ipv4_destination_policy():
    profile = default_profile("client")
    profile.network.allowed_networks = ["127.0.0.0/8"]
    store = Store(":memory:", profile)
    try:
        runtime = Runtime(store, "client")
        with pytest.raises(WorkbenchError) as denied:
            runtime.target("2000:1@192.0.2.1")
        assert denied.value.code == "destination_denied"
        with pytest.raises(WorkbenchError) as denied:
            runtime.target("2000:1@127.255.255.255", broadcast=True)
        assert denied.value.code == "broadcast_disabled"
    finally:
        store.close()
