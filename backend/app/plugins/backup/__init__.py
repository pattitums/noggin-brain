"""Backups: a daily copy of Noggin's database (memories, chats, activity, tokens,
synced documents) in a folder outside the data volume, with old copies pruned."""

from ...core.plugin import Job, Plugin, SetupGuide, Status
from . import service
from .routes import router
from .settings import settings


def status() -> Status:
    s = settings()
    if not service.mounted():
        return Status("ready", f"{s.dir} isn't a mounted folder: copies are lost when the container is "
                               "rebuilt. Mount one (see docs/setup.md).")
    backups = service.list_backups()
    last = f"last {backups[0]['taken']}, {len(backups)} kept" if backups else "no copy yet"
    return Status("ready", f"Daily at {s.at} to {s.dir} ({last})")


def setup_guide() -> SetupGuide:
    return SetupGuide(
        steps=[
            "Nothing to connect: a copy of the database is made every day and old ones are pruned.",
            "Copies go to ./backups next to docker-compose.yml. To use another folder, set BACKUP_PATH in .env "
            "and run `docker compose up -d`.",
        ],
        fields=["BACKUP_AT", "BACKUP_KEEP"],
        optional=True,
    )

plugin = Plugin(
    id="backup",
    name="Backups",
    description="A daily copy of Noggin's database, with old copies pruned.",
    router=router,              # mounted at /api/backup/
    jobs=[Job("backup", "Copy Noggin's database to the backups folder", settings().at, service.run_job)],
    status=status,
    setup=setup_guide,
)
