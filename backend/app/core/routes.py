import asyncio
import json
import logging
import uuid

from fastapi import APIRouter, HTTPException, Request
from fastapi.responses import FileResponse, JSONResponse, StreamingResponse
from pydantic import BaseModel

from . import automemory, changes, chips, db, images, replies, scheduler, semantic, spaces, twoway, voice
from .config import get_settings
from .errors import ConnectorError
from .brain import brain
from .plugin import all_jobs

router = APIRouter(prefix="/api/brain")
log = logging.getLogger("kms.brain")


class ChatIn(BaseModel):
    message: str = ""
    conversation_id: str | None = None
    images: list[dict | str] = []  # photos: data: URLs or {media_type, data}, at most 4 (core/images.py)


def _photos(body: ChatIn) -> tuple[list, list[str]]:
    """The message's photos for the model, and the refs they are kept under for the chat history."""
    imgs = images.parse_all(body.images)
    if not body.message.strip() and not imgs:
        raise ConnectorError("Write a message or add a photo", status=400)
    return imgs, images.keep(imgs)


def _shown(body: ChatIn, imgs: list) -> str:
    """What the chat history shows for the message: a photo sent alone is labelled so."""
    if body.message.strip() or not imgs:
        return body.message
    return "Photo" if len(imgs) == 1 else f"{len(imgs)} photos"


@router.post("/chat")
async def chat(body: ChatIn):
    imgs, refs = _photos(body)
    try:
        r = await brain.chat(body.message, body.conversation_id, images=imgs or None, instructions=chips.steer(body.message))
    except Exception as e:  # LLM not configured, auth failure, rate limit, network...
        log.exception("brain chat failed")
        return JSONResponse({"error": f"Brain error: {e}"}, status_code=502)
    db.add_chat_turn(r["conversation_id"], _shown(body, imgs), r["reply"], r.get("tool_calls"), r.get("changes"), refs)
    return {**r, "images": refs}


# Turns that are still running after their stream closed (a phone locked, a tab went away):
# held here so they finish and are saved, and the reply is in Past chats.
_running: set[asyncio.Task] = set()


@router.post("/chat/stream")
async def chat_stream(body: ChatIn):
    """The same turn as /chat, sent as server-sent events while it happens: `text` pieces of
    the reply (after a `start` naming the conversation), `tool` and `tool_done` for each tool call, `restart` if the easy-tier model hands
    over, then `done` with what /chat returns (or `error`). A comment line every 15 s keeps
    proxies from closing a quiet stream. Photos are checked before the stream starts (400 if not valid)."""
    imgs, refs = _photos(body)
    queue: asyncio.Queue = asyncio.Queue()
    # Named up front and sent first, so a client that loses the stream can still find the chat.
    conv_id = body.conversation_id or uuid.uuid4().hex
    queue.put_nowait({"type": "start", "conversation_id": conv_id})

    async def turn():
        try:
            r = await brain.chat(body.message, conv_id, images=imgs or None, instructions=chips.steer(body.message),
                                 on_event=queue.put)
            db.add_chat_turn(r["conversation_id"], _shown(body, imgs), r["reply"], r.get("tool_calls"), r.get("changes"), refs)
            await queue.put({"type": "done", **r, "images": refs})
        except Exception as e:
            log.exception("brain chat failed")
            await queue.put({"type": "error", "error": f"Brain error: {e}"})

    task = asyncio.create_task(turn())
    _running.add(task)
    task.add_done_callback(_running.discard)

    async def events():
        while True:
            try:
                ev = await asyncio.wait_for(queue.get(), timeout=15)
            except TimeoutError:
                yield ": still working\n\n"
                continue
            yield f"data: {json.dumps(ev, default=str)}\n\n"
            if ev["type"] in ("done", "error"):
                return

    # X-Accel-Buffering tells nginx (and proxies like it) to pass each event on at once.
    return StreamingResponse(events(), media_type="text/event-stream",
                             headers={"Cache-Control": "no-cache", "X-Accel-Buffering": "no"})


# --- changes the brain made: confirm the ones waiting for an OK, undo the rest ---

@router.post("/transcribe")
async def transcribe(request: Request, lang: str = ""):
    """Speech to text through the owner's own server (VOICE_URL). The body is the recorded audio itself
    (audio/webm, audio/mp4, audio/ogg, audio/wav...); answers {"text"}."""
    audio = await request.body()
    return {"text": await voice.transcribe(audio, request.headers.get("content-type", ""), lang)}


class ChangesIn(BaseModel):
    ids: list[int]
    space: str | None = None  # a change made in another space (other_space) lives there


def _ids(raw: str | None) -> list[int]:
    try:
        return [int(x) for x in (raw or "").split(",") if x.strip()]
    except ValueError:
        raise HTTPException(400, "ids is a comma-separated list of numbers")


@router.get("/changes")
async def list_changes(ids: str | None = None, space: str | None = None, status: str | None = None, limit: int = 30):
    """The brain's recent changes in this space, newest first, or the ones named in `ids`:
    summary, status (pending, done, failed, cancelled, expired, undone) and can_undo."""
    with spaces.use(spaces.pick(space) if space else spaces.current()):
        return changes.get(_ids(ids)) if ids else changes.recent(min(limit, 200), status)


@router.post("/changes/confirm")
async def confirm_changes(body: ChangesIn):
    """Runs changes that were waiting for your OK."""
    with spaces.use(spaces.pick(body.space) if body.space else spaces.current()):
        return await changes.confirm(body.ids)


@router.post("/changes/cancel")
async def cancel_changes(body: ChangesIn):
    """Drops changes that were waiting for your OK."""
    with spaces.use(spaces.pick(body.space) if body.space else spaces.current()):
        return changes.cancel(body.ids)


@router.post("/changes/undo")
async def undo_changes(body: ChangesIn):
    """Reverses changes the brain made. One that can't be undone comes back with `error`."""
    with spaces.use(spaces.pick(body.space) if body.space else spaces.current()):
        return await changes.undo(body.ids)


@router.get("/chips")
async def quick_chips(limit: int = chips.SHOWN):
    """Quick prefixes for the chat input ("todo", "note"...), the ones used most in recent chats first."""
    return chips.ranked(limit)


# --- chat history ---

class ChatTitleIn(BaseModel):
    title: str


@router.get("/chats")
async def chats(q: str | None = None, limit: int = 50):
    """Past brain chats, newest first: id, title, a preview of the last message."""
    return db.list_chats(q, limit)


@router.get("/chats/{chat_id}")
async def chat_detail(chat_id: str):
    c = db.get_chat(chat_id)
    if not c:
        raise HTTPException(404, "No such chat")
    return c


@router.patch("/chats/{chat_id}")
async def rename_chat(chat_id: str, body: ChatTitleIn):
    if not body.title.strip():
        raise HTTPException(400, "Give the chat a title")
    if not db.rename_chat(chat_id, body.title):
        raise HTTPException(404, "No such chat")
    return db.get_chat(chat_id)


@router.delete("/chats/{chat_id}")
async def delete_chat(chat_id: str):
    db.delete_chat(chat_id)
    return {"ok": True}


class MemoryIn(BaseModel):
    text: str
    kind: str = "fact"


@router.get("/models")
async def models():
    """Every model in use: the ladder, the models each job tries and the last one that answered it,
    the embedding model, whether Ollama is reachable, and the last handoff to a bigger model."""
    from .brain import routing
    from .brain.providers.ollama import status
    s = get_settings()
    defaults = {"chat": routing.FRONTIER}
    if s.memory_suggest:
        defaults[automemory.TASK] = routing.LOCAL
    embed = {"provider": s.embed_provider, "model": semantic.model(), "mode": "semantic" if semantic.available()
             else "keyword"} if semantic.enabled() else None
    return {"frontier": {"provider": s.llm_provider, "model": s.llm_model},
            "local": await status(), "routes": routing.routes(), "last_fallback": routing.last_fallback,
            "embed": embed, **routing.overview(defaults)}


@router.get("/route")
async def route(task: str = "chat", tier: str = "frontier", images: bool = False):
    """Which models a job will try, in order, before it runs. Chat starts at the frontier unless
    LLM_ROUTES moves it; each model hands the job to the next if it fails or asks for help."""
    from .brain import routing
    return {"task": task, "models": [r.as_dict() for r in routing.plan(task, tier, images)],
            "escalate_tool": get_settings().llm_escalate_tool}


@router.get("/memories")
async def memories(q: str | None = None, limit: int = 50):
    """Recent memories, or those matching q by words or meaning."""
    if not q:
        return db.recent_memories(limit)
    return (await semantic.search(q, limit, kinds=("memory",)))["memories"]


@router.get("/search")
async def search(q: str, limit: int = 10, kinds: str = "memory,activity,document", source: str | None = None):
    """Memories, activity and documents matching q by words or meaning (what the recall tool uses)."""
    return await semantic.search(q, limit, tuple(k.strip() for k in kinds.split(",")), source)


@router.get("/index")
async def index_status():
    """Semantic search: the embedding model, whether it works, and how much is indexed."""
    return semantic.status()


@router.post("/index/run")
async def index_run():
    """Embeds what isn't indexed yet, now (it also runs in the background every minute)."""
    if not semantic.enabled():
        raise HTTPException(400, "Search by meaning is off: set EMBED_BUILTIN=true, or an EMBED_MODEL")
    semantic.retry_now()  # the owner asked: try the model again now
    n = await semantic.index_pending(limit=2000)
    return {"indexed": n, **semantic.status()}


@router.post("/memories")
async def add_memory(m: MemoryIn):
    return db.add_memory(m.text, m.kind, source="dashboard")


class MemoryEditIn(BaseModel):
    text: str | None = None
    kind: str | None = None


async def _memory_change(tool: str, args: dict):
    """Runs the brain's own memory tool, so the change is in the changes log with Undo."""
    from .brain import tools
    return await changes.call(tools.toolbox()[tool], args, via="Dashboard")


@router.patch("/memories/{memory_id}")
async def edit_memory(memory_id: int, body: MemoryEditIn):
    """Changes a memory's text or kind. Recorded under Changes, so it can be undone."""
    if body.text is not None and not body.text.strip():
        raise HTTPException(400, "A memory needs some text; use Forget to remove it")
    return await _memory_change("memory_update", {"id": memory_id, "text": body.text, "kind": body.kind})


@router.delete("/memories/{memory_id}")
async def delete_memory(memory_id: int):
    """Forgets a memory. Recorded under Changes, so Undo brings it back."""
    await _memory_change("memory_forget", {"id": memory_id})
    return {"ok": True}


class ReplyIn(BaseModel):
    kind: str                         # memory | activity (a capture is an activity entry)
    id: int
    message: str
    conversation_id: str | None = None


@router.post("/reply")
async def reply(body: ReplyIn):
    """Reply to a memory or a log entry (a capture): the brain acts on the reply with its tools, knowing
    what the item is and what was filed for it. Same answer as /chat; follow-ups pass conversation_id."""
    try:
        return await replies.reply(body.kind, body.id, body.message, body.conversation_id)
    except ConnectorError:
        raise
    except Exception as e:
        log.exception("reply failed")
        return JSONResponse({"error": f"Brain error: {e}"}, status_code=502)


@router.get("/images/{day}/{name}")
async def kept_image(day: str, name: str):
    """A photo kept from a capture (core/images.py), while it is still kept."""
    path = images.file(f"{day}/{name}")
    if not path:
        raise HTTPException(404, "That photo is no longer kept.")
    return FileResponse(path, headers={"Cache-Control": "private, max-age=86400"})


# --- memory suggestions (the brain suggests, the owner keeps or skips) ---

class KeepIn(BaseModel):
    text: str | None = None
    kind: str | None = None


@router.get("/suggestions")
async def suggestions(status: str = "pending", limit: int = 50):
    """Memories the brain suggested after chats, newest first, with the chat each came from."""
    return db.list_suggestions(status, limit)


@router.get("/suggestions/status")
async def suggestions_status():
    s = get_settings()
    return {"enabled": s.memory_suggest, "idle_minutes": s.memory_suggest_idle, "last_run": automemory.last_run}


@router.post("/suggestions/run")
async def suggestions_run(idle_minutes: float = 0):
    """Reads quiet chats now instead of waiting for the next minute (by default, every chat with unread turns)."""
    return await automemory.run(idle_minutes)


@router.post("/suggestions/{suggestion_id}/keep")
async def suggestion_keep(suggestion_id: int, body: KeepIn | None = None):
    """Saves the suggestion as a memory; send text or kind to change it first."""
    if body and body.text is not None and not body.text.strip():
        raise HTTPException(400, "The memory can't be empty")
    m = automemory.keep(suggestion_id, body.text if body else None, body.kind if body else None)
    if not m:
        raise HTTPException(404, "No such suggestion waiting")
    return m


@router.post("/suggestions/{suggestion_id}/skip")
async def suggestion_skip(suggestion_id: int):
    if not automemory.skip(suggestion_id):
        raise HTTPException(404, "No such suggestion waiting")
    return {"ok": True}


@router.get("/activity")
async def activity(limit: int = 30):
    return db.recent_activity(limit)



# --- notifications (also read by the phone widget) ---

notifications_router = APIRouter(prefix="/api/notifications")


@notifications_router.get("")
async def notifications(unread: bool = False, limit: int = 50):
    return db.list_notifications(unread, limit)


@notifications_router.post("/{notification_id}/read")
async def read_one(notification_id: int):
    db.mark_read(notification_id)
    return {"ok": True}


@notifications_router.post("/read-all")
async def read_all():
    db.mark_read()
    return {"ok": True}


# --- scheduled jobs ---

jobs_router = APIRouter(prefix="/api/jobs")
RUN_NOW_WAIT = 20  # seconds


@jobs_router.get("")
async def jobs():
    return scheduler.describe()


@jobs_router.post("/{job_id}/run")
async def run(job_id: str):
    job = next((j for j in all_jobs() if j.id == job_id), None)
    if not job:
        raise HTTPException(404, f"No job {job_id}")
    task = scheduler.start_job(job)
    try:
        # Wait a little, so quick jobs answer with their result; a long one keeps running
        # in the backend and the Schedule tab shows its result when it ends.
        return await asyncio.wait_for(asyncio.shield(task), timeout=RUN_NOW_WAIT)
    except asyncio.TimeoutError:
        return {"running": True, "result": "Still running in the background."}


# --- two-way sync between built-ins and outside services (core/twoway.py) ---

sync_router = APIRouter(prefix="/api/sync")


@sync_router.get("")
async def sync_overview():
    """Each connection (a connector syncing a built-in's items) and the conflicts not yet looked at."""
    return twoway.overview()


@sync_router.post("/conflicts/{conflict_id}/undo")
async def sync_undo(conflict_id: int):
    """Put the version that lost back; it goes out to the service with the next sync."""
    return await twoway.undo(conflict_id)


@sync_router.post("/conflicts/{conflict_id}/dismiss")
async def sync_dismiss(conflict_id: int):
    """Keep the version that won and take the conflict off the list."""
    return twoway.dismiss(conflict_id)
