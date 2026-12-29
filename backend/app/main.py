"""The Noggin backend: the shared API (and LLM brain) behind the dashboard and phone widget.

Core: brain, memory, activity log. Everything else is a plugin in app/plugins/."""

import asyncio
import logging
import secrets
import time
from contextlib import asynccontextmanager

from fastapi import Depends, FastAPI, HTTPException, Request
from fastapi.responses import JSONResponse

from .core import automemory, db, http, links, mcp_server, plugin_catalog, scheduler, semantic, settings_page, setup, spaces, tickets, voice
from .core.cloudflare_access import CloudflareAccessMiddleware
from .core import routes as core_routes
from .core.config import currency_symbol, get_settings
from .core.errors import ConnectorError
from .core.version import VERSION
from .core.plugin import active_plugins, all_background, load_plugins


# Wrong passwords: after FREE_TRIES in a window, each further wrong try waits its turn for
# a second, so guessing goes no faster than one try a second however many are sent at once.
# Requests with the right password never wait.
FREE_TRIES, TRY_WINDOW = 20, 600.0
_wrong: list[float] = []
_wrong_lock = asyncio.Lock()


NO_PASSWORD = ("This Noggin has no password yet, so it stays locked. Open the dashboard and set one with the "
               "setup code (docker compose logs backend | grep \"setup code\"), or set ALLOW_NO_PASSWORD=true in .env.")


async def require_token(request: Request) -> None:
    s = get_settings()
    token = s.api_token
    if not token:
        if s.allow_no_password:
            return
        raise HTTPException(401, NO_PASSWORD)
    got = request.headers.get("authorization", "").removeprefix("Bearer ").strip()
    if secrets.compare_digest(got.encode(), token.encode()):
        return
    now = time.monotonic()
    _wrong[:] = [t for t in _wrong if now - t < TRY_WINDOW] + [now]
    if len(_wrong) > FREE_TRIES:
        if len(_wrong) == FREE_TRIES + 1:
            logging.getLogger("kms").warning("many wrong API tokens in the last %d minutes: slowing them down",
                                             TRY_WINDOW // 60)
        async with _wrong_lock:
            await asyncio.sleep(1)
    raise HTTPException(401, "Missing or wrong API token")


@asynccontextmanager
async def lifespan(_: FastAPI):
    setup.on_start()  # a new install without API_TOKEN gets a one-time setup code in the log
    for space in spaces.ids():
        with spaces.use(space):
            db.conn()  # create each space's SQLite file and schema
    tasks = [asyncio.create_task(scheduler.loop())] if get_settings().scheduler else []
    tasks.append(asyncio.create_task(semantic.loop()))  # keeps search-by-meaning vectors current
    if automemory.enabled() and get_settings().scheduler:
        tasks.append(asyncio.create_task(automemory.loop()))  # suggests memories from chats that went quiet
    for space in spaces.ids():
        with spaces.use(space):  # each task keeps the space it was started in
            tasks += [asyncio.create_task(_background(pid, fn)) for pid, fn in all_background()]
    async with mcp_server.lifespan():
        yield
    for task in tasks:
        task.cancel()
    await http.close()


async def _background(plugin_id: str, fn) -> None:
    """Runs a plugin's background task, logging (not raising) if it ends with an error."""
    try:
        await fn()
    except asyncio.CancelledError:
        raise
    except Exception:
        logging.getLogger("kms").exception("background task of plugin %s stopped", plugin_id)


app = FastAPI(title="Noggin brain API", version=VERSION, lifespan=lifespan)
app.add_middleware(spaces.Middleware)  # which space a request is for (X-KMS-Space or ?space=)
# No CORS: the dashboard reaches the API on its own origin (nginx, or Vite's proxy in dev), so other
# web pages can't read it from a browser, even on an install without a password.
# Requests from a Cloudflare Tunnel must be signed in with Cloudflare Access (docs/cloudflare-tunnel.md).
app.add_middleware(CloudflareAccessMiddleware)

protected = [Depends(require_token)]
app.include_router(core_routes.router, dependencies=protected)
app.include_router(core_routes.notifications_router, dependencies=protected)
app.include_router(core_routes.jobs_router, dependencies=protected)
app.include_router(core_routes.sync_router, dependencies=protected)
app.include_router(links.router, dependencies=protected)
app.include_router(settings_page.router, dependencies=protected)
app.include_router(plugin_catalog.router, dependencies=protected)
app.include_router(setup.router, dependencies=protected)
app.include_router(setup.public_router)  # trading the setup code for a password; guards itself

for plugin in load_plugins().values():
    if plugin.router:
        app.include_router(plugin.router, prefix=f"/api/{plugin.id}", tags=[plugin.name], dependencies=protected)
    if plugin.public_router:
        # Browser redirects (OAuth); each plugin guards these itself.
        app.include_router(plugin.public_router, prefix=f"/auth/{plugin.id}", tags=[plugin.name])


# Claude apps (MCP clients) reach the brain's tools here. It checks its own token (MCP_TOKEN).
app.router.add_route(mcp_server.PATH, mcp_server.app, methods=["GET", "POST", "DELETE"], include_in_schema=False)


@app.get("/api/mcp/status", dependencies=protected)
async def mcp_status():
    """Whether the MCP server is on, which tools it offers and when a Claude app last used one."""
    return mcp_server.status()


@app.exception_handler(ConnectorError)
async def connector_error(_: Request, exc: ConnectorError):
    # 401 from this API means "your Noggin password is wrong", and the dashboard says so. A service
    # that refused its own key, or isn't signed in, is a failure further along: 502.
    return JSONResponse({"error": str(exc)}, status_code=502 if exc.status == 401 else exc.status)


@app.post("/api/auth/ticket", dependencies=protected)
async def auth_ticket():
    """A one-time ticket for a sign-in link the browser opens itself (core/tickets.py)."""
    return {"ticket": tickets.issue()}


@app.get("/api/plugins", dependencies=protected)
async def plugins():
    """Plugins on in this space and their status. The dashboard builds its tabs from this."""
    return [p.info() for p in active_plugins().values()]


@app.get("/api/spaces", dependencies=protected)
async def list_spaces():
    """The spaces in this install (Personal, Work...) and which one this request is in."""
    return {"current": spaces.current(), "spaces": spaces.info()}


@app.get("/health")
async def health():
    s = get_settings()
    return {
        "ok": True,
        "version": VERSION,
        "brain": {"provider": s.llm_provider, "model": s.llm_model},
        "plugins": {p.id: p.status().state for p in active_plugins().values()},
        "space": {"id": spaces.current(), "name": spaces.name()},
        "auth_required": bool(s.api_token),
        "feedback_url": s.feedback_url.strip().rstrip("/"),
        "setup": setup.public_info(),
        "prefs": {"owner": s.owner_name, "currency": s.currency.upper(), "currency_symbol": currency_symbol(),
                  "locale": s.locale, "timezone": s.timezone, "voice": voice.mode()},
    }
