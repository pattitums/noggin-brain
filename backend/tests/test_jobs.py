import asyncio
from datetime import date, datetime
from zoneinfo import ZoneInfo

from fastapi.testclient import TestClient

from app.core import db, scheduler
from app.core.plugin import Job
from app.main import app
from app.plugins.brief import service as brief
from app.plugins.money import service as money
from app.plugins.reminders import service as reminders

TZ = ZoneInfo("Asia/Manila")


def test_scheduler_runs_once_per_day_after_time(monkeypatch):
    calls = []

    async def handler():
        calls.append(1)
        return "ok"

    job = Job("test-job", "t", "07:30", handler)
    early = datetime(2026, 12, 4, 7, 0, tzinfo=TZ)
    late = datetime(2026, 12, 4, 9, 0, tzinfo=TZ)
    monkeypatch.setattr(scheduler, "_now", lambda: late)  # run_job stamps "today" from the clock
    assert not scheduler.is_due(job, early)
    assert scheduler.is_due(job, late)
    asyncio.run(scheduler.run_job(job, scheduled=True))
    assert not scheduler.is_due(job, late)
    assert scheduler.is_due(job, datetime(2026, 12, 5, 7, 31, tzinfo=TZ))
    assert scheduler.last_run(job)["ok"] and calls == [1]


def test_days_of_month_filter():
    async def h():
        return ""
    job = Job("monthly", "t", "08:00", h, days_of_month=[15])
    assert not scheduler.is_due(job, datetime(2026, 12, 14, 9, 0, tzinfo=TZ))


def test_due_dates_and_windows():
    assert reminders.due_date("30th", 2027, 2) == date(2027, 2, 28)
    assert [(c, d.isoformat()) for c, d in reminders.windows(date(2026, 12, 13))] == [("15th", "2026-12-15")]
    # Early January still nudges about December 30th (3 days of overdue reminders by default)
    assert ("30th", date(2026, 12, 30)) in reminders.windows(date(2027, 1, 1))


def test_bill_reminder_posts_once(monkeypatch):
    async def fake_bills(month):
        return {"month_column": "Dec", "paid": [],
                "unpaid": [{"id": "b1", "name": "Credit card", "cycle": "15th", "url": ""},
                           {"id": "b2", "name": "Car loan", "cycle": "30th", "url": ""}]}

    monkeypatch.setattr(money, "bills", fake_bills)
    out = asyncio.run(reminders.check(date(2026, 12, 13)))
    assert "1 bill due on the 15th (in 2 days)" in out
    assert asyncio.run(reminders.check(date(2026, 12, 13))) == "Nothing due"  # no duplicate the same day
    n = [x for x in db.list_notifications() if x["source"] == "reminders"][0]
    assert "Credit card" in n["body"] and "Car loan" not in n["body"]


def test_brief_falls_back_to_plain_text(monkeypatch):
    async def fake_gather(today):
        return {"date": "2026-12-04", "weekday": "Friday", "events": [{"title": "Standup", "start": "2026-12-04T09:00:00+08:00"}],
                "bills_due": [{"due": "2026-12-15", "cycle": "15th", "days_left": 11, "bills": ["Credit card"]}],
                "spending": {"month_to_date": 18640, "top_categories": []}, "yesterday": []}

    monkeypatch.setattr(brief, "gather", fake_gather)
    b = asyncio.run(brief.generate(date(2026, 12, 4)))  # no API key in tests, so the brain can't write it
    assert b["written_by"] == "template"
    assert "09:00 Standup" in b["markdown"] and "₱18,640" in b["markdown"]
    assert brief.stored(date(2026, 12, 4))["markdown"] == b["markdown"]


def test_jobs_and_notifications_api():
    with TestClient(app) as c:
        ids = {j["id"] for j in c.get("/api/jobs").json()}
        assert {"bill-reminders", "morning-brief"} <= ids
        db.notify("test", "Hello", key="hello-1")
        unread = c.get("/api/notifications", params={"unread": True}).json()
        nid = next(n["id"] for n in unread if n["key"] == "hello-1")
        c.post(f"/api/notifications/{nid}/read")
        assert all(n["id"] != nid for n in c.get("/api/notifications", params={"unread": True}).json())

