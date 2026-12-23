"""Vendor definitions are exercised over actual BACnet/UDP."""
import asyncio
import socket
import pytest

from workbench.models import Profile, Device, Network, Point, Vendor, Read, Write, Discover, default_profile
from workbench.protocol import Runtime
from workbench.store import Store
from workbench.errors import WorkbenchError


def port():
    with socket.socket(socket.AF_INET, socket.SOCK_DGRAM) as sock:
        sock.bind(("127.0.0.1",0))
        return sock.getsockname()[1]


async def test_custom_vendor_property_roundtrip():
    vendor = Vendor.model_validate({
        "vendor_id": 39001,
        "properties": [{"name":"qualityIndex","identifier":512,"datatype":"real"}],
        "objects": [{"name":"customSensor","identifier":128,"base":"analog-value","properties":["qualityIndex"]}],
    })
    server_profile = Profile(
        device=Device(instance=390010, name="Custom vendor server", vendor_id=39001, accept_network_writes=True),
        network=Network(address=f"127.0.0.1:{port()}"),
        vendors=[vendor],
        objects=[Point(identifier="customSensor,1",name="Vendor sensor",commandable=True,
                       properties={"present-value":12.0,"relinquish-default":12.0,
                                   "units":"degrees-celsius","cov-increment":0.1,
                                   "quality-index":98.5})],
    )
    client_profile = default_profile("client")
    client_profile.network.address = f"127.0.0.1:{port()}"
    client_profile.vendors = [vendor]
    ss, cs = Store(":memory:", server_profile), Store(":memory:", client_profile)
    server, client = Runtime(ss,"server"), Runtime(cs,"client")
    try:
        await server.start()
        await client.start()
        address = server_profile.network.address
        # Vendor identity is learned from I-Am, not guessed from a local schema.
        devices = await client.discover_devices(Discover(address=address, timeout=0.5))
        assert devices[0]["vendor_id"] == 39001
        assert await client.read(Read(address=address,object_id="customSensor,1",property_id="quality-index")) == 98.5
        client.arm()
        await client.write(Write(address=address,object_id="customSensor,1",
                                 property_id="quality-index",value=95.25,confirm="WRITE"))
        assert await client.read(Read(address=address,object_id="customSensor,1",property_id=512)) == 95.25
        assert await client.read(Read(address=address,object_id="device,390010",property_id="vendor-identifier")) == 39001
    finally:
        await client.stop()
        await server.stop()
        cs.close()
        ss.close()
        await asyncio.sleep(0.05)


async def test_startup_error_does_not_claim_running():
    profile = default_profile("server")
    profile.network.address = f"127.0.0.1:{port()}"
    profile.objects.append(Point(identifier="notAStandardObject,1",name="Bad object"))
    store = Store(":memory:",profile)
    runtime = Runtime(store,"server")
    try:
        with pytest.raises(WorkbenchError):
            await runtime.start()
        assert runtime.status()["phase"] == "error"
        assert runtime.app is None
    finally:
        await runtime.stop()
        store.close()


async def test_profile_edit_while_running_preserves_transport():
    profile = default_profile("client")
    profile.network.address = f"127.0.0.1:{port()}"
    store = Store(":memory:",profile)
    runtime = Runtime(store,"client")
    try:
        await runtime.start()
        application=runtime.app
        await runtime.save(profile, 1)
        assert runtime.app is application and runtime.transport_ready()
        assert store.profile()[0] == 2
    finally:
        await runtime.stop()
        store.close()
