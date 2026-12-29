"""Dates and repeats in plain words, read locally (no AI, no outside service). For plugins that let
the owner type a date, such as tasks and calendar events.

parse("tomorrow 9am", today) -> Due(date(…), "09:00", None, False)
parse("every other friday", today) -> Due(<next friday>, None, "every 2 weeks on fri", False)

Repeats are kept as a short rule string (`every`) that parse_every() reads back, so the next
date can be worked out when a repeating task is completed:
  every N days | every weekday | every N weeks [on mon,fri] | every N months [on 15] | every N years
"every 3 days after done" (or Todoist's "every! 3 days") counts from the day it was completed.
"""

import calendar
import re
from dataclasses import dataclass
from datetime import date, timedelta

DAYS = ["mon", "tue", "wed", "thu", "fri", "sat", "sun"]
DAY_WORDS = {"monday": 0, "mon": 0, "tuesday": 1, "tue": 1, "tues": 1, "wednesday": 2, "wed": 2, "thursday": 3,
             "thu": 3, "thur": 3, "thurs": 3, "friday": 4, "fri": 4, "saturday": 5, "sat": 5, "sunday": 6, "sun": 6}
MONTHS = {m.lower(): i for i, m in enumerate(calendar.month_abbr) if m} | \
         {m.lower(): i for i, m in enumerate(calendar.month_name) if m} | {"sept": 9}
UNITS = {"day": "days", "days": "days", "week": "weeks", "weeks": "weeks", "month": "months", "months": "months",
         "year": "years", "years": "years"}
NO_DATE = ("no date", "none", "clear", "no due date", "")
HINT = "Try 'tomorrow 9am', 'fri', 'dec 20', 'in 3 days', 'every monday' or 'every month on 15'."


@dataclass
class Due:
    date: date | None
    time: str | None = None      # "HH:MM", local time
    every: str | None = None     # repeat rule, see the module docstring
    after_done: bool = False     # the next date counts from completion, not from the due date


def _add_months(d: date, n: int, day: int | None = None) -> date:
    m = d.month - 1 + n
    y, m = d.year + m // 12, m % 12 + 1
    return date(y, m, min(day or d.day, calendar.monthrange(y, m)[1]))


def _take_time(text: str) -> tuple[str, str | None]:
    """Pulls a time of day out of the text: 9am, 9:30 pm, at 14:00, noon."""
    pats = [(r"\b(?:at\s+)?(\d{1,2})(?::(\d{2}))?\s*(am|pm|a\.m\.|p\.m\.)", True),
            (r"\b(?:at\s+)?([01]?\d|2[0-3]):([0-5]\d)\b", False)]
    for pat, ampm in pats:
        m = re.search(pat, text)
        if m:
            h, mins = int(m.group(1)), int(m.group(2) or 0)
            if ampm:
                if not 1 <= h <= 12:
                    continue
                h = h % 12 + (12 if m.group(3).startswith("p") else 0)
            return (text[:m.start()] + " " + text[m.end():]).strip(), f"{h:02d}:{mins:02d}"
    for word, t in (("noon", "12:00"), ("midday", "12:00"), ("midnight", "00:00"), ("morning", "09:00"),
                    ("afternoon", "15:00"), ("evening", "19:00"), ("tonight", "20:00")):
        if re.search(rf"\b{word}\b", text):
            rest = re.sub(rf"\b(?:in the |this )?{word}\b", " ", text).strip()
            return (rest or ("today" if word == "tonight" else "")), t
    return text, None


def _next_weekday(today: date, wd: int, strictly_after: bool = False) -> date:
    ahead = (wd - today.weekday()) % 7
    if ahead == 0 and strictly_after:
        ahead = 7
    return today + timedelta(days=ahead)


def one_date(text: str, today: date) -> date | None:
    """A single date in words, or None when the text isn't one."""
    t = re.sub(r"\s+", " ", text.replace(",", " ")).strip()
    t = re.sub(r"^(on|by|due|this) ", "", t)
    if t in ("today", "tod", "now"):
        return today
    if t in ("tomorrow", "tmr", "tmrw", "tom"):
        return today + timedelta(days=1)
    if t == "yesterday":
        return today - timedelta(days=1)
    if t in ("next week",):
        return _next_weekday(today, 0, True)
    if t in ("weekend", "this weekend"):
        return _next_weekday(today, 5)
    if t == "next weekend":
        return _next_weekday(today, 5, True) + (timedelta(days=7) if today.weekday() < 5 else timedelta())
    if t == "next month":
        return _add_months(today.replace(day=1), 1)
    if t in ("end of month", "eom", "end of the month"):
        return today.replace(day=calendar.monthrange(today.year, today.month)[1])
    if t in ("end of week", "eow"):
        return _next_weekday(today, 4)
    m = re.fullmatch(r"(next )?([a-z]+)", t)
    if m and m.group(2) in DAY_WORDS:
        d = _next_weekday(today, DAY_WORDS[m.group(2)], strictly_after=bool(m.group(1)))
        return d
    m = re.fullmatch(r"in (a|an|one|\d+) (day|days|week|weeks|month|months|year|years)", t)
    if m:
        n = 1 if m.group(1) in ("a", "an", "one") else int(m.group(1))
        unit = UNITS[m.group(2)]
        if unit == "days":
            return today + timedelta(days=n)
        if unit == "weeks":
            return today + timedelta(weeks=n)
        return _add_months(today, n * (12 if unit == "years" else 1))
    m = re.fullmatch(r"(\d{4})-(\d{2})-(\d{2})", t)
    if m:
        return date(int(m.group(1)), int(m.group(2)), int(m.group(3)))
    m = re.fullmatch(r"([a-z]+)\.? (\d{1,2})(?:st|nd|rd|th)?(?: (\d{4}))?", t) or \
        re.fullmatch(r"(\d{1,2})(?:st|nd|rd|th)? (?:of )?([a-z]+)\.?(?: (\d{4}))?", t)
    if m:
        a, b, year = m.group(1), m.group(2), m.group(3)
        month_word, day = (a, b) if a.isalpha() else (b, a)
        if month_word in MONTHS:
            mon, dd = MONTHS[month_word], int(day)
            y = int(year) if year else today.year
            d = date(y, mon, min(dd, calendar.monthrange(y, mon)[1]))
            if not year and d < today:
                d = date(y + 1, mon, min(dd, calendar.monthrange(y + 1, mon)[1]))
            return d
    m = re.fullmatch(r"(?:the )?(\d{1,2})(?:st|nd|rd|th)", t)
    if m:  # "the 15th": this month's, or next month's once it has passed
        dd = int(m.group(1))
        d = today.replace(day=min(dd, calendar.monthrange(today.year, today.month)[1]))
        return d if d >= today else _add_months(today.replace(day=1), 1, dd)
    return None


def repeat_rule(text: str) -> str | None:
    """The repeat rule for 'every …' text (without the word every), or None."""
    t = re.sub(r"\s+", " ", text.replace(",", " ").replace(" and ", " ")).strip()
    t = re.sub(r"^(?:on )", "", t)
    n = 1
    m = re.match(r"(other|\d+) (.*)", t)
    if m:
        n, t = (2 if m.group(1) == "other" else int(m.group(1))), m.group(2)
    if t in ("day", "days"):
        return f"every {n} days"
    if t in ("weekday", "weekdays", "workday", "workdays") and n == 1:
        return "every weekday"
    if t in UNITS:
        return f"every {n} {UNITS[t]}"
    words = t.split()
    if words and all(w in DAY_WORDS for w in words):
        days = sorted({DAY_WORDS[w] for w in words})
        return f"every {n} weeks on {','.join(DAYS[d] for d in days)}"
    m = re.fullmatch(r"(?:month (?:on )?(?:the )?)?(\d{1,2})(?:st|nd|rd|th)?(?: (?:day )?of (?:the|each|every) month)?", t)
    if m and (t.startswith("month") or re.search(r"(st|nd|rd|th)\b|of", t)):
        return f"every {n} months on {int(m.group(1))}"
    m = re.fullmatch(r"([a-z]+)\.? (\d{1,2})(?:st|nd|rd|th)?", t) or re.fullmatch(r"(\d{1,2})(?:st|nd|rd|th)? ([a-z]+)", t)
    if m:
        a, b = m.group(1), m.group(2)
        month_word, day = (a, b) if a.isalpha() else (b, a)
        if month_word in MONTHS:
            return f"every {n} years on {MONTHS[month_word]:02d}-{int(day):02d}"
    return None


def parse_every(rule: str) -> dict:
    """{'unit': days|weeks|months|years|weekday, 'n': int, 'on': [weekdays] | monthday | 'MM-DD' | None}."""
    if rule == "every weekday":
        return {"unit": "weekday", "n": 1, "on": None}
    m = re.fullmatch(r"every (\d+) (days|weeks|months|years)(?: on (.+))?", rule)
    if not m:
        raise ValueError(f"Not a repeat rule: {rule}")
    unit, on = m.group(2), m.group(3)
    if on and unit == "weeks":
        on = [DAYS.index(d) for d in on.split(",")]
    elif on and unit == "months":
        on = int(on)
    return {"unit": unit, "n": int(m.group(1)), "on": on}


def first(rule: str, start: date) -> date:
    """The first date on or after start that the rule allows."""
    r = parse_every(rule)
    if r["unit"] == "weekday":
        while start.weekday() > 4:
            start += timedelta(days=1)
        return start
    if r["unit"] == "weeks" and r["on"]:
        while start.weekday() not in r["on"]:
            start += timedelta(days=1)
        return start
    if r["unit"] == "months" and r["on"]:
        d = start.replace(day=min(r["on"], calendar.monthrange(start.year, start.month)[1]))
        return d if d >= start else _add_months(start.replace(day=1), 1, r["on"])
    if r["unit"] == "years" and r["on"]:
        mon, dd = (int(x) for x in r["on"].split("-"))
        d = date(start.year, mon, min(dd, calendar.monthrange(start.year, mon)[1]))
        return d if d >= start else date(start.year + 1, mon, min(dd, calendar.monthrange(start.year + 1, mon)[1]))
    return start


def next_date(rule: str, after: date) -> date:
    """The next date after `after` (the current due date, or the day it was done)."""
    r = parse_every(rule)
    n = r["n"]
    if r["unit"] == "days":
        return after + timedelta(days=n)
    if r["unit"] == "weekday":
        return first(rule, after + timedelta(days=1))
    if r["unit"] == "weeks":
        if not r["on"]:
            return after + timedelta(weeks=n)
        d = after + timedelta(days=1)
        while d.weekday() not in r["on"]:
            d += timedelta(days=1)
        # Past the end of this week's days: skip the weeks in between ("every other mon,fri").
        if n > 1 and d.weekday() <= after.weekday():
            d += timedelta(weeks=n - 1)
        return d
    if r["unit"] == "months":
        return _add_months(after.replace(day=1), n, r["on"] or after.day)
    mon_day = r["on"] or f"{after.month:02d}-{after.day:02d}"
    mon, dd = (int(x) for x in mon_day.split("-"))
    y = after.year + n
    return date(y, mon, min(dd, calendar.monthrange(y, mon)[1]))


def parse(text: str | None, today: date) -> Due:
    """Reads a due date in plain words. Raises ValueError with a hint when it can't."""
    raw = (text or "").strip()
    t = raw.lower()
    if t in NO_DATE:
        return Due(None)
    after_done = bool(re.search(r"\bafter (?:done|completion|completed|it's done)\b|^every!", t))
    t = re.sub(r"\bafter (?:done|completion|completed|it's done)\b", " ", t).replace("every!", "every")
    t, time = _take_time(t)
    t = re.sub(r"\s+", " ", t).strip(" ,")
    rule = None
    m = re.match(r"(every|each) (.+?)(?: (?:starting|from) (.+))?$", t)
    if m:
        rule = repeat_rule(m.group(2))
        start = one_date(m.group(3), today) if m.group(3) else today
        if not rule or not start:
            raise ValueError(f"I couldn't read the repeat '{raw}'. {HINT}")
        return Due(first(rule, start), time, rule, after_done)
    for word, r in (("daily", "every 1 days"), ("weekly", "every 1 weeks"), ("monthly", "every 1 months"),
                    ("yearly", "every 1 years"), ("annually", "every 1 years")):
        if t == word:
            return Due(today, time, r, after_done)
    if not t:
        if time:
            return Due(today, time)
        raise ValueError(f"I couldn't read the date '{raw}'. {HINT}")
    d = one_date(t, today)
    if d is None:
        raise ValueError(f"I couldn't read the date '{raw}'. {HINT}")
    return Due(d, time)


def describe(d: Due) -> str:
    """Short words for a due date, kept as due_string: 'every 2 weeks on fri', 'Dec 20 09:00'."""
    if not d.date:
        return ""
    if d.every:
        words = d.every.replace("every 1 days", "every day").replace("every 1 weeks", "every week") \
            .replace("every 1 months", "every month").replace("every 1 years", "every year") \
            .replace("every 1 ", "every ").replace("every 2 weeks", "every other week")
        words = re.sub(r"every (week|other week) on", lambda m: "every" if m.group(1) == "week" else "every other", words)
        return words + (" after done" if d.after_done else "") + (f" at {d.time}" if d.time else "")
    return d.date.strftime("%b %-d") + (f" {d.time}" if d.time else "")


QUICK = re.compile(r"(?:(?<=\s)|^)(#[A-Za-z][\w-]*|@[A-Za-z][\w-]*|[pP][1-4])(?=\s|$)")


def quick_add(line: str) -> dict:
    """Todoist-style quick add for the add box: '#Project', '@label' and 'p1'..'p4' come out of the text.
    {"content", "project", "labels", "priority"}; what isn't there is None or []."""
    out = {"project": None, "labels": [], "priority": None}

    def take(m):
        tok = m.group(1)
        if tok[0] == "#":
            out["project"] = tok[1:].replace("_", " ")
        elif tok[0] == "@":
            out["labels"].append(tok[1:])
        else:
            out["priority"] = int(tok[1])
        return ""
    out["content"] = re.sub(r"\s+", " ", QUICK.sub(take, line)).strip()
    return out
