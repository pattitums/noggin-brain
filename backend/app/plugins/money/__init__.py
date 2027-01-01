"""Money: a journal of money in and money out, monthly spending, bills and utilities, with quick entry and a month-end review.
It keeps its data in Noggin's database, or in your Notion trackers when you choose (MONEY_STORE);
it doesn't need Notion."""

from ...core.config import local_today
from ...core.plugin import Chip, Job, Plugin, SetupGuide, Status
from . import service, store
from .routes import router
from .settings import settings
from .tools import TOOLS


def _bills_label() -> str:
    """The bill tracker used this year (one per year when the label has a year in it)."""
    return store.bill_tracker(local_today().year)[0] or settings().bills_db


def status() -> Status:
    if store.which() == "local":
        return Status("ready", "Kept in Noggin")
    from ...core.plugin import plugin_ready
    if not plugin_ready("notion"):
        return Status("needs_setup", "MONEY_STORE is notion: set up the Notion plugin, or set MONEY_STORE=local")
    from ..notion.settings import settings as notion_settings
    s = settings()
    missing = [d for d in (s.expenses_db, s.salary_db, s.consumption_db, _bills_label()) if d not in notion_settings().db_map]
    if missing:
        return Status("needs_setup", "Add to NOTION_DATABASES: " + ", ".join(missing))
    return Status("ready", "Kept in your Notion trackers")


def context() -> str | None:
    s = settings()
    if store.which() == "notion":
        return (f"Money is kept in Notion: expenses in '{s.expenses_db}', salary in '{s.salary_db}', utilities in "
                f"'{s.consumption_db}', bills/loans in '{_bills_label()}'; money in other than salary is kept in Noggin. "
                "Use the money_* tools for these, not notion_*.")
    return ("Money (expenses, income, bills and loans, utilities) is kept in Noggin. Use the money_* tools for it.")


GUIDANCE = [
    "Spending (\"350 lunch\", a receipt photo, a payment-app or bank screenshot): money_add_expense. For a receipt or "
    "screenshot use the total, the merchant as the item, and the date shown. Pick category and payment method from "
    "money_options; a payment-app screenshot (GCash, Venmo...) was paid with that app.",
    "A payment for a bill or loan listed in money_summary's bills: log the expense and also money_mark_bill_paid "
    "for that month. A new recurring bill or loan to track: money_add_bill.",
    "A utility bill (electricity, water, fuel) with its period, amount and usage: money_add_utility.",
    "Money received (salary or a payslip, freelance pay, a bonus, a gift, a refund, interest): money_add_income, "
    "with a category from money_options' income_categories. Spending is never income, even if a windfall paid for it.",
]


async def _database_choices() -> list[str]:
    """The labels in NOTION_DATABASES, for MONEY_*_DB (only used when money is kept in Notion)."""
    from ...core.plugin import plugin_ready
    if not plugin_ready("notion"):
        return []
    from ..notion.settings import settings as notion_settings
    return list(notion_settings().db_map)


def setup_guide() -> SetupGuide:
    return SetupGuide(
        steps=[
            "Nothing to connect: Money keeps money in and out, bills and utilities in Noggin itself.",
            "Already track money in Notion? Tick those trackers in the Notion step; MONEY_STORE auto then uses them "
            "(or set it to notion or local). Give the name of each tracker below (layout in docs/money.md).",
        ],
        fields=["MONEY_STORE", "MONEY_EXPENSES_DB", "MONEY_SALARY_DB", "MONEY_CONSUMPTION_DB", "MONEY_BILLS_DB"],
    )


plugin = Plugin(
    id="money",
    name="Money",
    description="A journal of money in and out, bills and utilities, kept in Noggin or in your Notion trackers.",
    setting_choices={k: _database_choices for k in
                     ("MONEY_EXPENSES_DB", "MONEY_SALARY_DB", "MONEY_CONSUMPTION_DB", "MONEY_BILLS_DB")},
    router=router,
    tools=TOOLS,
    jobs=[Job("money-review", "Month-end money review of the month that just ended", "08:00", service.review_job,
              days_of_month=[1])],
    status=status,
    context=context,
    guidance=GUIDANCE,
    chips=[Chip("spent", "Spent", "Log it as an expense with money_add_expense.", ["money_add_expense"]),
           Chip("income", "Income", "Log it as money in with money_add_income.", ["money_add_income"])],
    setup=setup_guide,
)
