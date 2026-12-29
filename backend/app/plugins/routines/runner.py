"""Running a routine.

A routine has steps, a prompt, or both:
  - steps only: each step is one brain tool call (money_summary, tasks_list...) run directly,
    with no AI at all. The results are laid out as plain text. Costs nothing.
  - steps and a prompt: the steps run the same way, then one AI call with no tools writes the
    result from what they returned. Starts on the easy tier (ROUTINES_TIER, default local).
  - a prompt only: the brain gets the prompt as a message, with all its tools, like a chat turn.

Steps and prompts can use dates that are worked out on each run: {today}, {month}, {week_start}...
(see dates()). The result goes to the run log, and to notifications unless the routine says not to."""

import asyncio
import json
import logging
import re
from datetime import date, datetime, timedelta
from zoneinfo import ZoneInfo

from ...core import changes, db
from ...core.config import get_settings, personalize
from . import schedule, store
from .settings import settings

log = logging.getLogger("kms.routines")

# Routines running now, by space and id (a routine isn't started again while it runs).
_running: dict[str, asyncio.Task] = {}


def now() -> datetime:
    return datetime.now(ZoneInfo(get_settings().timezone))


def kind(r: dict) -> str:
    """data (no AI) | summary (tool steps, then one AI write-up) | agent (the brain with all its tools)."""
    if r.get("steps") and not (r.get("prompt") or "").strip():
        return "data"
    return "summary" if r.get("steps") else "agent"


# --- dates worked out on each run ---

def dates(today: date) -> dict[str, str]:
    week_start = today - timedelta(days=today.weekday())
    month_start = today.replace(day=1)
    next_month = (month_start + timedelta(days=32)).replace(day=1)
    last_month_end = month_start - timedelta(days=1)
    return {
        "today": today.isoformat(),
        "yesterday": (today - timedelta(days=1)).isoformat(),
        "tomorrow": (today + timedelta(days=1)).isoformat(),
        "weekday": today.strftime("%A"),
        "week_start": week_start.isoformat(),
        "week_end": (week_start + timedelta(days=6)).isoformat(),
        "last_week_start": (week_start - timedelta(days=7)).isoformat(),
        "last_week_end": (week_start - timedelta(days=1)).isoformat(),
        "month": today.strftime("%Y-%m"),
        "month_start": month_start.isoformat(),
        "month_end": (next_month - timedelta(days=1)).isoformat(),
        "last_month": last_month_end.strftime("%Y-%m"),
        "last_month_start": last_month_end.replace(day=1).isoformat(),
        "last_month_end": last_month_end.isoformat(),
        "year": str(today.year),
    }


PLACEHOLDER = re.compile(r"\{(\w+)\}")


def fill(value, values: dict[str, str]):
    """Replaces {today}, {month}... in every string inside value. Unknown names stay as they are."""
    if isinstance(value, str):
        return PLACEHOLDER.sub(lambda m: values.get(m.group(1), m.group(0)), value)
    if isinstance(value, list):
        return [fill(v, values) for v in value]
    if isinstance(value, dict):
        return {k: fill(v, values) for k, v in value.items()}
    return value


# --- plain-text layout of tool results (the no-AI path) ---

TITLE_KEYS = ("title", "name", "content", "item", "summary", "label")
SKIP_KEYS = {"id", "url", "page_id", "link", "ref", "project_id", "section_id", "parent_id", "color"}
MAX_ITEMS = 40


def _scalar(v) -> bool:
    return v is None or isinstance(v, (str, int, float, bool))


def _fmt(v) -> str:
    if isinstance(v, bool):
        return "yes" if v else "no"
    if isinstance(v, float):
        return f"{v:,.2f}".rstrip("0").rstrip(".")
    if isinstance(v, int):
        return f"{v:,}"
    return str(v)


def _line(item: dict) -> str:
    title_key = next((k for k in TITLE_KEYS if item.get(k) not in (None, "")), None)
    head = _fmt(item[title_key]) if title_key else ""
    url = item.get("url") or item.get("link")
    if head and isinstance(url, str) and url.startswith("http"):
        head = f"[{head}]({url})"
    rest = [f"{k.replace('_', ' ')}: {_fmt(v)}" for k, v in item.items()
            if k != title_key and k not in SKIP_KEYS and _scalar(v) and v not in (None, "", [])]
    return " · ".join(([f"**{head}**"] if head else []) + rest) or "(empty)"


def render(value, depth: int = 0) -> str:
    """Turns a tool's JSON result into short Markdown: lists become bullets, objects become key: value lines."""
    pad = "  " * depth
    if _scalar(value):
        return pad + _fmt(value) if value not in (None, "") else pad + "(nothing)"
    if isinstance(value, list):
        if not value:
            return pad + "(none)"
        lines = []
        for v in value[:MAX_ITEMS]:
            if isinstance(v, dict):
                lines.append(f"{pad}- {_line(v)}")
            elif _scalar(v):
                lines.append(f"{pad}- {_fmt(v)}")
            else:
                lines.append(f"{pad}-\n{render(v, depth + 1)}")
        if len(value) > MAX_ITEMS:
            lines.append(f"{pad}- … and {len(value) - MAX_ITEMS} more")
        return "\n".join(lines)
    lines = []
    for k, v in value.items():
        if k in SKIP_KEYS:
            continue
        label = k.replace("_", " ")
        if _scalar(v):
            if v not in (None, ""):
                lines.append(f"{pad}- {label}: {_fmt(v)}")
        elif depth >= 3:
            lines.append(f"{pad}- {label}: {json.dumps(v, default=str)[:200]}")
        else:
            lines.append(f"{pad}- {label}:\n{render(v, depth + 1)}")
    return "\n".join(lines) or pad + "(nothing)"


def render_output(raw: str) -> str:
    try:
        return render(json.loads(raw))
    except (ValueError, TypeError):
        return raw.strip() or "(nothing)"


# --- running ---

def toolbox() -> dict:
    """The brain's tools in this space, minus this plugin's own (a routine doesn't make routines)."""
    from ...core.brain import tools
    return {k: t for k, t in tools.toolbox().items() if not k.startswith("routines_")}


def check_steps(steps: list) -> list[dict]:
    """Tidies steps and checks each names a tool the brain has here. Raises ValueError."""
    if not isinstance(steps, list):
        raise ValueError("steps must be a list of {\"tool\": ..., \"input\": {...}}")
    box, out = toolbox(), []
    for i, st in enumerate(steps, 1):
        if isinstance(st, str):
            st = {"tool": st}
        if not isinstance(st, dict) or not st.get("tool"):
            raise ValueError(f"step {i} needs a tool name")
        name = str(st["tool"]).strip()
        if name not in box:
            raise ValueError(f"step {i}: there's no tool called {name} here"
                             + (" (routines can't run routine tools)" if name.startswith("routines_") else ""))
        args = st.get("input") or {}
        if isinstance(args, str):
            try:
                args = json.loads(args) if args.strip() else {}
            except ValueError:
                raise ValueError(f"step {i}: input must be a JSON object") from None
        if not isinstance(args, dict):
            raise ValueError(f"step {i}: input must be an object")
        out.append({"tool": name, "input": args, **({"label": str(st["label"])} if st.get("label") else {})})
    return out


async def run_steps(steps: list[dict], values: dict) -> list[dict]:
    box = toolbox()
    results = []
    for st in steps:
        args = fill(st.get("input") or {}, values)
        label = st.get("label") or st["tool"]
        tool = box.get(st["tool"])
        if not tool:
            results.append({"label": label, "tool": st["tool"], "ok": False, "error": "This tool isn't available now."})
            continue
        try:
            out = await changes.call(tool, args, via="Routine")  # a change it makes can be undone like any other
            text = out if isinstance(out, str) else json.dumps(out, default=str)
            results.append({"label": label, "tool": st["tool"], "input": args, "ok": True, "output": text[:20000]})
        except Exception as e:
            results.append({"label": label, "tool": st["tool"], "input": args, "ok": False, "error": str(e)[:500]})
    return results


def plain(results: list[dict]) -> str:
    parts = []
    for r in results:
        body = render_output(r["output"]) if r["ok"] else f"Didn't work: {r['error']}"
        parts.append(f"**{r['label']}**\n{body}" if len(results) > 1 or not r["ok"] else body)
    return "\n\n".join(parts)


WRITE = """This is the scheduled routine "{name}" ({when}), running on its own: {owner} isn't here to answer questions.
Do this with the material below, then give the result for {owner} to read later, in short Markdown:

{prompt}

Use only the material. Say plainly if a part of it didn't work."""

AGENT = """This message comes from {owner}'s scheduled routine "{name}" ({when}), not from {owner} live.
Do what it asks with your tools. Nobody is there to answer questions, so don't ask any; make sensible choices
and say what you chose. Reply with the result for {owner} to read later, in short Markdown."""


async def execute(r: dict) -> tuple[bool, str, str]:
    """Runs a routine once. Returns (ok, output, model label or '' when no AI ran)."""
    from ...core.brain import brain  # here, not at the top: the brain imports every plugin's tools

    values = dates(now().date())
    when = schedule.describe(r["schedule"])
    tier = r.get("level") or settings().tier
    k = kind(r)
    results = await run_steps(r["steps"], values) if r["steps"] else []
    failed = [x for x in results if not x["ok"]]
    if k == "data":
        return not failed, plain(results), ""
    prompt = fill(r["prompt"], values)
    if k == "summary":
        material = "Today is {today} ({weekday}).\n\nMaterial (JSON):\n".format(**values) + json.dumps(
            [{key: x.get(key) for key in ("label", "input", "ok", "output", "error") if key in x} for x in results],
            default=str)
        instructions = personalize(WRITE.replace("{name}", r["name"]).replace("{when}", when)
                                   .replace("{prompt}", prompt))
        out = await brain.compose(instructions, material, task="routine", tier=tier)
        return not failed, out["text"], out["model_label"] or ""
    note = personalize(AGENT.replace("{name}", r["name"]).replace("{when}", when))
    out = await brain.chat(prompt, persist=False, origin="Routine", instructions=note, task="routine", tier=tier)
    reply = out["reply"]
    if out.get("failed"):
        reply += "\n\nDidn't go through: " + "; ".join(f"{f['name']}: {f['error']}" for f in out["failed"])
    return not out.get("failed"), reply, out.get("model_label") or ""


def _key(rid: str) -> str:
    from ...core import spaces
    return f"{spaces.current()}:{rid}"


def is_running(rid: str) -> bool:
    task = _running.get(_key(rid))
    return task is not None and not task.done()


async def run(r: dict, trigger: str = "manual") -> dict:
    """Runs a routine now, logs the run, and posts the result. Returns the run."""
    started = now()
    run_id = store.start_run(r["id"], started.isoformat(timespec="seconds"), trigger)
    try:
        ok, output, model = await execute(r)
    except Exception as e:
        log.exception("routine %s failed", r["id"])
        ok, output, model = False, f"Didn't work: {e}", ""
    cap = settings().max_chars
    if len(output) > cap:
        output = output[:cap].rstrip() + "\n\n… (cut short)"
    store.finish_run(run_id, now().isoformat(timespec="seconds"), ok, output, model, settings().keep_runs)
    title = r["name"] if ok else f"{r['name']} (didn't fully work)"
    if r.get("notify", True):
        db.notify("routines", title, output, key=f"routine:{r['id']}:{run_id}")
    first = next((ln.strip("*#- ") for ln in output.splitlines() if ln.strip()), "")
    db.log_activity("routines", "ran", f"{r['name']}: {first[:160]}", {"routine": r["id"], "ok": ok})
    return {"id": run_id, "routine_id": r["id"], "ok": ok, "output": output, "model": model,
            "started_at": started.isoformat(timespec="seconds"), "trigger": trigger}


def start(r: dict, trigger: str) -> asyncio.Task:
    """Runs a routine in the background (in the current space), or returns the run already going."""
    if is_running(r["id"]):
        return _running[_key(r["id"])]
    task = asyncio.create_task(run(r, trigger))
    _running[_key(r["id"])] = task
    return task


def next_run(sched: dict, after: datetime | None = None) -> str:
    return schedule.next_after(sched, after or now()).isoformat(timespec="seconds")


async def tick() -> str:
    """The every-minute job: starts each routine that is due in this space. A run missed by more than
    ROUTINES_CATCH_UP_HOURS (the backend was off) is logged as missed instead."""
    t = now()
    started, missed = [], []
    for r in store.all_routines():
        if not r["enabled"] or not r["next_run"]:
            continue
        due = datetime.fromisoformat(r["next_run"])
        if due > t or is_running(r["id"]):
            continue
        store.update(r["id"], next_run=next_run(r["schedule"], t))  # first, so a failing routine isn't retried
        if (t - due).total_seconds() > settings().catch_up_hours * 3600:
            rid = store.start_run(r["id"], due.isoformat(timespec="seconds"), "missed")
            store.finish_run(rid, t.isoformat(timespec="seconds"), False,
                             f"Missed: the backend was off at {due.strftime('%a %d %b %H:%M')}.", "", settings().keep_runs)
            missed.append(r["name"])
            continue
        start(r, "schedule")
        started.append(r["name"])
    if not started and not missed:
        return "Nothing due"
    return "; ".join(x for x in (f"Started {', '.join(started)}" if started else "",
                                 f"Missed {', '.join(missed)}" if missed else "") if x)
