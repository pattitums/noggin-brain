"""Cloudflare Access check for requests that arrive through a Cloudflare Tunnel.

The dashboard's nginx has a second port just for the tunnel (8081). It marks every request it
passes on with `X-KMS-Via: tunnel`, and the normal port drops that header, so the backend knows
which requests came from the internet. Those must carry the token Cloudflare Access adds after
the owner signs in (`Cf-Access-Jwt-Assertion`), signed by the team's keys and made for this
application (its AUD tag). Anything else is refused, including every tunnel request while
CF_ACCESS_TEAM_DOMAIN or CF_ACCESS_AUD is empty, so a tunnel without Access stays closed.

Local, Tailscale and MCP traffic never has the header and is not affected.
See docs/cloudflare-tunnel.md.
"""

import json
import time

import httpx
import jwt

from .config import get_settings

VIA_HEADER = b"x-kms-via"
TOKEN_HEADER = b"cf-access-jwt-assertion"
KEYS_TTL = 3600  # seconds; Cloudflare rotates its keys every few weeks and keeps the old one a while

_keys: dict[str, object] = {}
_keys_at = 0.0


def team_url() -> str:
    domain = get_settings().cf_access_team_domain.strip().rstrip("/")
    domain = domain.removeprefix("https://").removeprefix("http://")
    if domain and "." not in domain:
        domain += ".cloudflareaccess.com"  # just the team name was given
    return f"https://{domain}" if domain else ""


async def _fetch_keys(issuer: str) -> dict[str, object]:
    async with httpx.AsyncClient(timeout=10) as client:
        res = await client.get(f"{issuer}/cdn-cgi/access/certs")
        res.raise_for_status()
    keys = {}
    for k in res.json().get("keys", []):
        keys[k["kid"]] = jwt.algorithms.RSAAlgorithm.from_jwk(json.dumps(k))
    return keys


async def _key_for(kid: str, issuer: str):
    global _keys, _keys_at
    if kid not in _keys or time.time() - _keys_at > KEYS_TTL:
        _keys = await _fetch_keys(issuer)
        _keys_at = time.time()
    return _keys.get(kid)


async def verify(token: str) -> str:
    """Return the signed-in email if `token` is a valid Access token for this app, else raise ValueError."""
    s = get_settings()
    issuer, aud = team_url(), s.cf_access_aud.strip()
    if not issuer or not aud:
        raise ValueError("Set CF_ACCESS_TEAM_DOMAIN and CF_ACCESS_AUD in .env to use the Cloudflare Tunnel.")
    if not token:
        raise ValueError("Sign in through Cloudflare Access first.")
    try:
        kid = jwt.get_unverified_header(token).get("kid", "")
    except jwt.PyJWTError as exc:
        raise ValueError("Cloudflare Access token is unreadable.") from exc
    try:
        key = await _key_for(kid, issuer)
    except httpx.HTTPError as exc:
        raise ValueError("Couldn't fetch Cloudflare Access keys. Check CF_ACCESS_TEAM_DOMAIN.") from exc
    if key is None:
        raise ValueError("Cloudflare Access token was signed by an unknown key.")
    try:
        claims = jwt.decode(token, key=key, algorithms=["RS256"], audience=aud, issuer=issuer,
                            options={"require": ["exp", "iss", "aud"]}, leeway=30)
    except jwt.PyJWTError as exc:
        raise ValueError(f"Cloudflare Access token refused: {exc}.") from exc
    return claims.get("email", "")


class CloudflareAccessMiddleware:
    """ASGI middleware: tunnel requests need a valid Access token; others pass straight through."""

    def __init__(self, app):
        self.app = app

    async def __call__(self, scope, receive, send):
        if scope["type"] != "http":
            return await self.app(scope, receive, send)
        headers = dict(scope.get("headers") or [])
        if headers.get(VIA_HEADER, b"").decode().lower() != "tunnel":
            return await self.app(scope, receive, send)
        try:
            await verify(headers.get(TOKEN_HEADER, b"").decode())
        except ValueError as exc:
            body = json.dumps({"error": str(exc)}).encode()
            await send({"type": "http.response.start", "status": 403,
                        "headers": [(b"content-type", b"application/json"), (b"content-length", str(len(body)).encode())]})
            await send({"type": "http.response.body", "body": body})
            return
        return await self.app(scope, receive, send)
