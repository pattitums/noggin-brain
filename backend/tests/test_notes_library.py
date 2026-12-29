import pytest

from app.core import db
from app.core.errors import ConnectorError
from app.plugins.notes import library, vault
from app.plugins.notes import settings as notes_settings


@pytest.fixture
def lib(tmp_path, monkeypatch):
    """A library folder like iCloud's Obsidian folder: one vault with a project
    folder inside it, plus an empty mounted-folders root with one mount."""
    icloud = tmp_path / "icloud"
    proj = icloud / "Projects" / "Podcast"
    proj.mkdir(parents=True)
    (icloud / "Projects" / ".obsidian").mkdir()
    (proj / "Ideas.md").write_text("Ferry routes episode.\n")
    (icloud / "Journal").mkdir()
    mounts = tmp_path / "mounts"
    (mounts / "Work").mkdir(parents=True)
    (mounts / "Work" / "Plan.md").write_text("Plan.\n")
    monkeypatch.setenv("NOTES_ROOT", str(mounts))
    monkeypatch.setenv("NOTES_LIBRARY", str(icloud))
    notes_settings.settings.cache_clear()
    db.kv_set(library.KEY, "{}")
    yield icloud
    db.kv_set(library.KEY, "{}")
    notes_settings.settings.cache_clear()


def test_browse_shows_folders_and_vaults(lib):
    top = library.browse("")
    assert [f["name"] for f in top["folders"]] == ["Journal", "Projects"]
    assert [f["vault"] for f in top["folders"]] == [False, True]
    inner = library.browse("Projects/Podcast")
    assert inner["vault"] == "Projects/Podcast"
    for bad in ["../", "Projects/.obsidian", "Nope"]:
        with pytest.raises(ConnectorError):
            library.browse(bad)


def test_pick_a_folder_then_search_write_and_open_in_obsidian(lib):
    library.add("Podcast", "Projects/Podcast")
    assert [s["name"] for s in vault.source_list()] == ["Podcast", "Work"]
    by = {s["name"]: s for s in vault.source_list()}
    assert by["Podcast"]["added"] == "dashboard" and by["Work"]["added"] == "mounted"
    hit = vault.search("ferry")[0]
    assert hit["path"] == "Podcast/Ideas.md"
    assert hit["url"] == "obsidian://open?vault=Projects&file=Podcast%2FIdeas"
    out = vault.create("Ep 1", "Draft", source="Podcast")
    assert (lib / "Projects" / "Podcast" / "Ep 1.md").read_text() == "Draft\n"
    vault.append(out["path"], "more")
    assert library.browse("Projects/Podcast")["source"] == "Podcast"


def test_read_only_rename_and_remove_keep_files(lib):
    library.add("Pod", "Projects/Podcast", read_only=True)
    with pytest.raises(ConnectorError) as e:
        vault.append("Pod/Ideas.md", "x")
    assert e.value.status == 403
    library.update("Pod", read_only=False, new_name="Podcast")
    vault.append("Podcast/Ideas.md", "x")
    library.remove("Podcast")
    assert vault.sources() == ["Work"]
    assert vault.search("ferry") == []
    assert (lib / "Projects" / "Podcast" / "Ideas.md").exists()


def test_names_must_be_new_and_safe(lib):
    with pytest.raises(ConnectorError) as e:
        library.add("Work", "Journal")  # a mounted folder already has that name
    assert e.value.status == 409
    for bad in ["a/b", ".hidden", ""]:
        with pytest.raises(ConnectorError):
            library.add(bad, "Journal")


def test_make_folder(lib):
    out = library.make_folder("Projects", "Recipes")
    assert out["path"] == "Projects/Recipes" and (lib / "Projects" / "Recipes").is_dir()
    with pytest.raises(ConnectorError):
        library.make_folder("Projects", "Recipes")
    with pytest.raises(ConnectorError):
        library.make_folder("..", "Out")


def test_browse_names_the_library_folder_on_the_computer(lib, monkeypatch):
    monkeypatch.setenv("NOTES_LIBRARY_HOST", "./notes")
    assert library.browse("")["host"] == "./notes"
    monkeypatch.delenv("NOTES_LIBRARY_HOST")
    assert library.browse("")["host"] == ""


def test_each_space_picks_its_own_folders_from_the_same_library(lib, monkeypatch):
    from app.core import config, spaces

    monkeypatch.setenv("SPACES", "Work")
    monkeypatch.setenv("WORK_NOTES_ROOT", str(lib.parent / "no-work-mounts"))
    monkeypatch.setenv("WORK_NOTES_LIBRARY", str(lib))  # in Docker both use the default, /library
    config.get_settings.cache_clear()
    spaces.reset()
    notes_settings.settings.cache_clear()
    try:
        library.add("Podcast", "Projects/Podcast")
        with spaces.use("work"):
            assert library.browse("")["configured"]
            assert "Podcast" not in vault.sources()
            library.add("Journal", "Journal")
            assert vault.sources() == ["Journal"]
            db.kv_set(library.KEY, "{}")
        assert "Journal" not in vault.sources() and "Podcast" in vault.sources()
    finally:
        monkeypatch.delenv("SPACES")
        config.get_settings.cache_clear()
        spaces.reset()
        notes_settings.settings.cache_clear()


def test_folders_can_be_switched_between_obsidian_and_noggin(lib):
    library.add("Podcast", "Projects/Podcast")
    library.add("Journal", "Journal")
    assert vault.source_kinds() == {"Journal": "noggin", "Podcast": "obsidian", "Work": "noggin"}
    library.update("Podcast", kind="noggin")
    assert vault.source_kinds()["Podcast"] == "noggin"
    assert vault.search("ferry")[0]["url"].endswith("/?tab=notes&note=Podcast%2FIdeas.md")
    with pytest.raises(ConnectorError) as e:
        library.update("Journal", kind="notion")
    assert e.value.status == 400


def test_start_noggin_notes_makes_a_folder_once(lib):
    out = library.start_noggin()
    assert out["created"] and (lib / "Noggin").is_dir()
    by = {s["name"]: s for s in vault.source_list()}
    assert by["Noggin"]["kind"] == "noggin" and by["Noggin"]["obsidian_vault"] is None
    vault.create("First thought", "Hello", source="Noggin")
    assert (lib / "Noggin" / "First thought.md").read_text() == "Hello\n"
    with pytest.raises(ConnectorError) as e:
        library.start_noggin()
    assert e.value.status == 409


def test_a_new_install_gets_its_own_notes_folder(tmp_path, monkeypatch):
    """An empty library on a new install: the Noggin folder is made and used without being asked.
    A library that already holds folders, or one where a folder was picked before, is left alone."""
    from app.plugins import notes

    empty = tmp_path / "empty"
    empty.mkdir()
    monkeypatch.setenv("NOTES_LIBRARY", str(empty))
    monkeypatch.setenv("NOTES_ROOT", str(tmp_path / "none"))
    notes_settings.settings.cache_clear()
    db.execute("DELETE FROM kv WHERE key = ?", (library.KEY,))
    assert notes.status().state == "ready"
    assert (empty / "Noggin").is_dir() and vault.sources() == ["Noggin"]
    assert vault.source_kinds() == {"Noggin": "noggin"}

    library.remove("Noggin")  # the owner stops using it: it isn't started again
    assert notes.status().state == "needs_setup"

    full = tmp_path / "full"
    (full / "My Vault").mkdir(parents=True)
    monkeypatch.setenv("NOTES_LIBRARY", str(full))
    notes_settings.settings.cache_clear()
    db.execute("DELETE FROM kv WHERE key = ?", (library.KEY,))
    assert notes.status().state == "needs_setup"
    assert not (full / "Noggin").exists()
    db.kv_set(library.KEY, "{}")
    notes_settings.settings.cache_clear()
