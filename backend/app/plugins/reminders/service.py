"""Bill reminders: around the 15th and 30th, list bills/loans not yet ticked for
the month in the Bill Loan Tracker and post a notification (once per day)."""

import calendar
import logging
from datetime import date, timedelta

from ...core import db
from ...core.config import local_today
from ...core.plugin import plugin_ready
from ..money import service as money
from .settings import settings

log = logging.getLogger("kms.reminders")

CYCLES = {"15th": 15, "30th": 30}


def due_date(cycle: str, year: int, month: int) -> date:
    """The 15th, or the 30th (the last day in February)."""
    day = min(CYCLES[cycle], calendar.monthrange(year, month)[1])
    return date(year, month, day)


def windows(today: date) -> list[tuple[str, date]]:
    """(cycle, due date) pairs close enough to today to remind about:
    from lead_days before the due date to overdue_days after."""
    s = settings()
    out = []
    prev = date(today.year - (today.month == 1), (today.month - 2) % 12 + 1, 1)
    nxt = date(today.year + (today.month == 12), today.month % 12 + 1, 1)
    for m in (prev, today.replace(day=1), nxt):
        for cycle in CYCLES:
            d = due_date(cycle, m.year, m.month)
            if -s.overdue_days <= (d - today).days <= s.lead_days:
                out.append((cycle, d))
    return out


def open_dates(today: date) -> list[tuple[str, date]]:
    """The reminder window plus the latest 15th and 30th before it, so a bill that was missed stays
    listed until the same day of the next month comes up."""
    out = set(windows(today))
    prev = date(today.year - (today.month == 1), (today.month - 2) % 12 + 1, 1)
    nxt = date(today.year + (today.month == 12), today.month % 12 + 1, 1)
    for cycle in CYCLES:
        dates = [due_date(cycle, m.year, m.month) for m in (prev, today, nxt)]
        out.add((cycle, max(d for d in dates if (d - today).days <= settings().lead_days)))
    return sorted(out, key=lambda x: x[1])


async def upcoming(today: date | None = None) -> list[dict]:
    """Each due date in the reminder window, with the bills still unpaid for it."""
    today = today or local_today()
    return await _unpaid(windows(today), today)


async def outstanding(today: date | None = None) -> list[dict]:
    """Like upcoming, with bills still unpaid from the last 15th and 30th too, however late."""
    today = today or local_today()
    return await _unpaid(open_dates(today), today)


async def _unpaid(dates: list[tuple[str, date]], today: date) -> list[dict]:
    out, months = [], {}
    for cycle, d in dates:
        month = d.strftime("%Y-%m")
        if month not in months:
            months[month] = await money.bills(month)
        bills = months[month]
        # A bill added this month wasn't missed last month.
        unpaid = [b for b in bills["unpaid"] if b.get("cycle") == cycle and (b.get("since") or "") <= month]
        out.append({"cycle": cycle, "due": d.isoformat(), "days_left": (d - today).days,
                    "month_column": bills["month_column"], "unpaid": unpaid})
    return out


def _title(item: dict) -> str:
    n, days = len(item["unpaid"]), item["days_left"]
    what = f"{n} bill{'s' if n != 1 else ''}"
    if days > 0:
        return f"{what} due on the {item['cycle']} (in {days} day{'s' if days != 1 else ''})"
    if days == 0:
        return f"{what} due today ({item['cycle']})"
    return f"{what} still unpaid from the {item['cycle']} ({-days} day{'s' if days != -1 else ''} late)"


async def check(today: date | None = None) -> str:
    today = today or local_today()
    posted = []
    for item in await upcoming(today):
        if not item["unpaid"]:
            continue
        body = "\n".join(f"- {b['name']}" for b in item["unpaid"])
        key = f"bills:{item['due']}:{today.isoformat()}"
        if db.notify("reminders", _title(item), body, "/?tab=money", key=key):
            posted.append(_title(item))
        if settings().calendar_events and plugin_ready("calendar"):
            await _calendar_event(item)
    return "; ".join(posted) if posted else "Nothing due"


async def _calendar_event(item: dict) -> None:
    key = f"reminders:calendar:{item['due']}"
    if db.kv_get(key):
        return
    from ..calendar import service as calendar

    end = (date.fromisoformat(item["due"]) + timedelta(days=1)).isoformat()
    names = ", ".join(b["name"] for b in item["unpaid"])
    await calendar.create(f"Bills due ({item['cycle']})", item["due"], end, description=names)
    db.kv_set(key, "1")
