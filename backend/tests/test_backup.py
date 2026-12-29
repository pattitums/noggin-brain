import asyncio
import gzip
import sqlite3
from pathlib import Path

import pytest
from fastapi.testclient import TestClient

from app.core import db
from app.main import app
from app.plugins.backup import plugin, restore, service  # this file is skipped if the plugin is removed
from app.plugins.backup.settings import settings


@pytest.fixture
def bdir(tmp_path, monkeypatch):
    monkeypatch.setenv("BACKUP_DIR", str(tmp_path / "backups"))
    settings.cache_clear()
    yield tmp_path / "backups"
    settings.cache_clear()


def _touch(d: Path, *names):
    d.mkdir(parents=True, exist_ok=True)
    for n in names:
        (d / n).write_bytes(b"x")


def test_backup_is_listed_with_its_job():
    with TestClient(app) as c:
        assert "backup" in {p["id"] for p in c.get("/api/plugins").json()}
        assert "backup" in {j["id"] for j in c.get("/api/jobs").json()}


def test_backup_copies_a_sound_database(bdir):
    db.add_memory("Ana is my accountant")
    result = asyncio.run(plugin.jobs[0].handler())
    assert result.startswith("Saved kms-")
    files = list(bdir.glob("kms-*.db.gz"))
    assert len(files) == 1 and not list(bdir.glob(".*"))  # no temp files left
    raw = bdir / "check.db"
    raw.write_bytes(gzip.decompress(files[0].read_bytes()))
    texts = [r[0] for r in sqlite3.connect(raw).execute("SELECT text FROM memories")]
    assert "Ana is my accountant" in texts


def test_prune_keeps_newest_and_first_of_month(bdir, monkeypatch):
    monkeypatch.setenv("BACKUP_KEEP", "2")
    monkeypatch.setenv("BACKUP_KEEP_MONTHLY", "2")
    settings.cache_clear()
    _touch(bdir, "kms-2026-10-01-0230.db.gz", "kms-2026-10-02-0230.db.gz",
           "kms-2026-11-01-0230.db.gz", "kms-2026-11-02-0230.db.gz",
           "kms-2026-12-01-0230.db.gz", "kms-2026-12-02-0230.db.gz", "kms-2026-12-03-0230.db.gz",
           "notes.txt")
    removed = service.prune()
    left = sorted(p.name for p in bdir.iterdir())
    assert left == ["kms-2026-11-01-0230.db.gz", "kms-2026-12-01-0230.db.gz",
                    "kms-2026-12-02-0230.db.gz", "kms-2026-12-03-0230.db.gz", "notes.txt"]
    assert len(removed) == 3


def test_keep_zero_keeps_everything(bdir, monkeypatch):
    monkeypatch.setenv("BACKUP_KEEP", "0")
    settings.cache_clear()
    _touch(bdir, *(f"kms-2026-12-0{i}-0230.db.gz" for i in range(1, 6)))
    assert service.prune() == [] and len(list(bdir.iterdir())) == 5


def test_failed_backup_notifies(bdir, monkeypatch):
    def boom():
        raise OSError("disk full")
    monkeypatch.setattr(service, "_backup_sync", boom)
    with pytest.raises(OSError):
        asyncio.run(service.backup_now())
    assert any(n["title"] == "Backup failed" and "disk full" in n["body"] for n in db.list_notifications())


def test_routes_list_and_download(bdir):
    asyncio.run(service.backup_now())
    with TestClient(app) as c:
        listed = c.get("/api/backup/").json()["backups"]
        assert listed and listed[0]["name"].startswith("kms-")
        r = c.get(f"/api/backup/download/{listed[0]['name']}")
        assert r.status_code == 200 and gzip.decompress(r.content)[:15] == b"SQLite format 3"
        assert c.get("/api/backup/download/..%2Fkms.db").status_code == 404
        assert c.get("/api/backup/download/kms-2020-01-01-0000.db.gz").status_code == 404


def test_restore_puts_backup_back_and_keeps_the_old_db(bdir, tmp_path, monkeypatch):
    db.add_memory("before the backup")
    name = (asyncio.run(service.backup_now()))["name"]
    data = tmp_path / "data"
    monkeypatch.setenv("DATA_DIR", str(data))
    from app.core.config import get_settings
    get_settings.cache_clear()
    try:
        data.mkdir()
        sqlite3.connect(data / "kms.db").execute("CREATE TABLE junk(x)").connection.commit()
        restore.main([name])
        texts = [r[0] for r in sqlite3.connect(data / "kms.db").execute("SELECT text FROM memories")]
        assert "before the backup" in texts
        assert len(list(data.glob("kms.db.before-restore-*"))) == 1
        with pytest.raises(SystemExit):
            restore.main(["kms-1999-01-01-0000.db.gz"])
    finally:
        get_settings.cache_clear()
