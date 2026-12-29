from fastapi import APIRouter
from pydantic import BaseModel

from . import lookback, manage, store, suggest
from .settings import settings

router = APIRouter()


class SkillIn(BaseModel):
    name: str | None = None
    when: str | None = None
    steps: str | None = None


@router.get("")
async def list_skills(status: str = "active"):
    """Skills in this space: active (most used first), suggested or skipped (newest first)."""
    return store.all_skills(status if status in store.STATUSES else "active")


@router.post("")
async def add(body: SkillIn):
    skill, _ = manage.save(body.model_dump(exclude_none=True), source="owner")
    return skill


@router.get("/suggest/status")
async def suggest_status():
    s = settings()
    return {"enabled": s.suggest, "idle_minutes": s.suggest_idle, "min_steps": s.suggest_min_steps,
            "last_run": suggest.last_run()}


@router.post("/suggest/run")
async def suggest_run(idle_minutes: float = 0):
    """Reads quiet chats for skills now (it also runs every few minutes)."""
    return await suggest.run(idle_minutes)


@router.get("/lookback/status")
async def lookback_status():
    """Whether Noggin looks back for habits, how often, and what the last look found."""
    s = settings()
    return {"enabled": s.lookback, "days": s.lookback_days, "every_days": s.lookback_every_days,
            "repeat_min": s.repeat_min, "last": lookback.last_look()}


@router.post("/lookback/run")
async def lookback_run(days: int | None = None):
    """Looks back now over the past `days` (default SKILLS_LOOKBACK_DAYS) for things done again and again."""
    return await lookback.look(days)


@router.put("/{skill_id}")
async def change(skill_id: str, body: SkillIn):
    return manage.change(skill_id, body.model_dump(exclude_none=True))


@router.post("/{skill_id}/keep")
async def keep(skill_id: str, body: SkillIn | None = None):
    """Keeps a suggested skill; send name, when or steps to change it first."""
    return manage.keep(skill_id, body.model_dump(exclude_none=True) if body else None)


@router.post("/{skill_id}/skip")
async def skip(skill_id: str):
    return manage.skip(skill_id)


@router.delete("/{skill_id}")
async def delete(skill_id: str):
    s = manage.get(skill_id)
    store.delete(s["id"])
    return {"ok": True}
