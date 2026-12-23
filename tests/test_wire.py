"""Actual UDP on loopback: no protocol mocks or HTTP proxy substitutes."""
import asyncio
import socket
import pytest

from workbench.errors import WorkbenchError
from workbench.models import default_profile, Read, Write, Discover, Subscription
from workbench.protocol import Runtime
from workbench.store import Store


def free_port():
    with socket.socket(socket.AF_INET, socket.SOCK_DGRAM) as sock:
        sock.bind(("127.0.0.1",0))
        return sock.getsockname()[1]


@pytest.fixture
async def peers():
    p1, p2 = free_port(), free_port()
    while p1 == p2:
        p2 = free_port()
    server_profile, client_profile = default_profile("server"), default_profile("client")
    server_profile.network.address = f"127.0.0.1:{p1}"
    client_profile.network.address = f"127.0.0.1:{p2}"
    server_profile.device.accept_network_writes = True
    server_store, client_store = Store(":memory:", server_profile), Store(":memory:", client_profile)
    server, client = Runtime(server_store,"server"), Runtime(client_store,"client")
    try:
        await server.start()
        await client.start()
        yield server, client, server_profile.network.address
    finally:
        await client.stop()
        await server.stop()
        client_store.close()
        server_store.close()
        await asyncio.sleep(0.05)


async def test_who_is_and_read_multiple(peers):
    server, client, address = peers
    rows = await client.discover_devices(Discover(address=address, timeout=0.5))
    assert any(d["instance"] == 100001 for d in rows)
    value = await client.read(Read(address=address, object_id="analog-input,1"))
    assert value == pytest.approx(22.4, abs=0.001)
    rows = await client.read_multiple(address, [
        {"object_id":"analog-input,1","properties":["object-name","present-value"]},
        {"object_id":"device,100001","properties":["object-list[0]"]},
    ])
    assert len(rows) == 3
    assert not any(row["error"] for row in rows)
    assert rows[-1]["value"] == 6


async def test_priority_array_and_relinquish(peers):
    server, client, address = peers
    read = Read(address=address, object_id="analog-output,1")
    base = {"address":address,"object_id":"analog-output,1","confirm":"WRITE"}
    await client.write(Write(**base, value=25.0, priority=8))
    await client.write(Write(**base, value=19.0, priority=4))
    assert await client.read(read) == 19.0
    priorities = await client.read(Read(address=address, object_id="analog-output,1",
                                        property_id="priority-array", array_index=4))
    assert priorities is not None
    await client.write(Write(**base, value=None, priority=4))
    assert await client.read(read) == 25.0
    await client.write(Write(**base, value=None, priority=8))
    assert await client.read(read) == 21.0


async def test_write_multiple(peers):
    server, client, address = peers
    client.arm()
    writes = [
        Write(address=address, object_id="analog-output,1",value=24.0,priority=8,confirm="WRITE"),
        Write(address=address, object_id="binary-value,1",value="active",priority=8,confirm="WRITE"),
    ]
    result = await client.write_multiple(writes)
    assert result["acknowledged"]
    assert await client.read(Read(address=address, object_id="analog-output,1")) == 24.0
    assert await client.read(Read(address=address, object_id="binary-value,1")) == "active"


async def test_cov_notification_and_cancel(peers):
    server, client, address = peers
    sub = await client.subscribe(Subscription(address=address,object_id="analog-output,1",lifetime=30))
    assert sub["status"] == "active"
    client.arm()
    await client.write(Write(address=address,object_id="analog-output,1",value=23.0,priority=8,confirm="WRITE"))
    for _ in range(50):
        events = client.store.recent()
        if any(e["kind"] == "cov.notification" and e["data"]["value"] == 23.0 for e in events):
            break
        await asyncio.sleep(0.05)
    else:
        pytest.fail("No actual COV notification received")
    await client.unsubscribe(sub["id"])
    assert sub["id"] not in client._tasks


async def test_inbound_writes_follow_properties_not_an_application_gate(peers):
    server, client, address = peers
    server.app.accept_network_writes = False  # A retired setting cannot reintroduce the gate.
    await client.write(Write(address=address,object_id="analog-output,1",value=26.0,priority=8))
    assert await client.read(Read(address=address,object_id="analog-output,1")) == 26.0
    client.profile.network.allowed_networks = ["127.0.0.0/8"]
    with pytest.raises(WorkbenchError) as denied:
        await client.read(Read(address="8.8.8.8",object_id="device,1"))
    assert denied.value.code == "destination_denied"
    client.profile.network.allow_broadcast = False
    with pytest.raises(WorkbenchError) as disabled:
        await client.discover_devices(Discover())
    assert disabled.value.code == "broadcast_disabled"


async def test_unknown_property_is_error(peers):
    server, client, address = peers
    with pytest.raises(WorkbenchError):
        await client.read(Read(address=address,object_id="analog-input,999",property_id="present-value"))


async def test_rpm_partial_errors_remain_explicit(peers):
    server, client, address = peers
    rows = await client.read_multiple(address, [{
        "object_id":"binary-value,1", "properties":["present-value","units"]}])
    assert rows[0]["error"] is False
    assert rows[1]["error"] is True
    assert rows[1]["value"]["error-code"] == "unknown-property"


async def test_cov_indefinite_lifetime_and_explicit_cancellation(peers):
    _,client,address=peers
    subscription=await client.subscribe(Subscription(address=address,object_id="analog-output,1",lifetime=0))
    assert subscription["status"]=="active" and subscription["lifetime"]==0
    result=await client.unsubscribe(subscription["id"])
    assert result["status"]=="cancelled"


def test_cov_duration_uses_unsigned_range_not_application_window():
    from pydantic import ValidationError
    for lifetime in (0,1,29,3601,4294967295):
        assert Subscription(address="127.0.0.1",object_id="analog-output,1",lifetime=lifetime).lifetime==lifetime
    for lifetime in (-1,4294967296):
        with pytest.raises(ValidationError):
            Subscription(address="127.0.0.1",object_id="analog-output,1",lifetime=lifetime)
