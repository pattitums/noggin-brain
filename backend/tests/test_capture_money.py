import asyncio
import base64

import pytest

from app.core.brain import brain
from app.core.errors import ConnectorError
from app.plugins.capture import service as capture
from app.plugins.money import service as money
from app.plugins.money import store
from app.plugins.notion import client as notion

PNG = base64.b64encode(b"\x89PNG\r\n\x1a\n" + b"0" * 100).decode()


def test_parse_image_accepts_data_url_and_rejects_bad_type():
    img = capture.parse_image(f"data:image/png;base64,{PNG}")
    assert img.media_type == "image/png"
    with pytest.raises(ConnectorError):
        capture.parse_image({"media_type": "application/pdf", "data": PNG})


def test_capture_routes_through_brain_without_saving(monkeypatch):
    seen = {}

    async def fake_chat(message, conversation_id=None, images=None, instructions=None, persist=True, origin="Brain", **kw):
        seen.update(message=message, images=images, instructions=instructions, persist=persist, origin=origin, **kw)
        return {"conversation_id": "x", "reply": "Logged ₱350 Jollibee (Food, GCash) in the Expense Tracker.",
                "tool_calls": [{"name": "money_add_expense", "input": {}, "result": "{}"}]}

    monkeypatch.setattr(brain, "chat", fake_chat)
    monkeypatch.setattr(capture, "llm_configured", lambda: True)
    out = asyncio.run(capture.capture("₱350 jollibee gcash", [f"data:image/png;base64,{PNG}"], "widget"))
    assert out["actions"][0]["name"] == "money_add_expense"
    assert seen["persist"] is False and len(seen["images"]) == 1
    assert seen["task"] == "capture" and seen["tier"] == "local"
    assert seen["origin"] == "Capture"  # labels what it writes, e.g. "Capture:" in the daily note
    assert "CAPTURE MODE" in seen["instructions"] and "widget" in seen["message"]
    assert capture.recent()[0]["summary"].startswith("₱350 jollibee gcash →")
    assert len(capture.recent()[0]["images"]) == 1 and out["activity_id"] == capture.recent()[0]["id"]


def test_capture_needs_something():
    with pytest.raises(ConnectorError):
        asyncio.run(capture.capture("  ", []))


def _exp(rows):
    return [{"id": str(i), "url": "", "properties": {"Expense": n, "Amount Paid": a, "Date": d, "Category": [c],
                                                    "Payment Method": ["Cash"], "Windfall Source": None}}
            for i, (n, a, d, c) in enumerate(rows)]


def test_compare_and_review_fallback(monkeypatch):
    data = {
        "2026-11": _exp([("SM", 5000, "2026-11-03", "Groceries"), ("Jollibee", 1000, "2026-11-05", "Food")]),
        "2026-12": _exp([("SM", 6200, "2026-12-03", "Groceries"), ("Jollibee", 3850, "2026-12-05", "Food")]),
    }

    async def fake_query(database, limit=25, filter=None, sorts=None):
        if database == "Expense Tracker":
            return data[filter["and"][0]["date"]["on_or_after"][:7]]
        if database == "Salary Tracker":
            return [{"id": "s", "url": "", "properties": {"Net Amount": 30000, "Gross Amount": 36000}}]
        if database == "Bill Loan Tracker 2026":
            return [{"id": "b", "url": "", "properties": {"Bill/Loan": "Car loan", "15th/30th": "30th", "Dec": False}}]
        return []

    async def no_llm(*a, **k):
        raise RuntimeError("no key")

    monkeypatch.setattr(notion, "query", fake_query)
    monkeypatch.setattr(store, "which", lambda: "notion")  # this data is in the Notion tracker layout
    monkeypatch.setattr(store, "plugin_ready", lambda pid: True)
    monkeypatch.setattr(brain, "write", no_llm)
    c = asyncio.run(money.compare("2026-12"))
    assert c["previous"] == "2026-11" and c["change"] == 4050
    assert c["by_category"][0] == {"category": "Food", "this": 3850, "last": 1000, "change": 2850}
    r = asyncio.run(money.review("2026-12"))
    assert r["written_by"] == "template"
    assert "₱10,050" in r["markdown"] and "Car loan" in r["markdown"] and "₱19,950 left over" in r["markdown"]


def test_prev_month_wraps_year():
    assert money.prev_month("2027-01") == "2026-12"


def test_capture_without_llm_key_says_what_to_set(monkeypatch):
    monkeypatch.setattr(capture, "llm_configured", lambda: False)
    with pytest.raises(ConnectorError) as e:
        asyncio.run(capture.capture("lunch 250"))
    assert e.value.status == 503 and "ANTHROPIC_API_KEY" in str(e.value)
