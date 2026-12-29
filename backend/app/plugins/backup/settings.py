"""Settings for the Backups plugin, read from BACKUP_* in .env."""


from pydantic_settings import BaseSettings, SettingsConfigDict

from ...core.spaces import per_space


class BackupSettings(BaseSettings):
    model_config = SettingsConfigDict(env_file=".env", env_prefix="BACKUP_", extra="ignore")

    # Folder inside the backend for the copies. docker-compose.yml mounts BACKUP_PATH
    # (default ./backups next to docker-compose.yml) here, so they live outside the data volume.
    dir: str = "/backups"
    at: str = "02:30"        # BACKUP_AT: daily time (local), before the nightly syncs
    keep: int = 14           # newest daily copies to keep; 0 keeps every copy
    keep_monthly: int = 6    # also keep the first copy of each of this many recent months


# Per space (core/spaces.py): another space reads its own WORK_... values.
settings = per_space(BackupSettings, {"dir": "/backups/{space}"})


# Plain-word help for the Settings tab (core/settings_page.py): name, what it does, example, where to get it.
EXPLAIN = {
    "dir": {
        "label": "Backup folder inside Noggin",
        "what": "Where Noggin writes its daily copies. Leave it as is: to choose the folder on your computer, "
                "set BACKUP_PATH in .env instead.",
        "example": "/backups",
    },
    "at": {
        "label": "Backup time",
        "what": "When the daily copy of your Noggin is made, in your time zone. Pick a time when the computer is on "
                "but you're not using it.",
        "example": "02:30",
    },
    "keep": {
        "label": "Daily copies to keep",
        "what": "How many of the newest daily copies to keep. Older ones are deleted to save space. 0 keeps every copy.",
        "example": "14 (two weeks)",
    },
    "keep_monthly": {
        "label": "Monthly copies to keep",
        "what": "Also keeps one copy from each recent month, so you can go back further than the daily copies.",
        "example": "6 (half a year)",
    },
}
