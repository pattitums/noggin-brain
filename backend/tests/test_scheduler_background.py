import asyncio

from app.core import scheduler
from app.core.plugin import Job


def test_a_long_job_keeps_running_after_run_now_returns(monkeypatch):
    from app.core import routes

    async def scenario():
        gate = asyncio.Event()

        async def slow():
            await gate.wait()
            return "finished"

        job = Job("slow-job", "t", "03:00", slow)
        monkeypatch.setattr(routes, "all_jobs", lambda: [job])
        monkeypatch.setattr(routes, "RUN_NOW_WAIT", 0.05)
        first = await routes.run("slow-job")
        assert first["running"] and scheduler.is_running(job)
        assert scheduler.start_job(job) is scheduler._running["personal:slow-job"]  # no second copy
        gate.set()
        await scheduler._running["personal:slow-job"]
        assert not scheduler.is_running(job)
        assert scheduler.last_run(job)["result"] == "finished"

    asyncio.run(scenario())
