import asyncio
from types import SimpleNamespace

from app.core import db
from app.core import sync as core_sync
from app.plugins.notion import client, sync  # this file is skipped if the plugin is removed

DS = {"id": "ds1", "properties": {"Name": {"id": "t", "type": "title"}, "Amount": {"id": "a", "type": "number"},
                                   "Tags": {"id": "g", "type": "multi_select"}}}


def settings(**kw):
    base = dict(db_map={"Expenses": "db1"}, sync_databases="", sync_pages=True, sync_bodies=True, sync_max_rows=100)
    return SimpleNamespace(**{**base, **kw})


def fake(monkeypatch, rows, pages, complete=True):
    calls = []

    async def data_source(label):
        return DS

    async def query(label, limit=25, **_):
        return rows

    async def search_pages():
        return pages, complete

    async def page_markdown(ref):
        calls.append(ref)
        return f"Notes for {ref}"

    for name, fn in [("data_source", data_source), ("query", query), ("search_pages", search_pages),
                     ("page_markdown", page_markdown)]:
        monkeypatch.setattr(client, name, fn)
    return calls


def row(ref, name, edited, amount=100):
    return {"id": ref, "url": f"https://example.com/{ref}", "last_edited": edited,
            "properties": {"Name": name, "Amount": amount, "Tags": ["food", "work"]}}


def run():
    return asyncio.run(sync.run(pace=core_sync.Pace(0)))


def test_rows_and_pages_are_copied_and_only_edits_refetched(monkeypatch):
    db.delete_documents("notion")
    monkeypatch.setattr(sync, "settings", lambda: settings())
    rows = [row("r1", "Lunch", "2026-12-01T10:00:00Z")]
    pages = [{"id": "p1", "title": "Remittance fees", "url": None, "last_edited": "2026-12-02T10:00:00Z"},
             {"id": "r1", "title": "Lunch", "url": None, "last_edited": "2026-12-01T10:00:00Z"}]
    calls = fake(monkeypatch, rows, pages)
    out = run()
    assert out.startswith("2 updated")
    assert sorted(calls) == ["p1", "r1"]
    doc = db.get_document(db.search_documents("lunch", source="notion")[0]["id"])
    assert "Database: Expenses" in doc["text"] and "Amount: 100" in doc["text"] and "Tags: food, work" in doc["text"]

    rows = [row("r1", "Lunch", "2026-12-05T10:00:00Z", amount=150)]
    calls = fake(monkeypatch, rows, pages)
    out = run()
    assert calls == ["r1"] and out.startswith("1 updated, 1 unchanged")


def test_deletes_only_after_a_complete_listing(monkeypatch):
    db.delete_documents("notion")
    monkeypatch.setattr(sync, "settings", lambda: settings())
    pages = [{"id": "p1", "title": "A", "url": None, "last_edited": "x"},
             {"id": "p2", "title": "B", "url": None, "last_edited": "x"}]
    fake(monkeypatch, [], pages)
    run()
    fake(monkeypatch, [], pages[:1], complete=False)
    assert "Nothing removed" in run()
    assert set(db.document_stamps("notion")) == {"p1", "p2"}
    fake(monkeypatch, [], pages[:1])
    assert "1 removed" in run()
    assert set(db.document_stamps("notion")) == {"p1"}


def test_row_text_skips_title_and_empty_values():
    assert sync.row_text("Bills", "Name", {"Name": "Rent", "Paid": True, "Note": "", "Due": None}) == \
        "Database: Bills\nPaid: yes"
