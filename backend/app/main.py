"""Plateful-Backend (FastAPI)."""

import asyncio
import sqlite3
import time
from contextlib import asynccontextmanager

from fastapi import FastAPI, Request
from fastapi.responses import FileResponse, JSONResponse
from fastapi.staticfiles import StaticFiles
from starlette.concurrency import run_in_threadpool
from starlette.datastructures import Headers, MutableHeaders
from starlette.types import ASGIApp, Message, Receive, Scope, Send

from . import (
    __version__,
    admin,
    auth,
    backup,
    calibration,
    config,
    current_version,
    db,
    detect,
    dispatch,
    firstlayer,
    importer,
    live,
    maintenance,
    net,
    onboarding,
    orders,
    printing,
    push,
    requirements_ok,
    samples,
    stats,
    summary,
    swapwatch,
    timelapse,
    tokens,
    troubleshoot,
    usage,  # noqa: F401 – registers the job_ended hook (filament usage per job)
    userprofiles,
    wishes,
)
from .cameras import relay
from .engine import device, slicer
from .printers import api as printers_api
from .printers.manager import manager

UNSAFE_METHODS = {"POST", "PUT", "PATCH", "DELETE"}


@asynccontextmanager
async def lifespan(app: FastAPI):
    db.migrate()
    wishes.forget_seen()  # job ids of another database (tests, restored backup) mean other jobs
    conn = db.connect()
    try:
        auth.bootstrap_admin(conn)
    finally:
        conn.close()
    scheduler = backup.Scheduler()
    if not app.state.testing:
        scheduler.start()
        await manager.start()
        await printing.jobs.fail_interrupted()  # before the queue: their printers are free again
        dispatch.kick()  # orders that waited while the server was down
        cleaner = asyncio.create_task(printing.cleanup_loop())
        detector = asyncio.create_task(detect.loop())
        asyncio.create_task(asyncio.to_thread(printing.refresh_analyses))
    yield
    scheduler.stop()
    if not app.state.testing:
        cleaner.cancel()
        detector.cancel()
    await relay.stop()
    await manager.stop()
    await net.close()


app = FastAPI(
    title="Plateful", version=__version__, lifespan=lifespan, docs_url="/api/docs", openapi_url="/api/openapi.json"
)
app.state.testing = False


LOCAL_HOSTS = ("127.0.0.1", "localhost", "[::1]")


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
REQUESTER_BLOCKED_BELOW = ("/prints", "/prefs", "/prefs/next")  # sub paths closed inside an allowed prefix


def requester_allowed(method: str, path: str) -> bool:
    if any(path.endswith(b) for b in REQUESTER_BLOCKED_BELOW):
        return False
    for m, prefix in REQUESTER_ALLOWED:
        if m not in ("*", method):
            continue
        if path == prefix.rstrip("/") or path.startswith(prefix.rstrip("/") + "/"):
            return True
    return False


def _lookup_user(scope: Scope) -> tuple[dict | None, sqlite3.Connection]:
    conn = db.connect()
    try:
        return auth.session_user(Request(scope), conn), conn
    except BaseException:
        conn.close()
        raise


class Gate:
    """All request checks in one plain ASGI middleware (instead of @app.middleware, which pipes every response,
    camera streams and timelapses included, through an extra task and queue):

    - local mode: only requests to 127.0.0.1/localhost. A foreign web page whose name points to 127.0.0.1
      (DNS rebinding) sends its own host name along and so can't reach the API.
    - writing API calls only with our own header: a foreign form (cross-site) can't set it. No browser sends
      access tokens (Bearer) on its own, so they don't need the header.
    - wish accounts only on REQUESTER_ALLOWED. The session is looked up once: the result goes to
      request.state.user (auth.current_user uses it) and the connection to the request's get_db.
    - API answers get Cache-Control: no-store.
    WebSockets and lifespan pass through untouched (/ws checks its session itself)."""

    def __init__(self, app: ASGIApp) -> None:
        self.app = app

    async def __call__(self, scope: Scope, receive: Receive, send: Send) -> None:
        if scope["type"] != "http":
            await self.app(scope, receive, send)
            return
        path, method = scope["path"], scope["method"]
        api = path.startswith("/api/")
        conn = None
        if api and not requester_allowed(method, path):
            user, conn = await run_in_threadpool(_lookup_user, scope)
            if user and user["role"] == "requester":
                conn.close()
                await _deny(scope, receive, send, 403, "requester_forbidden")
                return
            scope.setdefault("state", {})["user"] = user
            scope[db.SCOPE_CONN] = conn
        try:
            headers = Headers(scope=scope)
            if config.LOCAL_KEY and headers.get("host", "").rsplit(":", 1)[0] not in LOCAL_HOSTS:
                await _deny(scope, receive, send, 421, "host_not_allowed")
                return
            if api and method in UNSAFE_METHODS:
                bearer = headers.get("authorization", "").lower().startswith("bearer ")
                if not bearer and headers.get(config.CSRF_HEADER) != "1":
                    await _deny(scope, receive, send, 403, "csrf_header_missing")
                    return
            if not api:
                await self.app(scope, receive, send)
                return

            async def send_api(message: Message) -> None:
                if message["type"] == "http.response.start":
                    # not taken over by get_db (endpoint without a connection): no need to keep it open while
                    # the body is sent
                    left = scope.pop(db.SCOPE_CONN, None)
                    if left is not None:
                        left.close()
                    MutableHeaders(scope=message).setdefault("cache-control", "no-store")
                await send(message)

            await self.app(scope, receive, send_api)
        finally:
            left = scope.pop(db.SCOPE_CONN, None)
            if left is not None:
                left.close()


async def _deny(scope: Scope, receive: Receive, send: Send, status: int, code: str) -> None:
    await JSONResponse({"detail": {"code": code}}, status_code=status, headers={"Cache-Control": "no-store"})(
        scope, receive, send
    )


app.add_middleware(Gate)


# Start time of this process: an update script uses it to tell whether uvicorn really reloaded the code
# (/api/health reads the version fresh from the file on every request, so that says nothing)
STARTED = round(time.time(), 3)


@app.get("/api/health")
def health():
    return {
        "ok": True,
        "version": current_version(),
        "started": STARTED,
        "requirements_ok": requirements_ok(),
        "engine": slicer.engine_info(),
    }


app.include_router(auth.router)
app.include_router(auth.me_router)
app.include_router(admin.router)
app.include_router(live.router)
# before printers_api: /printers/summary would otherwise hit /printers/{printer_id}
app.include_router(summary.router)
app.include_router(printers_api.router)
app.include_router(printing.router)
app.include_router(importer.router)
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
app.include_router(maintenance.router)
app.include_router(firstlayer.router)
app.include_router(swapwatch.router)
from .learn import router as learn_router  # noqa: E402

app.include_router(learn_router)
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
