"""Two-way sync in the core (core/twoway.py), with a made-up built-in and a made-up service.
Core tests import no plugin: the plugins here are built in the test."""

import asyncio
from datetime import datetime, timedelta, timezone

import pytest
from fastapi.testclient import TestClient

from app.core import db, twoway
from app.core.errors import ConnectorError
from app.core.plugin import Plugin, Pulled, Pushed, Remote, Sync, SyncHome
from app.main import app


def run(x):
    return asyncio.run(x)


def stamp(minutes=0):
    return (datetime.now(timezone.utc) + timedelta(minutes=minutes)).isoformat()


class Home:
    """A built-in keeping notes-like items in a dict."""

    def __init__(self):
        self.items: dict[str, dict] = {}
        self.refs: dict[str, str] = {}
        self.next = 1

    async def get(self, lid):
        return self.items.get(lid)

    async def apply(self, lid, item):
        if item is None:
            self.items[lid]["archived"] = True
            return lid
        if lid is None:
            lid, self.next = str(self.next), self.next + 1
        self.items[lid] = dict(item)
        twoway.changed("things", lid)  # ignored while a pull applies it
        return lid

    def add(self, title, **kw):
        lid, self.next = str(self.next), self.next + 1
        self.items[lid] = {"title": title, **kw}
        twoway.changed("things", lid)
        return lid

    def edit(self, lid, title):
        self.items[lid]["title"] = title
        twoway.changed("things", lid)

    def spec(self):
        return SyncHome("things", self.get, self.apply, lambda: [k for k, v in self.items.items() if not v.get("archived")],
                        refs=lambda c: dict(self.refs), id_fields=["parent"])


class Service:
    """An outside service: items by id, a change counter as the cursor."""

    def __init__(self):
        self.items: dict[str, dict] = {}
        self.changed_at: dict[str, int] = {}
        self.updated: dict[str, str] = {}
        self.clock = 0
        self.pushes = []
        self.fail: ConnectorError | None = None

    def put(self, eid, item, minutes=0):
        self.clock += 1
        self.items[eid] = item
        self.changed_at[eid] = self.clock
        self.updated[eid] = stamp(minutes)

    async def pull(self, cursor):
        since = int(cursor or 0)
        out = [Remote(e, self.items[e], self.updated[e]) for e, n in self.changed_at.items() if n > since]
        return Pulled(out, str(self.clock), cursor is None)

    async def push(self, op, eid, item):
        if self.fail:
            raise self.fail
        self.pushes.append((op, eid, item and item["title"]))
        if op == "delete":
            self.items[eid] = None
            return Pushed(None)
        eid = eid or f"x{len(self.items) + 1}"
        self.items[eid] = dict(item)
        self.updated[eid] = stamp()
        return Pushed(eid, self.updated[eid])  # the cursor isn't moved: the next pull doesn't see it


@pytest.fixture
def world(monkeypatch):
    for t in ("sync_links", "sync_log", "sync_conflicts"):
        db.execute(f"DELETE FROM {t}")
    db.execute("DELETE FROM kv WHERE key LIKE 'twoway:%'")
    home, svc = Home(), Service()
    builtin = Plugin(id="things", name="Things", description="", homes=[home.spec()])
    conn = Plugin(id="svc", name="Svc", description="", sync=[Sync("things", svc.pull, svc.push)])
    monkeypatch.setattr(twoway, "active_plugins", lambda space=None: {"things": builtin, "svc": conn})
    return home, svc, conn.sync[0]


def test_a_sync_becomes_a_job():
    p = Plugin(id="svc", name="Svc", description="", sync=[Sync("things", None, None, every_minutes=7)])
    assert [(j.id, j.every_minutes) for j in p.jobs] == [("svc-things-sync", 7)]
    assert p.info()["sync"] == ["things"]


def test_nothing_is_logged_without_a_connector(monkeypatch):
    db.execute("DELETE FROM sync_log")
    monkeypatch.setattr(twoway, "active_plugins", lambda space=None: {})
    twoway.changed("things", "1")
    assert db.query("SELECT count(*) AS n FROM sync_log")[0]["n"] == 0


def test_first_sync_pairs_copies_brings_new_ones_in_and_sends_local_ones_out(world):
    home, svc, spec = world
    copied = home.add("Copied before")
    home.refs = {"e1": copied, "gone": home.add("Copied, finished there since")}
    mine = home.add("Only in Noggin")
    svc.put("e1", {"title": "Copied before"})
    svc.put("e2", {"title": "Only in the service"})

    line = run(twoway.run("svc", spec))

    assert "out" in line
    titles = sorted(v["title"] for v in home.items.values())
    assert titles == ["Copied before", "Copied, finished there since", "Only in Noggin", "Only in the service"]
    assert home.items[home.refs["gone"]].get("archived")             # not in the service any more
    assert [p[2] for p in svc.pushes] == ["Only in Noggin"]           # no doubles of the copied ones
    assert twoway.link_of("things", "svc", mine) == "x3"


def test_changes_go_both_ways_without_echoes(world):
    home, svc, spec = world
    svc.put("e1", {"title": "Milk"})
    run(twoway.run("svc", spec))
    lid = next(iter(home.items))

    home.edit(lid, "Oat milk")
    run(twoway.run("svc", spec))
    assert svc.items["e1"]["title"] == "Oat milk"

    svc.pushes.clear()
    svc.put("e1", {"title": "Oat milk, 2 cartons"}, minutes=1)
    run(twoway.run("svc", spec))
    assert home.items[lid]["title"] == "Oat milk, 2 cartons"
    assert svc.pushes == []                                           # applying it sent nothing back
    assert run(twoway.run("svc", spec)).startswith("0 in")


def test_both_changed_newer_wins_and_the_other_can_be_put_back(world):
    home, svc, spec = world
    svc.put("e1", {"title": "Call the bank"})
    run(twoway.run("svc", spec))
    lid = next(iter(home.items))

    home.edit(lid, "Call the bank about the card")
    svc.put("e1", {"title": "Call the bank today"}, minutes=5)        # changed there later
    run(twoway.run("svc", spec))
    assert home.items[lid]["title"] == "Call the bank today"
    [c] = twoway.conflicts()
    assert (c["winner"], c["lost"]["title"]) == ("remote", "Call the bank about the card")
    assert ("upsert", "e1", "Call the bank about the card") not in svc.pushes

    run(twoway.undo(c["id"]))
    assert home.items[lid]["title"] == "Call the bank about the card"
    run(twoway.run("svc", spec))
    assert svc.items["e1"]["title"] == "Call the bank about the card"
    assert twoway.conflicts() == []


def test_local_newer_wins(world):
    home, svc, spec = world
    svc.put("e1", {"title": "Book"}, minutes=-10)
    run(twoway.run("svc", spec))
    lid = next(iter(home.items))
    svc.put("e1", {"title": "Book, there"}, minutes=-5)               # changed there earlier
    home.edit(lid, "Book, here")
    run(twoway.run("svc", spec))
    assert home.items[lid]["title"] == "Book, here" and svc.items["e1"]["title"] == "Book, here"
    assert twoway.conflicts()[0]["winner"] == "local"


def test_deleted_there_archives_here(world):
    home, svc, spec = world
    svc.put("e1", {"title": "Old"})
    run(twoway.run("svc", spec))
    svc.put("e1", None)
    run(twoway.run("svc", spec))
    assert next(iter(home.items.values()))["archived"]


def test_a_refused_change_is_listed_and_an_outage_waits(world):
    home, svc, spec = world
    run(twoway.run("svc", spec))
    home.add("Fine")
    svc.fail = ConnectorError("busy", status=503)
    assert "errors" in run(twoway.run("svc", spec))
    svc.fail = None
    run(twoway.run("svc", spec))
    assert [p[2] for p in svc.pushes] == ["Fine"]                    # sent once it was back

    lid = home.add("Bad")
    svc.fail = ConnectorError("nope", status=400)
    run(twoway.run("svc", spec))
    [c] = twoway.conflicts()
    assert c["winner"] == "failed" and "nope" in c["note"] and c["local_id"] == lid
    svc.fail = None
    run(twoway.undo(c["id"]))                                         # try again
    run(twoway.run("svc", spec))
    assert "Bad" in [p[2] for p in svc.pushes]


def test_routes_show_connections_and_conflicts(world):
    home, svc, spec = world
    svc.put("e1", {"title": "A"})
    run(twoway.run("svc", spec))
    lid = next(iter(home.items))
    home.edit(lid, "A here")
    svc.put("e1", {"title": "A there"}, minutes=5)
    run(twoway.run("svc", spec))
    with TestClient(app) as c:
        got = c.get("/api/sync").json()
        assert (got["connections"][0]["connector"], got["connections"][0]["on"]) == ("svc", True)
        cid = got["conflicts"][0]["id"]
        assert c.post(f"/api/sync/conflicts/{cid}/dismiss").json() == {"ok": True}
        assert c.post(f"/api/sync/conflicts/{cid}/dismiss").status_code == 404
        assert c.get("/api/sync").json()["conflicts"] == []


def test_parent_ids_are_swapped_both_ways_whatever_the_order(world):
    home, svc, spec = world
    svc.put("child", {"title": "Pack socks", "parent": "trip"})       # comes before its parent
    svc.put("trip", {"title": "Trip"})
    run(twoway.run("svc", spec))
    by_title = {v["title"]: k for k, v in home.items.items()}
    assert home.items[by_title["Pack socks"]]["parent"] == by_title["Trip"]

    lid = home.add("Pack the charger", parent=by_title["Trip"])
    run(twoway.run("svc", spec))
    sent = svc.items[twoway.link_of("things", "svc", lid)]
    assert sent["parent"] == "trip"
