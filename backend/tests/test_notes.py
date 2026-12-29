import pytest

from app.core.errors import ConnectorError
from app.plugins.notes import settings as notes_settings
from app.plugins.notes import vault

NOTE = """---
title: Episode 12
tags: [podcast, episode]
status: draft
---

# Episode 12

Talk about [[Jeepney Routes|jeepneys]] and #research ideas.
"""


@pytest.fixture
def notes(tmp_path, monkeypatch):
    kp = tmp_path / "Podcast"
    (kp / "Episodes").mkdir(parents=True)
    (kp / ".obsidian").mkdir()
    (kp / ".obsidian" / "app.json").write_text("{}")
    (kp / "Episodes" / "Ep 12.md").write_text(NOTE)
    (kp / "Jeepney Routes.md").write_text("Routes in Manila. See [[Ep 12]].\n")
    (tmp_path / "Work").mkdir()
    (tmp_path / "Work" / "Jeepney Routes.md").write_text("A different note with the same name.\n")
    monkeypatch.setenv("NOTES_ROOT", str(tmp_path))
    monkeypatch.setenv("NOTES_OBSIDIAN_VAULTS", "Podcast=Projects/Podcast")
    monkeypatch.setenv("NOTES_READ_ONLY", "Work")
    notes_settings.settings.cache_clear()
    vault.sync(force=True)
    yield tmp_path
    notes_settings.settings.cache_clear()


def test_sources_and_search(notes):
    assert [s["name"] for s in vault.source_list()] == ["Podcast", "Work"]
    hits = vault.search("jeepneys")
    assert hits[0]["path"] == "Podcast/Episodes/Ep 12.md"
    assert set(hits[0]["tags"]) == {"podcast", "episode", "research"}
    assert {h["source"] for h in vault.search("jeepney")} == {"Podcast", "Work"}
    assert [h["path"] for h in vault.search("routes", source="Work")] == ["Work/Jeepney Routes.md"]
    assert vault.search(tag="research")[0]["title"] == "Episode 12"


def test_read_links_backlinks_and_obsidian_url(notes):
    n = vault.read("Ep 12")
    assert n["frontmatter"]["status"] == "draft"
    # The wikilink resolves inside its own source, not to Work's note of the same name.
    assert n["outlinks"] == [{"name": "Jeepney Routes", "path": "Podcast/Jeepney Routes.md"}]
    assert n["backlinks"] == [{"path": "Podcast/Jeepney Routes.md", "title": "Jeepney Routes"}]
    assert n["url"] == "obsidian://open?vault=Projects&file=Podcast%2FEpisodes%2FEp%2012"


def test_append_keeps_existing_text_byte_for_byte(notes):
    p = notes / "Podcast" / "Episodes" / "Ep 12.md"
    before = p.read_bytes()
    vault.append("Ep 12", "- new idea", heading="Captured")
    after = p.read_bytes()
    assert after.startswith(before) and after.endswith(b"\n## Captured\n\n- new idea\n")
    assert vault.search("new idea")[0]["path"] == "Podcast/Episodes/Ep 12.md"


def test_create_never_overwrites_and_respects_read_only(notes):
    out = vault.create("Ep 13: Ferries?", "Draft", tags=["podcast"], folder="Episodes")
    assert out["path"] == "Podcast/Episodes/Ep 13 Ferries.md"
    text = (notes / out["path"]).read_text()
    assert text.startswith("---\ntags:\n- podcast\n---\n\nDraft")
    with pytest.raises(ConnectorError) as e:
        vault.create("Ep 13: Ferries?", "again", folder="Episodes")
    assert e.value.status == 409
    with pytest.raises(ConnectorError) as e:
        vault.append("Work/Jeepney Routes.md", "x")
    assert e.value.status == 403


def test_paths_cannot_escape_or_touch_hidden_files(notes):
    for bad in ["../secret", "Podcast/.obsidian/app", "Nope/x"]:
        with pytest.raises(ConnectorError):
            vault.safe_path(bad)


def test_deleted_files_leave_the_index(notes):
    (notes / "Work" / "Jeepney Routes.md").unlink()
    vault.sync(force=True)
    assert vault.search("routes", source="Work") == []


def test_edit_whole_note(notes):
    n = vault.read("Podcast/Episodes/Ep 12.md")
    assert n["text"] == NOTE and not n["read_only"]
    edited = NOTE.replace("status: draft", "status: done") + "\nNew line.\n"
    out = vault.save(n["path"], edited, n["version"])
    assert out["changed"] and out["version"] != n["version"]
    assert (notes / "Podcast" / "Episodes" / "Ep 12.md").read_text() == edited
    assert not list((notes / "Podcast" / "Episodes").glob(".*kms-save"))
    again = vault.read("Podcast/Episodes/Ep 12.md")
    assert again["frontmatter"]["status"] == "done" and again["version"] == out["version"]
    assert vault.save(n["path"], edited, out["version"])["changed"] is False


def test_edit_refuses_stale_version(notes):
    n = vault.read("Podcast/Episodes/Ep 12.md")
    f = notes / "Podcast" / "Episodes" / "Ep 12.md"
    f.write_text(NOTE + "\nWritten in Obsidian meanwhile.\n")
    with pytest.raises(ConnectorError) as e:
        vault.save(n["path"], "my edit\n", n["version"])
    assert e.value.status == 409
    assert "meanwhile" in f.read_text()


def test_edit_refuses_read_only_and_outside(notes):
    n = vault.read("Work/Jeepney Routes.md")
    assert n["read_only"]
    with pytest.raises(ConnectorError) as e:
        vault.save(n["path"], "x\n", n["version"])
    assert e.value.status == 403
    with pytest.raises(ConnectorError):
        vault.save("Podcast/../Work/Jeepney Routes.md", "x\n", n["version"])
    with pytest.raises(ConnectorError) as e:
        vault.save("Podcast/Missing.md", "x\n", "abc")
    assert e.value.status == 404


def test_link_targets_for_the_picker(notes):
    hits = vault.link_targets("jeep")
    assert [(h["wikilink"], h["scope"]) for h in hits][:2] in (
        [("Jeepney Routes", "Podcast"), ("Jeepney Routes", "Work")], [("Jeepney Routes", "Work"), ("Jeepney Routes", "Podcast")])
    by_scope = {h["scope"]: h for h in hits}
    assert by_scope["Podcast"]["url"].startswith("obsidian://open?") and by_scope["Podcast"]["label"] == "Obsidian"
    assert by_scope["Work"]["kind"] == "noggin" and by_scope["Work"]["label"] == "Noggin"
    ep = vault.link_targets("episode")[0]
    assert ep["title"] == "Episode 12" and ep["wikilink"] == "Ep 12" and ep["subtitle"] == "Podcast / Episodes"
    assert len(vault.link_targets("", limit=2)) == 2


def test_brain_edit_replaces_exact_text_once(notes):
    before = (notes / "Podcast" / "Jeepney Routes.md").read_text()
    out = vault.replace("Podcast/Jeepney Routes.md", "Routes in Manila", "Routes in Metro Manila")
    assert out["replaced"] == 1 and out["changed"]
    assert (notes / "Podcast" / "Jeepney Routes.md").read_text() == before.replace("Routes in Manila", "Routes in Metro Manila")
    with pytest.raises(ConnectorError, match="isn't in"):
        vault.replace("Podcast/Jeepney Routes.md", "Cebu", "x")
    with pytest.raises(ConnectorError, match="read-only"):
        vault.replace("Work/Jeepney Routes.md", "different", "x")


def _tool(name):
    from app.plugins.notes.tools import TOOLS
    return next(t for t in TOOLS if t.name == name)


async def _run(name, args):
    """Runs a notes tool the way the brain does, then returns what undo gets."""
    spec = _tool(name)
    before = await spec.before(args) if spec.before else None
    return spec, {"input": args, "before": before, "result": await spec.handler(args)}


def test_brain_note_changes_can_be_undone(notes):
    import asyncio
    path = notes / "Podcast" / "Jeepney Routes.md"
    original = path.read_text()
    spec, change = asyncio.run(_run("notes_edit", {"note": "Podcast/Jeepney Routes.md", "old_text": "Manila",
                                                   "new_text": "Cebu"}))
    assert "Cebu" in path.read_text()
    asyncio.run(spec.undo(change))
    assert path.read_text() == original
    spec, change = asyncio.run(_run("notes_append", {"note": "Podcast/Jeepney Routes.md", "text": "More."}))
    asyncio.run(spec.undo(change))
    assert path.read_text() == original
    spec, change = asyncio.run(_run("notes_create", {"title": "Fresh idea", "body": "x", "source": "Podcast"}))
    created = notes / change["result"]["path"]
    assert created.is_file()
    asyncio.run(spec.undo(change))
    assert not created.exists()


def test_undo_leaves_a_note_changed_since_alone(notes):
    import asyncio
    path = notes / "Podcast" / "Jeepney Routes.md"
    spec, change = asyncio.run(_run("notes_append", {"note": "Podcast/Jeepney Routes.md", "text": "From the brain."}))
    path.write_text(path.read_text() + "Typed in Obsidian afterwards.\n")
    with pytest.raises(ConnectorError, match="changed after"):
        asyncio.run(spec.undo(change))
    assert "Typed in Obsidian" in path.read_text()
    spec, change = asyncio.run(_run("notes_create", {"title": "Kept", "body": "x", "source": "Podcast"}))
    (notes / change["result"]["path"]).write_text("edited by hand\n")
    with pytest.raises(ConnectorError, match="changed since"):
        asyncio.run(spec.undo(change))


def test_note_text_goes_into_shared_search(notes, monkeypatch):
    from app.core import db
    db.execute("DELETE FROM documents WHERE source = 'notes'")
    vault.sync(force=True)  # unchanged files are still added when missing from the documents table
    docs = {d["ref"]: d for d in db.query("SELECT ref, title, text, url FROM documents WHERE source = 'notes'")}
    assert set(docs) == {"Podcast/Episodes/Ep 12.md", "Podcast/Jeepney Routes.md", "Work/Jeepney Routes.md"}
    assert docs["Podcast/Episodes/Ep 12.md"]["title"] == "Episode 12"
    assert "jeepneys" in docs["Podcast/Episodes/Ep 12.md"]["text"]
    assert "status: draft" not in docs["Podcast/Episodes/Ep 12.md"]["text"]  # body only, no frontmatter
    assert docs["Podcast/Episodes/Ep 12.md"]["url"].startswith("obsidian://open?vault=Projects")
    assert [d["ref"] for d in db.search_documents("jeepneys", source="notes")] == ["Podcast/Episodes/Ep 12.md"]

    (notes / "Podcast" / "Jeepney Routes.md").unlink()
    vault.sync(force=True)
    refs = {d["ref"] for d in db.query("SELECT ref FROM documents WHERE source = 'notes'")}
    assert "Podcast/Jeepney Routes.md" not in refs

    monkeypatch.setenv("NOTES_INDEX_TEXT", "false")
    notes_settings.settings.cache_clear()
    db.execute("DELETE FROM documents WHERE source = 'notes'")
    (notes / "Podcast" / "New.md").write_text("Fresh note.\n")
    vault.sync(force=True)
    assert db.query("SELECT ref FROM documents WHERE source = 'notes'") == []


def test_each_folder_says_whether_it_is_obsidian_or_noggin(notes, monkeypatch):
    # Podcast has a .obsidian folder; Work is a plain folder, so it holds Noggin's own notes.
    assert {s["name"]: s["kind"] for s in vault.source_list()} == {"Podcast": "obsidian", "Work": "noggin"}
    assert [h["source"] for h in vault.search(kind="noggin")] == ["Work"]
    assert {h["source"] for h in vault.search("jeepney", kind="obsidian")} == {"Podcast"}
    assert vault.search(kind="obsidian", source="Work") == []
    # A Noggin note opens in the Notes tab, not in Obsidian.
    n = vault.read("Work/Jeepney Routes.md")
    assert n["kind"] == "noggin" and n["url"].endswith("/?tab=notes&note=Work%2FJeepney%20Routes.md")
    assert "Podcast (Obsidian, 2 notes)" in vault.summary() and "Work (Noggin, 1 notes, read-only)" in vault.summary()
    # Without a .obsidian folder, naming the vault in NOTES_OBSIDIAN_VAULTS makes it Obsidian too.
    (notes / "Podcast" / ".obsidian" / "app.json").unlink()
    (notes / "Podcast" / ".obsidian").rmdir()
    assert vault.source_kinds()["Podcast"] == "obsidian"
    monkeypatch.setenv("NOTES_OBSIDIAN_VAULTS", "")
    notes_settings.settings.cache_clear()
    assert vault.source_kinds()["Podcast"] == "noggin"


def test_sources_route_says_where_new_notes_go(notes, monkeypatch):
    import asyncio

    from app.plugins.notes import routes
    monkeypatch.setenv("NOTES_NEW_NOTE_FOLDER", "/Inbox/")
    monkeypatch.setenv("NOTES_DEFAULT_SOURCE", "Podcast")
    notes_settings.settings.cache_clear()
    out = asyncio.run(routes.sources())
    assert out["new_note_folder"] == "Inbox"
    assert [s["name"] for s in out["sources"] if s["default"]] == ["Podcast"]


def test_rename_moves_the_file_sets_title_and_fixes_links(notes):
    p = notes / "Podcast" / "Episodes" / "Ep 12.md"
    (notes / "Podcast" / "Index.md").write_text(
        "See [[Ep 12#Intro|the episode]], ![[Episodes/Ep 12]] and `[[Ep 12]]` in code.\n")
    vault.sync(force=True)
    out = vault.rename("Podcast/Episodes/Ep 12.md", "Ep 12: Jeepneys", version=vault.read("Ep 12")["version"])
    new = notes / "Podcast" / "Episodes" / "Ep 12 Jeepneys.md"
    assert out["path"] == "Podcast/Episodes/Ep 12 Jeepneys.md" and not p.exists() and new.is_file()
    assert "title: 'Ep 12: Jeepneys'" in new.read_text() and "status: draft" in new.read_text()
    assert (notes / "Podcast" / "Index.md").read_text() == (
        "See [[Ep 12 Jeepneys#Intro|the episode]], ![[Episodes/Ep 12 Jeepneys]] and `[[Ep 12]]` in code.\n")
    assert (notes / "Podcast" / "Jeepney Routes.md").read_text() == "Routes in Manila. See [[Ep 12 Jeepneys]].\n"
    assert sorted(out["links_updated"]) == ["Podcast/Index.md", "Podcast/Jeepney Routes.md"]
    assert vault.read("Ep 12 Jeepneys")["backlinks"]


def test_rename_refuses_clashes_stale_versions_and_read_only(notes):
    with pytest.raises(ConnectorError) as e:
        vault.rename("Podcast/Episodes/Ep 12.md", "Ep 13", version="stale")
    assert e.value.status == 409
    (notes / "Podcast" / "Episodes" / "Taken.md").write_text("x\n")
    with pytest.raises(ConnectorError) as e:
        vault.rename("Podcast/Episodes/Ep 12.md", "Taken")
    assert e.value.status == 409
    with pytest.raises(ConnectorError) as e:
        vault.rename("Work/Jeepney Routes.md", "Other")
    assert e.value.status == 403
    assert (notes / "Podcast" / "Episodes" / "Ep 12.md").read_text() == NOTE


def test_rename_tool_undo_puts_name_title_and_links_back(notes):
    import asyncio
    from app.plugins.notes import tools
    t = {x.name: x for x in tools.TOOLS}["notes_rename"]
    result = asyncio.run(t.handler({"note": "Ep 12", "title": "Episode twelve"}))
    asyncio.run(t.undo({"result": result}))
    assert (notes / "Podcast" / "Episodes" / "Ep 12.md").read_text() == NOTE
    assert (notes / "Podcast" / "Jeepney Routes.md").read_text() == "Routes in Manila. See [[Ep 12]].\n"


def test_brain_saves_notes_locally_first(notes, monkeypatch):
    from app.plugins import notes as notes_plugin
    rule = notes_plugin.default_rule()
    assert "notes_create in the Podcast notes folder" in rule and "(the default)" in rule
    assert vault.writable_default() == "Podcast"
    monkeypatch.setenv("NOTES_DEFAULT_SOURCE", "Work")  # read-only: new notes still go somewhere writable
    notes_settings.settings.cache_clear()
    assert vault.writable_default() == "Podcast"
    assert vault.create("Loose idea")["path"] == "Podcast/Loose idea.md"
    monkeypatch.setenv("NOTES_READ_ONLY", "Work,Podcast")
    notes_settings.settings.cache_clear()
    assert notes_plugin.default_rule() is None


# --- answering while the folders are slow to look through ---

@pytest.fixture
def slow_disk(notes, monkeypatch):
    """Every note takes a while to reach, as on a big iCloud folder; returns a way to change that."""
    import time
    delay = {"s": 0.15}
    walk = vault._walk

    def slow(folder):
        for f in walk(folder):
            time.sleep(delay["s"])
            yield f

    monkeypatch.setattr(vault, "_walk", slow)
    monkeypatch.setattr(vault, "QUICK_WAIT", 0.02)
    yield delay
    for scan in list(vault._scans.values()):
        scan.result()


def _stale():
    vault._last_sync[vault.spaces.current()] = -1000.0


def test_search_answers_before_a_slow_scan_ends_and_the_scan_carries_on(notes, slow_disk):
    (notes / "Podcast" / "New.md").write_text("Routes by ferry\n")
    _stale()
    assert "Podcast/New.md" not in [h["path"] for h in vault.search("routes")]  # from the index as it was
    vault._scans[vault.spaces.current()].result()
    assert "Podcast/New.md" in [h["path"] for h in vault.search("routes")]


def test_nothing_found_waits_for_the_scan(notes, slow_disk):
    (notes / "Podcast" / "New.md").write_text("Pineapple\n")
    _stale()
    assert [h["path"] for h in vault.search("pineapple")] == ["Podcast/New.md"]
    (notes / "Podcast" / "Newer.md").write_text("Mango\n")
    _stale()
    assert vault.read("Newer")["path"] == "Podcast/Newer.md"


def test_own_changes_show_at_once_without_a_scan(notes, monkeypatch):
    monkeypatch.setattr(vault, "_scan", lambda: pytest.fail("looked through every folder"))
    vault._last_sync[vault.spaces.current()] = vault.time.monotonic()
    made = vault.create("Ferries", "Mango shake", source="Podcast")
    assert vault.search("mango")[0]["path"] == made["path"]
    vault.append(made["path"], "Durian")
    assert vault.search("durian")[0]["path"] == made["path"]
    version = vault.read(made["path"])["version"]
    vault.remove(made["path"], version)
    assert vault.search("mango") == []


def test_a_scan_keeps_what_noggin_wrote_meanwhile(notes, slow_disk):
    _stale()
    assert vault.refresh() is False  # under way
    made = vault.create("Ferries", "Mango shake", source="Podcast")
    vault.append("Podcast/Jeepney Routes.md", "Durian")
    vault._scans[vault.spaces.current()].result()
    paths = {r["path"] for r in vault.db.query("SELECT path FROM notes_index")}
    assert made["path"] in paths
    assert [h["path"] for h in vault.search("durian")] == ["Podcast/Jeepney Routes.md"]
