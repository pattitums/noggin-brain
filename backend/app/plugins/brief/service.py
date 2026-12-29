"""Morning brief: today's calendar, tasks, bills due soon, month-to-date spending and
what happened yesterday, written up by the brain and saved where the owner looks:
the Capacities daily note, the dashboard and the phone widget."""

import asyncio
import json
import logging
import time as clock
from datetime import date, datetime, time, timedelta
from zoneinfo import ZoneInfo

from ...core import db, spaces
from ...core.config import get_settings, local_today, money, personalize
from ...core.plugin import plugin_ready
from .settings import settings

log = logging.getLogger("kms.brief")

INSTRUCTIONS = """Write {owner}'s morning brief for today in Markdown, under 150 words.
Sections, skipping any with nothing in them: **Today** (events with times; name the calendar when it has one, e.g. "(Holidays)"), **Tasks** (open tasks due today, overdue ones first and marked overdue; at most 8, then "and N more"), **Money** (bills due soon by name, and
spending so far this month in one line), **Follow-ups** (anything from yesterday's activity or memory worth acting on).
Plain, friendly, no preamble. Amounts in {currency}."""


async def gather(today: date) -> dict:
    """Collect what the brief needs from whichever plugins are ready."""
    tz = ZoneInfo(get_settings().timezone)
    data: dict = {"date": today.isoformat(), "weekday": today.strftime("%A")}

    if plugin_ready("calendar"):
        from ..calendar import service as calendar
        start = datetime.combine(today, time.min, tz)
        try:
            got = await calendar.events(start.isoformat(), (start + timedelta(days=1)).isoformat())
            data["events"] = [{"title": e["title"], "start": e["start"], "location": e.get("location"),
                               **({"calendar": e["calendar_name"]} if e.get("calendar_name") not in UNNAMED else {})}
                              for e in got["events"]]
            if errors := [f"{x['calendar']}: {x['error']}" for x in got["errors"]]:
                data["events_error"] = "; ".join(errors)
        except Exception as e:
            data["events_error"] = str(e)

    if plugin_ready("feeds"):
        from ..feeds import service as feeds
        start = datetime.combine(today, time.min, tz)
        got = await feeds.events(start, start + timedelta(days=1))
        data.setdefault("events", []).extend(
            {"title": e["title"], "start": e["start"], "location": e.get("location"), "calendar": e["calendar"]}
            for e in got["events"])
        data["events"].sort(key=lambda e: e["start"] if len(e["start"]) > 10 else e["start"] + "T00:00")

    if plugin_ready("tasks"):
        from ..tasks import store as tasks
        if tasks.settings().in_brief:
            try:
                data["tasks"] = [{"task": t["content"], "due": t["due"], "overdue": t["overdue"], "priority": t["priority"],
                                  **({"deadline": t["deadline"]} if t.get("deadline") else {})}
                                 for t in sorted(await tasks.current().today(), key=lambda t: (not t["overdue"], t["priority"]))]
            except Exception as e:
                data["tasks_error"] = str(e)

    if plugin_ready("reminders"):
        from ..reminders import service as reminders
        try:
            data["bills_due"] = [
                {"due": i["due"], "cycle": i["cycle"], "days_left": i["days_left"], "bills": [b["name"] for b in i["unpaid"]]}
                for i in await reminders.upcoming(today) if i["unpaid"]
            ]
        except Exception as e:
            data["bills_error"] = str(e)

    if plugin_ready("money"):
        from ..money import service as money
        try:
            exp = await money.expenses(today.strftime("%Y-%m"))
            data["spending"] = {"month_to_date": exp["spent"], "top_categories": exp["by_category"][:3]}
        except Exception as e:
            data["spending_error"] = str(e)

    y = (today - timedelta(days=1)).isoformat()
    data["yesterday"] = [a["summary"] for a in db.recent_activity(40) if a["created_at"].startswith(y)]
    return data


# Calendars that go without a name in the brief: the ones nobody named.
UNNAMED = (None, "", "Google", "Noggin")


def _sort_start(e: dict) -> str:
    return e["start"] if e["start"] and len(e["start"]) > 10 else (e["start"] or "") + "T00:00"


async def _agenda(day: date) -> list[dict]:
    tz = ZoneInfo(get_settings().timezone)
    start = datetime.combine(day, time.min, tz)
    end = start + timedelta(days=1)
    events, errors = [], []
    if plugin_ready("calendar"):
        from ..calendar import service as calendar
        try:
            got = await calendar.events(start.isoformat(), end.isoformat())
            events += [{"id": e["id"], "title": e["title"], "start": e["start"], "end": e["end"],
                        "location": e.get("location"), "calendar": e.get("calendar_name"),
                        "color": e.get("color"), "link": e.get("link"), "source": e["source"]} for e in got["events"]]
            # A calendar you're only signed out of doesn't make an empty day an error.
            errors += [f"{x['calendar']}: {x['error']}" for x in got["errors"] if not x.get("action")]
        except Exception as e:
            errors.append(f"Calendar: {e}")
    if plugin_ready("feeds"):
        from ..feeds import service as feeds
        try:
            got = await feeds.events(start, end)
            events += [{"id": e.get("id"), "title": e["title"], "start": e["start"], "end": e.get("end"),
                        "location": e.get("location"), "calendar": e["calendar"], "color": e.get("color"),
                        "link": e.get("link"), "source": "feed"} for e in got["events"]]
        except Exception as e:
            errors.append(f"Subscriptions: {e}")
    if errors and not events:
        raise RuntimeError("; ".join(errors))
    return sorted(events, key=_sort_start)


async def _tasks(day: date) -> list[dict]:
    from ..tasks import store as tasks
    return sorted(await tasks.current().today(), key=lambda t: (not t["overdue"], t["priority"], t["due"] or ""))


async def _inbox(day: date) -> list[dict] | None:
    from ..tasks import store as tasks
    if not tasks.settings().inbox_in_today:
        return None
    return await tasks.current().inbox()


async def _bills(day: date) -> list[dict]:
    from ..reminders import service as reminders
    return [i for i in await reminders.upcoming(day) if i["unpaid"]]


async def _daily_note(day: date) -> dict:
    from ..capacities import client as capacities
    return await capacities.daily_note(day)


SECTIONS = {  # section -> (plugins it needs, loader)
    "agenda": (("calendar", "feeds"), _agenda),
    "tasks": (("tasks",), _tasks),
    "inbox": (("tasks",), _inbox),
    "bills": (("reminders",), _bills),
    "daily_note": (("capacities",), _daily_note),
}


# The Today view's sections, kept for BRIEF_VIEW_CACHE_SECONDS: {(space, day): (when, fetched_at, sections)}.
# Opening the tab again within that time doesn't ask Google, Todoist, Notion and Capacities again.
_views: dict[tuple[str, str], tuple[float, str, dict]] = {}


async def today_view(day: date | None = None, fresh: bool = False) -> dict:
    """Everything for the Today view, from whichever plugins are ready. Each section is
    {"data": ...} or {"error": "..."}; a section whose plugins aren't set up is left out.
    The sections are reused for BRIEF_VIEW_CACHE_SECONDS unless `fresh`; the brief is the one
    saved for the day and never rewritten here."""
    day = day or local_today()
    key = (spaces.current(), day.isoformat())
    ttl = settings().view_cache_seconds
    kept = _views.get(key)
    if not fresh and kept and ttl > 0 and clock.monotonic() - kept[0] < ttl:
        _, fetched_at, sections = kept
        return {"date": day.isoformat(), "weekday": day.strftime("%A"), "brief": stored(day),
                "sections": sections, "fetched_at": fetched_at, "cached": True}
    wanted = {k: load for k, (needs, load) in SECTIONS.items() if any(plugin_ready(p) for p in needs)}

    async def run(load):
        try:
            return {"data": await load(day)}
        except Exception as e:
            log.info("today view: %s", e)
            return {"error": str(e) or e.__class__.__name__}

    results = await asyncio.gather(*(run(load) for load in wanted.values()))
    sections = {k: r for k, r in zip(wanted, results) if r != {"data": None}}   # None: turned off in settings
    fetched_at = datetime.now(ZoneInfo(get_settings().timezone)).isoformat(timespec="seconds")
    if ttl > 0 and not any("error" in r for r in sections.values()):   # a failed source is tried again next time
        _views[key] = (clock.monotonic(), fetched_at, sections)
    return {"date": day.isoformat(), "weekday": day.strftime("%A"), "brief": stored(day),
            "sections": sections, "fetched_at": fetched_at, "cached": False}


def plain(data: dict) -> str:
    """Fallback when no LLM is available."""
    from datetime import date as _date
    d = _date.fromisoformat(data["date"])
    lines = [f"**{data['weekday']}, {d.strftime('%B')} {d.day}**", ""]  # "Sunday, December 13", like the Today header
    if data.get("events"):
        lines.append("**Today**")
        for e in data["events"]:
            t = e["start"][11:16] if e["start"] and len(e["start"]) > 10 else "all day"
            src = f" ({e['calendar']})" if e.get("calendar") not in UNNAMED else ""
            lines.append(f"- {t} {e['title']}{src}")
    if data.get("tasks"):
        lines.append("**Tasks**")
        for t in data["tasks"][:8]:
            lines.append(f"- {t['task']}" + (" (overdue)" if t["overdue"] else ""))
        if len(data["tasks"]) > 8:
            lines.append(f"- and {len(data['tasks']) - 8} more")
    if data.get("bills_due") or data.get("spending"):
        lines.append("**Money**")
        for b in data.get("bills_due", []):
            lines.append(f"- Due {b['cycle']} ({b['due']}): {', '.join(b['bills'])}")
        if data.get("spending"):
            lines.append(f"- Spent so far this month: {money(data['spending']['month_to_date'])}")
    if data.get("yesterday"):
        lines.append("**Yesterday**")
        lines += [f"- {a}" for a in data["yesterday"][:8]]
    if len(lines) == 2:
        lines.append("Nothing on the calendar, no bills due soon, and nothing new since yesterday.")
    return "\n".join(lines)


def stored(day: date) -> dict | None:
    raw = db.kv_get(f"brief:{day.isoformat()}")
    return json.loads(raw) if raw else None


async def generate(today: date | None = None) -> dict:
    today = today or local_today()
    data = await gather(today)
    text, by = plain(data), "template"
    if settings().use_llm:
        try:
            from ...core.brain import brain
            written = await brain.write(personalize(INSTRUCTIONS), "Material (JSON):\n" + json.dumps(data, default=str),
                                      task="brief", tier="local")
            if written:
                text, by = written, "brain"
        except Exception as e:
            log.warning("brain could not write the brief, using the plain version: %s", e)

    saved_to = ["dashboard"]
    if settings().to_capacities and plugin_ready("capacities"):
        from ..capacities import client as capacities
        try:
            await capacities.append_daily_note("## Morning brief\n\n" + text, "Brief")
            saved_to.append("capacities")
        except Exception as e:
            log.warning("could not write the brief to Capacities: %s", e)

    brief = {"date": today.isoformat(), "markdown": text, "written_by": by, "saved_to": saved_to, "data": data}
    db.kv_set(f"brief:{today.isoformat()}", json.dumps(brief, default=str))
    db.notify("brief", f"Morning brief for {data['weekday']}", text, "/?tab=brief", key=f"brief:{today.isoformat()}")
    db.log_activity("brief", "generate", f"Morning brief for {today.isoformat()} ({', '.join(saved_to)})")
    return brief


async def job() -> str:
    b = await generate()
    return f"Written by {b['written_by']}, saved to {', '.join(b['saved_to'])}"
