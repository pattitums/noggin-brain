from pydantic import Field
from pydantic_settings import BaseSettings, SettingsConfigDict

from ...core.spaces import per_space


class NotionSettings(BaseSettings):
    model_config = SettingsConfigDict(env_file=".env", env_prefix="NOTION_", extra="ignore")

    token: str = Field("", json_schema_extra={"keywords": "connect integration sign in"})  # the internal integration secret from notion.so/my-integrations; share pages with it
    version: str = "2026-12-01"  # Notion API version; leave as is unless the docs say otherwise
    # NOTION_DATABASES: comma-separated "Label=database_id" pairs.
    databases: str = ""
    # NOTION_COLUMNS: the order of columns and form fields per database, as
    # "Label=Prop,Prop,...", with ";" between databases. Unlisted properties follow.
    columns: str = ""
    # Nightly copy into the local store, so the brain can search Notion offline.
    sync: bool = True  # NOTION_SYNC
    sync_at: str = "03:30"  # NOTION_SYNC_AT, local time
    sync_databases: str = ""  # NOTION_SYNC_DATABASES: labels to copy; empty = all of NOTION_DATABASES
    sync_pages: bool = True  # NOTION_SYNC_PAGES: also copy every other page shared with the integration
    sync_bodies: bool = True  # NOTION_SYNC_BODIES: copy page content, not only titles and properties
    sync_max_rows: int = 5000  # NOTION_SYNC_MAX_ROWS per database

    @property
    def db_map(self) -> dict[str, str]:
        out: dict[str, str] = {}
        for pair in filter(None, (p.strip() for p in self.databases.split(","))):
            label, _, db_id = pair.partition("=")
            if db_id.strip():
                out[label.strip()] = db_id.strip()
        return out

    @property
    def column_map(self) -> dict[str, list[str]]:
        out: dict[str, list[str]] = {}
        for part in filter(None, (p.strip() for p in self.columns.split(";"))):
            label, _, names = part.partition("=")
            cols = [n.strip() for n in names.split(",") if n.strip()]
            if label.strip() and cols:
                out[label.strip()] = cols
        return out


# Per space (core/spaces.py): another space reads its own WORK_... values.
settings = per_space(NotionSettings)


# Plain-word help for the Settings tab (core/settings_page.py): name, what it does, example, where to get it.
EXPLAIN = {
    "token": {
        "label": "Notion key",
        "what": "Lets Noggin read and change the Notion pages you share with it, and nothing else.",
        "example": "ntn_…",
        "get": "Go to notion.so/my-integrations, press New integration, then copy the Internal Integration Secret. "
               "In Notion, open each database, press ••• > Connections and add your integration.",
    },
    "version": {
        "label": "Notion API version",
        "what": "Which version of Notion's connection rules to use. Leave it as is.",
        "example": "2026-12-01",
    },
    "databases": {
        "label": "Notion databases",
        "what": "The Notion databases Noggin can use, each with a short name you choose: name, =, and the "
                "database's id, separated by commas.",
        "example": "Reading List=0123456789abcdef0123456789abcdef",
        "get": "Open the database as a full page and copy its link: the id is the 32 letters and numbers before \"?v=\".",
    },
    "columns": {
        "label": "Column order",
        "what": "The order of columns in the Notion tab and its forms, per database: name, =, columns separated by "
                "commas, with ; between databases. Columns you leave out come after.",
        "example": "Reading List=Title,Author,Status;Trips=Name,Date",
    },
    "sync": {
        "label": "Copy Notion every night",
        "what": "Keeps a copy of your Notion pages in Noggin so the brain can search them fast, even when Notion is down.",
    },
    "sync_at": {
        "label": "Nightly copy time",
        "what": "When the nightly copy of Notion runs, in your time zone.",
        "example": "03:30",
    },
    "sync_databases": {
        "label": "Databases to copy",
        "what": "Names from your Notion databases to copy each night, separated by commas. Empty copies them all.",
        "example": "Reading List",
    },
    "sync_pages": {
        "label": "Copy other pages too",
        "what": "Also copies pages that aren't in a database, as long as they're shared with your integration.",
    },
    "sync_bodies": {
        "label": "Copy what's written on pages",
        "what": "Copies the text inside each page, not only its title and columns. Turn off for a faster, smaller copy.",
    },
    "sync_max_rows": {
        "label": "Most rows to copy",
        "what": "The largest number of rows copied from one database each night, so a huge database can't slow things down.",
        "example": "5000",
    },
}
