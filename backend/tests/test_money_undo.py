"""Undo for the brain's Money changes."""

import asyncio

from app.plugins.money import service
from app.plugins.money.tools import TOOLS


def tool(name):
    return next(t for t in TOOLS if t.name == name)


def test_expense_and_bill_undo(monkeypatch):
    seen = []

    async def remove_expense(expense_id):
        seen.append(("remove", expense_id))

    async def mark_bill_paid(page_id, month=None, paid=True):
        seen.append(("paid", page_id, month, paid))
        return {"id": page_id, "month": month, "paid": paid}
    monkeypatch.setattr(service, "remove_expense", remove_expense)
    monkeypatch.setattr(service, "mark_bill_paid", mark_bill_paid)
    asyncio.run(tool("money_add_expense").undo({"input": {}, "before": None, "result": {"id": "x1"}}))
    # Undone in January, a bill ticked in December is unticked for December.
    asyncio.run(tool("money_mark_bill_paid").undo({"input": {"page_id": "b1"}, "before": None,
                                                    "result": {"id": "b1", "month": "2026-12", "paid": True}}))
    assert seen == [("remove", "x1"), ("paid", "b1", "2026-12", False)]
