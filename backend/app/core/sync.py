"""Helpers for plugins that copy an outside source into the local documents table.

A plugin's nightly job lists what the source has, fetches the text of what changed
and stores it with db.upsert_document(source=<plugin id>, ref=<object id>, ...).
This module gives it the shared pieces: a polite pace with retries, the sync state
kept between runs, and a hand-off to semantic indexing when that is installed.
See docs/plugins.md, "Syncing a source".
"""

import asyncio
import importlib
import json
import logging
import time
from datetime import datetime, timezone
from typing import Any, Awaitable, Callable

import httpx

from . import db
from .errors import ConnectorError

log = logging.getLogger("kms.sync")
RETRY_STATUSES = {429, 500, 502, 503, 504, 529}


class Pace:
    """Spaces out calls to an outside API and retries rate limits, brief outages and dropped
    connections ("Server disconnected without sending a response", timeouts). A call that
    still fails raises ConnectorError, so a sync can skip that one item and carry on."""

    def __init__(self, min_interval: float, attempts: int = 4, backoff: float = 5.0):
        self.min_interval = min_interval
        self.attempts = attempts
        self.backoff = backoff
        self._last = 0.0

    async def wait(self) -> None:
        delay = self._last + self.min_interval - time.monotonic()
        if delay > 0:
            await asyncio.sleep(delay)
        self._last = time.monotonic()

    async def call(self, fn: Callable[..., Awaitable[Any]], *args, **kwargs) -> Any:
        for attempt in range(1, self.attempts + 1):
            await self.wait()
            try:
                return await fn(*args, **kwargs)
            except ConnectorError as e:
                if e.status not in RETRY_STATUSES or attempt == self.attempts:
                    raise
                log.info("retrying after %s (attempt %d)", e.status, attempt)
            except httpx.TransportError as e:
                if attempt == self.attempts:
                    raise ConnectorError(f"Connection failed after {attempt} tries: {e or type(e).__name__}",
                                         status=504) from e
                log.info("retrying after %s (attempt %d)", type(e).__name__, attempt)
            await asyncio.sleep(self.backoff * attempt)


def utc_now() -> str:
    return datetime.now(timezone.utc).isoformat(timespec="seconds").replace("+00:00", "Z")


def state(source: str) -> dict:
    """What a source's sync remembers between runs (e.g. {"since": ..., "full_pending": true})."""
    raw = db.kv_get(f"sync:{source}")
    return json.loads(raw) if raw else {}


def save_state(source: str, value: dict) -> None:
    db.kv_set(f"sync:{source}", json.dumps(value))


async def index_new() -> int | None:
    """Embed what a sync stored, when semantic search is part of the core. Never fails a sync."""
    try:
        semantic = importlib.import_module(f"{__package__}.semantic")
    except ImportError:
        return None
    try:
        return await semantic.index_pending()
    except Exception:
        log.exception("semantic indexing after sync failed")
        return None


def summary(stored: int, unchanged: int, removed: int, skipped: int, total: int, extra: str = "") -> str:
    """One line for the job log, e.g. "12 updated, 950 unchanged, 1 removed (962 in total)"."""
    parts = [f"{stored} updated", f"{unchanged} unchanged"]
    if removed:
        parts.append(f"{removed} removed")
    if skipped:
        parts.append(f"{skipped} skipped after errors")
    line = ", ".join(parts) + f" ({total} in total)"
    return f"{line}. {extra}".strip() if extra else line
