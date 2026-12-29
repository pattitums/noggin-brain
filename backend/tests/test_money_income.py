"""Money in (income) next to money out: the journal, salary as income, and Notion keeping only salary."""

import asyncio

import pytest

from app.core.errors import ConnectorError
from app.plugins.money import service as money
from app.plugins.money import store
from app.plugins.notion import client as notion

run = asyncio.run


@pytest.fixture
def in_kms(monkeypatch, tmp_path):
    from app.core import config, db
    monkeypatch.setattr(store, "which", lambda: "local")
    monkeypatch.setattr(config.get_settings(), "data_dir", str(tmp_path))
    monkeypatch.setattr(db, "_conns", {})


def test_journal_has_money_in_and_out(in_kms):
    run(money.add_expense("Groceries", 2500, ["Groceries"], ["Cash"], "2026-12-02"))
    run(money.add_expense("Grab", 300, ["Transportation"], ["GCash"], "2026-12-04"))
    run(money.add_salary(30000, "2026-12-15", 36000))
    gig = run(money.add_income("Logo for a cafe", 5000, "Freelance", "GCash", "2026-12-10", "half up front"))
    run(money.add_income("Old month", 1, "Gift", None, "2026-11-30"))

    j = run(money.journal("2026-12"))
    assert (j["in"], j["out"], j["left"]) == (35000, 2800, 32200)
    assert [(r["kind"], r["item"]) for r in j["items"]] == [
        ("in", "Salary"), ("in", "Logo for a cafe"), ("out", "Grab"), ("out", "Groceries")]
    gcash = next(a for a in j["accounts"] if a["account"] == "GCash")
    assert gcash == {"account": "GCash", "in": 5000, "out": 300, "net": 4700}

    out = run(money.summary("2026-12"))
    assert out["income"]["total"] == 35000 and out["left"] == 32200
    assert out["income"]["by_category"][0] == {"category": "Salary", "amount": 30000}
    assert out["salary"] == {"net": 30000, "gross": 36000, "payslips": 1}  # salary is income with category Salary
    assert out["journal"][0]["kind"] == "in"
    assert "Freelance" in run(money.expense_options())["income_categories"]

    changed = run(money.update_income(gig["id"], {"amount": 6000, "notes": ""}))
    assert changed["amount"] == 6000 and changed["notes"] is None and changed["before"] == {"amount": 5000, "notes": "half up front"}
    assert run(money.journal("2026-12"))["in"] == 36000
    assert run(money.delete_income(gig["id"]))["deleted"]
    assert run(money.income("2026-12"))["total"] == 30000
    assert run(money.compare("2026-12"))["income"] == 30000


def test_income_needs_a_source_and_an_amount(in_kms):
    with pytest.raises(ConnectorError):
        run(money.add_income("", 100))
    with pytest.raises(ConnectorError):
        run(money.add_income("Refund", 0))


def test_salary_kept_the_old_way_moves_into_income(in_kms):
    from app.core import db
    db.conn().executescript("CREATE TABLE money_salary (id INTEGER PRIMARY KEY AUTOINCREMENT, date TEXT NOT NULL, "
                            "net REAL NOT NULL DEFAULT 0, gross REAL, notes TEXT, ref TEXT, created_at TEXT NOT NULL)")
    db.execute("INSERT INTO money_salary (date, net, gross, created_at) VALUES ('2026-12-15', 30000, 36000, 'x')")
    out = run(money.income("2026-12"))
    assert out["total"] == 30000 and out["items"][0]["category"] == "Salary"
    store._ready.clear()  # opening again doesn't copy it twice
    assert run(money.income("2026-12"))["total"] == 30000


def test_notion_keeps_salary_and_noggin_keeps_other_income(monkeypatch, in_kms):
    monkeypatch.setattr(store, "which", lambda: "notion")
    monkeypatch.setattr(store, "plugin_ready", lambda pid: True)
    created = []

    async def fake_query(database, limit=25, filter=None, sorts=None):
        if database == "Salary Tracker":
            return [{"id": "s-1", "url": "u", "properties": {"Pay Date": "2026-12-15", "Net Amount": 30000}}]
        return []

    async def fake_create(database, values, body=None):
        created.append((database, values))
        return {"id": "s-2", "url": "u2"}

    monkeypatch.setattr(notion, "query", fake_query)
    monkeypatch.setattr(notion, "create_page", fake_create)
    run(money.add_income("Payroll", 30000, "Salary", "Bank", "2026-12-30"))
    assert created[0][0] == "Salary Tracker" and created[0][1]["Net Amount"] == 30000
    run(money.add_income("Tax refund", 1200, "Refund", "Bank", "2026-12-12"))
    assert len(created) == 1  # not a salary: kept in Noggin
    j = run(money.journal("2026-12"))
    assert j["in"] == 31200 and {r["item"] for r in j["items"]} == {"Salary", "Tax refund"}
    with pytest.raises(ConnectorError):
        run(money.update_income("s-1", {"account": "Cash"}))
