import pytest
from fastapi.testclient import TestClient
from workbench.api import create_app
from workbench.models import default_profile
from workbench.settings import Settings
from workbench.store import Store

HEADERS = {"X-Workbench-Request":"1"}


@pytest.fixture
def client():
    store = Store(":memory:", default_profile("server"))
    settings = Settings(allowed_hosts=("testserver","localhost","127.0.0.1"))
    with TestClient(create_app(settings, store)) as client:
        yield client
    store.close()


def test_health_and_explicit_readiness(client):
    assert client.get("/health").status_code == 200
    assert client.get("/ready").status_code == 503
    assert client.get("/api/status").json()["phase"] == "stopped"


def test_security_boundary(client):
    assert client.get("/api/profile", headers={"Host":"attacker.example"}).status_code == 400
    assert client.get("/api/profile", headers={"Origin":"https://evil.example"}).status_code == 403
    assert client.post("/api/runtime/start", json={}).status_code == 403
    assert client.post("/api/runtime/start", content="{}", headers=HEADERS).status_code == 415
    assert client.post("/api/profile/validate", content="x"*262145,
                       headers={**HEADERS,"Content-Type":"application/json"}).status_code == 413
    assert "script-src 'self'" in client.get("/health").headers["content-security-policy"]


def test_profile_revision(client):
    current = client.get("/api/profile").json()
    body = {"expected_revision":current["revision"],"profile":current["profile"],"confirm":"SAVE"}
    assert client.put("/api/profile", json=body, headers=HEADERS).status_code == 200
    assert client.put("/api/profile", json=body, headers=HEADERS).status_code == 409


def test_offline_read_never_fakes_success(client):
    r = client.post("/api/read", headers=HEADERS, json={
        "address":"127.0.0.1:47808","object_id":"analog-input,1"})
    assert r.status_code == 409
    assert r.json()["error"]["code"] == "not_running"


def test_catalog_no_false_conformance(client):
    c = client.get("/api/catalog").json()
    assert not c["baseline"]["full_conformance"]
    assert not c["baseline"]["btl_certified"]
    assert len(c["services"]) >= 40
    assert any(s["name"] == "DirectoryQueryRequest" for s in c["services"])
