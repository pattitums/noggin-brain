"""Capture: drop anything in one box and the brain files it (calendar, money,
Notion, Capacities, memory). Takes text, links and photos."""

from fastapi import APIRouter
from pydantic import BaseModel

from ...core.plugin import Plugin, Status
from . import service

router = APIRouter()


class CaptureIn(BaseModel):
    text: str = ""
    images: list[dict | str] = []   # data: URLs or {media_type, data}
    source: str = "dashboard"       # dashboard | widget | share


@router.post("")
async def capture(body: CaptureIn):
    return await service.capture(body.text, body.images, body.source)


@router.get("/recent")
async def recent(limit: int = 20):
    return service.recent(limit)


def status() -> Status:
    if not service.llm_configured():
        return Status("needs_setup", "Needs the brain: set ANTHROPIC_API_KEY")
    return Status("ready")


plugin = Plugin(
    id="capture",
    name="Capture",
    description="One box for anything: the brain files it in the right place.",
    router=router,
    status=status,
)
