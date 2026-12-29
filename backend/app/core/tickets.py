"""One-time tickets for links the browser opens itself, such as "Sign in with Google".

A plain link can't send the API token, so a plugin's public route (/auth/<id>/...) would be open
to anyone who can reach the dashboard. Instead the dashboard asks for a ticket with a signed-in
call (POST /api/auth/ticket) and adds it to the link as ?ticket=. The public route calls
require() before it does anything. A ticket works once, for a few minutes.

Without API_TOKEN and with ALLOW_NO_PASSWORD every route is open anyway, so require() lets
everything through; without API_TOKEN otherwise, nothing gets through until a password is set."""

import secrets
import time

from fastapi import HTTPException

from .config import get_settings

TTL = 300  # seconds
_tickets: dict[str, float] = {}


def issue() -> str:
    now = time.time()
    for t, at in list(_tickets.items()):
        if now - at > TTL:
            _tickets.pop(t, None)
    ticket = secrets.token_urlsafe(24)
    _tickets[ticket] = now
    return ticket


def require(ticket: str | None) -> None:
    """Raise 403 unless `ticket` is a fresh, unused ticket (or no password is set)."""
    s = get_settings()
    if not s.api_token:
        if s.allow_no_password:
            return
        raise HTTPException(403, "Set a password first: open the dashboard and follow the setup guide.")
    at = _tickets.pop(ticket or "", None)
    if at is None or time.time() - at > TTL:
        raise HTTPException(403, "This link has expired or was opened outside the dashboard. "
                                 "Open it again from the dashboard.")
