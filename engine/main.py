from __future__ import annotations

import logging
import resource
import threading
from contextlib import asynccontextmanager
from ipaddress import ip_address

import uvicorn
from fastapi import FastAPI
from fastapi.responses import JSONResponse, PlainTextResponse
from fastapi.staticfiles import StaticFiles
from uvicorn.protocols.http.auto import AutoHTTPProtocol

from engine.api.routes import SETUP_LINK_INACTIVE, STUDIO_LINK_INACTIVE, router
from engine.camera import CameraService
from engine.capture_delivery import CaptureDelivery
from engine.config import ROOT_DIR, ConfigStore
from engine.kiosk_watchdog import KioskWatchdog
from engine.storage import Storage
from engine.templates import TemplateRegistry
from engine.upload_queue import UploadQueue

WEB_DIR = ROOT_DIR / "web"
# Eight 3 MB template images, base64-encoded, plus the layer JSON.
MAX_STUDIO_BODY_BYTES = 40 * 1024 * 1024
MAX_SETUP_BODY_BYTES = 16 * 1024
MAX_LAN_CONNECTIONS = 200


class NoCacheStaticFiles(StaticFiles):
    """Serve the kiosk UI with caching disabled.

    Everything is fetched over loopback (dev machine and the Pi itself both hit
    http://localhost:8080), so caching saves nothing — but a stale cached ES
    module silently runs OLD JavaScript after a code change/image update, which
    is a real footgun. Force the browser to revalidate every asset.
    """

    async def get_response(self, path, scope):
        response = await super().get_response(path, scope)
        response.headers["Cache-Control"] = "no-cache, no-store, must-revalidate"
        return response


@asynccontextmanager
async def lifespan(app: FastAPI):
    store = ConfigStore()
    app.state.config_store = store
    store.ensure()
    # Admin sessions intentionally live in memory: a reboot/restart always asks
    # for the operator PIN before exposing settings again.
    app.state.admin_tokens = set()
    app.state.template_pairings = {}
    app.state.setup_pairings = set()
    app.state.onboarding_lock = threading.Lock()
    storage = Storage()
    app.state.storage = storage
    app.state.templates = TemplateRegistry()
    app.state.camera = CameraService()
    app.state.upload_queue = UploadQueue(storage, store)
    app.state.capture_delivery = CaptureDelivery(
        storage,
        app.state.camera,
        app.state.templates,
        app.state.upload_queue,
    )
    # Restarts Chromium when the kiosk page stops heartbeating (appliance only;
    # armed via PICCIE_KIOSK_WATCHDOG=1 in the systemd unit).
    app.state.kiosk_watchdog = KioskWatchdog()
    app.state.capture_delivery.recover()
    app.state.upload_queue.check_cloud_health_async()
    yield
    app.state.upload_queue.close()
    # Checkpoint the WAL on a clean stop so the -wal file doesn't grow unbounded.
    try:
        with storage._connect() as conn:
            conn.execute("PRAGMA wal_checkpoint(TRUNCATE)")
    except Exception:
        pass
    app.state.camera.close()


app = FastAPI(title="Piccie Engine", lifespan=lifespan)


@app.get("/healthz", response_class=PlainTextResponse)
def healthz() -> str:
    return "ok"


def _local_client(host: str) -> bool:
    try:
        return ip_address(host).is_loopback
    except ValueError:
        return host == "testclient"


def lan_request_allowed(host: str, path: str) -> bool:
    if _local_client(host):
        return True
    exact = {
        "/healthz",
        "/studio.html",
        "/css/studio.css",
        "/js/studio.js",
        "/setup.html",
        "/css/setup.css",
        "/js/setup.js",
        "/assets/piccie-wordmark.svg",
    }
    prefixes = ("/fonts/", "/api/studio/", "/api/setup/")
    return path in exact or path.startswith(prefixes)


@app.middleware("http")
async def restrict_lan_surface(request, call_next):
    """Only token-protected phone tools are reachable from venue Wi-Fi."""
    host = request.client.host if request.client else ""
    path = request.url.path
    if not lan_request_allowed(host, path):
        return PlainTextResponse("Not found", status_code=404)
    if path.startswith("/api/studio/") and not _local_client(host):
        # FastAPI reads the whole body before a route can check the token, so
        # turn unpaired or oversized phone requests away here, body unread.
        pairings = getattr(request.app.state, "template_pairings", {})
        if request.headers.get("X-Studio-Token", "") not in pairings:
            return JSONResponse({"detail": STUDIO_LINK_INACTIVE}, status_code=401)
        length = request.headers.get("content-length", "")
        if request.method not in ("GET", "HEAD") and (
            not length.isdigit() or int(length) > MAX_STUDIO_BODY_BYTES
        ):
            return JSONResponse({"detail": "This template is too large to install."}, status_code=413)
    if path.startswith("/api/setup/") and not _local_client(host):
        if request.headers.get("X-Setup-Code", "") not in getattr(
            request.app.state, "setup_pairings", set()
        ):
            return JSONResponse({"detail": SETUP_LINK_INACTIVE}, status_code=401)
        length = request.headers.get("content-length", "")
        if request.method not in ("GET", "HEAD") and (
            not length.isdigit() or int(length) > MAX_SETUP_BODY_BYTES
        ):
            return JSONResponse({"detail": "This request is too large."}, status_code=413)
    return await call_next(request)


app.include_router(router)

if WEB_DIR.exists():
    app.mount("/", NoCacheStaticFiles(directory=str(WEB_DIR), html=True), name="web")


class LanLimitedProtocol(AutoHTTPProtocol):
    """Keep venue Wi-Fi from using up the engine's file handles.

    uvicorn never closes a connection that stays silent, and its own limit would
    turn the kiosk away too. Here a new Wi-Fi connection pushes out the oldest.
    """

    lan: dict[LanLimitedProtocol, None] = {}

    def connection_made(self, transport) -> None:
        super().connection_made(transport)
        if not _local_client(self.client[0] if self.client else ""):
            self.lan[self] = None
            if len(self.lan) > MAX_LAN_CONNECTIONS:
                oldest = next(iter(self.lan))
                del self.lan[oldest]
                oldest.transport.abort()

    def connection_lost(self, exc) -> None:
        self.lan.pop(self, None)
        super().connection_lost(exc)


def _failed_request(record: logging.LogRecord) -> bool:
    """Log only failed requests, and never the query: QR requests carry guest links."""
    client, method, path, version, status = record.args
    record.args = (client, method, path.partition("?")[0], version, status)
    return status >= 400


def run() -> None:
    logging.getLogger("uvicorn.access").addFilter(_failed_request)
    # A fast burst outruns the limit above, and picamera2 leaks a handle per failed open.
    hard = resource.getrlimit(resource.RLIMIT_NOFILE)[1]
    resource.setrlimit(resource.RLIMIT_NOFILE, (min(hard, 16384), hard))
    # LAN binding is needed for the paired phone Studio. Middleware above keeps
    # capture, event, configuration, and gallery APIs loopback-only.
    uvicorn.run(
        "engine.main:app",
        host="0.0.0.0",
        port=8080,
        reload=False,
        http=LanLimitedProtocol,
        # An open live preview never ends by itself and would block a restart.
        timeout_graceful_shutdown=5,
    )


if __name__ == "__main__":
    run()
