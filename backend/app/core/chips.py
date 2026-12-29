"""Quick prefixes ("chips") above the brain chat input.

Plugins declare chips (plugin.Chip); the core adds one for remember. The dashboard shows
the ones the owner uses most, from what the brain actually did in recent chats: a turn
counts for a chip when the owner started it with the chip's prefix, or the brain used one
of the chip's tools. A message that starts with "<prefix>:" gets the chip's hint as a note
to the brain, so it goes to the right tool without guessing."""

import logging
import re
from datetime import datetime, timedelta, timezone

from . import db
from .config import personalize
from .plugin import Chip, active_plugins

log = logging.getLogger("kms.chips")

DAYS = 90   # how far back use is counted
SHOWN = 6   # how many chips the dashboard shows

CORE = [Chip("remember", "Remember", "Save this as a memory with remember.", ["remember"])]

_PREFIX = re.compile(r"^\s*([A-Za-z][\w-]*)\s*:\s*", re.S)


def available() -> list[Chip]:
    """Chips of ready plugins, then the core's. The first chip with a prefix wins."""
    found: dict[str, Chip] = {}
    for p in active_plugins().values():
        if not p.chips:
            continue
        try:
            if p.status().state != "ready":
                continue
        except Exception:
            log.exception("status of plugin %s failed", p.id)
            continue
        for c in p.chips:
            found.setdefault(c.prefix.lower(), c)
    for c in CORE:
        found.setdefault(c.prefix, c)
    return list(found.values())


def prefix_of(message: str) -> str | None:
    m = _PREFIX.match(message or "")
    return m.group(1).lower() if m else None


def usage(chips: list[Chip], days: int = DAYS) -> dict[str, dict]:
    """How many recent turns used each chip, and when it was last used."""
    since = (datetime.now(timezone.utc) - timedelta(days=days)).isoformat()
    out = {c.prefix: {"uses": 0, "last_used": None} for c in chips}
    for t in db.chat_turns_since(since):
        start, tools = prefix_of(t["user"]), set(t["tools"])
        for c in chips:
            if start == c.prefix or tools & set(c.tools):
                u = out[c.prefix]
                u["uses"] += 1
                u["last_used"] = max(u["last_used"] or "", t["at"])
    return out


def ranked(limit: int = SHOWN) -> list[dict]:
    """The chips to show, most used first; unused ones keep their plugin order."""
    chips = available()
    use = usage(chips)
    order = {c.prefix: i for i, c in enumerate(chips)}
    chips.sort(key=lambda c: (-use[c.prefix]["uses"], -_ts(use[c.prefix]["last_used"]), order[c.prefix]))
    return [{"prefix": c.prefix, "label": c.label, **use[c.prefix]} for c in chips[:limit]]


def _ts(iso: str | None) -> float:
    try:
        return datetime.fromisoformat(iso).timestamp() if iso else 0.0
    except ValueError:
        return 0.0


def steer(message: str) -> str | None:
    """The system note for a message that starts with a chip's prefix, else None."""
    start = prefix_of(message)
    if not start:
        return None
    chip = next((c for c in available() if c.prefix == start), None)
    if not chip:
        return None
    return personalize(f'{{owner}} started this message with the quick prefix "{chip.prefix}:". '
                       f"{chip.hint} The text after the prefix is what to act on.")
