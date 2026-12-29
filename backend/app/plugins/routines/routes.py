from fastapi import APIRouter
from pydantic import BaseModel

from . import manage, runner, store

router = APIRouter()


class RoutineIn(BaseModel):
    name: str | None = None
    schedule: dict | None = None
    steps: list | None = None
    prompt: str | None = None
    level: str | None = None
    notify: bool | None = None
    enabled: bool | None = None


@router.get("")
async def list_routines():
    """Every routine in this space, with its schedule in words, next runs and last result."""
    return [manage.view(r) for r in store.all_routines()]


@router.post("")
async def add(body: RoutineIn):
    return manage.create(body.model_dump(exclude_none=True))


@router.get("/tools")
async def tools():
    """The tools a step can call here, with their inputs, for the dashboard's step picker."""
    return [{"name": t.name, "description": t.description, "input_schema": t.input_schema}
            for t in runner.toolbox().values()]


@router.get("/placeholders")
async def placeholders():
    """The dates steps and prompts can use, with today's values."""
    return runner.dates(runner.now().date())


@router.put("/{routine_id}")
async def change(routine_id: str, body: RoutineIn):
    return manage.change(routine_id, body.model_dump(exclude_none=True))


@router.delete("/{routine_id}")
async def delete(routine_id: str):
    r = manage.get(routine_id)
    store.delete(r["id"])
    return {"ok": True}


@router.post("/{routine_id}/run")
async def run_now(routine_id: str):
    """Runs it now and waits for the result (an AI routine can take a minute)."""
    r = manage.get(routine_id)
    if runner.is_running(r["id"]):
        return await runner.start(r, "manual")
    return await runner.run(r, "manual")


@router.get("/{routine_id}/runs")
async def runs(routine_id: str, limit: int = 10):
    return store.runs(manage.get(routine_id)["id"], limit)
