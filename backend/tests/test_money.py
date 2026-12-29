import asyncio

import pytest

from app.plugins.money import service as money
from app.plugins.money import store
from app.plugins.notion import client as notion


@pytest.fixture
def in_notion(monkeypatch):
    """Money kept in the Notion trackers (as if MONEY_STORE=notion and Notion were set up)."""
    monkeypatch.setattr(store, "which", lambda: "notion")
    monkeypatch.setattr(store, "plugin_ready", lambda pid: True)


@pytest.fixture
def in_kms(monkeypatch, tmp_path):
    """Money kept in Noggin's database, a fresh one per test."""
    from app.core import config, db
    monkeypatch.setattr(store, "which", lambda: "local")
    monkeypatch.setattr(config.get_settings(), "data_dir", str(tmp_path))
    monkeypatch.setattr(db, "_conns", {})


def test_money_summary(monkeypatch, in_notion):
    rows = {
        "Expense Tracker": [
            {"id": "e1", "url": "u1", "properties": {"Expense": "Groceries SM", "Amount Paid": 2500, "Date": "2026-12-02",
                                                       "Category": ["Groceries"], "Payment Method": ["GCash"], "Windfall Source": None}},
            {"id": "e2", "url": "u2", "properties": {"Expense": "Jollibee", "Amount Paid": 350, "Date": "2026-12-03",
                                                       "Category": ["Food", "Wants"], "Payment Method": ["Cash"], "Windfall Source": None}},
            {"id": "e3", "url": "u3", "properties": {"Expense": "Shoes", "Amount Paid": 1500, "Date": "2026-12-01",
                                                       "Category": ["Wants"], "Payment Method": ["Cash"], "Windfall Source": "Bonus"}},
        ],
        "Salary Tracker": [{"id": "s1", "url": "", "properties": {"Net Amount": 30000, "Gross Amount": 36000}}],
        "Bill Loan Tracker 2026": [
            {"id": "b1", "url": "", "properties": {"Bill/Loan": "PLDT", "15th/30th": "15th", "Dec": True}},
            {"id": "b2", "url": "", "properties": {"Bill/Loan": "Car loan", "15th/30th": "30th", "Dec": False}},
        ],
        "Consumption Tracker": [
            {"id": "c1", "url": "", "properties": {"Bill Type": "Meralco", "Covered Dates": "2026-11-01 → 2026-11-30", "Amount Due": 4200}},
            {"id": "c2", "url": "", "properties": {"Bill Type": "Meralco", "Covered Dates": "2026-10-01 → 2026-10-31", "Amount Due": 3900}},
        ],
    }

    async def fake_query(database, limit=25, filter=None, sorts=None):
        return rows[database]

    monkeypatch.setattr(notion, "query", fake_query)
    out = asyncio.run(money.summary("2026-12"))
    # A row paid from a windfall is still spending; windfall sums what those rows cost.
    assert out["spent"] == 4350 and out["windfall"] == 1500
    assert out["by_category"][0] == {"category": "Groceries", "amount": 2500}
    assert out["salary"]["net"] == 30000
    assert [b["name"] for b in out["bills"]["unpaid"]] == ["Car loan"]
    assert out["utilities"] == [{"type": "Meralco", "period": "2026-11-01 → 2026-11-30", "due": 4200, "used": None, "url": ""}]


def test_add_expense_maps_fields(monkeypatch, in_notion):
    seen = {}

    async def fake_create(database, values, body=None):
        seen.update(database=database, values=values)
        return {"id": "p1", "url": "u"}

    monkeypatch.setattr(notion, "create_page", fake_create)
    asyncio.run(money.add_expense("Grab", 180, ["Transportation"], ["GCash"], "2026-12-04"))
    assert seen["database"] == "Expense Tracker"
    assert seen["values"]["Amount Paid"] == 180 and seen["values"]["Category"] == ["Transportation"]


def test_money_works_without_notion(in_kms):
    run = asyncio.run
    run(money.add_expense("Groceries", 2500, ["Groceries"], ["Cash"], "2026-12-02"))
    lunch = run(money.add_expense("Lunch", 350, "Food", None, "2026-12-03"))
    run(money.add_expense("Last month", 999, ["Food"], None, "2026-11-30"))
    run(money.add_salary(30000, "2026-12-15", 36000))
    internet = run(money.add_bill("Internet", "15th"))
    run(money.add_bill("Car loan", "30th"))
    run(money.add_utility("Electricity", "2026-11-01", "2026-11-30", due=4200, used=310))
    run(money.mark_bill_paid(internet["id"], "2026-12"))

    out = run(money.summary("2026-12"))
    assert out["store"] == "local"
    assert out["spent"] == 2850 and out["by_category"][0] == {"category": "Groceries", "amount": 2500}
    assert out["recent"][0]["item"] == "Lunch" and out["recent"][0]["category"] == ["Food"]
    assert out["salary"] == {"net": 30000, "gross": 36000, "payslips": 1}
    assert [b["name"] for b in out["bills"]["paid"]] == ["Internet"]
    assert [b["name"] for b in out["bills"]["unpaid"]] == ["Car loan"]
    assert out["utilities"][0]["period"] == "2026-11-01 → 2026-11-30" and out["utilities"][0]["due"] == 4200
    # Paid is per month: next month the bill is due again.
    assert [b["name"] for b in run(money.bills("2027-01"))["unpaid"]] == ["Internet", "Car loan"]  # 15th first

    assert run(money.delete_expense(lunch["id"]))["deleted"]
    assert run(money.expenses("2026-12"))["spent"] == 2500
    opts = run(money.expense_options())
    assert "Groceries" in opts["categories"] and "Cash" in opts["payments"]
    # Notes and a windfall source are kept; a row paid from a windfall is still spending, and its source is offered next time.
    gift = run(money.add_expense("Cake", 2000, on="2026-12-20", notes="for Tita Ana", windfall="Gift"))
    row = next(r for r in run(money.expenses("2026-12"))["items"] if r["id"] == gift["id"])
    assert row["notes"] == "for Tita Ana" and row["windfall"] == "Gift"
    assert run(money.expenses("2026-12"))["windfall"] >= 2000
    assert "Gift" in run(money.expense_options())["windfalls"]
    assert run(money.compare("2026-12"))["spent_previous"] == 999


def test_copy_notion_trackers_into_the_kms(monkeypatch, in_kms):
    rows = {
        "Expense Tracker": [{"id": "e1", "url": "u1", "properties": {
            "Expense": "Groceries", "Amount Paid": 2500, "Date": "2026-12-02", "Category": ["Groceries"],
            "Payment Method": ["Cash"], "Windfall Source": None}}],
        "Salary Tracker": [{"id": "s1", "url": "", "properties": {"Pay Date": "2026-12-15", "Net Amount": 30000}}],
        "Bill Loan Tracker 2026": [{"id": "b1", "url": "", "properties": {"Bill/Loan": "Internet", "15th/30th": "15th",
                                                                          "Nov": True, "Dec": False}}],
        "Consumption Tracker": [{"id": "c1", "url": "", "properties": {
            "Bill Type": "Water", "Covered Dates": "2026-11-01 → 2026-11-30", "Amount Due": 600}}],
    }

    async def fake_query(database, limit=25, filter=None, sorts=None):
        return rows[database]

    monkeypatch.setattr(notion, "query", fake_query)
    monkeypatch.setattr(store, "plugin_ready", lambda pid: True)
    monkeypatch.setattr(money, "local_today", lambda: __import__("datetime").date(2026, 12, 10))
    first = asyncio.run(money.import_from_notion())
    assert (first["expenses"], first["salary"], first["bills"], first["utilities"]) == (1, 1, 1, 1)
    assert first["bill_months"] == 1
    again = asyncio.run(money.import_from_notion())
    assert (again["expenses"], again["bills"], again["utilities"]) == (0, 0, 0)  # nothing copied twice

    out = asyncio.run(money.summary("2026-11"))
    assert [b["name"] for b in out["bills"]["paid"]] == ["Internet"]
    assert asyncio.run(money.expenses("2026-12"))["spent"] == 2500
    assert out["utilities"][0]["period"] == "2026-11-01 → 2026-11-30"


def test_auto_store_follows_notion_setup(monkeypatch):
    from app.plugins.money.settings import settings
    monkeypatch.setattr(settings(), "store", "auto")
    assert store.which() == "local"  # no Notion token in the tests
    monkeypatch.setattr(settings(), "store", "notion")
    assert store.which() == "notion"


def test_money_does_not_need_notion():
    from app.plugins.money import plugin
    assert "notion" not in plugin.requires


def test_undo_works_with_money_in_the_kms(in_kms):
    from app.plugins.money import tools
    run = asyncio.run
    spec = {t.name: t for t in tools.TOOLS}
    added = run(spec["money_add_expense"].handler({"item": "Taxi", "amount": 200, "date": "2026-12-05"}))
    run(spec["money_add_expense"].undo({"input": {}, "result": added, "before": None}))
    assert run(money.expenses("2026-12"))["items"] == []

    bill = run(money.add_bill("Water", "30th"))
    paid = run(spec["money_mark_bill_paid"].handler({"bill_id": bill["id"], "month": "2026-12"}))
    run(spec["money_mark_bill_paid"].undo({"input": {"bill_id": bill["id"]}, "result": paid, "before": None}))
    assert [b["name"] for b in run(money.bills("2026-12"))["unpaid"]] == ["Water"]
    assert spec["money_delete_expense"].effect == "delete"


def test_edit_expense_in_the_kms(in_kms):
    run = asyncio.run
    row = run(money.add_expense("Lunch", 350, ["Food"], ["Cash"], "2026-12-03", "with team"))
    out = run(money.update_expense(row["id"], {"amount": "420", "payment": ["GCash"], "notes": "", "date": "2026-12-04"}))
    assert out["amount"] == 420 and out["payment"] == ["GCash"] and out["notes"] is None and out["date"] == "2026-12-04"
    assert out["before"] == {"amount": 350, "payment": ["Cash"], "notes": "with team", "date": "2026-12-03"}
    assert out["notion"] is None  # not copied from Notion: nothing to keep in step
    assert out["item"] == "Lunch" and out["category"] == ["Food"]  # fields left out stay
    with pytest.raises(Exception):
        run(money.update_expense(row["id"], {"item": " "}))
    with pytest.raises(Exception):
        run(money.update_expense("999", {"amount": 1}))


def test_edit_expense_goes_to_notion(monkeypatch, in_notion):
    seen = {}

    async def fake_live(page_id):
        return {"url": "u", "properties": {"Expense": "Grab", "Amount Paid": 180, "Date": "2026-12-04",
                                           "Category": ["Transportation"], "Payment Method": ["GCash"]}}

    async def fake_update(database, page_id, values):
        seen.update(database=database, page_id=page_id, values=values)
        return {"id": page_id, "url": "u"}

    monkeypatch.setattr(notion, "live_page", fake_live)
    monkeypatch.setattr(notion, "update_page", fake_update)
    out = asyncio.run(money.update_expense("p1", {"amount": 200, "notes": "airport"}))
    assert seen == {"database": "Expense Tracker", "page_id": "p1", "values": {"Amount Paid": 200.0, "Notes": "airport"}}
    assert out["notion"] == "synced" and out["before"]["amount"] == 180


def test_edit_copied_expense_syncs_to_notion(monkeypatch, in_kms):
    run = asyncio.run
    row = run(store.LocalStore().add_expense({"item": "Grab", "amount": 180, "date": "2026-12-04", "ref": "n1"}))
    pushed = []

    async def fake_update(database, page_id, values):
        pushed.append((page_id, values))
        return {"id": page_id}

    monkeypatch.setattr(store, "notion_set_up", lambda: True)
    monkeypatch.setattr(store, "plugin_ready", lambda pid: True)
    monkeypatch.setattr(notion, "update_page", fake_update)
    monkeypatch.setattr(store.NotionStore, "get_expense", lambda self, i: asyncio.sleep(0, None))
    out = run(money.update_expense(row["id"], {"item": "Grab to airport"}))
    assert pushed == [("n1", {"Expense": "Grab to airport"})] and out["notion"] == "synced"

    async def broken(database, page_id, values):
        raise RuntimeError("Notion 502")
    monkeypatch.setattr(notion, "update_page", broken)
    out = run(money.update_expense(row["id"], {"amount": 190}))
    assert out["amount"] == 190 and out["notion"].startswith("not synced")


def test_undo_an_expense_edit(in_kms):
    from app.plugins.money import tools
    run = asyncio.run
    spec = {t.name: t for t in tools.TOOLS}
    row = run(money.add_expense("Taxi", 200, ["Transport"], None, "2026-12-05"))
    changed = run(spec["money_update_expense"].handler({"id": row["id"], "amount": 250, "category": ["Gifts"]}))
    run(spec["money_update_expense"].undo({"input": {}, "result": changed, "before": None}))
    item = run(money.expenses("2026-12"))["items"][0]
    assert item["amount"] == 200 and item["category"] == ["Transport"]
