"""The brain's tools as an MCP server, so Claude apps (Claude Code, Claude Desktop, ...)
share Noggin's memory and every loaded plugin's tools.

Served at /api/mcp over Streamable HTTP. It is off until MCP_ENABLED=true, and it
always needs a token (MCP_TOKEN, or API_TOKEN when that is empty): it exposes
personal memory. Tools come from the same toolbox the brain chat uses, so a
plugin's tools show up here without the plugin knowing about MCP."""

import asyncio
import json
import logging
import secrets
import time
from contextlib import asynccontextmanager

import mcp_types as types
from mcp.server.lowlevel import Server
from mcp.server.streamable_http_manager import StreamableHTTPSessionManager
from mcp.server.transport_security import TransportSecuritySettings
from starlette.responses import JSONResponse

from . import changes, db, spaces
from .version import VERSION
from .brain import brain, tools
from .config import get_settings, personalize
from .plugin import ToolSpec, obj_schema

log = logging.getLogger("kms.mcp")

PATH = "/api/mcp"
ORIGIN = "Claude"  # how tools label what they write (e.g. the daily note prefix)
SLOW = 3.0  # seconds; a tool that takes longer is named in the log
SEEN_EVERY = 30.0  # seconds between saves of "last connected"; every request would mean a disk write each
_seen = spaces.local(dict)  # {"at": when an app last connected, "saved": monotonic time it was last saved}


async def _context(_: dict) -> str:
    return await asyncio.to_thread(brain.build_context)  # it reads files (notes folders); other calls carry on


CONTEXT_TOOL = ToolSpec(
    "kms_context",
    "What Noggin knows right now: the current time, a line from each connected source, the newest saved "
    "memories and recent activity. Call it at the start of a conversation about {owner}'s plans, notes, "
    "money or tasks.",
    obj_schema({}), _context)

INSTRUCTIONS = """This is {owner}'s second brain, Noggin (a personal knowledge management system): long-term memory plus tools
for each connected source. Use recall before answering about people, projects or past notes, and remember
for lasting facts about {owner}. When asked to add something, pick the right home:"""


def _split(value: str) -> set[str]:
    return {v.strip() for v in value.split(",") if v.strip()}


def exposed() -> dict[str, ToolSpec]:
    """The tools Claude apps see: the brain's toolbox plus kms_context, minus MCP_EXCLUDE,
    limited to MCP_TOOLS unless that is "all"."""
    s = get_settings()
    box = {CONTEXT_TOOL.name: CONTEXT_TOOL, **tools.toolbox()}
    allow = None if s.mcp_tools.strip() in ("", "all") else _split(s.mcp_tools)
    deny = _split(s.mcp_exclude)
    return {n: t for n, t in box.items() if (allow is None or n in allow) and n not in deny}


def instructions() -> str:
    rules = brain.system_prompt().split("Where things go:", 1)
    where = rules[1] if len(rules) > 1 else ""
    return personalize(INSTRUCTIONS) + where


async def list_tools(_ctx, _params) -> types.ListToolsResult:
    return types.ListToolsResult(tools=[
        types.Tool(name=t.name, description=personalize(t.description), input_schema=t.input_schema,
                   annotations=_hints(t))
        for t in exposed().values()])


def _hints(t: ToolSpec) -> types.ToolAnnotations | None:
    """Tells Claude apps which tools only read and which delete, so they can ask before risky ones."""
    if t.effect == "read" and t.name not in ("changes_confirm", "changes_undo", "other_space"):
        return types.ToolAnnotations(read_only_hint=True)
    return types.ToolAnnotations(read_only_hint=False, destructive_hint=t.effect == "delete")


async def call_tool(_ctx, params: types.CallToolRequestParams) -> types.CallToolResult:
    box = exposed()
    spec = box.get(params.name)
    if not spec:
        return _result(f"Unknown tool {params.name}", error=True)
    token = brain._origin.set(ORIGIN)
    started = time.monotonic()
    try:
        # Recorded for undo (dashboard or changes_undo), never held: Claude apps ask before each tool call.
        out = await changes.call(spec, dict(params.arguments or {}), via=ORIGIN)
    except Exception as e:  # not configured, upstream failure, bad arguments...
        log.warning("MCP tool %s failed: %s", params.name, e)
        return _result(f"{params.name} failed: {e}", error=True)
    finally:
        brain._origin.reset(token)
        took = time.monotonic() - started
        if took > SLOW:
            log.warning("MCP tool %s took %.1f s", params.name, took)
    db.kv_set("mcp_last_call", json.dumps({"tool": params.name, "at": db.now_iso(), "ms": round(took * 1000)}))
    return _result(out if isinstance(out, str) else json.dumps(out, default=str, ensure_ascii=False)[:50000])


def _result(text: str, error: bool = False) -> types.CallToolResult:
    return types.CallToolResult(content=[types.TextContent(type="text", text=text)], is_error=error)


def build_server() -> Server:
    return Server("kms", version=VERSION, title="Noggin", instructions=instructions(),
                  on_list_tools=list_tools, on_call_tool=call_tool)


_manager: StreamableHTTPSessionManager | None = None


def manager() -> StreamableHTTPSessionManager:
    global _manager
    if _manager is None:
        # Stateless and plain JSON: each POST stands alone, which suits a proxy (nginx, Tailscale)
        # and a backend that restarts on every update. Origin checks are done in app() below.
        _manager = StreamableHTTPSessionManager(
            app=build_server(), json_response=True, stateless=True,
            security_settings=TransportSecuritySettings(enable_dns_rebinding_protection=False))
    return _manager


@asynccontextmanager
async def lifespan():
    """Runs the MCP session manager inside the backend's lifespan. It runs even while MCP is off
    (check() refuses every request then), so turning it on in Settings works without a restart."""
    global _manager
    _manager = None  # a session manager runs once; each start of the app gets its own
    async with manager().run():
        yield


def token() -> str:
    s = get_settings()
    return s.mcp_token or s.api_token


def check(headers: dict[str, str]) -> JSONResponse | None:
    """An error response when the request may not use MCP, else None."""
    s = get_settings()
    if not s.mcp_enabled:
        return JSONResponse({"error": "The MCP server is off. Turn it on in Settings > Claude apps (MCP), or set MCP_ENABLED=true in .env."}, status_code=404)
    want = token()
    if not want:
        return JSONResponse({"error": "Set MCP_TOKEN (or API_TOKEN) in .env: the MCP server never runs without one."},
                            status_code=503)
    origin = headers.get("origin")
    if origin and origin not in _split(s.mcp_allowed_origins):
        # Browsers send Origin; Claude apps don't. Blocks web pages (DNS rebinding) from reaching memory.
        return JSONResponse({"error": "Origin not allowed"}, status_code=403)
    got = headers.get("authorization", "")
    got = got[7:].strip() if got[:7].lower() == "bearer " else ""
    if not secrets.compare_digest(got.encode(), want.encode()):
        return JSONResponse({"error": "Missing or wrong MCP token"}, status_code=401,
                            headers={"WWW-Authenticate": 'Bearer realm="kms"'})
    return None


class Endpoint:
    """ASGI endpoint for /api/mcp: token and Origin checks, then the MCP transport.
    (A class, so Starlette passes the raw ASGI call through instead of a Request.)"""

    async def __call__(self, scope, receive, send) -> None:
        await _serve(scope, receive, send)


app = Endpoint()


def _saw_app() -> None:
    """A Claude app reached it with the right token."""
    seen, now = _seen(), time.monotonic()
    seen["at"] = db.now_iso()
    if now - seen.get("saved", -SEEN_EVERY) >= SEEN_EVERY:
        db.kv_set("mcp_last_seen", seen["at"])
        seen["saved"] = now


async def _serve(scope, receive, send) -> None:
    headers = {k.decode("latin-1").lower(): v.decode("latin-1") for k, v in scope.get("headers", [])}
    refused = check(headers)
    if refused is not None:
        await refused(scope, receive, send)
        return
    if scope.get("method") == "POST":
        _saw_app()
    await manager().handle_request(scope, receive, send)


def status() -> dict:
    s = get_settings()
    last = db.kv_get("mcp_last_call")
    return {"enabled": s.mcp_enabled, "has_token": bool(token()), "path": PATH,
            "tools": sorted(exposed()) if s.mcp_enabled else [],
            "last_seen": _seen().get("at") or db.kv_get("mcp_last_seen"), "last_call": json.loads(last) if last else None}
