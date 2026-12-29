"""Routines: things the brain does on a schedule, set up from the chat or the Routines tab.
"Every Friday at 5pm, sum up my spending." A routine runs tool calls directly (no AI, no cost),
optionally has one cheap AI call write up the results, or hands a prompt to the brain with all
its tools. Results arrive as notifications. Each space has its own routines."""

from ...core.plugin import Chip, Job, Plugin, Status
from . import manage, runner, store
from .routes import router
from .tools import TOOLS


def _context() -> str | None:
    rs = [r for r in store.all_routines()]
    if not rs:
        return None
    return "Routines: " + "; ".join(manage.summary_line(r) for r in rs[:12])


def _status() -> Status:
    rs = store.all_routines()
    on = sum(1 for r in rs if r["enabled"])
    return Status("ready", f"{on} routine{'s' if on != 1 else ''} on" if rs else "No routines yet")


plugin = Plugin(
    id="routines",
    name="Routines",
    description="Things the brain does on a schedule, like a weekly spending summary. Plain data pulls use no AI.",
    router=router,
    tools=TOOLS,
    jobs=[Job("routines", "Run routines that are due", "00:00", runner.tick, every_minutes=1)],
    status=_status,
    context=_context,
    guidance=["Something to do on a schedule (\"every Friday at 5pm sum up my spending\", \"each morning list "
              "overdue tasks\"): routines_add. Use steps (tool calls, no AI) where they can do it, and a prompt only "
              "when the result needs writing up."],
    chips=[Chip("routine", "Routine", "Set this up as a routine with routines_add. Prefer steps (tool calls with no AI); "
                "add a prompt only if the result needs writing up.", tools=["routines_add"])],
)
