"""Plateful-Backend (FastAPI)."""
import asyncio
import time
from contextlib import asynccontextmanager

from fastapi import FastAPI, Request
from fastapi.responses import FileResponse, JSONResponse
from fastapi.staticfiles import StaticFiles

from . import __version__, admin, auth, backup, config, current_version, db, importer, live, printing, push, requirements_ok, spools, stats, timelapse, tokens, detect, userprofiles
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
    # Lokaler Modus: nur Anfragen an 127.0.0.1/localhost. Eine fremde Webseite, deren Name auf 127.0.0.1 zeigt
    # (DNS-Rebinding), schickt ihren eigenen Host-Namen mit und kommt so nicht an die API.
    if config.LOCAL_KEY and request.headers.get("host", "").rsplit(":", 1)[0] not in LOCAL_HOSTS:
        return JSONResponse({"detail": {"code": "host_not_allowed"}}, status_code=421)
    # Schreibende API-Aufrufe nur mit eigenem Header: ein fremdes Formular (Cross-Site) kann ihn nicht setzen.
    # Zugangsschlüssel (Bearer) schickt kein Browser von selbst mit, die brauchen den Header nicht.
    if request.method in UNSAFE_METHODS and request.url.path.startswith("/api/"):
        bearer = request.headers.get("authorization", "").lower().startswith("bearer ")
        if not bearer and request.headers.get(config.CSRF_HEADER) != "1":
            return JSONResponse({"detail": {"code": "csrf_header_missing"}}, status_code=403)
    response = await call_next(request)
    if request.url.path.startswith("/api/"):
        response.headers.setdefault("Cache-Control", "no-store")
    return response


# Startzeit dieses Prozesses: ein Update-Skript erkennt daran, ob uvicorn den Code wirklich neu geladen hat
# (die Version liest /api/health bei jeder Anfrage frisch aus der Datei, die sagt darüber nichts)
STARTED = round(time.time(), 3)


@app.get("/api/health")
def health():
    return {"ok": True, "version": current_version(), "started": STARTED, "requirements_ok": requirements_ok(),
            "engine": slicer.engine_info()}


app.include_router(auth.router)
app.include_router(auth.me_router)
app.include_router(admin.router)
app.include_router(live.router)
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
manager.listeners.append(push.on_printer_change)


# --- Nur für Entwicklung: WebApp direkt ausliefern (im Betrieb macht das der nginx-Container)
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
