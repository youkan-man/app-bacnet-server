"""Windows shared-socket regression, also reproduced on Linux CI."""
import asyncio
import socket
from types import SimpleNamespace

from bacpypes3.pdu import IPv4Address, LocalBroadcast, PDU
from workbench.ipv4_transport import use_exact_ipv4_self_endpoint
from workbench.models import default_profile, Read, Discover
from workbench.protocol import Runtime
from workbench.store import Store


def test_only_windows_original_unicast_destination_is_corrected():
    async def check():
        received = []
        async def sink(pdu):
            received.append(pdu)
        server = SimpleNamespace(indication=sink, confirmation=sink,
            local_address=("127.0.0.1", 47808), _shared_broadcast_transport=True)
        use_exact_ipv4_self_endpoint(server)
        for function in (0x0a, 0x0b, 0x04):
            packet = PDU(bytes((0x81, function, 0, 4)),
                source=IPv4Address("127.0.0.1:47809"), destination=LocalBroadcast())
            await server.confirmation(packet)
            if function == 0x0a:
                assert packet.pduDestination == IPv4Address(server.local_address)
            else:
                assert isinstance(packet.pduDestination, LocalBroadcast)
        server._shared_broadcast_transport = False
        packet = PDU(b"\x81\x0a\x00\x04", destination=LocalBroadcast())
        await server.confirmation(packet)
        assert isinstance(packet.pduDestination, LocalBroadcast)
        assert len(received) == 4
    asyncio.run(check())


def test_confirmed_read_with_windows_shared_receive_socket():
    def free_udp_port():
        with socket.socket(socket.AF_INET, socket.SOCK_DGRAM) as sock:
            sock.bind(("127.0.0.1", 0))
            return sock.getsockname()[1]

    async def check():
        runtimes = []
        try:
            for index in range(2):
                profile = default_profile("server")
                profile.device.instance = 810001 + index
                profile.network.address = f"127.0.0.1:{free_udp_port()}"
                profile.network.timeout_seconds = 1.0
                runtime = Runtime(Store(":memory:", profile), "server")
                runtimes.append(runtime)
                await runtime.start()
                for layer in runtime.app.link_layers.values():
                    # Reproduce BACpypes3's Windows socket destination metadata.
                    layer.server._shared_broadcast_transport = True
                    layer.server.local_protocol.destination = LocalBroadcast()
            peer = runtimes[1].profile.network.address
            discovered = await runtimes[0].discover_devices(Discover(
                address=peer, low=810002, high=810002, timeout=0.5))
            assert any(row["instance"] == 810002 for row in discovered)
            value = await runtimes[0].read(Read(address=peer,
                object_id="device,810002", property_id="object-name"))
            assert value == "Workbench Server"
        finally:
            for runtime in runtimes:
                await runtime.stop()
                runtime.store.close()
    asyncio.run(check())
