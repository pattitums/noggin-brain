"""Cloudflare Access check: tunnel requests need a valid Access token, other requests are untouched."""

import time

import jwt
import pytest
from cryptography.hazmat.primitives.asymmetric import rsa
from fastapi.testclient import TestClient

from app.core import cloudflare_access
from app.core.config import get_settings
from app.main import app

TEAM = "example-team.cloudflareaccess.com"
ISSUER = f"https://{TEAM}"
AUD = "test-aud-tag"
TUNNEL = {"X-KMS-Via": "tunnel"}

KEY = rsa.generate_private_key(public_exponent=65537, key_size=2048)
OTHER_KEY = rsa.generate_private_key(public_exponent=65537, key_size=2048)


def token(key=KEY, kid="k1", **claims):
    body = {"aud": [AUD], "iss": ISSUER, "email": "owner@example.com", "exp": int(time.time()) + 600,
            "iat": int(time.time()), **claims}
    return jwt.encode(body, key, algorithm="RS256", headers={"kid": kid})


@pytest.fixture
def client(monkeypatch):
    s = get_settings()
    monkeypatch.setattr(s, "cf_access_team_domain", TEAM)
    monkeypatch.setattr(s, "cf_access_aud", AUD)
    monkeypatch.setattr(s, "api_token", "")
    fetched = []

    async def fake_fetch(issuer):
        fetched.append(issuer)
        return {"k1": KEY.public_key()}

    monkeypatch.setattr(cloudflare_access, "_fetch_keys", fake_fetch)
    monkeypatch.setattr(cloudflare_access, "_keys", {})
    monkeypatch.setattr(cloudflare_access, "_keys_at", 0.0)
    with TestClient(app) as c:
        c.fetched = fetched
        yield c


def test_local_requests_need_no_access_token(client):
    assert client.get("/health").status_code == 200


def test_tunnel_request_without_token_is_refused(client):
    r = client.get("/health", headers=TUNNEL)
    assert r.status_code == 403
    assert "Sign in" in r.json()["error"]


def test_tunnel_request_with_valid_token_passes(client):
    r = client.get("/health", headers={**TUNNEL, "Cf-Access-Jwt-Assertion": token()})
    assert r.status_code == 200
    assert client.fetched == [ISSUER]


def test_keys_are_cached(client):
    for _ in range(3):
        client.get("/health", headers={**TUNNEL, "Cf-Access-Jwt-Assertion": token()})
    assert len(client.fetched) == 1


@pytest.mark.parametrize("bad", [
    token(aud=["another-app"]),
    token(iss="https://someone-else.cloudflareaccess.com"),
    token(exp=int(time.time()) - 3600),
    token(key=OTHER_KEY),
    token(kid="unknown"),
    "not-a-jwt",
])
def test_tunnel_request_with_bad_token_is_refused(client, bad):
    assert client.get("/health", headers={**TUNNEL, "Cf-Access-Jwt-Assertion": bad}).status_code == 403


def test_tunnel_stays_closed_until_access_is_configured(client, monkeypatch):
    monkeypatch.setattr(get_settings(), "cf_access_aud", "")
    r = client.get("/health", headers={**TUNNEL, "Cf-Access-Jwt-Assertion": token()})
    assert r.status_code == 403
    assert "CF_ACCESS_AUD" in r.json()["error"]


def test_api_token_still_applies_through_the_tunnel(client, monkeypatch):
    monkeypatch.setattr(get_settings(), "api_token", "secret")
    headers = {**TUNNEL, "Cf-Access-Jwt-Assertion": token()}
    assert client.get("/api/plugins", headers=headers).status_code == 401
    assert client.get("/api/plugins", headers={**headers, "Authorization": "Bearer secret"}).status_code == 200


def test_team_name_alone_is_accepted(monkeypatch):
    monkeypatch.setattr(get_settings(), "cf_access_team_domain", "example-team")
    assert cloudflare_access.team_url() == ISSUER
    monkeypatch.setattr(get_settings(), "cf_access_team_domain", f"https://{TEAM}/")
    assert cloudflare_access.team_url() == ISSUER
