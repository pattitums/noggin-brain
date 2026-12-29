"""Today: the dashboard's Today view (agenda, tasks, bills due and the daily note side by
side) and the morning brief, a short daily summary written to the Capacities daily note,
the dashboard and the widget. Uses whichever of calendar, feeds, tasks, reminders,
money and capacities are set up."""

from datetime import date

from fastapi import APIRouter

from ...core.config import local_today
from ...core.plugin import Job, Plugin, SetupGuide, Status, ToolSpec, obj_schema
from . import service
from .settings import settings

router = APIRouter()


@router.get("/today")
async def today():
    return service.stored(local_today())


@router.get("/view")
async def view(day: str | None = None, fresh: bool = False):
    """The Today view: agenda, tasks, bills due and the daily note, plus the stored brief.
    The sections are reused for a few minutes (BRIEF_VIEW_CACHE_SECONDS); `fresh=true` fetches them again.
    The brief itself is only written at BRIEF_AT or by POST /generate, never here."""
    return await service.today_view(date.fromisoformat(day) if day else None, fresh)


@router.get("/{day}")
async def on(day: str):
    return service.stored(date.fromisoformat(day))


@router.post("/generate")
async def generate():
    return await service.generate()


async def _brief(a):
    b = service.stored(local_today()) or await service.generate()
    return b["markdown"]


def setup_guide() -> SetupGuide:
    return SetupGuide(
        steps=["Nothing to connect: the Today view and the morning brief use whatever else you set up "
               "(calendar, tasks, bills, daily note). Pick when the brief is written."],
        fields=["BRIEF_AT"],
        optional=True,
    )

plugin = Plugin(
    id="brief",
    name="Morning brief",
    description="Today view (agenda, tasks, bills, daily note) and a short morning brief.",
    router=router,
    tools=[ToolSpec("morning_brief", "Today's morning brief (writes it if it hasn't been written yet).", obj_schema({}), _brief)],
    jobs=[Job("morning-brief", "Write the morning brief", settings().at, service.job)],
    status=lambda: Status("ready", f"Daily at {settings().at}"),
    setup=setup_guide,
)
