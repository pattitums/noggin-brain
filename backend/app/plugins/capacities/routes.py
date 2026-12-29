from datetime import date

from fastapi import APIRouter
from pydantic import BaseModel

from ...core import db
from ...core.config import local_today
from . import client

router = APIRouter()


@router.get("/search")
async def search(q: str, limit: int = 20):
    return await client.search(q, limit=limit)


@router.get("/objects/{object_id}")
async def read(object_id: str):
    return {"id": object_id, "markdown": await client.get_markdown(object_id)}


@router.get("/structures")
async def structures():
    return await client.structures()


class NoteIn(BaseModel):
    markdown: str


@router.get("/daily-note")
async def read_daily_note(day: str | None = None):
    """Today's daily note (or `day`, YYYY-MM-DD) as Markdown; markdown is null when it doesn't exist yet."""
    return await client.daily_note(date.fromisoformat(day) if day else local_today())


@router.post("/daily-note")
async def daily_note(note: NoteIn):
    await client.append_daily_note(note.markdown, "Note")
    db.log_activity("capacities", "daily_note", note.markdown[:300])
    return {"ok": True}


class LinkIn(BaseModel):
    url: str
    note: str | None = None


@router.post("/weblinks")
async def weblink(link: LinkIn):
    obj = await client.save_weblink(link.url, link.note)
    db.log_activity("capacities", "weblink", f"Saved link {link.url}", obj)
    return obj
