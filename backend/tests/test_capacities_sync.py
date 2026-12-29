import asyncio

from app.core import db
from app.core import sync as core_sync
from app.core.errors import ConnectorError
from app.plugins.capacities import client, sync  # this file is skipped if the plugin is removed

SPACE = {
    "a1": {"id": "a1", "structureId": "page", "title": "Remittance fees"},
    "a2": {"id": "a2", "structureId": "page", "title": "Trip ideas"},
    "img": {"id": "img", "structureId": "image", "title": "photo.png"},
}


def fake_client(monkeypatch, space, changed=(), broken=()):
    calls = {"markdown": []}

    async def structures():
        return {"structures": [{"id": "page", "title": "Page"}, {"id": "image", "title": "Image"}]}

    async def list_by_structure(sid):
        return [o for o in space.values() if o["structureId"] == sid]

    async def list_updated(from_iso, to_iso):
        return [space[r] for r in changed if r in space]

    async def get_markdown(ref):
        calls["markdown"].append(ref)
        if ref in broken:
            raise ConnectorError("gone", status=404)
        return f"# {space[ref]['title']}\n\nBody of {ref}"

    for name, fn in [("structures", structures), ("list_by_structure", list_by_structure),
                     ("list_updated", list_updated), ("get_markdown", get_markdown)]:
        monkeypatch.setattr(client, name, fn)
    return calls


def reset():
    db.delete_documents("capacities")
    core_sync.save_state("capacities", {})


def run(**kw):
    return asyncio.run(sync.run(pace=core_sync.Pace(0), **kw))


def test_first_run_copies_everything_then_only_changes(monkeypatch):
    reset()
    calls = fake_client(monkeypatch, SPACE)
    out = run()
    assert "3 updated" in out and "Full listing" in out
    assert sorted(calls["markdown"]) == ["a1", "a2", "img"]
    hits = db.search_documents("remittance", source="capacities")
    assert [h["ref"] for h in hits] == ["a1"]

    calls = fake_client(monkeypatch, SPACE, changed=["a2"])
    out = run(full=False)
    assert calls["markdown"] == ["a2"]
    assert out.startswith("1 updated")


def test_full_listing_removes_deleted_objects_and_skipped_types(monkeypatch):
    reset()
    fake_client(monkeypatch, SPACE)
    run()
    monkeypatch.setattr(sync, "_skipped_types", lambda: {"image"})
    space = {k: v for k, v in SPACE.items() if k != "a2"}
    calls = fake_client(monkeypatch, space)
    out = run(full=True)
    assert calls["markdown"] == []  # nothing new to fetch
    assert "2 removed" in out
    assert set(db.document_stamps("capacities")) == {"a1"}


def test_failed_objects_are_retried_next_run(monkeypatch):
    reset()
    fake_client(monkeypatch, SPACE, broken=["a2"])
    out = run()
    assert "1 skipped" in out
    assert core_sync.state("capacities")["retry"] == ["a2"]
    calls = fake_client(monkeypatch, SPACE)
    run(full=False)
    assert calls["markdown"] == ["a2"]
    assert "a2" in db.document_stamps("capacities")
    assert core_sync.state("capacities")["retry"] == []


def test_a_dropped_connection_skips_one_object_and_a_failed_listing_removes_nothing(monkeypatch):
    import httpx

    reset()
    fake_client(monkeypatch, SPACE)
    run()

    async def drops(ref):
        if ref == "a2":
            raise httpx.RemoteProtocolError("Server disconnected without sending a response.")
        return f"Body of {ref}"

    async def listing_fails(sid):
        if sid == "image":
            raise ConnectorError("boom", status=500)
        return [o for o in SPACE.values() if o["structureId"] == sid]

    space = {**SPACE, "a3": {"id": "a3", "structureId": "page", "title": "New"}}
    fake_client(monkeypatch, space, changed=["a2", "a3"])
    monkeypatch.setattr(client, "get_markdown", drops)
    monkeypatch.setattr(client, "list_by_structure", listing_fails)
    out = asyncio.run(sync.run(full=True, pace=core_sync.Pace(0, attempts=2, backoff=0)))
    assert "1 updated" in out and "1 skipped" in out and "nothing removed" in out
    assert set(db.document_stamps("capacities")) == {"a1", "a2", "a3", "img"}  # img kept although unlisted
    st = core_sync.state("capacities")
    assert st["retry"] == ["a2"] and st["full_pending"]
