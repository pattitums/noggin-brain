"""Times shown to the owner use their TIMEZONE, not the container's clock (UTC in Docker)."""
from app.core.config import local_stamp


def test_local_stamp_uses_owner_timezone():
    # 2026-12-13 00:31 UTC is 08:31 in Asia/Manila (conftest sets TIMEZONE).
    assert local_stamp(1797121860) == "2026-12-13 08:31"
