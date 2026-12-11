"""Plateful-Backend (FastAPI)."""
import asyncio
import time
from contextlib import asynccontextmanager

from fastapi import FastAPI, Request
from fastapi.responses import FileResponse, JSONResponse
from fastapi.staticfiles import StaticFiles

from . import __version__, admin, auth, backup, calibration, config, current_version, db, dispatch, importer, live, onboarding, orders, printing, push, requirements_ok, samples, spools, stats, summary, timelapse, tokens, detect, troubleshoot, userprofiles, wishes
from .cameras import relay
from .engine import device, slicer
from .printers import api as printers_api
from .printers.manager import manager

UNSAFE_METHODS = {"POST", "PUT", "PATCH", "DELETE"}


@asynccontextmanager
async def lifespan(app: FastAPI):
    db.migrate()
    conn = db.connect()
    try:
        auth.bootstrap_admin(conn)
    finally:
        conn.close()
    scheduler = backup.Scheduler()
    if not app.state.testing:
        scheduler.start()
        await manager.start()
        dispatch.kick()   # orders that waited while the server was down
        cleaner = asyncio.create_task(printing.cleanup_loop())
        spool_sync = asyncio.create_task(spools.sync_loop())
        detector = asyncio.create_task(detect.loop())
        asyncio.create_task(asyncio.to_thread(printing.refresh_analyses))
    yield
    scheduler.stop()
    if not app.state.testing:
        cleaner.cancel()
        spool_sync.cancel()
        detector.cancel()
    await relay.stop()
    await manager.stop()


app = FastAPI(title="Plateful", version=__version__, lifespan=lifespan,
              docs_url="/api/docs", openapi_url="/api/openapi.json")
app.state.testing = False


LOCAL_HOSTS = ("127.0.0.1", "localhost", "[::1]")


@app.middleware("http")
async def csrf_and_cache(request: Request, call_next):
    # Local mode: only requests to 127.0.0.1/localhost. A foreign web page whose name points to 127.0.0.1
    # (DNS rebinding) sends its own host name along and so can't reach the API.
    if config.LOCAL_KEY and request.headers.get("host", "").rsplit(":", 1)[0] not in LOCAL_HOSTS:
        return JSONResponse({"detail": {"code": "host_not_allowed"}}, status_code=421)
    # Writing API calls only with our own header: a foreign form (cross-site) can't set it.
    # No browser sends access tokens (Bearer) on its own, so they don't need the header.
    if request.method in UNSAFE_METHODS and request.url.path.startswith("/api/"):
        bearer = request.headers.get("authorization", "").lower().startswith("bearer ")
        if not bearer and request.headers.get(config.CSRF_HEADER) != "1":
            return JSONResponse({"detail": {"code": "csrf_header_missing"}}, status_code=403)
    response = await call_next(request)
    if request.url.path.startswith("/api/"):
        response.headers.setdefault("Cache-Control", "no-store")
    return response


# Wish accounts (role requester, family mode) may only use these API paths: an allow list, so a new router is
# closed to them until it is added here. Everything else answers 403 requester_forbidden.
# Entries: (method or "*", path prefix); a prefix matches the path itself and everything below it.
REQUESTER_ALLOWED: tuple[tuple[str, str], ...] = (
    ("*", "/api/health"),
    ("*", "/api/auth"),
    ("*", "/api/me"),
    ("*", "/api/import"),
    ("*", "/api/samples"),
    ("*", "/api/push"),
    ("*", "/api/wishes"),
    ("GET", "/api/catalog/colors"),
    # own library (printing._get_file only hands out own files to non-admins); not /prints (history, printers)
    ("GET", "/api/files"),
    ("POST", "/api/files"),
    ("PATCH", "/api/files/"),
    ("DELETE", "/api/files/"),
)
REQUESTER_BLOCKED_BELOW = ("/prints", "/prefs", "/prefs/next")   # sub paths closed inside an allowed prefix


def requester_allowed(method: str, path: str) -> bool:
    if any(path.endswith(b) for b in REQUESTER_BLOCKED_BELOW):
        return False
    for m, prefix in REQUESTER_ALLOWED:
        if m not in ("*", method):
            continue
        if path == prefix.rstrip("/") or path.startswith(prefix.rstrip("/") + "/"):
            return True
    return False


@app.middleware("http")
async def requester_guard(request: Request, call_next):
    path = request.url.path
    if path.startswith("/api/") and not requester_allowed(request.method, path):
        conn = db.connect()
        try:
            u = auth.session_user(request, conn)
        finally:
            conn.close()
        if u and u["role"] == "requester":
            return JSONResponse({"detail": {"code": "requester_forbidden"}}, status_code=403)
    return await call_next(request)


# Start time of this process: an update script uses it to tell whether uvicorn really reloaded the code
# (/api/health reads the version fresh from the file on every request, so that says nothing)
STARTED = round(time.time(), 3)


@app.get("/api/health")
def health():
    return {"ok": True, "version": current_version(), "started": STARTED, "requirements_ok": requirements_ok(),
            "engine": slicer.engine_info()}


app.include_router(auth.router)
app.include_router(auth.me_router)
app.include_router(admin.router)
app.include_router(live.router)
# before printers_api: /printers/summary would otherwise hit /printers/{printer_id}
app.include_router(summary.router)
app.include_router(printers_api.router)
app.include_router(printing.router)
app.include_router(importer.router)
app.include_router(spools.router)
app.include_router(stats.router)
app.include_router(timelapse.router)
app.include_router(detect.router)
app.include_router(tokens.router)
app.include_router(push.router)
app.include_router(device.router)
app.include_router(userprofiles.router)
app.include_router(samples.router)
app.include_router(onboarding.router)
app.include_router(wishes.router)
app.include_router(wishes.catalog_router)
app.include_router(calibration.router)
app.include_router(orders.router)
app.include_router(troubleshoot.router)
manager.listeners.append(push.on_printer_change)


# --- Development only: serve the web app directly (in production the nginx container does this)
if config.STATIC_DIR and (config.STATIC_DIR / "index.html").exists():
    app.mount("/assets", StaticFiles(directory=config.STATIC_DIR / "assets"), name="assets")

    @app.get("/{path:path}", include_in_schema=False)
    def frontend(path: str):
        if path.startswith("api/"):
            return JSONResponse({"detail": "Not Found"}, status_code=404)
        candidate = (config.STATIC_DIR / path).resolve()
        if path and candidate.is_file() and config.STATIC_DIR.resolve() in candidate.parents:
            return FileResponse(candidate)
        return FileResponse(config.STATIC_DIR / "index.html")
