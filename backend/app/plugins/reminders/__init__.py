"""Bill reminders on the 15th and 30th, for the bills and loans the money plugin tracks."""

from fastapi import APIRouter

from ...core.plugin import Job, Plugin, SetupGuide, Status, ToolSpec, obj_schema
from ..money import status as money_status
from . import service
from .settings import settings

router = APIRouter()


@router.get("/upcoming")
async def upcoming():
    return await service.outstanding()


@router.post("/check")
async def check():
    return {"result": await service.check()}


async def _bills_due(a):
    return await service.outstanding()


def status() -> Status:
    s = money_status()
    if s.state != "ready":
        return Status("needs_setup", "Needs the money plugin: " + s.detail)
    return Status("ready", f"Checks daily at {settings().at}, {settings().lead_days} days ahead")


def setup_guide() -> SetupGuide:
    return SetupGuide(
        steps=["Nothing to connect: it reads the bills tracker from Money and notifies you before bills are due."],
        fields=["REMINDERS_AT", "REMINDERS_LEAD_DAYS"],
        optional=True,
    )

plugin = Plugin(
    id="reminders",
    name="Bill reminders",
    description="Reminds you of unpaid bills and loans around the 15th and 30th.",
    router=router,
    tools=[ToolSpec("bills_due", "Bills and loans not ticked as paid yet: due around the next 15th/30th, or late from "
                    "the last ones (days_left below 0).", obj_schema({}), _bills_due)],
    jobs=[Job("bill-reminders", "Notify about unpaid bills near the 15th and 30th", settings().at, service.check)],
    requires=["money"],
    status=status,
    setup=setup_guide,
)
