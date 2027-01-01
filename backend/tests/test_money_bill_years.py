"""Money in Notion: one bill tracker per year, and the months after its year ends."""

import asyncio
from datetime import date

import pytest

from app.core.errors import ConnectorError
from app.plugins.money import service as money
from app.plugins.money import store
from app.plugins.notion import client as notion
from app.plugins.notion.settings import settings as notion_settings

run = asyncio.run
OLD, NEW = "Bill Loan Tracker 2026", "Bill Loan Tracker 2027"


def bill(id, name, cycle="15th", **months):
    return {"id": id, "url": "", "properties": {"Bill/Loan": name, "15th/30th": cycle, **months}}


@pytest.fixture
def trackers(monkeypatch, tmp_path):
    from app.core import config, db
    monkeypatch.setattr(store, "which", lambda: "notion")
    monkeypatch.setattr(store, "plugin_ready", lambda pid: True)
    monkeypatch.setattr(config.get_settings(), "data_dir", str(tmp_path))
    monkeypatch.setattr(db, "_conns", {})
    monkeypatch.setattr(notion_settings(), "databases", f"{OLD}=a")
    rows = {OLD: [bill("b1", "Internet", Jan=True, Dec=True), bill("b2", "Car loan", "30th", Jan=True, Dec=False)]}

    async def query(database, limit=25, filter=None, sorts=None):
        return rows.get(database, [])

    async def update_page(database, page_id, values):
        next(r for r in rows[database] if r["id"] == page_id)["properties"].update(values)
        return {"id": page_id, "url": ""}

    monkeypatch.setattr(notion, "query", query)
    monkeypatch.setattr(notion, "update_page", update_page)
    return rows


def names(month, which="unpaid"):
    return [b["name"] for b in run(money.bills(month))[which]]


def list_2027(monkeypatch, rows):
    monkeypatch.setattr(notion_settings(), "databases", f"{OLD}=a,{NEW}=b")
    rows[NEW] = [bill("n1", "Internet"), bill("n2", "Car loan", "30th")]


def test_last_januarys_ticks_dont_count_for_this_january(trackers):
    assert names("2027-01") == ["Internet", "Car loan"]
    assert "2027" in run(money.bills("2027-01"))["note"]
    assert names("2026-01", "paid") == ["Internet", "Car loan"]  # the tracker's own year is as before
    assert names("2026-12") == ["Car loan"] and "note" not in run(money.bills("2026-12"))


def test_ticks_without_a_tracker_stay_out_of_last_years(trackers):
    run(money.mark_bill_paid("b2", "2027-12"))
    assert names("2027-12", "paid") == ["Car loan"] and names("2027-11", "paid") == []
    assert trackers[OLD][1]["properties"]["Dec"] is False  # 2026's December is untouched
    run(money.mark_bill_paid("b2", "2027-12", False))
    assert names("2027-12", "paid") == []


def test_new_tracker_takes_over_and_keeps_earlier_ticks(trackers, monkeypatch):
    run(money.mark_bill_paid("b1", "2027-01"))
    list_2027(monkeypatch, trackers)  # MONEY_BILLS_DB still says 2026
    assert names("2027-01", "paid") == ["Internet"] and "note" not in run(money.bills("2027-01"))
    run(money.mark_bill_paid("n2", "2027-01"))
    assert trackers[NEW][1]["properties"]["Jan"] is True
    run(money.mark_bill_paid("n1", "2027-01", False))  # also drops the tick Noggin kept
    assert names("2027-01") == ["Internet"]
    assert names("2026-12") == ["Car loan"]


def test_year_before_the_first_tracker(trackers):
    out = run(money.bills("2025-12"))
    assert out["paid"] == out["unpaid"] == [] and "2025" in out["note"]
    with pytest.raises(ConnectorError):
        run(money.mark_bill_paid("b1", "2025-12"))


def test_label_without_a_year_is_used_every_year(trackers, monkeypatch):
    from app.plugins.money.settings import settings
    monkeypatch.setattr(settings(), "bills_db", "Bills")
    monkeypatch.setattr(notion_settings(), "databases", "Bills=a")
    trackers["Bills"] = trackers[OLD]
    assert names("2027-12", "paid") == ["Internet"]


def test_january_reminders_come(trackers):
    from app.plugins.reminders import service as reminders
    item = next(i for i in run(reminders.upcoming(date(2027, 1, 14))) if i["due"] == "2027-01-15")
    assert [b["name"] for b in item["unpaid"]] == ["Internet"]


def test_copy_into_noggin_keeps_years_apart(trackers, monkeypatch):
    monkeypatch.setattr(money, "local_today", lambda: date(2027, 1, 20))
    run(money.mark_bill_paid("b1", "2027-01"))
    assert run(money.import_from_notion())["bills"] == 2
    list_2027(monkeypatch, trackers)
    assert run(money.import_from_notion())["bills"] == 0  # the same bills, not two of each
    monkeypatch.setattr(store, "which", lambda: "local")
    assert names("2027-01", "paid") == ["Internet"]
    assert names("2026-01", "paid") == ["Internet", "Car loan"]
    assert names("2026-12") == ["Car loan"]


def test_copy_again_matches_notion_until_the_switch(trackers, monkeypatch):
    monkeypatch.setattr(money, "local_today", lambda: date(2026, 12, 29))
    pay = {"Pay Date": "2026-12-29", "Net Amount": 0, "Gross Amount": None, "Notes": "13th month"}
    trackers["Salary Tracker"] = [{"id": "s1", "url": "", "properties": pay}]
    trackers["Expense Tracker"] = [
        {"id": f"e{i}", "url": "", "properties": {"Expense": f"Lunch {i}", "Amount Paid": 100, "Date": d,
                                                 "Category": ["Food"], "Payment Method": ["Cash"], "Notes": ""}}
        for i, d in enumerate(["2026-12-01", "2026-12-02", None])]
    trackers["Consumption Tracker"] = [{"id": "c1", "url": "", "properties": {
        "Bill Type": "Fuel", "Covered Dates": "2026-12-16", "Amount Due": 1800, "Remarks": "KM: 280"}}]
    run(money.mark_bill_paid("b2", "2027-01"))  # paid early: Noggin keeps it, there's no 2027 tracker
    run(money.add_income("Gift from Ana", 500, "Gift", on="2026-12-24"))  # Noggin's own, never touched
    first = run(money.import_from_notion())
    assert (first["expenses"], first["salary"], first["no_date"]) == (2, 1, 1)
    same = run(money.import_from_notion())
    assert not any(v for k, v in same.items() if k not in ("no_date", "note"))

    pay.update({"Net Amount": 30000, "Gross Amount": 30000})
    del trackers["Expense Tracker"][0]
    trackers[OLD][0]["properties"].update({"Dec": False, "Bill/Loan": "Fibre"})
    again = run(money.import_from_notion())
    assert (again["expenses"], again["bills"], again["removed"], again["changed"]) == (0, 0, 1, 3)

    monkeypatch.setattr(store, "which", lambda: "local")
    income = run(money.income("2026-12"))
    assert income["total"] == 30500 and {"13th month", None} == {r["notes"] for r in income["items"]}
    assert run(money.expenses("2026-12"))["spent"] == 100
    assert names("2026-12") == ["Fibre", "Car loan"]
    assert names("2027-01") == ["Fibre"] and names("2027-01", "paid") == ["Car loan"]
    assert run(money.utility_history())["Fuel"][0]["notes"] == "KM: 280"

    # Ids from before the switch (an undo, a change that waited offline) reach the copied rows.
    run(money.mark_bill_paid("b1", "2027-01"))
    assert names("2027-01") == []
    assert run(money.delete_expense("e1"))["deleted"] and not run(money.delete_expense("gone"))["deleted"]
    # In Noggin, what you change there counts: another copy leaves it alone.
    run(money.update_income("s1", {"amount": 31000}))
    run(money.import_from_notion())
    assert run(money.income("2026-12"))["total"] == 31500


def test_old_money_tables_get_notes_and_a_deleted_payslip_stays_deleted(trackers, monkeypatch):
    from app.core import db
    monkeypatch.setattr(store, "which", lambda: "local")
    db.conn().executescript(store.SCHEMA.replace("created_at TEXT NOT NULL,\n    notes TEXT", "created_at TEXT NOT NULL"))
    db.execute("INSERT INTO money_salary (date, net, created_at) VALUES ('2026-12-15', 30000, 'x')")
    run(money.add_utility("Water", "2026-12-01", due=600))
    row = run(money.income("2026-12"))["items"][0]
    run(money.delete_income(row["id"]))
    store._ready.clear()
    assert run(money.income("2026-12"))["total"] == 0
