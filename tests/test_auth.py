import json
import time
import pytest
from fastapi.testclient import TestClient
from workbench.api import create_app
from workbench.auth import Auth, Login, Principal, principal, password_hash, verify_password, COOKIE
from workbench.models import default_profile
from workbench.settings import Settings
from workbench.store import Store
from workbench.protocol import Runtime
from workbench.errors import WorkbenchError

H = {"X-Workbench-Request":"1"}
PASSWORD = "Testing-password-only-42"


@pytest.fixture
def account_settings(tmp_path):
    path = tmp_path/"accounts.json"
    encoded = password_hash(PASSWORD)
    path.write_text(json.dumps({"version":1,"users":[
        {"username":role,"role":role,"password_hash":encoded} for role in ["admin","operator","viewer"]
    ]}))
    return Settings(users_file=path,allowed_hosts=("testserver",),session_seconds=300)


@pytest.fixture
def authenticated_app(account_settings):
    store = Store(":memory:",default_profile("client"))
    with TestClient(create_app(account_settings, store)) as client:
        yield client
    store.close()


def login(client, role):
    return client.post("/api/auth/login",headers=H,json={"username":role,"password":PASSWORD})


def test_hash_salted_and_verified():
    one, two = password_hash(PASSWORD), password_hash(PASSWORD)
    assert one != two
    assert verify_password(PASSWORD, one)
    assert not verify_password("wrong-password", one)
    with pytest.raises(ValueError):
        password_hash("short")


def test_login_cookie_logout(authenticated_app):
    c = authenticated_app
    assert c.get("/").status_code == 200
    assert c.get("/health").status_code == 200
    assert c.get("/api/profile").status_code == 401
    assert c.get("/api/auth/me").json()["authenticated"] is False
    response = login(c,"admin")
    assert response.status_code == 200, response.text
    cookie = response.headers["set-cookie"]
    assert "HttpOnly" in cookie and "SameSite=strict" in cookie and "Max-Age=300" in cookie
    assert c.get("/api/profile").status_code == 200
    assert c.get("/api/auth/me").json()["role"] == "admin"
    token = c.cookies.get(COOKIE)
    assert c.post("/api/auth/logout",headers=H,json={}).status_code == 200
    c.cookies.set(COOKIE, token)
    assert c.get("/api/profile").status_code == 401


@pytest.mark.parametrize("role,expected",[("admin",200),("operator",403),("viewer",403)])
def test_profile_roles(authenticated_app,role,expected):
    c = authenticated_app
    assert login(c,role).status_code == 200
    current = c.get("/api/profile").json()
    response = c.put("/api/profile",headers=H,json={
        "profile":current["profile"],"expected_revision":current["revision"],"confirm":"SAVE"})
    assert response.status_code == expected
    if expected != 200:
        assert c.get("/api/profile").json()["revision"] == 1


def test_viewer_cannot_arm_or_send_generic_service(authenticated_app):
    c=authenticated_app
    login(c,"viewer")
    assert c.post("/api/write-arm",headers=H,json={"confirm":"ENABLE WRITES"}).status_code == 403
    assert c.post("/api/services/send",headers=H,json={}).status_code == 403
    # Read operations pass authorization; stopped runtime is a domain conflict.
    assert c.post("/api/read",headers=H,json={"address":"127.0.0.1","object_id":"device,1"}).status_code == 409


def test_login_rate_and_nondisclosure(authenticated_app):
    c=authenticated_app
    for _ in range(5):
        response=c.post("/api/auth/login",headers=H,json={"username":"unknown","password":"bad"})
        assert response.status_code == 401
        assert "unknown" not in response.text
    assert login(c,"admin").status_code == 429


async def test_sessions_expire_and_do_not_share_arm(account_settings):
    auth=Auth(account_settings)
    first, actor1=await auth.login(Login(username="operator",password=PASSWORD),"one")
    second, actor2=await auth.login(Login(username="operator",password=PASSWORD),"two")
    assert first != second and actor1.scope != actor2.scope
    store=Store(":memory:",default_profile("client"))
    runtime=Runtime(store,"client")
    reset=principal.set(actor1)
    try:
        runtime.armed_until=time.monotonic()+30
        assert runtime.write_armed
        principal.set(actor2)
        assert not runtime.write_armed
        principal.set(actor1)
        assert runtime.write_armed
        auth.sessions[actor1.scope]=Principal(actor1.username,actor1.role,actor1.scope,time.time()-1)
        assert auth.actor(COOKIE+"="+first) is None
        assert auth.actor(COOKIE+"="+second) == actor2
    finally:
        principal.reset(reset)
        store.close()


def test_remote_bind_fails_closed(account_settings):
    from dataclasses import replace
    with pytest.raises(ValueError,match="non-loopback"):
        Auth(Settings(host="0.0.0.0"))
    with pytest.raises(ValueError,match="secure cookies"):
        Auth(replace(account_settings,host="0.0.0.0"))
    Auth(replace(account_settings,host="0.0.0.0",secure_cookie=True))


def test_audit_has_actor_without_session_token(authenticated_app):
    c=authenticated_app
    login(c,"admin")
    token=c.cookies.get(COOKIE)
    current=c.get("/api/profile").json()
    c.put("/api/profile",headers=H,json={"profile":current["profile"],"expected_revision":1,"confirm":"SAVE"})
    events=c.get("/api/events").json()["items"]
    save=next(e for e in events if e["kind"]=="profile.saved")
    assert save["data"]["actor"]=={"user":"admin","role":"admin"}
    assert PASSWORD not in json.dumps(events) and token not in json.dumps(events)
