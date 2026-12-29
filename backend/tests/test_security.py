"""Browser and sign-in protections in the core: no CORS, one-time tickets, slower wrong passwords,
and tools that always wait for the owner's OK."""

import asyncio
import json

import pytest
from fastapi.testclient import TestClient

from app import main
from app.core import changes, db, tickets
from app.core.config import get_settings
from app.core.plugin import ToolSpec, obj_schema
from app.main import app


@pytest.fixture
def client():
    return TestClient(app)


def test_other_web_pages_get_no_cors_headers(client):
    res = client.get("/health", headers={"Origin": "https://evil.example"})
    assert "access-control-allow-origin" not in res.headers
    pre = client.options("/api/plugins", headers={"Origin": "https://evil.example", "Access-Control-Request-Method": "GET"})
    assert "access-control-allow-origin" not in pre.headers


def test_tickets_need_the_password_and_work_once(client, monkeypatch):
    monkeypatch.setattr(get_settings(), "api_token", "a-long-password")
    assert client.post("/api/auth/ticket").status_code == 401
    t = client.post("/api/auth/ticket", headers={"Authorization": "Bearer a-long-password"}).json()["ticket"]
    tickets.require(t)
    with pytest.raises(Exception) as e:
        tickets.require(t)
    assert getattr(e.value, "status_code", None) == 403
    with pytest.raises(Exception):
        tickets.require(None)
    monkeypatch.setattr(tickets, "TTL", -1)
    old = tickets.issue()
    with pytest.raises(Exception):
        tickets.require(old)


def test_without_a_password_tickets_are_not_needed(monkeypatch):
    monkeypatch.setattr(get_settings(), "api_token", "")
    tickets.require(None)


def test_many_wrong_passwords_are_slowed_down(client, monkeypatch):
    monkeypatch.setattr(get_settings(), "api_token", "a-long-password")
    monkeypatch.setattr(main, "FREE_TRIES", 2)
    main._wrong.clear()
    slept = []

    async def fake_sleep(s):
        slept.append(s)

    monkeypatch.setattr(main.asyncio, "sleep", fake_sleep)
    for _ in range(4):
        assert client.get("/api/plugins", headers={"Authorization": "Bearer guess"}).status_code == 401
    assert slept == [1, 1]
    slept.clear()
    assert client.get("/api/plugins", headers={"Authorization": "Bearer a-long-password"}).status_code == 200
    assert slept == []  # the right password never waits
    main._wrong.clear()


def test_a_confirm_tool_always_waits_in_a_chat(monkeypatch):
    monkeypatch.setattr(get_settings(), "brain_confirm_deletes", False)
    monkeypatch.setattr(get_settings(), "brain_confirm_over", 0)
    ran = []

    async def handler(a):
        ran.append(a)
        return {"ok": True}

    spec = ToolSpec("test_schedule_thing", "test", obj_schema({}), handler, effect="write", confirm=True)
    token = changes.start_turn("sec1")
    try:
        out = asyncio.run(changes.call(spec, {"x": 1}))
    finally:
        changes.end_turn(token)
    assert json.loads(out)["waiting_for_ok"] is True and ran == []
    assert "keeps working after the chat" in json.loads(out)["note"]
    # Outside a chat (Claude apps over MCP, which ask before each call) it runs.
    asyncio.run(changes.call(spec, {"x": 2}))
    assert ran == [{"x": 2}]
    db.execute("DELETE FROM changes WHERE tool = 'test_schedule_thing'")


def test_without_a_password_only_setup_works_unless_allowed(client, monkeypatch):
    s = get_settings()
    monkeypatch.setattr(s, "api_token", "")
    monkeypatch.setattr(s, "allow_no_password", False)
    res = client.get("/api/plugins")
    assert res.status_code == 401 and "setup code" in res.json()["detail"]
    health = client.get("/health").json()
    assert health["setup"]["locked"] is True and health["setup"]["show"] is True
    assert client.post("/api/setup/dismiss").status_code == 409
    with pytest.raises(Exception):
        tickets.require(None)
    # The setup code claim still works: it's how a locked install gets its password.
    assert client.post("/api/setup/claim", json={"code": "WRONG-CODE0", "password": "x" * 12}).status_code == 403
    monkeypatch.setattr(s, "allow_no_password", True)
    assert client.get("/api/plugins").status_code == 200
    assert client.get("/health").json()["setup"]["locked"] is False
