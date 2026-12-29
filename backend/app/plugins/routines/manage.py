"""Adding, changing and showing routines: shared by the brain tools and the REST routes."""

from datetime import datetime

from ...core.errors import ConnectorError
from . import runner, schedule, store

LEVELS = ("", "local", "middle", "frontier")
FIELDS = ("name", "schedule", "steps", "prompt", "level", "notify", "enabled")


def _bad(msg: str) -> ConnectorError:
    return ConnectorError(msg, status=400)


def _clean(data: dict, current: dict | None = None) -> dict:
    out = {}
    if "name" in data or current is None:
        name = str(data.get("name") or "").strip()
        if not name:
            raise _bad("A routine needs a name.")
        out["name"] = name[:120]
    if "schedule" in data or current is None:
        try:
            out["schedule"] = schedule.normalize(data.get("schedule"))
        except schedule.ScheduleError as e:
            raise _bad(f"Schedule: {e}") from None
    if "steps" in data:
        try:
            out["steps"] = runner.check_steps(data.get("steps") or [])
        except ValueError as e:
            raise _bad(str(e)) from None
    if "prompt" in data:
        out["prompt"] = str(data.get("prompt") or "").strip()
    if "level" in data:
        level = str(data.get("level") or "").strip().lower()
        if level not in LEVELS:
            raise _bad("level must be local, middle or frontier (or empty for the default)")
        out["level"] = level
    for flag in ("notify", "enabled"):
        if flag in data and data[flag] is not None:
            out[flag] = bool(data[flag])
    merged = {**(current or {"steps": [], "prompt": ""}), **out}
    if not merged.get("steps") and not (merged.get("prompt") or "").strip():
        raise _bad("A routine needs steps (tool calls, no AI), a prompt for the brain, or both.")
    return out


def view(r: dict) -> dict:
    """A routine as the dashboard and the brain see it."""
    out = dict(r)
    out["when"] = schedule.describe(r["schedule"])
    out["kind"] = runner.kind(r)
    out["running"] = runner.is_running(r["id"])
    out["last_run"] = store.last_run(r["id"])
    try:
        out["upcoming"] = [t.isoformat(timespec="minutes") for t in schedule.upcoming(r["schedule"], runner.now())]
    except schedule.ScheduleError:
        out["upcoming"] = []
    return out


def create(data: dict) -> dict:
    data = {**data, "steps": data.get("steps") or [], "prompt": data.get("prompt") or ""}
    c = _clean(data)
    r = store.create(c["name"], c["schedule"], c.get("steps", []), c.get("prompt", ""), c.get("level", ""),
                     c.get("notify", True), runner.next_run(c["schedule"]))
    if c.get("enabled") is False:
        r = store.update(r["id"], enabled=False)
    return view(r)


def change(ref: str, data: dict) -> dict:
    r = get(ref)
    c = _clean({k: v for k, v in data.items() if k in FIELDS and v is not None}, r)
    if "schedule" in c or (c.get("enabled") and not r["enabled"]):
        c["next_run"] = runner.next_run(c.get("schedule", r["schedule"]))  # resuming doesn't run what was missed
    return view(store.update(r["id"], **c))


def get(ref: str) -> dict:
    r = store.find(ref)
    if not r:
        raise ConnectorError(f"No routine called {ref}.", status=404)
    return r


def summary_line(r: dict) -> str:
    nxt = datetime.fromisoformat(r["next_run"]).strftime("%a %d %b %H:%M") if r.get("next_run") else "-"
    state = f"next {nxt}" if r["enabled"] else "paused"
    return f"{r['name']} ({schedule.describe(r['schedule'])}, {state})"
