from pydantic import Field
from pydantic_settings import BaseSettings, SettingsConfigDict

from ...core.spaces import per_space


def _pairs(raw: str) -> dict[str, str]:
    out = {}
    for part in raw.split(","):
        if "=" in part:
            k, v = part.split("=", 1)
            out[k.strip()] = v.strip()
    return out


class NotesSettings(BaseSettings):
    model_config = SettingsConfigDict(env_file=".env", env_prefix="NOTES_", extra="ignore")

    # Every folder mounted under this directory is one notes source, named after
    # its mount point (docker-compose.override.yml: /Users/me/Notes/Podcast mounted at /notes/Podcast).
    root: str = "/notes"
    # Where the notes library is mounted inside the container. docker-compose.yml mounts
    # NOTES_LIBRARY_PATH (./notes by default) here; the Notes tab > Folders picks folders in it.
    library: str = Field("/library", json_schema_extra={"env_only": True})
    # Obsidian vault names for "Open in Obsidian" links, when they differ from the
    # source name: "Podcast=My Vault/Podcast,Work=Work notes".
    obsidian_vaults: str = ""
    # Where new notes go when no source is named: a source name. Empty means the first one.
    default_source: str = ""
    # Folder inside a source for notes Noggin creates. Empty means the source's top level.
    new_note_folder: str = ""
    # Sources Noggin may read but never write: "Archive,Work".
    read_only: str = ""
    # Put the text of your notes into Noggin's search, so recall finds them by meaning as it does
    # Capacities and Notion. Turn off to keep notes out of the shared index.
    index_text: bool = True

    @property
    def vault_names(self) -> dict[str, str]:
        return _pairs(self.obsidian_vaults)

    @property
    def read_only_sources(self) -> set[str]:
        return {s.strip() for s in self.read_only.split(",") if s.strip()}


# Per space (core/spaces.py): another space reads its own WORK_... values.
settings = per_space(NotesSettings, {"root": "/notes-{space}"})


# Plain-word help for the Settings tab (core/settings_page.py): name, what it does, example, where to get it.
EXPLAIN = {
    "root": {
        "label": "Notes folder inside Noggin",
        "what": "Where your notes folders appear inside Noggin. Leave it as is: pick folders in the Notes tab > Folders.",
        "example": "/notes",
    },
    "obsidian_vaults": {
        "label": "Obsidian vault names",
        "what": "Only if you use Obsidian and a folder's vault has a different name there. Makes \"Open in Obsidian\" "
                "links open the right vault: folder name, =, vault name.",
        "example": "Podcast=My Vault/Podcast",
    },
    "default_source": {
        "label": "Folder for new notes",
        "what": "Which notes folder gets new notes when you don't say. Leave it empty to use the first one.",
        "example": "Journal",
    },
    "new_note_folder": {
        "label": "Subfolder for new notes",
        "what": "A folder inside it where new notes go, such as an inbox you tidy later. Empty puts them at the top.",
        "example": "Inbox",
    },
    "read_only": {
        "label": "Folders Noggin must not change",
        "what": "Notes folders Noggin may read but never write to, separated by commas.",
        "example": "Archive,Work",
    },
    "index_text": {
        "label": "Search inside notes by meaning",
        "what": "Lets the brain find your notes by what they mean, like Capacities and Notion. "
                "Turn off to keep notes out of that search.",
    },
}
