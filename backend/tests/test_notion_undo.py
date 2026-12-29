"""Undo for the brain's Notion changes."""

import asyncio

from app.plugins.notion import client
from app.plugins.notion.tools import TOOLS


def tool(name):
    return next(t for t in TOOLS if t.name == name)


def test_update_puts_back_the_old_values(monkeypatch):
    sent = []

    async def update_page(database, page_id, values):
        sent.append((database, page_id, values))
        return {"id": page_id}
    monkeypatch.setattr(client, "update_page", update_page)
    before = {"title": "Rent", "properties": {"Status": "To do", "When": "2026-12-01 → 2026-12-03", "Paid": False}}
    note = asyncio.run(tool("notion_update").undo({
        "input": {"database": "Bills", "page_id": "p1", "values": {"status": "Done", "When": "2026-12-05"}},
        "before": before, "result": {}}))
    assert sent == [("Bills", "p1", {"Status": "To do", "When": "2026-12-01/2026-12-03"})]
    assert "Status" in note


def test_delete_comes_back_out_of_the_trash(monkeypatch):
    restored = []

    async def restore_page(page_id):
        restored.append(page_id)
        return {"id": page_id, "url": None, "title": "Rent"}
    monkeypatch.setattr(client, "restore_page", restore_page)
    asyncio.run(tool("notion_delete").undo({"input": {"page_id": "p1"}, "before": {"title": "Rent"}, "result": {}}))
    assert restored == ["p1"]
    assert tool("notion_delete").effect == "delete" and tool("notion_query").effect == "read"


def test_dashboard_delete_goes_through_changes(monkeypatch):
    from app.plugins.notion import routes
    calls = []

    async def fake_call(spec, args, via=None):
        calls.append((spec.name, args, via))
        return {"trashed": args["page_id"]}
    monkeypatch.setattr(routes.changes, "call", fake_call)
    out = asyncio.run(routes.delete_row("Bills", "p1"))
    assert out == {"trashed": "p1"}
    assert calls == [("notion_delete", {"page_id": "p1"}, "Dashboard")]
