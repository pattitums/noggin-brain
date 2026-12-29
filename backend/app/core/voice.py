"""Speech to text for the mic buttons, when the owner runs their own speech-to-text server (VOICE_URL).

Without VOICE_URL the dashboard uses the browser's own speech recognition and nothing comes here.
With it, the dashboard records a short clip and posts it to /api/brain/transcribe, which hands it to
an OpenAI-compatible /audio/transcriptions endpoint (a local Whisper server, or a hosted service)."""

import httpx

from .config import get_settings
from .errors import ConnectorError

MAX_BYTES = 20 * 1024 * 1024   # about 20 minutes of compressed speech; a mic clip is far smaller
TYPES = {"audio/webm": "webm", "audio/ogg": "ogg", "audio/mp4": "m4a", "audio/mpeg": "mp3",
         "audio/wav": "wav", "audio/x-wav": "wav", "audio/aac": "aac"}


def mode() -> str:
    """How the dashboard should listen: "server" (VOICE_URL), "device" (browser, on-device only) or "browser"."""
    s = get_settings()
    if s.voice_url.strip():
        return "server"
    return "device" if s.voice_on_device_only else "browser"


async def transcribe(audio: bytes, content_type: str, language: str = "") -> str:
    s = get_settings()
    base = s.voice_url.strip().rstrip("/")
    if not base:
        raise ConnectorError("Voice isn't set up on the server: set VOICE_URL, or use the browser's mic", status=400)
    if not audio:
        raise ConnectorError("No sound was recorded", status=400)
    if len(audio) > MAX_BYTES:
        raise ConnectorError("That recording is too long; keep it under a few minutes", status=413)
    kind = content_type.split(";")[0].strip().lower()
    if kind not in TYPES:
        raise ConnectorError(f"Unsupported audio type {kind or '(none)'}", status=400)
    data = {"model": s.voice_model or "whisper-1"}
    if language:
        data["language"] = language.split("-")[0].lower()  # Whisper wants "en", not "en-PH"
    headers = {"Authorization": f"Bearer {s.voice_api_key}"} if s.voice_api_key else {}
    try:
        async with httpx.AsyncClient(timeout=120) as c:
            r = await c.post(f"{base}/audio/transcriptions", headers=headers, data=data,
                             files={"file": (f"speech.{TYPES[kind]}", audio, kind)})
    except httpx.HTTPError as e:
        raise ConnectorError(f"Couldn't reach the speech-to-text server: {e}", status=502)
    if r.status_code >= 400:
        raise ConnectorError(f"The speech-to-text server said {r.status_code}: {r.text[:200]}", status=502)
    try:
        return str(r.json().get("text", "")).strip()
    except ValueError:
        return r.text.strip()
