"""HTTP presentation/composition; protocol mechanics remain in Runtime."""
from __future__ import annotations

import asyncio
import json
import os
from contextlib import asynccontextmanager
from pathlib import Path
from typing import Literal

from fastapi import FastAPI, Query, Request
from fastapi.responses import FileResponse, JSONResponse, Response, StreamingResponse
from fastapi.staticfiles import StaticFiles
from pydantic import Field

from . import __version__
from .catalog import catalog
from .errors import WorkbenchError
from .models import Model, Profile, Read, Write, Discover, Subscription, ServiceRequest, default_profile, Network
from .protocol import Runtime
from .security import BrowserBoundary
from .settings import Settings
from .store import Store


class ProfileUpdate(Model):
    expected_revision: int = Field(ge=1)
    profile: Profile
    confirm: Literal["SAVE"]


class StopRequest(Model):
    confirm: Literal["STOP"]


class ArmRequest(Model):
    confirm: Literal["ENABLE WRITES"]
    seconds: int = Field(default=600, ge=30, le=900)


class MultipleRead(Model):
    address: str = Field(min_length=1, max_length=128)
    references: list[dict] = Field(min_length=1, max_length=64)


class MultipleWrite(Model):
    writes: list[Write] = Field(min_length=1, max_length=64)


def initial_profile(settings: Settings) -> Profile:
    source = os.getenv("WORKBENCH_PROFILE")
    if source:
        path = Path(source)
        if path.stat().st_size > 262144:
            raise ValueError("Initial profile exceeds 256 KiB")
        if path.suffix.lower() in {".yaml", ".yml"}:
            import yaml
            return Profile.model_validate(yaml.safe_load(path.read_text()))
        return Profile.model_validate_json(path.read_text())
    profile = default_profile(settings.role)
    address = os.getenv("BACNET_ADDRESS")
    if address:
        profile.network = Network.model_validate({**profile.network.model_dump(), "address": address})
    instance = os.getenv("BACNET_DEVICE_INSTANCE")
    if instance:
        profile.device.instance = int(instance)
    return Profile.model_validate(profile.model_dump())


def create_app(settings: Settings | None = None, store: Store | None = None) -> FastAPI:
    settings = settings or Settings.from_env()
    owns_store = store is None

    @asynccontextmanager
    async def lifespan(app):
        database = store or Store(settings.state_dir / "workbench.sqlite3", initial_profile(settings))
        runtime = Runtime(database, settings.role)
        app.state.store, app.state.runtime = database, runtime
        app.state.streams = 0
        if settings.autostart:
            try:
                await runtime.start()
            except WorkbenchError:
                pass  # UI remains available; /ready explicitly returns 503.
        try:
            yield
        finally:
            await runtime.stop()
            if owns_store:
                database.close()

    app = FastAPI(title="BACnet Workbench", version=__version__, lifespan=lifespan,
                  docs_url=None, redoc_url=None)
    app.add_middleware(BrowserBoundary, allowed_hosts=settings.allowed_hosts,
                       allowed_origins=settings.allowed_origins)

    @app.exception_handler(WorkbenchError)
    async def domain_error(request, exc: WorkbenchError):
        return JSONResponse({"error": exc.document()}, status_code=exc.status)

    @app.get("/health")
    async def health():
        return {"status": "ok", "role": settings.role, "version": __version__}

    @app.get("/ready")
    async def ready(request: Request):
        result = request.app.state.runtime.status()
        return JSONResponse(result, status_code=200 if result["phase"] == "running" else 503)

    @app.get("/api/status")
    async def status(request: Request):
        return {**request.app.state.runtime.status(), "version": __version__}

    @app.get("/api/profile")
    async def profile(request: Request):
        revision, value = request.app.state.store.profile()
        return {"revision": revision, "profile": value.model_dump()}

    @app.get("/api/profile/export")
    async def export_profile(request: Request):
        _, value = request.app.state.store.profile()
        return Response(value.model_dump_json(indent=2), media_type="application/json",
                        headers={"Content-Disposition": 'attachment; filename="bacnet-profile.json"'})

    @app.post("/api/profile/validate")
    async def validate_profile(value: Profile):
        return {"schema_valid": True, "runtime_validation": "performed_on_start",
                "objects": len(value.objects), "vendors": len(value.vendors)}

    @app.put("/api/profile")
    async def save_profile(value: ProfileUpdate, request: Request):
        revision = await request.app.state.runtime.save(value.profile, value.expected_revision)
        return {"revision": revision, "profile": value.profile.model_dump()}

    @app.post("/api/runtime/start")
    async def start(request: Request):
        return await request.app.state.runtime.start()

    @app.post("/api/runtime/stop")
    async def stop(value: StopRequest, request: Request):
        return await request.app.state.runtime.stop()

    @app.post("/api/write-arm")
    async def arm(value: ArmRequest, request: Request):
        return request.app.state.runtime.arm(value.seconds)

    @app.delete("/api/write-arm")
    async def disarm(request: Request):
        return request.app.state.runtime.disarm()

    @app.get("/api/devices")
    async def devices(request: Request):
        return {"items": list(request.app.state.runtime.devices.values())}

    @app.post("/api/discover")
    async def discover(value: Discover, request: Request):
        return {"items": await request.app.state.runtime.discover_devices(value)}

    @app.post("/api/read")
    async def read(value: Read, request: Request):
        return {"value": await request.app.state.runtime.read(value)}

    @app.post("/api/read-multiple")
    async def read_multiple(value: MultipleRead, request: Request):
        return {"items": await request.app.state.runtime.read_multiple(value.address, value.references)}

    @app.post("/api/write")
    async def write(value: Write, request: Request):
        return await request.app.state.runtime.write(value)

    @app.post("/api/write-multiple")
    async def write_multiple(value: MultipleWrite, request: Request):
        return await request.app.state.runtime.write_multiple(value.writes)

    @app.post("/api/services/send")
    async def service(value: ServiceRequest, request: Request):
        return {"result": await request.app.state.runtime.service(value)}

    @app.get("/api/local-objects")
    async def local_objects(request: Request):
        return {"items": request.app.state.runtime.local_objects()}

    @app.get("/api/subscriptions")
    async def subscriptions(request: Request):
        return {"items": list(request.app.state.runtime.subscriptions.values())}

    @app.post("/api/subscriptions")
    async def subscribe(value: Subscription, request: Request):
        return await request.app.state.runtime.subscribe(value)

    @app.delete("/api/subscriptions/{subscription_id}")
    async def unsubscribe(subscription_id: str, request: Request):
        return await request.app.state.runtime.unsubscribe(subscription_id)

    @app.get("/api/catalog")
    async def get_catalog():
        return catalog()

    @app.get("/api/events")
    async def events(request: Request, after: int | None = Query(None, ge=0),
                     limit: int = Query(200, ge=1, le=1000)):
        database = request.app.state.store
        items = database.recent(limit) if after is None else database.events(after, limit)
        return {"items": items, "cursor": items[-1]["id"] if items else after or 0}

    @app.get("/api/events/stream")
    async def event_stream(request: Request, after: int = Query(0, ge=0)):
        if request.app.state.streams >= 16:
            raise WorkbenchError("stream_limit", "Too many event streams", 429)
        last_id = request.headers.get("last-event-id")
        if last_id:
            try:
                after = max(after, int(last_id))
            except ValueError:
                raise WorkbenchError("invalid_cursor", "Invalid Last-Event-ID", 422)
        request.app.state.streams += 1
        async def stream():
            cursor = after
            try:
                while not await request.is_disconnected():
                    items = request.app.state.store.events(cursor, 200)
                    for event in items:
                        cursor = event["id"]
                        yield "id: " + str(cursor) + "\ndata: " + json.dumps(event, ensure_ascii=False) + "\n\n"
                    if not items:
                        yield ": keepalive\n\n"
                    await asyncio.sleep(1)
            finally:
                request.app.state.streams -= 1
        return StreamingResponse(stream(), media_type="text/event-stream",
                                 headers={"X-Accel-Buffering": "no"})

    static = Path(__file__).parent / "static"
    if static.exists():
        app.mount("/static", StaticFiles(directory=static), name="static")

        @app.get("/", include_in_schema=False)
        async def index():
            return FileResponse(static / "index.html")

    return app
