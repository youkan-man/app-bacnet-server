import pytest
from pydantic import ValidationError
from workbench.models import Profile, Point, Device, Network, Vendor, Write, Discover, bounded_json, default_profile


def test_defaults():
    server, client = default_profile("server"), default_profile("client")
    assert server.device.instance != client.device.instance
    assert server.network.address == client.network.address == "0.0.0.0:47808"
    assert len(server.objects) == 4
    assert "accept_network_writes" not in server.device.model_dump()
    assert not server.network.allow_broadcast
    assert client.network.allow_broadcast


@pytest.mark.parametrize("instance", [-1, 4194303, 9999999])
def test_instance_reserved(instance):
    with pytest.raises(ValidationError):
        Device(instance=instance)


@pytest.mark.parametrize("value", [float("nan"), float("inf"), {"x": float("-inf")}])
def test_nonfinite_rejected(value):
    with pytest.raises(ValueError):
        bounded_json(value)


def test_depth_limit():
    value = 0
    for _ in range(14):
        value = [value]
    with pytest.raises(ValueError):
        bounded_json(value)


@pytest.mark.parametrize("address", ["example.org", "http://127.0.0.1", "127.0.0.1:0", "127.0.0.1:65536", "127.0.0.1/33"])
def test_invalid_bindings(address):
    with pytest.raises(ValidationError):
        Network(address=address)


def test_profile_duplicate_and_unknown_fields():
    p = Point(identifier="analog-value,1", name="one")
    with pytest.raises(ValidationError):
        Profile(objects=[p,p])
    with pytest.raises(ValidationError):
        Profile(arbitrary_code="pass")


@pytest.mark.parametrize("identifier", ["device,1", "network-port,1", "analog-value,4194303", "../../etc,1", "analog-value,-1"])
def test_invalid_point(identifier):
    with pytest.raises(ValidationError):
        Point(identifier=identifier, name="invalid")


def test_reserved_priority_and_no_application_write_confirmation():
    data = {"address":"127.0.0.1","object_id":"analog-value,1","value":1.0}
    with pytest.raises(ValidationError):
        Write(**data, priority=6, confirm="WRITE")
    assert Write(**data).value == 1.0


def test_discovery_bounds():
    with pytest.raises(ValidationError):
        Discover(low=10)
    with pytest.raises(ValidationError):
        Discover(low=20, high=10)


def test_vendor_reserved_ranges():
    with pytest.raises(ValidationError):
        Vendor(vendor_id=999)
    with pytest.raises(ValidationError):
        Vendor(vendor_id=888, properties=[{"name":"x","identifier":511,"datatype":"real"}])
