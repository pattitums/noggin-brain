"""Tiny in-process scheduler for plugin jobs.

Checks every 30 seconds. A job is due when today matches its days of the month,
the local time is past its `at`, and it hasn't run yet today. The last run of
each job is kept in SQLite, so restarts don't repeat or skip a day.

With several spaces (core/spaces.py), each space runs its own plugins' jobs with its
own settings, and keeps its own last runs in its own database."""

import asyncio
import json
import logging
from datetime import datetime
from zoneinfo import ZoneInfo

from . import db, spaces
from .config import get_settings
from .plugin import Job, active_plugins

log = logging.getLogger("kms.scheduler")
TICK_SECONDS = 30
# Jobs running now, by space and id. Jobs run as tasks, so a long one (the first sync of a big
# space can take half an hour) neither blocks other jobs nor depends on a browser waiting.
_running: dict[str, asyncio.Task] = {}


def _now() -> datetime:
    return datetime.now(ZoneInfo(get_settings().timezone))


def last_run(job: Job) -> dict | None:
    """The most recent run, scheduled or manual."""
    raw = db.kv_get(f"job:{job.id}:last")
    return json.loads(raw) if raw else None


def is_due(job: Job, now: datetime) -> bool:
    if job.every_minutes:
        raw = db.kv_get(f"job:{job.id}:scheduled_at")
        try:
            last = datetime.fromisoformat(raw) if raw else None
        except ValueError:
            last = None
        # A few seconds of slack, so a 1-minute job isn't pushed to every 90 seconds by the 30-second tick.
        return last is None or (now - last).total_seconds() >= job.every_minutes * 60 - 5
    if job.days_of_month and now.day not in job.days_of_month:
        return False
    hh, mm = (int(x) for x in job.at.split(":"))
    if (now.hour, now.minute) < (hh, mm):
        return False
    # Manual runs don't count: the scheduled run still happens once a day.
    return db.kv_get(f"job:{job.id}:scheduled_date") != now.date().isoformat()


async def run_job(job: Job, scheduled: bool = False) -> dict:
    now = _now()
    if scheduled:
        mark_scheduled(job, now)  # first, so a failing job isn't retried every 30 seconds
    try:
        result, ok = await job.handler(), True
    except Exception as e:
        log.exception("job %s failed", job.id)
        result, ok = f"Failed: {e}", False
    record = {"at": now.isoformat(timespec="seconds"), "ok": ok, "result": result, "scheduled": scheduled}
    db.kv_set(f"job:{job.id}:last", json.dumps(record))
    return record


def mark_scheduled(job: Job, now: datetime) -> None:
    if job.every_minutes:
        db.kv_set(f"job:{job.id}:scheduled_at", now.isoformat(timespec="seconds"))
    else:
        db.kv_set(f"job:{job.id}:scheduled_date", now.date().isoformat())


def when(job: Job) -> str:
    if job.every_minutes:
        return "every minute" if job.every_minutes == 1 else f"every {job.every_minutes} minutes"
    return f"days {', '.join(map(str, job.days_of_month))} at {job.at}" if job.days_of_month else f"daily at {job.at}"


def _key(job: Job) -> str:
    return f"{spaces.current()}:{job.id}"


def is_running(job: Job) -> bool:
    task = _running.get(_key(job))
    return task is not None and not task.done()


def start_job(job: Job, scheduled: bool = False) -> asyncio.Task:
    """Run a job in the background (in the current space), or return the run already in progress."""
    if is_running(job):
        return _running[_key(job)]
    task = asyncio.create_task(run_job(job, scheduled=scheduled))  # the task keeps the current space
    _running[_key(job)] = task
    return task


def _ready(plugin) -> bool:
    try:
        return plugin.status().state == "ready"
    except Exception:
        return False


def describe() -> list[dict]:
    out = []
    for p in active_plugins().values():
        for j in p.jobs:
            out.append({"id": j.id, "plugin": p.id, "description": j.description, "when": when(j),
                        "active": _ready(p), "running": is_running(j), "last_run": last_run(j)})
    return out


def tick() -> None:
    """Start every job that is due, in every space."""
    now = _now()
    for space in spaces.ids():
        with spaces.use(space):
            for plugin in active_plugins().values():
                if not plugin.jobs or not _ready(plugin):
                    continue  # a plugin that isn't set up yet has nothing to do
                for job in plugin.jobs:
                    if is_due(job, now) and not is_running(job):
                        log.info("running job %s in %s", job.id, space)
                        mark_scheduled(job, now)
                        start_job(job, scheduled=True)


async def loop() -> None:
    while True:
        try:
            tick()
        except Exception:
            log.exception("scheduler tick failed")
        await asyncio.sleep(TICK_SECONDS)
