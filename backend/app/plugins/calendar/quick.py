"""Quick add for Noggin's own calendar, read locally (no AI, no outside service):

    "Lunch with Ana Friday 12pm to 1:30pm at Cafe Luna"
    "Standup every weekday 9:15am for 15 minutes"
    "Trip to Cebu dec 20 to dec 24"

The first date, time and repeat found come out of the line; what's left is the title."""

import re
from datetime import date, datetime, timedelta

from ...core import plain_dates
from ...core.errors import ConnectorError
from . import repeats

CLOCK = r"(\d{1,2})(?::([0-5]\d))?\s*(am|pm|a\.m\.|p\.m\.)?"
RANGE = re.compile(rf"\b(?:from |at )?{CLOCK}\s*(?:-|–|to|until|till)\s*{CLOCK}(?=\s|$|,)", re.I)
LENGTH = re.compile(r"\bfor (?:(\d+(?:\.\d+)?|an?) ?(?:hours?|hrs?|h)\b)?(?: ?(?:and )?(\d+) ?(?:minutes?|mins?|m)\b)?", re.I)
HINT = "Try 'Dentist Friday 3pm', 'Trip dec 20 to dec 24' or 'Standup every weekday 9am for 15 minutes'."
TIME = re.compile(rf"\b(?:at )?{CLOCK}(?![\w:])", re.I)
TIME_WORDS = {"noon": (12, 0), "midday": (12, 0), "midnight": (0, 0), "tonight": (20, 0)}
# plain_dates reads these as days, but in an event's title they're a name or a word ("Lunch with Tom").
LEAD = {"on", "this", "from", "starting"}  # goes with the date after it
NOT_DATES = {"tom", "tod", "now"}


def _clock(h: str, m: str | None, ap: str | None) -> tuple[int, int] | None:
    hh, mm = int(h), int(m or 0)
    if ap:
        if not 1 <= hh <= 12:
            return None
        hh = hh % 12 + (12 if ap.lower().startswith("p") else 0)
    return (hh, mm) if hh < 24 else None


def _take_range(t: str) -> tuple[str, tuple | None, tuple | None]:
    """"12pm to 1:30pm", "2-3pm", "14:00-15:00" out of the text."""
    for m in RANGE.finditer(t):
        h1, m1, a1, h2, m2, a2 = m.groups()
        if not (a1 or a2 or (m1 and m2)):
            continue  # "rooms 2-3" isn't a time
        end = _clock(h2, m2, a2)
        start = _clock(h1, m1, a1 or a2)
        if start and end and not a1 and a2 and start > end:  # "11-1pm" starts in the morning
            start = _clock(h1, m1, "am")
        if start and end:
            return t[:m.start()] + " " + t[m.end():], start, end
    return t, None, None


def _take_time(t: str) -> tuple[str, tuple | None]:
    """"3pm", "at 9:30" or "noon" out of the text; a bare number isn't a time."""
    for m in TIME.finditer(t):
        if (m.group(2) or m.group(3)) and (at := _clock(*m.groups())):
            return t[:m.start()] + " " + t[m.end():], at
    if m := re.search(rf"\b(?:at )?({'|'.join(TIME_WORDS)})\b", t, re.I):
        word = m.group(1).lower()
        return t[:m.start()] + (" today " if word == "tonight" else " ") + t[m.end():], TIME_WORDS[word]
    return t, None


def _day(text: str, today: date) -> date | None:
    try:
        return None if text in NOT_DATES else plain_dates.one_date(text, today)
    except ValueError:  # "2026-13-40"
        return None


def _take_length(t: str) -> tuple[str, timedelta | None]:
    for m in LENGTH.finditer(t):
        if m.group(1) or m.group(2):
            hours = 1.0 if (m.group(1) or "").lower() in ("a", "an") else float(m.group(1) or 0)
            return t[:m.start()] + " " + t[m.end():], timedelta(hours=hours, minutes=int(m.group(2) or 0))
    return t, None


def _spans(words: list[str], most: int):
    """Runs of words, longest first, then the later ones first: a date usually ends the line."""
    for size in range(min(most, len(words)), 0, -1):
        for i in range(len(words) - size, -1, -1):
            yield i, i + size


def _take_repeat(words: list[str], start: datetime, today: date) -> tuple[list[str], str | None]:
    for i, w in enumerate(words):
        if w.lower() not in ("every", "each", "daily", "weekly", "monthly", "yearly", "weekdays"):
            continue
        for j in range(len(words), i, -1):
            text = " ".join(words[i:j])
            try:
                return words[:i] + words[j:], repeats.from_words(text, start, today)
            except ConnectorError:
                continue
    return words, None


def _take_date(words: list[str], today: date) -> tuple[list[str], date | None, date | None]:
    low = [w.lower().strip(",.") for w in words]
    # "dec 20 to dec 24", "dec 20 - 24"
    for k, w in enumerate(low):
        if w not in ("to", "-", "–", "until", "till"):
            continue
        for i, j in _spans(low[:k], 3):
            a = _day(" ".join(low[i:j]), today) if j == k else None
            if not a:
                continue
            for size in range(min(3, len(low) - k - 1), 0, -1):
                after = " ".join(low[k + 1:k + 1 + size])
                b = _day(after, a)
                if not b and re.fullmatch(r"\d{1,2}", after) and int(after) > a.day:
                    try:
                        b = a.replace(day=int(after))
                    except ValueError:
                        b = None
                if b and b >= a:
                    lead = i - 1 if i and low[i - 1] in LEAD else i
                    return words[:lead] + words[k + 1 + size:], a, b
    for i, j in _spans(low, 4):
        text = " ".join(low[i:j])
        d = _day(text, today)
        if d:
            lead = i - 1 if i and low[i - 1] in LEAD else i
            return words[:lead] + words[j:], d, None
    return words, None, None


def parse(line: str, now: datetime) -> dict:
    """{"title", "start", "end", "location", "repeat"}, with start and end as the store takes them."""
    today = now.date()
    t = re.sub(r"\s+", " ", line).strip()
    t, start_at, end_at = _take_range(t)
    t, length = _take_length(t)
    if not start_at:
        t, start_at = _take_time(t)
    words = t.split()
    first_day = datetime.combine(today, datetime.min.time())
    words, rule = _take_repeat(words, first_day, today)
    words, day, last = _take_date(words, today)
    if not day and not start_at and not rule:
        raise ConnectorError(f"I couldn't find a date or time in '{line.strip()}'. {HINT}", status=400)
    if not day:
        day = today
        if start_at and not rule and datetime.combine(today, datetime.min.time().replace(*start_at)) < now.replace(tzinfo=None):
            day = today + timedelta(days=1)  # "call mum 9am", typed at noon, is tomorrow's
    title, location = _place(" ".join(words))
    out = {"title": title or "(untitled)", "location": location, "repeat": rule}
    if start_at:
        s = datetime.combine(day, datetime.min.time().replace(*start_at))
        if end_at:
            e = datetime.combine(last or day, datetime.min.time().replace(*end_at))
            e += timedelta(days=1) if e <= s else timedelta()
        else:
            e = s + (length or timedelta(hours=1)) if not last else datetime.combine(last, s.time()) + timedelta(hours=1)
        return {**out, "start": s.isoformat(timespec="minutes"), "end": e.isoformat(timespec="minutes")}
    return {**out, "start": day.isoformat(), "end": ((last or day) + timedelta(days=1)).isoformat()}


def _place(text: str) -> tuple[str, str | None]:
    """"Lunch with Ana at Cafe Luna" -> ("Lunch with Ana", "Cafe Luna"). A trailing "at" left by a time goes."""
    text = re.sub(r"\s+(?:at|on|from)$", "", text.strip(" ,-–"), flags=re.I)
    m = re.match(r"(.+?)\s+(?:at|@)\s+(\S.*)$", text, re.I)
    return (m.group(1).strip(" ,"), m.group(2).strip(" ,")) if m else (text, None)
