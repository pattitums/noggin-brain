"""When a routine runs: a small schedule format the brain and the dashboard both write.

    {"every": "day", "at": "07:30"}
    {"every": "week", "days": ["fri"], "at": "17:00"}          ("weekday" = Monday to Friday)
    {"every": "month", "days": [1, 15, "last"], "at": "09:00"} (31 means the last day in shorter months)
    {"every": "hours", "interval": 3, "at": "08:00", "until": "20:00"}  (08:00, 11:00 ... 20:00)

Times are local (TIMEZONE)."""

import calendar
from datetime import date, datetime, time, timedelta

DAYS = ["mon", "tue", "wed", "thu", "fri", "sat", "sun"]
DAY_NAMES = ["Monday", "Tuesday", "Wednesday", "Thursday", "Friday", "Saturday", "Sunday"]
EVERY = ("day", "week", "month", "hours")


class ScheduleError(ValueError):
    pass


def _hhmm(raw, field: str) -> str:
    try:
        hh, mm = str(raw).strip().split(":")
        t = time(int(hh), int(mm))
    except Exception:
        raise ScheduleError(f"{field} must be a time like 17:00, not {raw!r}") from None
    return t.strftime("%H:%M")


def normalize(raw: dict) -> dict:
    """Checks a schedule and returns it in its tidy form. Raises ScheduleError with a plain reason."""
    if not isinstance(raw, dict):
        raise ScheduleError("schedule must be an object like {\"every\": \"week\", \"days\": [\"fri\"], \"at\": \"17:00\"}")
    every = str(raw.get("every", "")).strip().lower()
    days = raw.get("days") or []
    if isinstance(days, (str, int)):
        days = [days]
    if every in ("weekday", "weekdays"):
        every, days = "week", DAYS[:5]
    if every in ("daily",):
        every = "day"
    if every in ("weekly",):
        every = "week"
    if every in ("monthly",):
        every = "month"
    if every in ("hour", "hourly"):
        every = "hours"
    if every not in EVERY:
        raise ScheduleError("every must be day, weekday, week, month or hours")
    out = {"every": every, "at": _hhmm(raw.get("at") or ("00:00" if every == "hours" else "08:00"), "at")}
    if every == "week":
        picked = set()
        for d in days:
            key = str(d).strip().lower()[:3]
            if key not in DAYS:
                raise ScheduleError(f"{d!r} isn't a day of the week (use mon, tue, wed, thu, fri, sat, sun)")
            picked.add(key)
        if not picked:
            raise ScheduleError("a weekly schedule needs days, e.g. [\"fri\"]")
        out["days"] = [d for d in DAYS if d in picked]
    elif every == "month":
        picked = set()
        for d in days:
            if str(d).strip().lower() == "last":
                picked.add("last")
                continue
            try:
                n = int(d)
            except (TypeError, ValueError):
                raise ScheduleError(f"{d!r} isn't a day of the month (1 to 31, or \"last\")") from None
            if not 1 <= n <= 31:
                raise ScheduleError(f"{n} isn't a day of the month (1 to 31, or \"last\")")
            picked.add(n)
        if not picked:
            raise ScheduleError("a monthly schedule needs days, e.g. [1] or [\"last\"]")
        out["days"] = sorted((d for d in picked if d != "last")) + (["last"] if "last" in picked else [])
    elif every == "hours":
        try:
            interval = int(raw.get("interval") or 1)
        except (TypeError, ValueError):
            raise ScheduleError("interval must be a whole number of hours") from None
        if not 1 <= interval <= 23:
            raise ScheduleError("interval must be between 1 and 23 hours")
        out["interval"] = interval
        if raw.get("until"):
            out["until"] = _hhmm(raw["until"], "until")
            if out["until"] < out["at"]:
                raise ScheduleError("until must be later in the day than at")
    return out


def _times(s: dict) -> list[time]:
    hh, mm = (int(x) for x in s["at"].split(":"))
    if s["every"] != "hours":
        return [time(hh, mm)]
    end = s.get("until", "23:59")
    out, h = [], hh
    while h < 24 and f"{h:02d}:{mm:02d}" <= end:
        out.append(time(h, mm))
        h += s["interval"]
    return out


def _runs_on(s: dict, d: date) -> bool:
    if s["every"] == "week":
        return DAYS[d.weekday()] in s["days"]
    if s["every"] == "month":
        last = calendar.monthrange(d.year, d.month)[1]
        # "last", and 29 to 31 in shorter months, mean the month's last day.
        return any((last if day == "last" else min(day, last)) == d.day for day in s["days"])
    return True


def next_after(s: dict, after: datetime) -> datetime:
    """The first run strictly after `after` (an aware local datetime)."""
    tz = after.tzinfo
    d = after.date()
    for _ in range(400):
        if _runs_on(s, d):
            for t in _times(s):
                at = datetime.combine(d, t, tzinfo=tz)
                if at > after:
                    return at
        d += timedelta(days=1)
    raise ScheduleError("this schedule never runs")


def upcoming(s: dict, after: datetime, n: int = 3) -> list[datetime]:
    out, t = [], after
    for _ in range(n):
        t = next_after(s, t)
        out.append(t)
    return out


def _ordinal(n: int) -> str:
    suffix = "th" if 10 <= n % 100 <= 20 else {1: "st", 2: "nd", 3: "rd"}.get(n % 10, "th")
    return f"{n}{suffix}"


def _join(items: list[str]) -> str:
    return items[0] if len(items) == 1 else ", ".join(items[:-1]) + " and " + items[-1]


def describe(s: dict) -> str:
    """ "Every Friday at 17:00", "On the 1st and the last day at 09:00"... """
    at = s["at"]
    if s["every"] == "day":
        return f"Every day at {at}"
    if s["every"] == "week":
        if s["days"] == DAYS[:5]:
            return f"Weekdays at {at}"
        if s["days"] == DAYS:
            return f"Every day at {at}"
        return f"Every {_join([DAY_NAMES[DAYS.index(d)] for d in s['days']])} at {at}"
    if s["every"] == "month":
        days = [("the last day" if d == "last" else f"the {_ordinal(d)}") for d in s["days"]]
        return f"Monthly on {_join(days)} at {at}"
    hours = "Every hour" if s["interval"] == 1 else f"Every {s['interval']} hours"
    return f"{hours} from {at}" + (f" to {s['until']}" if s.get("until") else "")
