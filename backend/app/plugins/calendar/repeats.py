"""Repeating events: how often one comes back, kept as an iCal RRULE (RFC 5545), the format
Google Calendar and .ics files use, so rules can cross over unchanged later.

    from_words("every other friday until mar 1", start) -> "FREQ=WEEKLY;INTERVAL=2;BYDAY=FR;UNTIL=20270301"
    words("FREQ=WEEKLY;INTERVAL=2;BYDAY=FR")            -> "every 2 weeks on fri"

Everything here works on the event's own wall-clock time (no time zone), so an event at 9:00 stays
at 9:00 when the clocks change. words() writes what from_words() reads back."""

import calendar
import re
from datetime import date, datetime, timedelta
from typing import Iterator

from dateutil.rrule import rrulestr

from ...core import plain_dates
from ...core.errors import ConnectorError

DAYS = ["MO", "TU", "WE", "TH", "FR", "SA", "SU"]
WEEKDAYS = "MO,TU,WE,TH,FR"
UNITS = {"DAILY": "day", "WEEKLY": "week", "MONTHLY": "month", "YEARLY": "year"}
KEYS = ["FREQ", "INTERVAL", "BYMONTH", "BYMONTHDAY", "BYDAY", "BYSETPOS", "WKST", "COUNT", "UNTIL"]
NTH = {"first": 1, "1st": 1, "second": 2, "2nd": 2, "third": 3, "3rd": 3, "fourth": 4, "4th": 4, "fifth": 5,
       "5th": 5, "last": -1}
NTH_WORDS = {1: "first", 2: "second", 3: "third", 4: "fourth", 5: "fifth", -1: "last"}
HINT = "Try 'every day', 'every weekday', 'every mon, wed', 'every 2 weeks on fri', 'every month on 15', " \
       "'every month on the first mon' or 'every year', with 'until mar 1' or 'for 10 times' if it ends."


def _bad(text: str) -> ConnectorError:
    return ConnectorError(f"I couldn't read the repeat '{text}'. {HINT}", status=400)


def parts(rule: str) -> dict[str, str]:
    return dict(p.split("=", 1) for p in rule.split(";") if "=" in p)


def join(p: dict[str, str]) -> str:
    return ";".join(f"{k}={p[k]}" for k in KEYS if p.get(k) and not (k == "INTERVAL" and p[k] == "1"))


def _day_code(d: date) -> str:
    return DAYS[d.weekday()]


def _nth(d: date) -> int:
    """Which of its weekday in the month a date is: 2 for the second Tuesday."""
    return (d.day - 1) // 7 + 1


def clean(rule: str, start: datetime) -> str:
    """A checked rule in one spelling: parts in order, a weekly or monthly rule naming its days, and
    UNTIL in the event's own time. Raises ConnectorError for one Noggin can't use."""
    raw = rule.strip().upper().removeprefix("RRULE:")
    p = parts(raw)
    if set(p) - set(KEYS) or p.get("FREQ") not in UNITS:
        raise _bad(rule)
    if until := p.get("UNTIL"):
        # A UTC time ("…Z") only matters to the day here: the last occurrence is on or before it.
        m = re.fullmatch(r"(\d{8})(?:T(\d{6})Z?)?", until)
        if not m:
            raise _bad(rule)
        p["UNTIL"] = m.group(1) + (f"T{m.group(2)}" if m.group(2) else "")
        p.pop("COUNT", None)
    if p["FREQ"] == "WEEKLY" and not p.get("BYDAY"):
        p["BYDAY"] = _day_code(start)
    if p["FREQ"] == "MONTHLY" and not p.get("BYDAY") and not p.get("BYMONTHDAY"):
        p["BYMONTHDAY"] = str(start.day)
    out = join(p)
    try:
        first(out, start)
    except ConnectorError:
        raise
    except Exception as e:
        raise _bad(rule) from e
    return out


def _rule(rule: str, start: datetime):
    p = parts(rule)
    if len(p.get("UNTIL", "")) == 8:  # a date means through the end of that day
        p["UNTIL"] += "T235959"
    return rrulestr(join(p), dtstart=start)


def first(rule: str, start: datetime) -> datetime:
    """The first time on or after start that the rule allows."""
    got = next(iter(_rule(rule, start)), None)
    if got is None:
        raise ConnectorError("That repeat never happens. Check its days and when it ends.", status=400)
    return got


def between(rule: str, start: datetime, a: datetime, b: datetime) -> Iterator[datetime]:
    """Every occurrence from a up to (not including) b."""
    for d in _rule(rule, start).xafter(a, inc=True):
        if d >= b:
            return
        yield d


def happens(rule: str, start: datetime, at: datetime) -> bool:
    return next(between(rule, start, at, at + timedelta(seconds=1)), None) is not None


def split_at(rule: str, start: datetime, at: datetime) -> tuple[str, str]:
    """(the rule ending before `at`, the rule carrying on from `at`)."""
    before, after = parts(rule), parts(rule)
    if n := before.pop("COUNT", None):
        done = sum(1 for _ in between(rule, start, start, at))
        after["COUNT"] = str(max(1, int(n) - done))
    before["UNTIL"] = (at - timedelta(seconds=1)).strftime("%Y%m%dT%H%M%S")
    return join(before), join(after)


def moved(rule: str, old: date, new: date) -> str:
    """The rule after its occurrence on `old` moves to `new`: every Friday, moved a day, is every Saturday."""
    if old == new:
        return rule
    p = parts(rule)
    if by := p.get("BYDAY"):
        codes = by.split(",")
        if p["FREQ"] == "WEEKLY":
            codes = {_day_code(new) if c == _day_code(old) else c for c in codes}
            p["BYDAY"] = ",".join(sorted(codes, key=DAYS.index))
        elif len(codes) == 1 and (m := re.fullmatch(r"([+-]?\d+)([A-Z]{2})", codes[0])):
            p["BYDAY"] = f"{-1 if m.group(1) == '-1' and is_last(new) else _nth(new)}{_day_code(new)}"
    elif p.get("BYMONTHDAY") and "," not in p["BYMONTHDAY"]:
        last = new.day == calendar.monthrange(new.year, new.month)[1]
        p["BYMONTHDAY"] = "-1" if p["BYMONTHDAY"] == "-1" and last else str(new.day)
    return join(p)


def is_last(d: date) -> bool:
    """Whether a date is the last of its weekday in the month."""
    return d.day + 7 > calendar.monthrange(d.year, d.month)[1]


def from_words(text: str, start: datetime, today: date) -> str:
    """A rule from plain words, or an RRULE passed through. The start fills in what's left out:
    "every week" from a Friday is every Friday."""
    raw = text.strip()
    if "FREQ=" in raw.upper():
        return clean(raw, start)
    t = re.sub(r"\s+", " ", raw.lower().replace(",", " ").replace(" and ", " ")).strip()
    end = {}
    if m := re.search(r"\s(?:until|till|through|ending) (.+)$", t):
        try:
            last = plain_dates.parse(m.group(1), today).date
        except ValueError:
            last = None
        if not last:
            raise _bad(raw)
        end["UNTIL"], t = last.strftime("%Y%m%d"), t[:m.start()]
    elif m := re.search(r"\s(?:for )?(\d+) (?:times|occurrences)$", t):
        end["COUNT"], t = m.group(1), t[:m.start()]
    t = {"daily": "every day", "weekly": "every week", "monthly": "every month", "yearly": "every year",
         "annually": "every year", "weekdays": "every weekday"}.get(t, t)
    m = re.match(r"(?:every|each) (.+)", t)
    if not m:
        raise _bad(raw)
    t = m.group(1)
    n = 1
    if m := re.match(r"(other|\d+) (day|week|month|year)s?\b(.*)", t):
        n = 2 if m.group(1) == "other" else int(m.group(1))
        t = m.group(2) + m.group(3)
    nth = "|".join(NTH)
    if m := re.fullmatch(rf"(?:month )?(?:on )?(?:the )?({nth}) ([a-z]+)(?: (?:of|in) (?:the|each|every) month)?", t):
        if m.group(1) == "last" and m.group(2) == "day":
            p = {"FREQ": "MONTHLY", "INTERVAL": str(n), "BYMONTHDAY": "-1"}
        elif m.group(2) in plain_dates.DAY_WORDS:
            p = {"FREQ": "MONTHLY", "INTERVAL": str(n),
                 "BYDAY": f"{NTH[m.group(1)]}{DAYS[plain_dates.DAY_WORDS[m.group(2)]]}"}
        else:
            raise _bad(raw)
    elif m := re.fullmatch(r"week on (.+)", t):
        days = m.group(1).split()
        if not all(d in plain_dates.DAY_WORDS for d in days):
            raise _bad(raw)
        p = {"FREQ": "WEEKLY", "INTERVAL": str(n),
             "BYDAY": ",".join(DAYS[i] for i in sorted({plain_dates.DAY_WORDS[d] for d in days}))}
    else:
        p = _from_task_rule(re.sub(r"^year on (?:the )?", "", t), n)
        if not p:
            raise _bad(raw)
    return clean(join({**p, **end}), start)


def _from_task_rule(t: str, n: int) -> dict[str, str] | None:
    """The repeats tasks understand ("friday", "weekday", "15th", "dec 25") as RRULE parts."""
    rule = plain_dates.repeat_rule(t)
    if not rule:
        return None
    r = plain_dates.parse_every(rule)
    n = str(n if r["n"] == 1 else r["n"])
    if r["unit"] == "weekday":
        return {"FREQ": "WEEKLY", "BYDAY": WEEKDAYS}
    if r["unit"] == "days":
        return {"FREQ": "DAILY", "INTERVAL": n}
    if r["unit"] == "weeks":
        return {"FREQ": "WEEKLY", "INTERVAL": n, "BYDAY": ",".join(DAYS[i] for i in r["on"] or [])}
    if r["unit"] == "months":
        return {"FREQ": "MONTHLY", "INTERVAL": n, "BYMONTHDAY": str(r["on"] or "")}
    month, day = r["on"].split("-") if r["on"] else ("", "")
    return {"FREQ": "YEARLY", "INTERVAL": n, "BYMONTH": month.lstrip("0"), "BYMONTHDAY": day.lstrip("0")}


def _date_words(d: str) -> str:
    return f"{d[:4]}-{d[4:6]}-{d[6:8]}"


def words(rule: str) -> str:
    """A rule as the owner reads it: "every 2 weeks on mon, fri until 2027-03-01"."""
    p = parts(rule)
    n, unit = int(p.get("INTERVAL", 1)), UNITS[p["FREQ"]]
    out = f"every {unit}" if n == 1 else f"every {n} {unit}s"
    by = p.get("BYDAY", "")
    if p["FREQ"] == "WEEKLY" and by == WEEKDAYS and n == 1:
        out = "every weekday"
    elif p["FREQ"] == "WEEKLY" and by:
        days = ", ".join(plain_dates.DAYS[DAYS.index(c)] for c in by.split(","))
        out = f"every {days}" if n == 1 else f"{out} on {days}"
    elif p["FREQ"] == "MONTHLY" and (m := re.fullmatch(r"([+-]?\d)([A-Z]{2})", by)):
        out += f" on the {NTH_WORDS.get(int(m.group(1)), m.group(1))} {plain_dates.DAYS[DAYS.index(m.group(2))]}"
    elif p["FREQ"] == "MONTHLY" and p.get("BYMONTHDAY"):
        out += " on the last day" if p["BYMONTHDAY"] == "-1" else f" on {p['BYMONTHDAY']}"
    elif p["FREQ"] == "YEARLY" and p.get("BYMONTH") and p.get("BYMONTHDAY") and "," not in p["BYMONTH"]:
        out += f" on {calendar.month_abbr[int(p['BYMONTH'])].lower()} {p['BYMONTHDAY']}"
    if p.get("UNTIL"):
        out += f" until {_date_words(p['UNTIL'])}"
    elif p.get("COUNT"):
        out += f" for {p['COUNT']} times"
    return out
