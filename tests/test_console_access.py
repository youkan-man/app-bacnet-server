"""No account/role layer remains; protocol and input safeguards are independent."""
from dataclasses import fields
import importlib.util
import json
from pathlib import Path
import socket
import time

import pytest
from fastapi.testclient import TestClient
from cryptography import x509
from cryptography.hazmat.primitives import serialization

from workbench.api import create_app
from workbench.models import default_profile, Profile
from workbench.protocol import Runtime
from workbench.settings import Settings
from workbench.store import Store

H = {"X-Workbench-Request": "1"}


def free_udp():
    with socket.socket(socket.AF_INET, socket.SOCK_DGRAM) as sock:
        sock.bind(("127.0.0.1", 0))
        return sock.getsockname()[1]


@pytest.fixture
def console(tmp_path):
    profile = default_profile("server")
    profile.network.address = f"127.0.0.1:{free_udp()}"
    store = Store(":memory:", profile)
    settings = Settings(host="0.0.0.0", allowed_hosts=("testserver",),
                        sc_credentials_dir=tmp_path / "sc")
    with TestClient(create_app(settings, store)) as client:
        yield client, store
    store.close()


@pytest.mark.parametrize("path", [
    "/api/status", "/api/profile", "/api/profile/export", "/api/catalog",
    "/api/devices", "/api/subscriptions", "/api/events", "/api/audit/verify",
    "/api/backup/export", "/api/certificates", "/openapi.json",
])
def test_all_read_surfaces_work_without_credentials(console, path):
    client, _ = console
    response = client.get(path)
    assert response.status_code == 200, response.text
    assert "set-cookie" not in response.headers
    assert "www-authenticate" not in response.headers
    assert not client.cookies


@pytest.mark.parametrize("method,path", [
    ("GET", "/api/auth/me"), ("POST", "/api/auth/login"), ("POST", "/api/auth/logout"),
])
def test_login_routes_are_deleted_not_disabled(console, method, path):
    client, _ = console
    response = client.request(method, path, headers=H, **({"json": {}} if method == "POST" else {}))
    assert response.status_code == 404
    assert "set-cookie" not in response.headers
    assert not any(route.path.startswith("/api/auth") for route in client.app.routes)


def test_removed_modules_cli_and_browser_gates(console):
    client, _ = console
    for module in ("workbench.auth", "workbench.accounts"):
        assert importlib.util.find_spec(module) is None
    for path in ("compose.auth.yaml", "scripts/account.py"):
        assert not Path(path).exists()
    assert "bacnet-account" not in Path("pyproject.toml").read_text()
    names = {field.name for field in fields(Settings)}
    assert not {"users_file", "secure_cookie", "session_seconds"} & names
    for asset in ("/", "/static/app.js", "/static/operations.js", "/static/app.css"):
        response = client.get(asset)
        assert response.status_code == 200
        for marker in ("loginScreen", "loginForm", "loginPassword", "logoutButton", "requireLogin",
                       "state.identity", "/api/auth/", "data-role", ".login-panel", ".identity"):
            assert marker not in response.text, (asset, marker)
    schema = client.get("/openapi.json").json()
    assert not schema.get("components", {}).get("securitySchemes")
    assert all(not op.get("security") for path in schema["paths"].values()
               for op in path.values() if isinstance(op, dict))


@pytest.mark.parametrize("host", ["0.0.0.0", "::", "192.0.2.5"])
def test_non_loopback_and_stale_account_settings_cannot_restore_auth(monkeypatch, tmp_path, host):
    # Deliberately invalid legacy settings would have prevented startup before.
    users = tmp_path / "users.json"
    users.write_text("not JSON; must not be read")
    monkeypatch.setenv("WORKBENCH_USERS_FILE", str(users))
    monkeypatch.setenv("WORKBENCH_SECURE_COOKIE", "false")
    monkeypatch.setenv("WORKBENCH_SESSION_SECONDS", "not-a-number")
    monkeypatch.setenv("WORKBENCH_HOST", host)
    monkeypatch.setenv("WORKBENCH_ALLOWED_HOSTS", "testserver")
    store = Store(":memory:", default_profile("client"))
    try:
        with TestClient(create_app(Settings.from_env("client"), store)) as client:
            headers = {"Cookie": "workbench_session=expired", "Authorization": "Bearer obsolete"}
            response = client.get("/api/profile", headers=headers)
            assert response.status_code == 200
            profile = response.json()
            saved = client.put("/api/profile", headers={**headers, **H}, json={
                "profile": profile["profile"], "expected_revision": profile["revision"], "confirm": "SAVE"})
            assert saved.status_code == 200
            assert "set-cookie" not in saved.headers
            assert users.read_text() == "not JSON; must not be read"
    finally:
        store.close()


def test_profile_backup_and_restore_have_no_user_permission_gate(console):
    client, store = console
    before = client.get("/api/profile").json()
    doc = before["profile"]
    doc["device"]["name"] = "Shared console configuration"
    saved = client.put("/api/profile", headers=H, json={
        "profile": doc, "expected_revision": before["revision"], "confirm": "SAVE"})
    assert saved.status_code == 200, saved.text
    backup = client.get("/api/backup/export").json()
    restored = client.post("/api/backup/restore", headers=H, json={
        "snapshot": backup, "expected_revision": saved.json()["revision"], "confirm": "RESTORE"})
    assert restored.status_code == 200, restored.text
    assert restored.json()["restored"]
    for event in store.events():
        assert "actor" not in event["data"]
        assert not event["kind"].startswith("auth.")
    assert store.audit.verify()["valid"]


def test_certificate_csr_and_activation_need_no_login(console):
    from test_secure_connect import ca, leaf  # Test-only PKI, never persistent credentials.
    client, store = console
    value = client.get("/api/profile").json()
    profile = value["profile"]
    profile["network"].update(transport="sc", address="0x020000000001", secure_connect={
        "device_uuid": "2f786bf6-c173-4ed8-a8a2-e288296f9789", "primary_hub": "wss://127.0.0.1:47811"})
    saved = client.put("/api/profile", headers=H, json={
        "profile": profile, "expected_revision": value["revision"], "confirm": "SAVE"})
    assert saved.status_code == 200, saved.text
    response = client.post("/api/certificates/csr", headers=H, json={})
    assert response.status_code == 200, response.text
    payload = response.json()
    # The CSR is public; the HTTP layer must not return private key material.
    assert "PRIVATE KEY" not in response.text
    pem = next(v for v in payload.values() if isinstance(v, str) and "BEGIN CERTIFICATE REQUEST" in v)
    csr = x509.load_pem_x509_csr(pem.encode())
    issuer = ca()
    # Use the CSR public key without reading the application's private key.
    class CSRKey:
        def public_key(self):
            return csr.public_key()
    certificate = leaf(CSRKey(), issuer)
    installed = client.post("/api/certificates/activate", headers=H, json={
        "certificate_pem": certificate.public_bytes(serialization.Encoding.PEM).decode(),
        "issuers_pem": issuer[1].public_bytes(serialization.Encoding.PEM).decode(),
        "confirm": "ACTIVATE",
    })
    assert installed.status_code == 200, installed.text
    assert "PRIVATE KEY" not in installed.text
    assert not client.cookies


def test_write_arm_is_shared_and_resets_on_stop(console):
    first, store = console
    assert first.post("/api/runtime/start", headers=H, json={}).status_code == 200
    second = TestClient(first.app)  # Share runtime, not the lifecycle or cookies.
    try:
        assert not first.cookies and not second.cookies
        assert not second.get("/api/status").json()["write_armed"]
        armed = first.post("/api/write-arm", headers=H, json={"confirm": "ENABLE WRITES", "seconds": 30})
        assert armed.status_code == 200
        assert second.get("/api/status").json()["write_armed"]
        assert second.delete("/api/write-arm", headers=H).status_code == 200
        assert not first.get("/api/status").json()["write_armed"]
        second.post("/api/write-arm", headers=H, json={"confirm": "ENABLE WRITES", "seconds": 30})
        assert first.get("/api/status").json()["write_armed"]
        first.app.state.runtime.armed_until = time.monotonic() - 1
        assert not second.get("/api/status").json()["write_armed"]
        first.post("/api/write-arm", headers=H, json={"confirm": "ENABLE WRITES", "seconds": 30})
        assert second.post("/api/runtime/stop", headers=H, json={"confirm": "STOP"}).status_code == 200
        assert not first.get("/api/status").json()["write_armed"]
        assert first.post("/api/runtime/start", headers=H, json={}).status_code == 200
        assert not second.get("/api/status").json()["write_armed"]
    finally:
        second.close()


def test_existing_actor_history_is_not_rewritten(tmp_path):
    path = tmp_path / "history.db"
    store = Store(path, default_profile("client"))
    historical = {"revision": 1, "actor": {"user": "previous-user", "role": "admin"}}
    store.event("legacy.profile.saved", historical)
    original = store.db.execute("SELECT document FROM events WHERE id=1").fetchone()[0]
    store.close()
    store = Store(path, default_profile("client"))
    try:
        store.event("profile.saved", {"revision": 2})
        assert store.db.execute("SELECT document FROM events WHERE id=1").fetchone()[0] == original
        assert store.events()[1]["data"] == {"revision": 2}
        assert store.audit.verify()["valid"]
    finally:
        store.close()


def test_input_and_origin_safety_are_still_enforced(console):
    client, _ = console
    assert client.get("/api/profile", headers={"Host": "evil.invalid"}).status_code == 400
    assert client.post("/api/runtime/start", json={}).status_code == 403  # Missing same-origin marker.
    assert client.post("/api/runtime/start", headers={**H, "Origin": "https://evil.invalid"}, json={}).status_code == 403
    assert client.post("/api/profile/validate", headers=H, json={"not_a_setting": 1}).status_code == 422
    assert client.post("/api/write-arm", headers=H, json={}).status_code == 422
