"""Skills: procedures the brain worked out and saved, so the next time is done the same way.
"Save that as my weekly review." The brain lists the saved skills in its context and loads a
skill's steps with skills_use before following it. After a chat with a longer procedure goes
quiet, it may suggest a skill for the owner to keep or skip on the Skills tab. Each space has
its own skills."""

from ...core.plugin import Job, Plugin, Status
from . import lookback, store, suggest
from .routes import router
from .settings import settings
from .tools import TOOLS


def _context() -> str | None:
    skills = store.all_skills()
    waiting = len(store.all_skills("suggested"))
    if not skills and not waiting:
        return None
    limit = max(settings().listed, 1)
    lines = []
    if skills:
        named = "; ".join(f"{s['name']}" + (f" ({s['use_when']})" if s["use_when"] else "") for s in skills[:limit])
        more = f"; and {len(skills) - limit} more (skills_list)" if len(skills) > limit else ""
        lines.append(f"Saved skills. Before doing one, load its steps with skills_use: {named}{more}.")
    if waiting:
        lines.append(f"{waiting} suggested skill{'s' if waiting != 1 else ''} waiting for the owner on the Skills tab.")
    return " ".join(lines)


def _status() -> Status:
    n = len(store.all_skills())
    waiting = len(store.all_skills("suggested"))
    detail = f"{n} skill{'s' if n != 1 else ''}" if n else "No skills yet"
    return Status("ready", detail + (f", {waiting} suggested" if waiting else ""))


plugin = Plugin(
    id="skills",
    name="Skills",
    description="Procedures the brain worked out with you, saved so it does them the same way next time, like a weekly review.",
    router=router,
    tools=TOOLS,
    jobs=[Job("skills_suggest", "Suggest skills from chats that went quiet", "00:00", suggest.job, every_minutes=5),
          Job("skills_lookback", "Look back over past chats, captures and routines for things done again and again",
              "04:40", lookback.job)],
    status=_status,
    context=_context,
    guidance=[
        "A request a saved skill covers (they are listed under [Skills] in the context): skills_use first, then "
        "follow its steps.",
        "A way of doing something {owner} wants repeated (\"save that as my weekly review\", \"do it like this next "
        "time\"): skills_save. After you work through a longer procedure {owner} is likely to repeat, offer once to "
        "save it as a skill; save only if {owner} says yes.",
    ],
)
