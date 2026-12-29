"""Checking and saving skills: shared by the brain tools and the REST routes."""

from ...core import db
from ...core.errors import ConnectorError
from . import store

MAX_STEPS_CHARS = 8000


def _bad(msg: str) -> ConnectorError:
    return ConnectorError(msg, status=400)


def clean(data: dict) -> dict:
    name = " ".join(str(data.get("name") or "").split())[:80]
    use_when = " ".join(str(data.get("when") or data.get("use_when") or "").split())[:300]
    steps = str(data.get("steps") or "").strip()
    if not name:
        raise _bad("A skill needs a name, such as \"Weekly review\".")
    if not steps:
        raise _bad("A skill needs its steps: what to do, in order.")
    if len(steps) > MAX_STEPS_CHARS:
        raise _bad(f"The steps are too long (over {MAX_STEPS_CHARS} characters). Keep a skill to one procedure.")
    return {"name": name, "use_when": use_when, "steps": steps}


def save(data: dict, source: str = "brain", chat_id: str | None = None) -> tuple[dict, bool]:
    """Adds a skill, or replaces the one with the same name (a suggested one becomes active).
    Returns (skill, True if it was new)."""
    fields = clean(data)
    current = store.find(fields["name"], status=None)
    if current:
        skill = store.update(current["id"], **fields, status="active")
        db.log_activity("skills", "update", f"Updated the skill {skill['name']}")
        return skill, False
    skill = store.create(**fields, source=source, chat_id=chat_id)
    db.log_activity("skills", "add", f"Saved the skill {skill['name']}")
    return skill, True


def change(skill_id: str, data: dict) -> dict:
    """The owner's edit from the Skills tab: only the fields given."""
    current = get(skill_id)
    merged = {"name": current["name"], "when": current["use_when"], "steps": current["steps"]}
    merged.update({k: v for k, v in data.items() if v is not None})
    fields = clean(merged)
    other = store.find(fields["name"], status=None)
    if other and other["id"] != current["id"]:
        raise _bad(f"There is already a skill called {other['name']}.")
    skill = store.update(current["id"], **fields)
    db.log_activity("skills", "update", f"Edited the skill {skill['name']}")
    return skill


def get(ref: str, status: str | None = None) -> dict:
    skill = store.find(ref, status=status)
    if not skill:
        raise ConnectorError(f"No skill called {ref!r}. skills_list shows the saved ones.", status=404)
    return skill


def keep(skill_id: str, data: dict | None = None) -> dict:
    s = get(skill_id, status="suggested")
    if data:
        change(s["id"], data)
    skill = store.update(s["id"], status="active")
    db.log_activity("skills", "add", f"Kept the suggested skill {skill['name']}")
    return skill


def skip(skill_id: str) -> dict:
    return store.update(get(skill_id, status="suggested")["id"], status="skipped")


def brief(s: dict) -> dict:
    return {"id": s["id"], "name": s["name"], "when": s["use_when"], "uses": s["uses"], "last_used": s["last_used"]}
