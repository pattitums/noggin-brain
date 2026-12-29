"""Copy the SQLite database to a gzipped file, check it, and prune old copies.

The copy uses SQLite's online backup API, so it is consistent even while the
backend is writing. Files are named kms-YYYY-MM-DD-HHMM.db.gz in local time, so
sorting by name sorts by age."""

import asyncio
import gzip
import os
import re
import shutil
import sqlite3
from datetime import datetime
from pathlib import Path
from zoneinfo import ZoneInfo

from ...core import db
from ...core.config import get_settings
from .settings import settings

NAME = re.compile(r"^kms-(\d{4})-(\d{2})-(\d{2})-(\d{4})\.db\.gz$")


def backup_dir() -> Path:
    return Path(settings().dir)


def _now() -> datetime:
    return datetime.now(ZoneInfo(get_settings().timezone))


def _human(size: int) -> str:
    for unit in ("bytes", "KB", "MB", "GB"):
        if size < 1024 or unit == "GB":
            return f"{size:.0f} {unit}" if unit == "bytes" else f"{size:.1f} {unit}"
        size /= 1024
    return ""


def list_backups() -> list[dict]:
    """Backups in the folder, newest first."""
    d = backup_dir()
    if not d.is_dir():
        return []
    out = []
    for f in sorted(d.iterdir(), key=lambda p: p.name, reverse=True):
        m = NAME.match(f.name)
        if m and f.is_file():
            y, mo, da, hm = m.groups()
            out.append({"name": f.name, "size": f.stat().st_size, "size_text": _human(f.stat().st_size),
                        "taken": f"{y}-{mo}-{da} {hm[:2]}:{hm[2:]}"})
    return out


def check_file(path: Path) -> None:
    """Raise if a plain (not gzipped) SQLite file isn't a sound Noggin database."""
    c = sqlite3.connect(f"file:{path}?mode=ro", uri=True)
    try:
        result = c.execute("PRAGMA integrity_check").fetchone()[0]
        if result != "ok":
            raise ValueError(f"integrity check failed: {result}")
        c.execute("SELECT count(*) FROM memories").fetchone()
    finally:
        c.close()


def _backup_sync() -> dict:
    d = backup_dir()
    d.mkdir(parents=True, exist_ok=True)
    name = _now().strftime("kms-%Y-%m-%d-%H%M.db.gz")
    raw, part = d / ".backup.db.tmp", d / f".{name}.part"
    try:
        dst = sqlite3.connect(raw)
        try:
            db.conn().backup(dst)  # one step: a consistent snapshot of the whole database
        finally:
            dst.close()
        check_file(raw)
        with open(raw, "rb") as src, gzip.open(part, "wb", compresslevel=6) as out:
            shutil.copyfileobj(src, out)
        os.replace(part, d / name)  # only complete files ever get a backup name
    finally:
        for f in (raw, part):
            f.unlink(missing_ok=True)
    removed = prune()
    return {"name": name, "size": (d / name).stat().st_size, "removed": removed}


def prune() -> list[str]:
    """Delete copies beyond BACKUP_KEEP, sparing the first copy of each recent month."""
    s = settings()
    if s.keep <= 0:
        return []
    backups = list_backups()  # newest first
    keep = {b["name"] for b in backups[: s.keep]}
    first_of_month: dict[str, str] = {}
    for b in backups:  # newest to oldest, so the last one seen in a month is its first
        first_of_month[b["taken"][:7]] = b["name"]
    for month in sorted(first_of_month, reverse=True)[: max(s.keep_monthly, 0)]:
        keep.add(first_of_month[month])
    removed = []
    for b in backups:
        if b["name"] not in keep:
            (backup_dir() / b["name"]).unlink(missing_ok=True)
            removed.append(b["name"])
    return removed


async def backup_now() -> dict:
    try:
        r = await asyncio.to_thread(_backup_sync)
    except Exception as e:
        db.notify("backup", "Backup failed", f"Noggin's database wasn't copied to {settings().dir}: {e}",
                  key=f"backup-failed:{_now().date().isoformat()}")
        raise
    db.kv_set("backup:last", r["name"])
    return r


async def run_job() -> str:
    r = await backup_now()
    kept = len(list_backups())
    gone = f", removed {len(r['removed'])} old" if r["removed"] else ""
    return f"Saved {r['name']} ({_human(r['size'])}); {kept} kept{gone}"


def mounted() -> bool:
    """True when the folder is a mount (so copies outlive the container), or outside Docker."""
    d = backup_dir()
    if not Path("/.dockerenv").exists():
        return True
    while not d.exists() and d != d.parent:
        d = d.parent
    while d != d.parent:
        if os.path.ismount(d):
            return True
        d = d.parent
    return False
