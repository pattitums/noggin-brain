"""Notes: folders of Markdown files, such as Obsidian vaults. Search,
read with links and backlinks, create, append, edit and rename. The brain's
changes can be undone; the owner can edit a whole note in the dashboard."""

import asyncio

from ...core.plugin import Chip, Plugin, SetupGuide, Status
from . import library, vault
from .routes import router
from .tools import TOOLS


async def link_search(q: str, limit: int) -> list[dict]:
    return await asyncio.to_thread(vault.link_targets, q, limit)


def status() -> Status:
    srcs = vault.sources()
    if not srcs and library.first_run():
        srcs = vault.sources()
    if not srcs:
        if library.configured():
            return Status("needs_setup", "Pick your notes folders in the Notes tab > Folders")
        return Status("needs_setup", "Set NOTES_LIBRARY_PATH in .env to your notes folder, then docker compose up -d (docs/setup.md)")
    return Status("ready", ", ".join(srcs))


def setup_guide() -> SetupGuide:
    return SetupGuide(
        steps=[
            "Your notes live in folders on the computer running Noggin. The backend sees one parent folder, "
            "your notes library, mounted at /library (see docs/setup.md, section 6).",
            "To use a folder outside the project, such as your iCloud Obsidian folder, set it as the library in "
            ".env or docker-compose.override.yml and run `docker compose up -d`. That part can't be done from here.",
            "Then open the **Notes** tab > **Folders** and pick, create or make read-only the folders to use. "
            "No restart needed.",
        ],
        fields=["NOTES_DEFAULT_SOURCE", "NOTES_READ_ONLY"],
    )


def default_rule() -> str | None:
    """Notes Noggin keeps itself are where things go when nothing else fits, ahead of Capacities
    and Notion, as long as there is a notes folder Noggin may write to."""
    folder = vault.writable_default()
    if not folder:
        return None
    return (f"A note, thought, idea, journal entry or anything else to keep: notes_create in the {folder} notes folder, "
            "or notes_append to a note it clearly belongs to (notes_search) (the default). It "
            "comes before Capacities and Notion: use those only when {owner} names them, or for a link or a row that "
            "fits one of their databases.")


async def _source_choices() -> list[str]:
    return vault.sources()


plugin = Plugin(
    id="notes",
    name="Notes",
    description="Markdown and Obsidian folders: search, read with backlinks, add and edit notes.",
    router=router,
    tools=TOOLS,
    status=status,
    context=vault.summary,
    link_search=link_search,
    setting_choices={"NOTES_DEFAULT_SOURCE": _source_choices},
    guidance=["Anything about a topic one of the Markdown notes folders covers (their names are in the context), or "
              "meant for {owner}'s Obsidian/Markdown notes: notes_search for a matching note and notes_append to it, "
              "or notes_create a new note in the right notes folder. Write Obsidian Markdown. To change what a note "
              "already says: notes_read, then notes_edit. To give a note a new title: notes_rename.",
              default_rule],
    chips=[Chip("note", "Note", "Put it in the Markdown notes: notes_append to the note it names or best fits "
                "(notes_search), or notes_create a new note in the right folder.", ["notes_create", "notes_append"])],
    setup=setup_guide,
)
