"""Google sign-in: browser redirects, so no token header. /start needs a one-time ticket from the
signed-in dashboard, and the callback is guarded by the OAuth state."""

import secrets

from fastapi import APIRouter, HTTPException
from fastapi.responses import RedirectResponse

from ...core import db, spaces, tickets
from ...core.config import get_settings
from . import client

public = APIRouter()


@public.get("/start")
async def google_start(ticket: str | None = None):
    tickets.require(ticket)
    # The state carries the space (/auth/google_calendar/start?space=work), so the sign-in lands there.
    state = f"{spaces.current()}.{secrets.token_urlsafe(16)}"
    db.kv_set("google_oauth_state", state)
    return RedirectResponse(client.auth_url(state))


@public.get("/callback")
async def google_callback(code: str, state: str):
    with spaces.use(spaces.pick(state.partition(".")[0] if "." in state else None)):
        if not state or state != db.kv_get("google_oauth_state"):
            raise HTTPException(400, "OAuth state mismatch")
        db.kv_set("google_oauth_state", "")  # each sign-in's state works once
        await client.exchange_code(code)
    return RedirectResponse(get_settings().dashboard_url + "/?calendar=connected")
