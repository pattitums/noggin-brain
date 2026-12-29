from fastapi import APIRouter
from pydantic import BaseModel

from . import context, steps

router = APIRouter()


@router.get("/steps")
async def list_steps():
    """The writing steps and the section each one writes."""
    return steps.steps()


@router.get("/context")
async def gather(topic: str, limit: int | None = None):
    """What the owner already wrote on a topic: notes, Capacities, Notion and memories, with excerpts and links."""
    return await context.gather(topic, limit)


@router.get("/related")
async def related(ref: str, source: str = "notes", limit: int = 10):
    """Items nearest in meaning to one note (by path or name), each marked linked or not."""
    return await context.related(ref, source, limit)


class RunIn(BaseModel):
    step: str
    title: str = ""
    text: str = ""
    topic: str | None = None


@router.post("/run")
async def run(body: RunIn):
    """Run one writing step on a piece and return the Markdown for its section."""
    return await steps.run(body.step, body.title, body.text, body.topic)
