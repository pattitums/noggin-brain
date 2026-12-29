"""Events in Noggin's calendars for the [[ link picker and the brain's find."""

from . import store


async def link_search(q: str, limit: int) -> list[dict]:
    return [{"title": e["title"], "url": store.url(e["id"]),
             "subtitle": " · ".join(x for x in (e["repeat_text"] or e["start"][:16].replace("T", " "), e["location"]) if x)}
            for e in store.search(q, limit)]


async def live_item(ref: str) -> dict | None:
    """The event as it is now, or None once it's deleted."""
    try:
        return store.get(ref)
    except Exception:
        return None
