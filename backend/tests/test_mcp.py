"""The MCP server: off by default, token and Origin checks, both protocol eras, tool filters."""

import json

import pytest
from fastapi.testclient import TestClient

from app.core import db
from app.core.config import get_settings
from app.main import app

ACCEPT = {"Accept": "application/json, text/event-stream", "Content-Type": "application/json"}
AUTH = {**ACCEPT, "Authorization": "Bearer test-mcp-token"}
LEGACY = {**AUTH, "MCP-Protocol-Version": "2025-11-25"}
MODERN = "2026-07-28"
META = {"io.modelcontextprotocol/protocolVersion": MODERN,
        "io.modelcontextprotocol/clientInfo": {"name": "test", "version": "1"},
        "io.modelcontextprotocol/clientCapabilities": {}}


@pytest.fixture
def mcp_on(monkeypatch):
    s = get_settings()
    monkeypatch.setattr(s, "mcp_enabled", True)
    monkeypatch.setattr(s, "mcp_token", "test-mcp-token")
    monkeypatch.setattr(s, "mcp_tools", "all")
    monkeypatch.setattr(s, "mcp_exclude", "")
    monkeypatch.setattr(s, "mcp_allowed_origins", "")
    with TestClient(app) as c:
        yield c


def rpc(c, method, params=None, headers=LEGACY, id=1):
    body = {"jsonrpc": "2.0", "id": id, "method": method}
    if params is not None:
        body["params"] = params
    return c.post("/api/mcp", headers=headers, json=body)


def test_off_by_default():
    with TestClient(app) as c:
        assert c.post("/api/mcp", headers=AUTH, json={}).status_code == 404


def test_needs_a_token(monkeypatch):
    s = get_settings()
    monkeypatch.setattr(s, "mcp_enabled", True)
    monkeypatch.setattr(s, "mcp_token", "")
    monkeypatch.setattr(s, "api_token", "")
    with TestClient(app) as c:
        assert c.post("/api/mcp", headers=ACCEPT, json={}).status_code == 503


def test_refuses_wrong_token_and_web_pages(mcp_on):
    assert rpc(mcp_on, "tools/list", headers=ACCEPT).status_code == 401
    assert rpc(mcp_on, "tools/list", headers={**LEGACY, "Authorization": "Bearer nope"}).status_code == 401
    assert rpc(mcp_on, "tools/list", headers={**LEGACY, "Origin": "https://example.com"}).status_code == 403


def test_handshake_lists_tools_with_filing_rules(mcp_on):
    r = rpc(mcp_on, "initialize", {"protocolVersion": "2025-11-25", "capabilities": {},
                                   "clientInfo": {"name": "test", "version": "1"}})
    assert r.status_code == 200
    init = r.json()["result"]
    assert "tools" in init["capabilities"]
    assert "recall" in init["instructions"] and "remember" in init["instructions"]
    names = {t["name"] for t in rpc(mcp_on, "tools/list", id=2).json()["result"]["tools"]}
    assert {"remember", "recall", "kms_context"} <= names


def test_remember_then_recall_shares_memory(mcp_on):
    r = rpc(mcp_on, "tools/call", {"name": "remember", "arguments": {"text": "Lia is my dentist", "kind": "person"}})
    saved = json.loads(r.json()["result"]["content"][0]["text"])
    assert saved["source"] == "claude"  # marked as written by a Claude app
    assert any(m["text"] == "Lia is my dentist" for m in db.recent_memories(5))

    # The newer protocol: no handshake, version and method in headers and _meta.
    headers = {**AUTH, "MCP-Protocol-Version": MODERN, "Mcp-Method": "tools/call", "Mcp-Name": "recall"}
    r = rpc(mcp_on, "tools/call", {"name": "recall", "arguments": {"query": "dentist"}, "_meta": META}, headers=headers)
    assert r.status_code == 200
    assert "Lia is my dentist" in r.json()["result"]["content"][0]["text"]
    status = mcp_on.get("/api/mcp/status").json()
    assert status["last_call"]["tool"] == "recall" and status["last_seen"]
    assert status["last_call"]["ms"] >= 0  # how long it took, to spot a slow source


def test_tool_errors_come_back_as_results(mcp_on):
    r = rpc(mcp_on, "tools/call", {"name": "remember", "arguments": {}})
    result = r.json()["result"]
    assert result["isError"] and "remember failed" in result["content"][0]["text"]


def test_exclude_and_allow_lists(mcp_on, monkeypatch):
    s = get_settings()
    monkeypatch.setattr(s, "mcp_exclude", "remember")
    names = {t["name"] for t in rpc(mcp_on, "tools/list").json()["result"]["tools"]}
    assert "remember" not in names and "recall" in names
    r = rpc(mcp_on, "tools/call", {"name": "remember", "arguments": {"text": "x"}}, id=2)
    assert r.json()["result"]["isError"]

    monkeypatch.setattr(s, "mcp_exclude", "")
    monkeypatch.setattr(s, "mcp_tools", "recall,kms_context")
    names = {t["name"] for t in rpc(mcp_on, "tools/list", id=3).json()["result"]["tools"]}
    assert names == {"recall", "kms_context"}
