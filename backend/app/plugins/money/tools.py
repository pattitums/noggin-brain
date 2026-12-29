from ...core.plugin import ToolSpec, obj_schema
from . import service

S = {"type": "string"}
LIST = {"type": "array", "items": {"type": "string"}}


async def _summary(a):
    return await service.summary(a.get("month"))


async def _expenses(a):
    return await service.expenses(a.get("month"))


async def _add(a):
    return await service.add_expense(a["item"], float(a["amount"]), a.get("category"), a.get("payment"),
                                     a.get("date"), a.get("notes"), a.get("windfall"))


async def _paid(a):
    return await service.mark_bill_paid(a.get("bill_id") or a["page_id"], a.get("month"), a.get("paid", True))


async def _options(a):
    return await service.expense_options()


async def _salary(a):
    return await service.add_salary(float(a["net"]), a.get("date"), a.get("gross"), a.get("notes"))


async def _income_add(a):
    return await service.add_income(a["source"], float(a["amount"]), a.get("category"), a.get("account"),
                                    a.get("date"), a.get("notes"), a.get("gross"))


async def _income_update(a):
    return await service.update_income(a["id"], {k: v for k, v in a.items() if k != "id"})


async def _income_delete(a):
    return await service.delete_income(a["id"])


async def _journal(a):
    return await service.journal(a.get("month"))


async def _undo_income_add(c):
    await service.delete_income(c["result"]["id"])
    return "Removed the money in."


async def _undo_income_update(c):
    await service.update_income(c["result"]["id"], c["result"]["before"])
    return "Put the money in back as it was."


async def _bill(a):
    return await service.add_bill(a["name"], a.get("cycle"))


async def _utility(a):
    return await service.add_utility(a["type"], a.get("start"), a.get("end"), a.get("due"), a.get("used"), a.get("rate"))


async def _delete(a):
    return await service.delete_expense(a["id"])


async def _update(a):
    return await service.update_expense(a["id"], {k: v for k, v in a.items() if k != "id"})


async def _undo_update(c):
    await service.update_expense(c["result"]["id"], c["result"]["before"])
    return "Put the expense back as it was."


# --- undo (core/changes.py) ---

async def _undo_add(c):
    await service.remove_expense(c["result"]["id"])
    return "Removed the expense."


async def _undo_paid(c):
    r, i = c["result"], c["input"]
    await service.mark_bill_paid(i.get("bill_id") or i["page_id"], r.get("month"), not r.get("paid", True))
    return f"Marked it {'unpaid' if r.get('paid', True) else 'paid'} again."


async def _undo_bill(c):
    await service.remove_bill(c["result"]["id"])
    return "Stopped tracking the bill."


async def _compare(a):
    return await service.compare(a.get("month"))


async def _utilities(a):
    return await service.utility_history()


TOOLS = [
    ToolSpec("money_compare", "Spending this month (YYYY-MM, default current) vs the month before, by category, "
             "with salary for both.", obj_schema({"month": S}), _compare),
    ToolSpec("money_utilities", "Electricity (Meralco), water and fuel usage and amounts over time.",
             obj_schema({}), _utilities),
    ToolSpec("money_summary", "Money overview for a month (YYYY-MM, default this month): total spent, spending "
             "by category, how much was paid from windfalls, money in (income) by category and what's left, "
             "salary received, bills/loans paid and unpaid, latest utility bills.",
             obj_schema({"month": S}), _summary),
    ToolSpec("money_expenses", "Every expense in a month (YYYY-MM), with date, amount, category and payment method.",
             obj_schema({"month": S}), _expenses),
    ToolSpec("money_add_expense", "Log an expense. Use the existing category and payment method names from "
             "money_options. date is YYYY-MM-DD, default today. windfall names the extra money "
             "that paid for it (a bonus, a gift, a loan); it is still an expense. Leave it out for everyday money.",
             obj_schema({"item": S, "amount": {"type": "number"}, "category": LIST, "payment": LIST, "date": S, "notes": S,
                         "windfall": S},
                        ["item", "amount"]), _add, effect="write", undo=_undo_add),
    ToolSpec("money_mark_bill_paid", "Tick a bill or loan as paid (or unpaid) for a month (YYYY-MM, default this "
             "month). bill_id comes from money_summary's bills list.",
             obj_schema({"bill_id": S, "month": S, "paid": {"type": "boolean"}}, ["bill_id"]), _paid,
             effect="write", undo=_undo_paid),
    ToolSpec("money_options", "The category and payment method names to use for expenses.", obj_schema({}), _options),
    ToolSpec("money_journal", "Money in and money out for a month (YYYY-MM, default this month) in one list, "
             "newest first, each with kind in/out and account, plus totals in, out, left and per account.",
             obj_schema({"month": S}), _journal),
    ToolSpec("money_add_income", "Log money received: source (who paid or what it was), amount, category (from "
             "money_options' income_categories: Salary, Freelance, Bonus, Gift, Refund, Interest...), account (where "
             "it went, from money_options' payments), date YYYY-MM-DD (default today), notes, gross (salary before "
             "deductions). Not for spending: that's money_add_expense.",
             obj_schema({"source": S, "amount": {"type": "number"}, "category": S, "account": S, "date": S,
                         "notes": S, "gross": {"type": "number"}}, ["source", "amount"]),
             _income_add, effect="write", undo=_undo_income_add),
    ToolSpec("money_update_income", "Change money in: give its id (from money_journal, kind in) and only the fields "
             "to change (source, amount, category, account, date, notes, gross).",
             obj_schema({"id": S, "source": S, "amount": {"type": "number"}, "category": S, "account": S, "date": S,
                         "notes": S, "gross": {"type": "number"}}, ["id"]),
             _income_update, effect="write", undo=_undo_income_update),
    ToolSpec("money_delete_income", "Delete money in logged by mistake. id comes from money_journal.",
             obj_schema({"id": S}, ["id"]), _income_delete, effect="delete"),
    ToolSpec("money_add_salary", "Record salary received: net amount, optional gross, date YYYY-MM-DD (default today). "
             "The same as money_add_income with category Salary.",
             obj_schema({"net": {"type": "number"}, "gross": {"type": "number"}, "date": S, "notes": S}, ["net"]),
             _salary, effect="write"),
    ToolSpec("money_add_bill", "Start tracking a recurring bill or loan. cycle is '15th' or '30th' (when it's due; "
             "bill reminders use it).", obj_schema({"name": S, "cycle": S}, ["name"]), _bill, effect="write",
             undo=_undo_bill),
    ToolSpec("money_add_utility", "Record a utility bill: type (Electricity, Water, Fuel...), period start and end "
             "(YYYY-MM-DD), amount due, amount used (kWh, cubic metres, litres) and rate.",
             obj_schema({"type": S, "start": S, "end": S, "due": {"type": "number"}, "used": {"type": "number"},
                         "rate": {"type": "number"}}, ["type"]), _utility, effect="write"),
    ToolSpec("money_update_expense", "Change an expense: give its id (from money_expenses) and only the fields "
             "to change (item, amount, date YYYY-MM-DD, category, payment, notes, windfall). An empty notes "
             "or windfall clears it.",
             obj_schema({"id": S, "item": S, "amount": {"type": "number"}, "category": LIST, "payment": LIST,
                         "date": S, "notes": S, "windfall": S}, ["id"]), _update, effect="write", undo=_undo_update),
    ToolSpec("money_delete_expense", "Delete an expense logged by mistake. id comes from money_expenses.",
             obj_schema({"id": S}, ["id"]), _delete, effect="delete"),
]
