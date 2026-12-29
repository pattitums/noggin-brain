import asyncio

from app.core import sync
from app.core.errors import ConnectorError


def test_pace_retries_rate_limits_then_gives_up():
    tries = []

    async def flaky():
        tries.append(1)
        if len(tries) < 3:
            raise ConnectorError("slow down", status=429)
        return "ok"

    assert asyncio.run(sync.Pace(0, backoff=0).call(flaky)) == "ok"

    async def missing():
        tries.append(1)
        raise ConnectorError("nope", status=404)

    tries.clear()
    try:
        asyncio.run(sync.Pace(0, backoff=0).call(missing))
    except ConnectorError:
        pass
    assert len(tries) == 1  # not retried


def test_state_round_trips_and_summary_reads_well():
    sync.save_state("example", {"since": "2026-12-01T00:00:00Z"})
    assert sync.state("example")["since"] == "2026-12-01T00:00:00Z"
    assert sync.summary(2, 10, 1, 0, 12) == "2 updated, 10 unchanged, 1 removed (12 in total)"


def test_pace_retries_dropped_connections_then_reports_them_as_connector_errors():
    import httpx

    tries = []

    async def drops_once():
        tries.append(1)
        if len(tries) == 1:
            raise httpx.RemoteProtocolError("Server disconnected without sending a response.")
        return "ok"

    assert asyncio.run(sync.Pace(0, backoff=0).call(drops_once)) == "ok"

    async def always_drops():
        raise httpx.ReadTimeout("timed out")

    try:
        asyncio.run(sync.Pace(0, attempts=2, backoff=0).call(always_drops))
        raise AssertionError("should have failed")
    except ConnectorError as e:
        assert e.status == 504 and "2 tries" in str(e)
