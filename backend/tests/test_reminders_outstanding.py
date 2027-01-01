"""Bills due: bills missed on the last 15th or 30th stay listed until that day comes round again."""

import asyncio
from datetime import date

import pytest

from app.core import config, db
from app.plugins.money import service as money
from app.plugins.money import store
from app.plugins.reminders import service as reminders

run = asyncio.run


@pytest.fixture
def local(monkeypatch, tmp_path):
    monkeypatch.setattr(store, "which", lambda: "local")
    monkeypatch.setattr(config.get_settings(), "data_dir", str(tmp_path))
    monkeypatch.setattr(db, "_conns", {})


def add(name, cycle, since="2026-01-05T00:00:00+00:00", ref=None):
    bill = run(store.current().add_bill({"name": name, "cycle": cycle, "ref": ref}))
    store._db().execute("UPDATE money_bills SET created_at = ? WHERE id = ?", (since, int(bill["id"])))
    return bill["id"]


def listed(today):
    return [(i["due"], b["name"]) for i in run(reminders.outstanding(today)) for b in i["unpaid"]]


def test_open_dates():
    def dates(*d):
        return [x.isoformat() for _, x in reminders.open_dates(date(*d))]
    assert dates(2026, 12, 29) == ["2026-12-15", "2026-12-30"]
    assert dates(2027, 1, 5) == ["2026-12-15", "2026-12-30"]
    assert dates(2027, 1, 13) == ["2026-12-30", "2027-01-15"]
    assert dates(2027, 3, 1) == ["2027-02-15", "2027-02-28"]


def test_missed_bills_stay_until_ticked(local):
    internet = add("Internet", "15th")
    add("Car loan", "30th")
    today = date(2026, 12, 29)
    assert listed(today) == [("2026-12-15", "Internet"), ("2026-12-30", "Car loan")]
    assert [i["due"] for i in run(reminders.upcoming(today))] == ["2026-12-30"]  # reminders stop as before
    run(money.mark_bill_paid(internet, "2026-12"))
    assert listed(today) == [("2026-12-30", "Car loan")]


def test_a_new_bill_isnt_late_from_last_month(local):
    add("Gym", "15th", since="2027-01-03T00:00:00+00:00")
    add("Rent", "15th", since="2027-01-03T00:00:00+00:00", ref="notion-1")  # copied from Notion, so older
    assert listed(date(2027, 1, 5)) == [("2026-12-15", "Rent")]
    assert ("2027-01-15", "Gym") in listed(date(2027, 1, 13))
