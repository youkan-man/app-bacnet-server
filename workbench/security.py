"""Same-origin browser protection and bounded requests, not user authentication."""
import json
from urllib.parse import urlsplit

from starlette.responses import JSONResponse

MAX_BODY = 262_144


class BrowserBoundary:
    def __init__(self, app, allowed_hosts: tuple[str, ...], allowed_origins: tuple[str, ...]):
        self.app = app
        self.hosts = {host.strip("[]").lower() for host in allowed_hosts}
        self.origins = set(allowed_origins)

    async def __call__(self, scope, receive, send):
        if scope["type"] != "http":
            return await self.app(scope, receive, send)
        headers = {k.decode().lower(): v.decode("latin-1") for k, v in scope["headers"]}
        host = headers.get("host", "")
        try:
            hostname = urlsplit("http://" + host).hostname
        except ValueError:
            hostname = None

        async def reject(status, code, message):
            await JSONResponse({"error": {"code": code, "message": message}}, status_code=status)(scope, receive, send)

        if not hostname or any(c in host for c in "/\\@\t\r\n ") or ("*" not in self.hosts and hostname.lower() not in self.hosts):
            return await reject(400, "untrusted_host", "Host is not allowed")
        origin = headers.get("origin")
        expected_origin = scope.get("scheme", "http") + "://" + host
        if origin and origin not in self.origins | {expected_origin}:
            return await reject(403, "untrusted_origin", "Cross-origin access is not allowed")
        body_limit=25*1024*1024 if scope["path"]=="/api/backup/restore" else MAX_BODY
        mutation = scope["method"] in {"POST", "PUT", "PATCH", "DELETE"}
        if mutation and (headers.get("x-workbench-request") != "1" or
                         headers.get("sec-fetch-site") == "cross-site"):
            return await reject(403, "browser_boundary", "A same-origin Workbench request is required")
        if scope["method"] in {"POST", "PUT", "PATCH"} and headers.get("content-type", "").split(";")[0].strip() != "application/json":
            return await reject(415, "json_required", "Use application/json")
        if mutation:
            try:
                if int(headers.get("content-length", "0")) > body_limit:
                    return await reject(413, "body_limit", "Request body exceeds the endpoint limit")
            except ValueError:
                return await reject(400, "invalid_length", "Invalid Content-Length")
            body = bytearray()
            while True:
                event = await receive()
                if event["type"] == "http.disconnect":
                    return
                body.extend(event.get("body", b""))
                if len(body) > body_limit:
                    return await reject(413, "body_limit", "Request body exceeds the endpoint limit")
                if not event.get("more_body"):
                    break
            original_receive, delivered = receive, False
            async def replay():
                nonlocal delivered
                if not delivered:
                    delivered = True
                    return {"type": "http.request", "body": bytes(body), "more_body": False}
                return await original_receive()
            receive = replay

        async def secured_send(message):
            if message["type"] == "http.response.start":
                extra = [
                    (b"x-content-type-options", b"nosniff"),
                    (b"x-frame-options", b"DENY"),
                    (b"referrer-policy", b"no-referrer"),
                    (b"content-security-policy",
                     b"default-src 'self'; script-src 'self'; style-src 'self'; img-src 'self' data:; connect-src 'self'; object-src 'none'; base-uri 'none'; frame-ancestors 'none'"),
                    (b"cache-control", b"no-store"),
                ]
                message = {**message, "headers": list(message.get("headers", [])) + extra}
            await send(message)
        await self.app(scope, receive, secured_send)
