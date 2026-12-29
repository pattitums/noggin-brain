"""Put a backup back in place of the current database.

Stop the backend first, then run in a one-off container (docs/setup.md):
    docker compose stop backend
    docker compose run --rm --no-deps backend python -m app.plugins.backup.restore [NAME|latest]
    docker compose start backend

Without a name it lists the backups. The current database is kept beside the
restored one as kms.db.before-restore-<time>, so a restore can be undone."""

import gzip
import shutil
import sys
from datetime import datetime
from pathlib import Path

from ...core.config import get_settings
from . import service


def restore(name: str) -> Path:
    backups = service.list_backups()
    if not backups:
        raise SystemExit(f"No backups in {service.backup_dir()}")
    if name == "latest":
        name = backups[0]["name"]
    if name not in {b["name"] for b in backups}:
        raise SystemExit(f"No backup named {name} in {service.backup_dir()}")
    data = Path(get_settings().data_dir)
    data.mkdir(parents=True, exist_ok=True)
    target, incoming = data / "kms.db", data / "kms.db.restoring"
    with gzip.open(service.backup_dir() / name, "rb") as src, open(incoming, "wb") as out:
        shutil.copyfileobj(src, out)
    try:
        service.check_file(incoming)
    except Exception:
        incoming.unlink(missing_ok=True)
        raise
    kept = None
    if target.exists():
        kept = data / f"kms.db.before-restore-{datetime.now().strftime('%Y%m%d-%H%M%S')}"
        target.replace(kept)
    for extra in ("-journal", "-wal", "-shm"):
        (data / f"kms.db{extra}").unlink(missing_ok=True)
    incoming.replace(target)
    print(f"Restored {name} to {target}." + (f" The previous database is in {kept.name}." if kept else ""))
    return target


def main(argv: list[str]) -> None:
    if not argv:
        backups = service.list_backups()
        print(f"Backups in {service.backup_dir()} (newest first):" if backups else f"No backups in {service.backup_dir()}")
        for b in backups:
            print(f"  {b['name']}  {b['size_text']}")
        print("Restore one with: python -m app.plugins.backup.restore <name|latest>")
        return
    restore(argv[0])


if __name__ == "__main__":
    main(sys.argv[1:])
