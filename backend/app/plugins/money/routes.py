from fastapi import APIRouter
from pydantic import BaseModel

from . import service

router = APIRouter()


@router.get("/summary")
async def summary(month: str | None = None):
    """month as YYYY-MM; defaults to the current month."""
    return await service.summary(month)


@router.get("/expenses")
async def expenses(month: str | None = None):
    return await service.expenses(month)


@router.get("/bills")
async def bills(month: str | None = None):
    return await service.bills(month)


class ExpenseIn(BaseModel):
    item: str
    amount: float
    category: list[str] | str | None = None
    payment: list[str] | str | None = None
    date: str | None = None
    notes: str | None = None
    windfall: str | None = None  # the extra money that paid for it (a bonus, a loan)


@router.post("/expenses")
async def add_expense(e: ExpenseIn):
    return await service.add_expense(e.item, e.amount, e.category, e.payment, e.date, e.notes, e.windfall)


class ExpenseChange(BaseModel):
    """Only the fields sent are changed."""
    item: str | None = None
    amount: float | None = None
    category: list[str] | str | None = None
    payment: list[str] | str | None = None
    date: str | None = None
    notes: str | None = None
    windfall: str | None = None


@router.patch("/expenses/{expense_id}")
async def update_expense(expense_id: str, e: ExpenseChange):
    return await service.update_expense(expense_id, e.model_dump(exclude_unset=True))


class PaidIn(BaseModel):
    month: str | None = None
    paid: bool = True


@router.post("/bills/{bill_id}/paid")
async def mark_paid(bill_id: str, body: PaidIn):
    return await service.mark_bill_paid(bill_id, body.month, body.paid)


class BillIn(BaseModel):
    name: str
    cycle: str | None = None  # "15th" or "30th", for reminders


@router.post("/bills")
async def add_bill(b: BillIn):
    return await service.add_bill(b.name, b.cycle)


@router.delete("/bills/{bill_id}")
async def remove_bill(bill_id: str):
    return await service.remove_bill(bill_id)


@router.delete("/expenses/{expense_id}")
async def delete_expense(expense_id: str):
    return await service.delete_expense(expense_id)


class SalaryIn(BaseModel):
    net: float
    gross: float | None = None
    date: str | None = None
    notes: str | None = None


@router.post("/salary")
async def add_salary(x: SalaryIn):
    return await service.add_salary(x.net, x.date, x.gross, x.notes)


@router.get("/journal")
async def journal(month: str | None = None):
    """Money in and money out for a month in one list, with totals per account."""
    return await service.journal(month)


@router.get("/income")
async def income(month: str | None = None):
    return await service.income(month)


class IncomeIn(BaseModel):
    source: str  # who paid you or what it was: "Acme payroll", "Freelance logo", "Tax refund"
    amount: float
    category: str | None = None  # Salary, Freelance, Bonus, Gift, Refund, Interest...
    account: str | None = None  # where it went: cash, a bank, an e-wallet
    date: str | None = None
    notes: str | None = None
    gross: float | None = None  # salary before deductions


@router.post("/income")
async def add_income(x: IncomeIn):
    return await service.add_income(x.source, x.amount, x.category, x.account, x.date, x.notes, x.gross)


class IncomeChange(BaseModel):
    """Only the fields sent are changed."""
    source: str | None = None
    amount: float | None = None
    category: str | None = None
    account: str | None = None
    date: str | None = None
    notes: str | None = None
    gross: float | None = None


@router.patch("/income/{income_id}")
async def update_income(income_id: str, x: IncomeChange):
    return await service.update_income(income_id, x.model_dump(exclude_unset=True))


@router.delete("/income/{income_id}")
async def delete_income(income_id: str):
    return await service.delete_income(income_id)


class UtilityIn(BaseModel):
    type: str
    start: str | None = None
    end: str | None = None
    due: float | None = None
    used: float | None = None
    rate: float | None = None


@router.post("/utilities")
async def add_utility(u: UtilityIn):
    return await service.add_utility(u.type, u.start, u.end, u.due, u.used, u.rate)


@router.get("/store")
async def where():
    """Where Money keeps its data (local or notion), and how many rows the local copy has."""
    return service.where()


@router.post("/import-notion")
async def import_notion():
    """Copy the Notion trackers into Noggin's database; rows copied before are skipped."""
    return await service.import_from_notion()


@router.get("/options")
async def options():
    """Category and payment-method choices for the quick-add form."""
    return await service.expense_options()


@router.get("/compare")
async def compare(month: str | None = None):
    """Month vs the month before, by category."""
    return await service.compare(month)


@router.get("/utilities")
async def utilities():
    """Usage and amount due over time per bill type."""
    return await service.utility_history()


@router.get("/review")
async def review(month: str):
    return service.stored_review(month)


@router.post("/review")
async def write_review(month: str | None = None):
    return await service.review(month)
