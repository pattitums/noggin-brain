import asyncio

from app.plugins.google_calendar import client  # noqa: F401  (this file is skipped if the plugin is removed)


def test_google_calendar_aliases_names_and_colours(monkeypatch):
    from app.plugins.google_calendar import client as gcal
    import importlib
    gset_mod = importlib.import_module("app.plugins.google_calendar.settings")
    monkeypatch.setenv("GOOGLE_CALENDAR_IDS", "Personal=primary, abc123@group.calendar.google.com,Family=fam@group.calendar.google.com")
    monkeypatch.setenv("GOOGLE_CALENDAR_COLORS", "Family=#d6336c")
    gset_mod.settings.cache_clear()
    s = gset_mod.settings()
    assert s.aliases == {"primary": "Personal", "abc123@group.calendar.google.com": "", "fam@group.calendar.google.com": "Family"}

    class Resp:
        status_code = 200
        def json(self):
            return {"items": [
                {"id": "me@example.com", "primary": True, "summary": "me@example.com", "backgroundColor": "#9fe1e7"},
                {"id": "abc123@group.calendar.google.com", "summary": "Kids school", "backgroundColor": "#f83a22"},
                {"id": "fam@group.calendar.google.com", "summary": "Fam", "backgroundColor": "#7bd148"}]}

    class FakeClient:
        async def __aenter__(self): return self
        async def __aexit__(self, *a): return False
        async def get(self, *a, **k): return Resp()

    async def fake_client():
        return FakeClient()

    monkeypatch.setattr(gcal, "_client", fake_client)
    try:
        meta = asyncio.run(gcal.calendar_meta(refresh=True))
        assert [(m["name"], m["color"]) for m in meta.values()] == [
            ("Personal", "#9fe1e7"), ("Kids school", "#f83a22"), ("Family", "#d6336c")]
        assert gcal.resolve_calendar("family") == "fam@group.calendar.google.com"
        assert gcal.resolve_calendar("Kids school") == "abc123@group.calendar.google.com"
        assert gcal.resolve_calendar(None) == "primary"
        ev = gcal._simplify({"id": "e", "summary": "Swim", "start": {"date": "2026-12-05"}}, "fam@group.calendar.google.com")
        assert ev["calendar_name"] == "Family" and ev["color"] == "#d6336c"
    finally:
        gset_mod.settings.cache_clear()
        gcal._meta.clear()
