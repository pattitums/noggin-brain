"""Undo for the brain's changes to events in Google Calendar (test_calendar.py has Noggin's own)."""

import asyncio

from app.plugins.calendar import service
from app.plugins.calendar.tools import TOOLS

EVENT = {"id": "e1", "calendar": "primary", "title": "Dentist", "start": "2026-12-12T10:00:00+08:00",
         "end": "2026-12-12T11:00:00+08:00", "location": "Makati", "description": None}


def tool(name):
    return next(t for t in TOOLS if t.name == name)


def test_update_and_delete_undo(monkeypatch):
    seen = []

    async def update_event(*a, **k):
        seen.append(("update", a, k))
        return EVENT

    async def create_event(*a):
        seen.append(("create", a))
        return {**EVENT, "id": "e2"}

    async def delete_event(*a):
        seen.append(("delete", a))
    from app.plugins.google_calendar import client
    monkeypatch.setattr(service, "_google", lambda: client)
    monkeypatch.setattr(client, "update_event", update_event)
    monkeypatch.setattr(client, "create_event", create_event)
    monkeypatch.setattr(client, "delete_event", delete_event)

    asyncio.run(tool("calendar_update").undo({"input": {"event_id": "e1", "calendar": "Personal",
                                                        "start": "2026-12-13T10:00", "end": "2026-12-13T11:00"},
                                              "before": EVENT, "result": {}}))
    assert seen[-1] == ("update", ("e1", "primary"), {"title": None, "start": EVENT["start"], "end": EVENT["end"],
                                                      "description": None, "location": None})
    asyncio.run(tool("calendar_delete").undo({"input": {"event_id": "e1"}, "before": EVENT, "result": {}}))
    assert seen[-1] == ("create", ("Dentist", EVENT["start"], EVENT["end"], None, "Makati", "primary"))
    asyncio.run(tool("calendar_add").undo({"input": {}, "before": None, "result": EVENT}))
    assert seen[-1] == ("delete", ("e1", "primary"))
