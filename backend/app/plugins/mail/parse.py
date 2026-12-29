"""Reading a payment out of a bank's confirmation email. Pure functions, no network.

Banks put the details in a two-column table (label, value) or in "Label: value" lines.
We look for an amount, who was paid, the date and a reference number by their labels,
and fall back to the subject (the part a * pattern stands for) for who was paid."""

import html
import re
from datetime import date, datetime
from email.message import EmailMessage
from email.utils import parseaddr, parsedate_to_datetime
from html.parser import HTMLParser
from zoneinfo import ZoneInfo

PAYEE_LABELS = ("pay to", "paid to", "transfer to", "send to", "sent to", "recipient", "merchant", "merchant name", "payee", "biller", "biller name", "to")
REF_LABELS = ("confirmation number", "confirmation no", "reference number", "reference no", "ref no",
              "transaction ref no", "transaction reference", "reference")
MONTHS = {m: i for i, m in enumerate(
    ["jan", "feb", "mar", "apr", "may", "jun", "jul", "aug", "sep", "oct", "nov", "dec"], start=1)}


def _pattern(p: str) -> re.Pattern:
    parts = [re.escape(x) for x in p.strip().split("*")]
    return re.compile("^" + "(.+?)".join(parts) + "$", re.I)


def match_subject(subject: str, patterns: list[str]) -> str | None:
    """None when no pattern matches; otherwise what the first * stood for ("" when none)."""
    subject = " ".join(subject.split())
    for p in patterns:
        m = _pattern(p).match(subject)
        if m:
            return m.group(1).strip() if m.groups() else ""
    return None


class _Cells(HTMLParser):
    """Collects table rows as lists of cell texts, and all text as lines."""

    def __init__(self):
        super().__init__(convert_charrefs=True)
        self.rows: list[list[str]] = []
        self.lines: list[str] = []
        self._row: list[str] | None = None
        self._cell: list[str] | None = None
        self._text: list[str] = []

    def handle_starttag(self, tag, attrs):
        if tag == "tr":
            self._row = []
        elif tag in ("td", "th") and self._row is not None:
            self._cell = []
        elif tag in ("br", "p", "div", "tr", "li"):
            self._flush()

    def handle_endtag(self, tag):
        if tag in ("td", "th") and self._row is not None and self._cell is not None:
            self._row.append(" ".join("".join(self._cell).split()))
            self._cell = None
        elif tag == "tr" and self._row is not None:
            if self._row:
                self.rows.append(self._row)
            self._row = None
        if tag in ("p", "div", "tr", "td", "th", "li", "table"):
            self._flush()

    def handle_data(self, data):
        if self._cell is not None:
            self._cell.append(data)
        self._text.append(data)

    def _flush(self):
        line = " ".join("".join(self._text).split())
        if line:
            self.lines.append(line)
        self._text = []

    def close(self):
        super().close()
        self._flush()


def fields(body_html: str | None, body_text: str | None) -> dict[str, str]:
    """Label -> value pairs (labels lower-cased, without a trailing colon or full stop)."""
    out: dict[str, str] = {}

    def put(label: str, value: str):
        label = label.strip().strip(":").strip().rstrip(".").lower()
        value = value.strip()
        if label and label not in out:
            out[label] = value

    if body_html:
        p = _Cells()
        p.feed(body_html)
        p.close()
        for row in p.rows:
            if len(row) == 2:
                put(*row)
        lines = p.lines
    else:
        lines = []
    for line in lines + (body_text or "").splitlines():
        line = line.strip()
        if line.startswith("|"):  # Markdown-style table row: | Label | value |
            cells = [c.strip() for c in line.strip("|").split("|")]
            if len(cells) == 2 and not set(cells[0]) <= {"-", ":"}:
                put(*cells)
        elif ":" in line and len(line) < 200:
            label, _, value = line.partition(":")
            if 0 < len(label) <= 40 and value.strip():
                put(label, value)
    return out


def _first(f: dict[str, str], labels: tuple[str, ...]) -> str | None:
    for label in labels:
        if f.get(label):
            return f[label]
    return None


def payee_key(value: str) -> str:
    """A payee for matching: lower case, without spaces, dashes or dots."""
    return re.sub(r"[\s.\-]", "", value).lower()


def amount(f: dict[str, str]) -> float | None:
    """The amount paid: a "total amount" (with fees) when the email has one, else the first other amount."""
    labels = sorted(f, key=lambda label: 0 if re.search(r"\btotal\b", label) else 1)
    for label in labels:
        value = f[label]
        if re.search(r"\bamount\b", label) and not re.search(r"\b(due|minimum|balance|limit)\b", label):
            m = re.search(r"(\d[\d,]*(?:\.\d+)?)", value)
            if m:
                return float(m.group(1).replace(",", ""))
    return None


def clean_payee(value: str) -> str:
    """'Power Co (Power Co)' -> 'Power Co'; trims spaces."""
    value = " ".join(value.split())
    m = re.match(r"^(.*?)\s*\((.*)\)$", value)
    if m and m.group(1).strip().lower() == m.group(2).strip().lower():
        return m.group(1).strip()
    return value


def when(f: dict[str, str]) -> date | None:
    """The transaction date from a date label: 'Tuesday, Dec 08 2026; 08:11 PM', '8 Dec 2026' or '2026-12-08'."""
    for label, value in f.items():
        if "date" not in label:
            continue
        m = re.search(r"(\d{4})-(\d{2})-(\d{2})", value)
        if m:
            return date(int(m[1]), int(m[2]), int(m[3]))
        m = re.search(r"\b([A-Za-z]{3,9})\.?\s+(\d{1,2}),?\s+(\d{4})\b", value)
        if m and m[1][:3].lower() in MONTHS:
            return date(int(m[3]), MONTHS[m[1][:3].lower()], int(m[2]))
        m = re.search(r"\b(\d{1,2})\s+([A-Za-z]{3,9})\.?,?\s+(\d{4})\b", value)
        if m and m[2][:3].lower() in MONTHS:
            return date(int(m[3]), MONTHS[m[2][:3].lower()], int(m[1]))
    return None


def bodies(msg: EmailMessage) -> tuple[str | None, str | None]:
    """The HTML and plain-text bodies of a message."""
    h = msg.get_body(preferencelist=("html",))
    t = msg.get_body(preferencelist=("plain",))
    return (h.get_content() if h else None, t.get_content() if t else None)


def sender(msg: EmailMessage) -> str:
    return parseaddr(str(msg.get("From", "")))[1].lower()


def received(msg: EmailMessage, tz: str) -> date | None:
    try:
        return parsedate_to_datetime(str(msg["Date"])).astimezone(ZoneInfo(tz)).date()
    except Exception:
        return None


def payment(msg: EmailMessage, payment_subjects: list[str], skip_subjects: list[str], tz: str = "UTC",
            payees: dict[str, tuple[str, str]] | None = None) -> dict:
    """What to do with one email: {"action": "record"|"skip"|"unreadable", "reason", and for
    a payment "item", "amount", "date", "ref", "subject", and "category" when a payee rule set one}.
    A payment subject is recorded; any other email is recorded only when its payee is in `payees`
    (payee key -> (name, category)), with that name and category."""
    subject = " ".join(html.unescape(str(msg.get("Subject", ""))).split())
    if match_subject(subject, skip_subjects) is not None:
        return {"action": "skip", "reason": "matches MAIL_SKIP_SUBJECTS", "subject": subject}
    hit = match_subject(subject, payment_subjects)
    f = fields(*bodies(msg))
    raw_payee = _first(f, PAYEE_LABELS)
    rule = (payees or {}).get(payee_key(raw_payee)) if raw_payee else None
    if hit is None and rule is None:
        return {"action": "skip", "reason": "not a payment subject or a listed payee", "subject": subject,
                "payee": clean_payee(raw_payee) if raw_payee else None, "amount": amount(f),
                "date": (when(f) or received(msg, tz) or datetime.now(ZoneInfo(tz)).date()).isoformat()}
    value = amount(f)
    payee = clean_payee(raw_payee or hit or subject)
    if rule and rule[0]:
        payee = rule[0]
    on = when(f) or received(msg, tz) or datetime.now(ZoneInfo(tz)).date()
    out = {"subject": subject, "item": payee, "payee": clean_payee(raw_payee) if raw_payee else None, "amount": value, "date": on.isoformat(), "ref": _first(f, REF_LABELS),
           "category": rule[1] if rule and rule[1] else None}
    if value is None:
        return {**out, "action": "unreadable", "reason": "no amount found"}
    return {**out, "action": "record", "reason": ""}
