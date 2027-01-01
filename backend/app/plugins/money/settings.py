"""Money settings: where it keeps its data, the choices in the expense form, and, when it
keeps them in Notion, which databases (labels from NOTION_DATABASES) and fields it reads.
The Notion defaults follow the tracker layout in docs/money.md; override any with MONEY_* vars."""


from pydantic_settings import BaseSettings, SettingsConfigDict

from ...core.spaces import per_space


class MoneySettings(BaseSettings):
    model_config = SettingsConfigDict(env_file=".env", env_prefix="MONEY_", extra="ignore")

    # Where expenses, salary, bills and utilities are kept: "local" (Noggin's database), "notion"
    # (your Notion trackers, through the Notion plugin), or "auto": Notion when the Notion plugin is on
    # and NOTION_DATABASES lists the expense tracker, otherwise local.
    store: str = "auto"
    # Choices in the expense form when money is kept locally, comma-separated. Ones you've used are added.
    categories: str = "Food,Groceries,Transportation,Bills,Shopping,Health,Wants,Other"
    payment_methods: str = "Cash,Card,Bank transfer"
    # Kinds of money in, for the "Money in" form, comma-separated. Ones you've used are added. Salary is
    # the one that goes to the Notion Salary Tracker when money is kept in Notion.
    income_categories: str = "Salary,Freelance,Bonus,Gift,Refund,Interest,Other"

    # Notion only: labels from NOTION_DATABASES for each tracker.
    expenses_db: str = "Expense Tracker"  # label of the expense database in NOTION_DATABASES
    salary_db: str = "Salary Tracker"  # label of the salary database
    consumption_db: str = "Consumption Tracker"  # label of the utilities (consumption) database
    bills_db: str = "Bill Loan Tracker 2026"  # label of the bills and loans database

    # Expense Tracker fields
    expense_title: str = "Expense"  # property name in your Expense Tracker
    expense_amount: str = "Amount Paid"  # property name in your Expense Tracker
    expense_date: str = "Date"  # property name in your Expense Tracker
    expense_category: str = "Category"  # property name in your Expense Tracker
    expense_payment: str = "Payment Method"  # property name in your Expense Tracker
    expense_notes: str = "Notes"  # property name in your Expense Tracker
    expense_windfall: str = "Windfall Source"  # property name in your Expense Tracker

    # Salary Tracker fields
    salary_date: str = "Pay Date"  # property name in your Salary Tracker
    salary_net: str = "Net Amount"  # property name in your Salary Tracker
    salary_gross: str = "Gross Amount"  # property name in your Salary Tracker
    # Written only when Net Amount is a formula, so that gross minus deductions comes to the net.
    salary_deductions: str = "Deductions"  # property name in your Salary Tracker
    salary_notes: str = "Notes"  # property name in your Salary Tracker

    # Consumption Tracker fields
    consumption_type: str = "Bill Type"  # property name in your Consumption Tracker
    consumption_dates: str = "Covered Dates"  # property name in your Consumption Tracker
    consumption_due: str = "Amount Due"  # property name in your Consumption Tracker
    consumption_used: str = "Amt Consumed"  # property name in your Consumption Tracker
    consumption_rate: str = "Rate"  # property name in your Consumption Tracker
    consumption_notes: str = "Remarks"  # property name in your Consumption Tracker

    # Bill Loan Tracker fields: one checkbox per month, plus a 15th/30th select
    bills_title: str = "Bill/Loan"  # property name in your Bill Loan Tracker
    bills_cycle: str = "15th/30th"  # property name in your Bill Loan Tracker
    bills_months: str = "Jan,Feb,Mar,Apr,May,June,July,Aug,Sept,Oct,Nov,Dec"  # the month checkbox properties in your Bill Loan Tracker, Jan to Dec, comma-separated

    def month_column(self, month: int) -> str:
        return self.bills_months.split(",")[month - 1].strip()


# Per space (core/spaces.py): another space reads its own WORK_... values.
settings = per_space(MoneySettings)


# Plain-word help for the Settings tab (core/settings_page.py): name, what it does, example, where to get it.
def _column(tracker: str, what: str, default: str) -> dict:
    return {"label": f"{tracker}: {what} column",
            "what": f"Only when Money is kept in Notion: the name of the column in your {tracker} that holds {what}. "
                    "Change it if you named that column differently. Capitals and spaces must match.",
            "example": default}


def _tracker(what: str, default: str) -> dict:
    return {"label": f"Notion {what} tracker",
            "what": f"Only when Money is kept in Notion: the name you gave your {what} database in the Notion "
                    "databases setting (the part before =).",
            "example": default}


EXPLAIN = {
    "store": {
        "label": "Where your money records live",
        "what": "\"local\" keeps expenses, salary, bills and utilities in Noggin itself. \"notion\" uses your Notion "
                "trackers. \"auto\" uses Notion when it's set up and has an expense tracker, otherwise Noggin.",
        "example": "local",
    },
    "categories": {
        "label": "Expense categories",
        "what": "The categories to pick from when you add an expense kept in Noggin, separated by commas. "
                "Categories you type yourself are added to the list.",
        "example": "Food,Groceries,Transportation,Bills,Other",
    },
    "payment_methods": {
        "label": "Ways you pay",
        "what": "The payment methods to pick from when you add an expense kept in Noggin, separated by commas.",
        "example": "Cash,Card,Bank transfer,GCash",
    },
    "income_categories": {
        "label": "Kinds of money in",
        "what": "The categories to pick from when you log money you received, separated by commas. Categories "
                "you type yourself are added to the list. Salary goes to your Notion Salary Tracker when Money is "
                "kept in Notion; the others are kept in Noggin.",
        "example": "Salary,Freelance,Bonus,Gift,Refund,Interest,Other",
    },
    "expenses_db": _tracker("expense", "Expense Tracker"),
    "salary_db": _tracker("salary", "Salary Tracker"),
    "consumption_db": _tracker("utilities (consumption)", "Consumption Tracker"),
    "bills_db": {**_tracker("bills and loans", "Bill Loan Tracker 2026"),
                 "what": "Only when Money is kept in Notion: the name you gave your bills and loans database in the "
                         "Notion databases setting (the part before =). With a year in the name, next year's tracker "
                         "is picked up by itself: list it with the same name and the new year."},
    "expense_title": _column("Expense Tracker", "what you bought", "Expense"),
    "expense_amount": _column("Expense Tracker", "the amount paid", "Amount Paid"),
    "expense_date": _column("Expense Tracker", "the date", "Date"),
    "expense_category": _column("Expense Tracker", "the category", "Category"),
    "expense_payment": _column("Expense Tracker", "how you paid", "Payment Method"),
    "expense_notes": _column("Expense Tracker", "notes", "Notes"),
    "expense_windfall": _column("Expense Tracker", "the extra money that paid for an expense (a bonus, a gift, a loan)", "Windfall Source"),
    "salary_date": _column("Salary Tracker", "the pay date", "Pay Date"),
    "salary_net": _column("Salary Tracker", "take-home pay", "Net Amount"),
    "salary_gross": _column("Salary Tracker", "pay before deductions", "Gross Amount"),
    "salary_deductions": _column("Salary Tracker", "deductions (used when take-home pay is a formula)", "Deductions"),
    "salary_notes": _column("Salary Tracker", "notes", "Notes"),
    "consumption_type": _column("Consumption Tracker", "the kind of bill (electricity, water…)", "Bill Type"),
    "consumption_dates": _column("Consumption Tracker", "the dates the bill covers", "Covered Dates"),
    "consumption_due": _column("Consumption Tracker", "the amount due", "Amount Due"),
    "consumption_used": _column("Consumption Tracker", "how much you used", "Amt Consumed"),
    "consumption_rate": _column("Consumption Tracker", "the price per unit", "Rate"),
    "consumption_notes": _column("Consumption Tracker", "notes", "Remarks"),
    "bills_title": _column("Bill Loan Tracker", "the bill or loan name", "Bill/Loan"),
    "bills_cycle": _column("Bill Loan Tracker", "whether it's due on the 15th or 30th", "15th/30th"),
    "bills_months": {
        "label": "Bill Loan Tracker: month columns",
        "what": "Only when Money is kept in Notion: the names of your twelve month tick-box columns, January to "
                "December, separated by commas. A tick means that month is paid.",
        "example": "Jan,Feb,Mar,Apr,May,June,July,Aug,Sept,Oct,Nov,Dec",
    },
}
