"""Photos kept after a capture so a reply can show them to the brain again (core/images.py)."""

import base64
from datetime import timedelta

from fastapi.testclient import TestClient

from app.core import images
from app.core.brain.providers.base import Image
from app.core.config import get_settings, local_today
from app.main import app

PNG = base64.b64encode(b"\x89PNG\r\n\x1a\n" + b"1" * 50).decode()


def test_keep_and_load_and_serve():
    [ref] = images.keep([Image("image/png", PNG), Image("application/pdf", PNG)])  # only images are kept
    assert ref.startswith(local_today().isoformat() + "/") and ref.endswith(".png")
    assert images.load([ref, "nope", "2026-01-01/" + "0" * 32 + ".png"])[0].data == PNG
    with TestClient(app) as client:
        r = client.get(f"/api/brain/images/{ref}")
        assert r.status_code == 200 and r.content.startswith(b"\x89PNG")
        assert client.get("/api/brain/images/2026-01-01/" + "a" * 32 + ".png").status_code == 404
        assert client.get("/api/brain/images/..%2F..%2Fkms.db/x.png").status_code == 404


def test_old_days_are_pruned_and_zero_keeps_none(monkeypatch):
    old = images.folder() / (local_today() - timedelta(days=get_settings().brain_keep_images_days + 1)).isoformat()
    old.mkdir(parents=True, exist_ok=True)
    (old / ("b" * 32 + ".png")).write_bytes(b"x")
    images.keep([Image("image/png", PNG)])
    assert not old.exists()
    monkeypatch.setattr(get_settings(), "brain_keep_images_days", 0)
    assert images.keep([Image("image/png", PNG)]) == []
