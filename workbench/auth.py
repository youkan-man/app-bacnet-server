"""Local account authentication, bounded sessions, roles and request identity.

Account hashes are supplied by an operator-owned file, never by an HTTP/profile
endpoint. No default password is embedded or generated into an application image.
"""
from __future__ import annotations

import asyncio
import base64
import hashlib
import hmac
import ipaddress
import json
import re
import secrets
import time
from collections import OrderedDict, deque
from contextvars import ContextVar
from dataclasses import dataclass
from http.cookies import SimpleCookie
from pathlib import Path
from typing import Literal

from pydantic import BaseModel, ConfigDict, Field, field_validator
from starlette.responses import JSONResponse
from starlette.requests import Request

from .errors import WorkbenchError

Role = Literal["viewer", "operator", "admin"]
COOKIE = "workbench_session"
ROLE_LEVEL = {"viewer": 0, "operator": 1, "admin": 2}


@dataclass(frozen=True)
class Principal:
    username: str
    role: Role
    scope: str
    expires_at: float = 0.0


LOCAL = Principal("local", "admin", "local")
principal: ContextVar[Principal] = ContextVar("workbench_principal", default=LOCAL)


def password_hash(password: str, salt: bytes | None = None) -> str:
    if not 12 <= len(password) <= 256:
        raise ValueError("Password must be 12..256 characters")
    salt = salt or secrets.token_bytes(16)
    derived = hashlib.scrypt(password.encode(), salt=salt, n=16384, r=8, p=1, dklen=32)
    return "scrypt$16384$8$1$" + base64.b64encode(salt).decode() + "$" + base64.b64encode(derived).decode()


def valid_hash(value: str) -> str:
    parts = value.split("$")
    if len(parts) != 6 or parts[:4] != ["scrypt", "16384", "8", "1"]:
        raise ValueError("Expected a supported scrypt hash")
    try:
        if len(base64.b64decode(parts[4], validate=True)) != 16 or len(base64.b64decode(parts[5], validate=True)) != 32:
            raise ValueError("Invalid hash length")
    except Exception as exc:
        raise ValueError("Invalid password hash") from exc
    return value


def verify_password(password: str, encoded: str) -> bool:
    parts = encoded.split("$")
    derived = hashlib.scrypt(password.encode(), salt=base64.b64decode(parts[4]),
                             n=16384, r=8, p=1, dklen=32)
    return hmac.compare_digest(derived, base64.b64decode(parts[5]))


class Account(BaseModel):
    model_config = ConfigDict(extra="forbid")
    username: str = Field(pattern=r"^[A-Za-z0-9][A-Za-z0-9_.-]{0,63}$")
    role: Role
    password_hash: str
    disabled: bool = False

    _validate_hash = field_validator("password_hash")(valid_hash)


class AccountFile(BaseModel):
    model_config = ConfigDict(extra="forbid")
    version: Literal[1] = 1
    users: list[Account] = Field(min_length=1, max_length=128)


class Login(BaseModel):
    model_config = ConfigDict(extra="forbid")
    username: str = Field(min_length=1, max_length=64)
    password: str = Field(min_length=1, max_length=256)


class Auth:
    def __init__(self, settings):
        self.settings = settings
        self.enabled = settings.users_file is not None
        self.users: dict[str, Account] = {}
        self.sessions: OrderedDict[str, Principal] = OrderedDict()
        self.attempts: OrderedDict[str, deque] = OrderedDict()
        self.global_attempts: deque = deque()
        self._login_slots = asyncio.Semaphore(2)
        if self.enabled:
            path = Path(settings.users_file)
            if not path.is_file() or path.stat().st_size > 131072:
                raise ValueError("Account file is missing or exceeds 128 KiB")
            records = AccountFile.model_validate_json(path.read_text())
            self.users = {u.username: u for u in records.users}
            if len(self.users) != len(records.users):
                raise ValueError("Account usernames must be unique")
            if not any(u.role == "admin" and not u.disabled for u in records.users):
                raise ValueError("At least one active administrator is required")
        try:
            loopback = ipaddress.ip_address(settings.host).is_loopback
        except ValueError:
            loopback = settings.host == "localhost"
        if not loopback and not self.enabled:
            raise ValueError("A non-loopback HTTP bind requires WORKBENCH_USERS_FILE")
        if not loopback and not settings.secure_cookie:
            raise ValueError("Remote HTTP binds require secure cookies and an HTTPS reverse proxy")
        # Equal-cost password work for unknown/disabled usernames.
        self._dummy_hash = password_hash(secrets.token_urlsafe(32)) if self.enabled else ""

    def actor(self, cookie: str | None) -> Principal | None:
        if not self.enabled:
            return LOCAL
        if not cookie or len(cookie) > 4096:
            return None
        try:
            parsed = SimpleCookie(cookie)
            value = parsed[COOKIE].value
        except Exception:
            return None
        if not re.fullmatch(r"[A-Za-z0-9_-]{43}", value):
            return None
        digest = hashlib.sha256(value.encode()).hexdigest()
        actor = self.sessions.get(digest)
        if actor and actor.expires_at > time.time():
            return actor
        self.sessions.pop(digest, None)
        return None

    async def login(self, request: Login, peer: str) -> tuple[str, Principal]:
        if not self.enabled:
            raise WorkbenchError("auth_disabled", "Local mode does not require login", 409)
        now = time.monotonic()
        bucket = self.attempts.setdefault(peer, deque())
        self.attempts.move_to_end(peer)
        while len(self.attempts) > 1024:
            self.attempts.popitem(last=False)
        for history in (bucket, self.global_attempts):
            while history and history[0] < now - 60:
                history.popleft()
        if len(bucket) >= 5 or len(self.global_attempts) >= 60:
            raise WorkbenchError("login_rate_limited", "Too many login attempts; retry after 60 seconds", 429)
        bucket.append(now)
        self.global_attempts.append(now)
        account = self.users.get(request.username)
        encoded = account.password_hash if account and not account.disabled else self._dummy_hash
        async with self._login_slots:
            accepted = await asyncio.to_thread(verify_password, request.password, encoded)
        if not accepted or not account or account.disabled:
            raise WorkbenchError("invalid_credentials", "Invalid username or password", 401)
        # Never reuse a caller-provided identifier or authenticate a pre-login cookie.
        token = secrets.token_urlsafe(32)
        digest = hashlib.sha256(token.encode()).hexdigest()
        for key, value in list(self.sessions.items()):
            if value.expires_at <= time.time():
                self.sessions.pop(key, None)
        if len(self.sessions) >= 256:
            self.sessions.popitem(last=False)
        actor = Principal(account.username, account.role, digest,
                          time.time() + self.settings.session_seconds)
        self.sessions[digest] = actor
        return token, actor

    def logout(self, actor: Principal) -> None:
        self.sessions.pop(actor.scope, None)


def required_role(method: str, path: str) -> str:
    if path.startswith(("/api/certificates", "/api/backup")):
        return "admin"
    if method in {"GET", "HEAD"}:
        return "viewer"
    if path in {"/api/auth/login", "/api/auth/logout", "/api/discover", "/api/read",
                "/api/read-multiple", "/api/trend/read", "/api/files/read", "/api/alarms/read",
                "/api/schedule/read", "/api/calendar/read"}:
        return "viewer"
    if path.startswith(("/api/profile", "/api/backup/restore", "/api/objects", "/api/certificates")):
        return "admin"
    return "operator"


class Authentication:
    def __init__(self, app, auth: Auth):
        self.app, self.auth = app, auth

    async def __call__(self, scope, receive, send):
        if scope["type"] != "http":
            return await self.app(scope, receive, send)
        path, method = scope["path"], scope["method"]
        headers = {key.decode().lower(): value.decode("latin-1") for key, value in scope["headers"]}
        actor = self.auth.actor(headers.get("cookie"))
        public = path in {"/", "/health", "/api/auth/me", "/api/auth/login"} or path.startswith("/static/")
        if not actor and not public:
            return await JSONResponse({"error":{"code":"login_required","message":"Sign in to continue"}},
                                      status_code=401)(scope, receive, send)
        if actor and not public and ROLE_LEVEL[actor.role] < ROLE_LEVEL[required_role(method,path)]:
            return await JSONResponse({"error":{"code":"role_denied","message":"This operation requires a higher role"}},
                                      status_code=403)(scope, receive, send)
        scope["workbench_actor"] = actor
        reset = principal.set(actor or Principal("anonymous", "viewer", "anonymous"))
        try:
            await self.app(scope, receive, send)
        finally:
            principal.reset(reset)


def install_auth_routes(app, auth: Auth):
    from fastapi import Request

    @app.get("/api/auth/me")
    async def me(request: Request):
        actor = request.scope.get("workbench_actor")
        return {"enabled":auth.enabled,"authenticated":actor is not None,
                "user":actor.username if actor else None,"role":actor.role if actor else None,
                "expires_at":actor.expires_at if actor else None}

    @app.post("/api/auth/login")
    async def login(value: Login, request: Request):
        peer = request.client.host if request.client else "unknown"
        try:
            token, actor = await auth.login(value, peer)
        except WorkbenchError:
            request.app.state.store.event("auth.login_failed", {"peer":peer})
            raise
        request.app.state.store.event("auth.login", {"user":actor.username,"role":actor.role})
        response = JSONResponse({"authenticated":True,"user":actor.username,"role":actor.role,
                                 "expires_at":actor.expires_at})
        response.set_cookie(COOKIE, token, max_age=auth.settings.session_seconds,
                            secure=auth.settings.secure_cookie, httponly=True,
                            samesite="strict", path="/")
        return response

    @app.post("/api/auth/logout")
    async def logout(request: Request):
        actor = principal.get()
        auth.logout(actor)
        request.app.state.runtime.disarm()
        request.app.state.store.event("auth.logout", {"user":actor.username})
        response = JSONResponse({"authenticated":False})
        response.delete_cookie(COOKIE, path="/", secure=auth.settings.secure_cookie,
                               httponly=True, samesite="strict")
        return response
