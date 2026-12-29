"""First-run setup: the dashboard's setup guide, and how a new install gets its password.

A new install has no API_TOKEN, so anyone who can open the dashboard could use it. To set
one safely from the browser, the backend makes a one-time setup code when it starts
without API_TOKEN, prints it in its log and keeps it in DATA_DIR/setup-code (mode 600).
Only someone who can read the log (the owner, at the computer or over SSH) can type it.
Claiming the code with a new password saves API_TOKEN as a Settings-tab value
(core/overrides.py) and deletes the code. Five wrong codes in a row make a new one.

The guide's own state (which steps are done or skipped, whether it is finished) is kept
in DATA_DIR/setup.json. Settings themselves are read and saved through the Settings tab's
routes (core/settings_page.py); this module only adds what the guide needs on top.

Forgot the password? `docker compose exec backend python -m app.core.setup reset`, then
`docker compose restart backend` and read the new code in `docker compose logs backend`."""

import json
import logging
import os
import re
import secrets
import sys
from datetime import datetime, timezone
from pathlib import Path

from fastapi import APIRouter, HTTPException
from pydantic import BaseModel

from . import overrides
from .config import get_settings
from .plugin import available_plugins, load_plugins

log = logging.getLogger("kms.setup")

router = APIRouter(prefix="/api/setup", tags=["setup"])          # needs API_TOKEN (main.py)
public_router = APIRouter(prefix="/api/setup", tags=["setup"])   # before there is one

CODE_FILE = "setup-code"
STATE_FILE = "setup.json"
MAX_TRIES = 5
MIN_PASSWORD = 12
# No 0/O or 1/I/L, so a code read off a terminal is typed right.
ALPHABET = "ABCDEFGHJKMNPQRSTUVWXYZ23456789"

_tries = 0


def _data() -> Path:
    return Path(get_settings().data_dir)


def _write_private(p: Path, text: str) -> None:
    p.parent.mkdir(parents=True, exist_ok=True)
    tmp = p.with_suffix(".tmp")
    tmp.write_text(text, encoding="utf-8")
    os.chmod(tmp, 0o600)
    tmp.replace(p)


# --- the one-time code ---

def _code_path() -> Path:
    return _data() / CODE_FILE


def new_code() -> str:
    raw = "".join(secrets.choice(ALPHABET) for _ in range(10))
    code = f"{raw[:5]}-{raw[5:]}"
    _write_private(_code_path(), code)
    return code


def current_code() -> str | None:
    try:
        return _code_path().read_text(encoding="utf-8").strip() or None
    except OSError:
        return None


def _norm(code: str) -> str:
    return re.sub(r"[^A-Z0-9]", "", code.upper())


def announce(code: str) -> None:
    """Print the code where the owner will look: the backend's log."""
    lines = [
        "",
        "=" * 64,
        f"  Noggin setup code: {code}",
        "  Open the dashboard and type it to choose your password.",
        "  It works once. Find it again with: docker compose logs backend",
        "=" * 64,
        "",
    ]
    # Printed, not logged, so it shows however logging is set up (docker compose logs backend).
    print("\n".join(lines), file=sys.stderr, flush=True)


def on_start() -> None:
    """At startup: without API_TOKEN, make sure there is a setup code and print it."""
    if get_settings().api_token:
        if _code_path().exists():
            _code_path().unlink(missing_ok=True)  # a password was set in .env meanwhile
        return
    announce(current_code() or new_code())


# --- the guide's state ---

def _state_path() -> Path:
    return _data() / STATE_FILE


def state() -> dict:
    try:
        data = json.loads(_state_path().read_text(encoding="utf-8"))
    except (OSError, ValueError):
        data = {}
    return {"started": bool(data.get("started")), "finished": bool(data.get("finished")),
            "dismissed": bool(data.get("dismissed")), "steps": dict(data.get("steps") or {})}


def _save_state(data: dict) -> dict:
    _write_private(_state_path(), json.dumps(data, indent=2))
    return data


def show() -> bool:
    """Whether the dashboard opens the guide by itself: on a new install (no password yet)
    and while a started guide isn't finished. Installs set up by hand in .env never see it."""
    s = state()
    if locked():
        return True  # nothing else works until there is a password
    if s["finished"] or s["dismissed"]:
        return False
    return not get_settings().api_token or s["started"]


def locked() -> bool:
    """No password and ALLOW_NO_PASSWORD off: only the setup guide's password step works."""
    s = get_settings()
    return not s.api_token and not s.allow_no_password


def public_info() -> dict:
    """For /health: enough for the dashboard to know whether to open the guide."""
    return {"show": show(), "needs_password": not get_settings().api_token, "locked": locked()}


# --- routes ---

class Claim(BaseModel):
    code: str
    password: str


@public_router.post("/claim")
async def claim(body: Claim):
    """Trade the setup code for a password (API_TOKEN). Only while no password is set."""
    global _tries
    if get_settings().api_token:
        raise HTTPException(409, "A password is already set. Sign in with it instead.")
    code = current_code()
    if not code:
        code = new_code()
        announce(code)
    if not secrets.compare_digest(_norm(body.code), _norm(code)):
        _tries += 1
        if _tries >= MAX_TRIES:
            _tries = 0
            announce(new_code())
            raise HTTPException(403, "That code is wrong. After too many tries a new one was made: "
                                     "find it in the backend's log.")
        raise HTTPException(403, "That code is wrong. Copy it from the backend's log (docker compose logs backend).")
    password = body.password.strip()
    if len(password) < MIN_PASSWORD or any(c.isspace() for c in password):
        raise HTTPException(422, f"Use at least {MIN_PASSWORD} characters, with no spaces.")
    _tries = 0
    overrides.update({"API_TOKEN": password})
    _code_path().unlink(missing_ok=True)
    s = state()
    _save_state({**s, "started": True, "dismissed": False})
    log.info("password set with the setup code")
    return {"ok": True}


@public_router.post("/dismiss")
async def dismiss_without_password():
    """Close the guide on an install that has no password and won't get one here
    (it stays open to anyone who can reach it, and the Settings tab stays read-only)."""
    if get_settings().api_token:
        raise HTTPException(409, "Sign in first.")
    if locked():
        raise HTTPException(409, "Without a password Noggin stays locked. Set one here, or set ALLOW_NO_PASSWORD=true "
                                 "in .env and restart to run it open.")
    return _save_state({**state(), "dismissed": True})


@router.get("")
async def guide():
    """Everything the guide shows besides the settings themselves: its state, every plugin
    there is (loaded or not) and how to connect the loaded ones."""
    loaded = load_plugins()
    plugins = []
    for p in available_plugins().values():
        item = {"id": p.id, "name": p.name, "description": p.description, "requires": p.requires,
                "split_from": p.split_from, "loaded": p.id in loaded, "guide": None}
        if p.id in loaded:
            try:
                item.update({k: v for k, v in p.info().items() if k in ("status", "detail", "action")})
            except Exception as e:  # a plugin's status check shouldn't break the guide
                item.update({"status": "error", "detail": str(e)})
            if p.setup:
                try:
                    g = p.setup()
                    item["guide"] = {"steps": g.steps, "fields": g.fields, "copy": g.copy, "optional": g.optional,
                                     "pick": {"field": g.pick.field, "label": g.pick.label} if g.pick else None}
                except Exception as e:
                    log.warning("setup guide of %s failed: %s", p.id, e)
        plugins.append(item)
    s = get_settings()
    return {**state(), "plugins": plugins, "plugins_setting": s.plugins,
            "public_base_url": s.public_base_url, "dashboard_url": s.dashboard_url}


@router.get("/pick/{plugin_id}")
async def pick(plugin_id: str):
    """The list a plugin's guide offers to tick from (SetupPick), fetched from its service."""
    p = load_plugins().get(plugin_id)
    g = p.setup() if p and p.setup else None
    if not g or not g.pick:
        raise HTTPException(404, f"{plugin_id} has nothing to pick from")
    return {"field": g.pick.field, "options": await g.pick.options()}


class Step(BaseModel):
    id: str
    state: str | None  # "done", "skipped", or null to clear


@router.put("/step")
async def step(body: Step):
    if body.state not in ("done", "skipped", None):
        raise HTTPException(422, "state is done, skipped or null")
    s = state()
    if body.state is None:
        s["steps"].pop(body.id, None)
    else:
        s["steps"][body.id] = body.state
    return _save_state({**s, "started": True})


class Finish(BaseModel):
    finished: bool = True


@router.post("/finish")
async def finish(body: Finish):
    """Finish (or close) the guide, or reopen it with finished=false. Steps keep their state."""
    s = state()
    return _save_state({**s, "started": True, "finished": body.finished, "dismissed": False})


@router.post("/test-brain")
async def test_brain():
    """Ask the brain's main model for one word, to check the provider, model and key."""
    from .brain.providers import get_provider

    async def no_tools(name: str, args: dict) -> str:
        return ""

    try:
        provider = get_provider()
        r = await provider.run("Reply with the single word OK.", "",
                               [provider.user_message("Are you there?")], [], no_tools, max_steps=1)
    except Exception as e:
        return {"ok": False, "error": str(e)[:400]}
    s = get_settings()
    return {"ok": True, "model": s.llm_model, "reply": (r.text or "").strip()[:200]}


# --- forgot the password ---

def reset() -> str:
    """Remove a password set with the setup code and make a new code. The running backend
    keeps the old password until it restarts."""
    had = "API_TOKEN" in overrides.load()
    if had:
        overrides.update({"API_TOKEN": None})
    code = new_code()
    data = state()
    _save_state({**data, "finished": False, "dismissed": False})
    if not had:
        return ("No password was set with the setup code. If API_TOKEN is in .env, change it there instead.\n"
                f"New setup code (used once API_TOKEN is empty): {code}")
    return f"Password removed. Run: docker compose restart backend\nThen open the dashboard and type the setup code: {code}"


if __name__ == "__main__":
    if sys.argv[1:] != ["reset"]:
        sys.exit("usage: python -m app.core.setup reset")
    print(reset())
