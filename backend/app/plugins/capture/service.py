"""Capture: one box (dashboard, phone widget, later share sheet) where the owner drops
anything (text, a link, a receipt photo, a payment-app screenshot) and the brain files
it in the right place using the other plugins' tools."""

import json
import logging
import os

from ...core import db, images as kept
from ...core.config import personalize
from ...core.brain import brain
from ...core.errors import ConnectorError

log = logging.getLogger("kms.capture")

# Where each kind of item goes comes from the plugins' `guidance` rules, which the
# brain's system prompt lists under "Where things go".
INSTRUCTIONS = """CAPTURE MODE. {owner} dropped a quick item into the capture box. File it now, without asking questions,
following "Where things go" above. One capture can need several actions. Reply in one or two short lines:
what you filed, where, and the key numbers."""

# Checked by the core, which the brain chat shares (core/images.py).
parse_image = kept.parse


def llm_configured() -> bool:
    from ...core.config import get_settings
    s = get_settings()
    if s.llm_provider == "anthropic":
        return bool(s.anthropic_api_key or os.environ.get("ANTHROPIC_AUTH_TOKEN") or s.llm_local_model)
    return bool(s.openai_compat_base_url or s.llm_local_model)


async def capture(text: str = "", images: list | None = None, source: str = "dashboard") -> dict:
    imgs = kept.parse_all(images)
    if not text.strip() and not imgs:
        raise ConnectorError("Nothing to capture", status=400)
    if not llm_configured():
        raise ConnectorError("Capture needs the brain: set ANTHROPIC_API_KEY in .env (see docs/setup.md)", status=503)
    prompt = f"Captured from the {source}:\n{text.strip() or '(no text, see the image)'}"
    # Not saved as a conversation: images would bloat the database, and the
    # activity log already records what was filed.
    try:
        out = await brain.chat(prompt, images=imgs, instructions=personalize(INSTRUCTIONS), persist=False,
                              origin="Capture", task="capture", tier="local")
    except ConnectorError:
        raise
    except Exception as e:  # auth failure, rate limit, network...
        log.exception("capture failed")
        raise ConnectorError(f"Brain error: {e}", status=502) from e
    filed = [c["name"] for c in out["tool_calls"]]
    summary = (text.strip()[:120] or f"{len(imgs)} image(s)") + f" → {out['reply'][:200]}"
    # The changes it made, so a reply to this capture ("actually it was 500") can fix the exact items.
    made = [{"space": c["space"], "id": c["id"]} for c in out.get("changes") or []]
    # The photos are kept for a while (BRAIN_KEEP_IMAGES_DAYS), so a reply to this capture shows them again.
    payload = {"tools": filed, "model": out.get("model"), "changes": made}
    if refs := kept.keep(imgs):
        payload["images"] = refs
    activity_id = db.log_activity("capture", source, summary, payload)
    return {"reply": out["reply"], "actions": out["tool_calls"], "changes": out.get("changes") or [],
            "activity_id": activity_id}


def recent(limit: int = 20) -> list[dict]:
    """Recent captures, each with the refs of its photos that are still kept (shown at /api/brain/images/<ref>)."""
    rows = db.query("SELECT id, action AS source, summary, payload, created_at FROM activity WHERE source = 'capture' "
                    "ORDER BY id DESC LIMIT ?", (limit,))
    for r in rows:
        try:
            refs = (json.loads(r.pop("payload") or "{}") or {}).get("images") or []
        except (ValueError, AttributeError):
            refs = []
        r["images"] = [ref for ref in refs if kept.file(ref)]
    return rows
