"""Photos sent to the brain (from the capture box or the brain chat): checked here, and kept for a
while so a reply to the capture, or a reopened chat, can show the photo again.

Each photo is a file under DATA_DIR/images/<day>/ (DATA_DIR/spaces/<space>/images/ for another space),
named by a random id. Whoever keeps one stores the returned ref (e.g. in an activity payload as
"images") and reads it back with load(). Files older than BRAIN_KEEP_IMAGES_DAYS are deleted the next
time a photo is kept, and refs to them simply load nothing."""

import base64
import binascii
import logging
import re
import shutil
import uuid
from datetime import date, timedelta
from pathlib import Path

from . import spaces
from .brain.providers.base import Image
from .config import get_settings, local_today
from .errors import ConnectorError

log = logging.getLogger("kms.images")

EXT = {"image/jpeg": "jpg", "image/png": "png", "image/webp": "webp", "image/gif": "gif"}
TYPE = {v: k for k, v in EXT.items()}
MAX_BYTES = 5 * 1024 * 1024
MAX_PER_MESSAGE = 4
REF = re.compile(r"^(\d{4}-\d{2}-\d{2})/([0-9a-f]{32})\.(jpg|png|webp|gif)$")


def parse(item: dict | str) -> Image:
    """One photo from a request: a data: URL or {"media_type", "data"} (base64). JPEG, PNG, WebP or GIF, up to 5 MB."""
    if isinstance(item, str):
        if not item.startswith("data:") or ";base64," not in item:
            raise ConnectorError("Images must be data: URLs or {media_type, data}", status=400)
        head, data = item[5:].split(";base64,", 1)
        item = {"media_type": head, "data": data}
    if not isinstance(item, dict):
        raise ConnectorError("Images must be data: URLs or {media_type, data}", status=400)
    media_type, data = item.get("media_type", ""), item.get("data", "")
    if media_type not in EXT:
        raise ConnectorError(f"Unsupported image type {media_type}; use JPEG, PNG, WebP or GIF", status=400)
    try:
        size = len(base64.b64decode(data, validate=True))
    except (binascii.Error, ValueError):
        raise ConnectorError("Image data is not valid base64", status=400)
    if size > MAX_BYTES:
        raise ConnectorError("Image is over 5 MB; send a smaller one", status=413)
    return Image(media_type, data)


def parse_all(items: list | None) -> list[Image]:
    """The photos of one message, at most MAX_PER_MESSAGE."""
    items = items or []
    if len(items) > MAX_PER_MESSAGE:
        raise ConnectorError(f"Send at most {MAX_PER_MESSAGE} photos at a time", status=400)
    return [parse(i) for i in items]


GONE = "[A photo was attached here. It is no longer shown to you; use what you said about it.]"


def _has_image(msg: dict) -> bool:
    content = msg.get("content")
    return bool(msg.get("images")) or (isinstance(content, list) and any(
        isinstance(b, dict) and b.get("type") in ("image", "image_url") for b in content))


def strip_old(messages: list[dict], keep_last: int = 1) -> list[dict]:
    """A stored conversation with the photo data taken out of all but the last `keep_last` user messages that
    had photos, so a long chat doesn't resend (and store) every photo on every turn. Works on all three
    providers' message shapes: Anthropic image blocks, OpenAI image_url parts and Ollama's `images` list."""
    seen, out = 0, []
    for msg in reversed(messages):
        if msg.get("role") == "user" and _has_image(msg):
            seen += 1
            if seen > keep_last:
                msg = dict(msg)
                if msg.get("images"):
                    msg.pop("images")
                    msg["content"] = f"{msg.get('content') or ''}\n{GONE}".strip()
                if isinstance(msg.get("content"), list):
                    msg["content"] = [{"type": "text", "text": GONE} if isinstance(b, dict) and b.get("type") in ("image", "image_url")
                                      else b for b in msg["content"]]
        out.append(msg)
    return out[::-1]


def keep_days() -> int:
    return max(0, int(get_settings().brain_keep_images_days or 0))


def folder(space: str | None = None) -> Path:
    space = space or spaces.current()
    base = Path(get_settings().data_dir)
    return base / "images" if spaces.is_main(space) else base / "spaces" / space / "images"


def file(ref: str) -> Path | None:
    """The file for a ref, or None when the ref is malformed or the photo is gone."""
    if not isinstance(ref, str) or not REF.match(ref):
        return None
    p = folder() / ref
    return p if p.is_file() else None


def prune() -> int:
    """Deletes the day folders older than the keep window. Returns how many were removed."""
    root = folder()
    if not root.is_dir():
        return 0
    cutoff = local_today() - timedelta(days=keep_days())
    gone = 0
    for d in root.iterdir():
        try:
            day = date.fromisoformat(d.name)
        except ValueError:
            continue
        if d.is_dir() and day < cutoff:
            shutil.rmtree(d, ignore_errors=True)
            gone += 1
    return gone


def keep(images: list[Image]) -> list[str]:
    """Saves the photos and returns their refs; [] when keeping is off (BRAIN_KEEP_IMAGES_DAYS=0)."""
    if not images or keep_days() == 0:
        return []
    try:
        prune()
        day = local_today().isoformat()
        target = folder() / day
        target.mkdir(parents=True, exist_ok=True)
        refs = []
        for img in images:
            ext = EXT.get(img.media_type)
            if not ext:
                continue
            name = f"{uuid.uuid4().hex}.{ext}"
            (target / name).write_bytes(base64.b64decode(img.data))
            refs.append(f"{day}/{name}")
        return refs
    except OSError:  # a full or read-only disk must not stop the capture itself
        log.exception("couldn't keep the captured photos")
        return []


def load(refs: list[str] | None) -> list[Image]:
    """The photos still kept, in order; missing or expired ones are left out."""
    out = []
    for ref in refs or []:
        p = file(ref)
        if p:
            out.append(Image(TYPE[p.suffix[1:]], base64.b64encode(p.read_bytes()).decode()))
    return out
