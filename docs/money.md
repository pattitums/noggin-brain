# Money trackers (Notion layout)
<!-- [plugin: money] This page belongs to the money plugin and is removed with it. -->

Money doesn't need Notion: by default it keeps expenses, salary, bills and utilities in Noggin's database. This page is for when you'd rather keep them in Notion (`MONEY_STORE=notion`, or `auto` with the expense tracker listed in `NOTION_DATABASES`). Then the money plugin, bill reminders and expense capture read and write four Notion databases. Make them with these properties, or point the plugin at your own names with the `MONEY_*` settings shown next to each one (see `backend/app/plugins/money/settings.py`). Amounts use `CURRENCY` from `.env`.

Notion has a place for salary only. Other money in (freelance pay, a gift, a refund, interest) is kept in Noggin's database even when the rest is in Notion, and shows in the same journal on the Money tab.

To move from these trackers to Noggin, use **Copy into Noggin** on the Money tab, then set `MONEY_STORE=local`.

List the databases in `NOTION_DATABASES` as `Label=database_id`. The plugin finds them by label:

| Tracker | Default label | Setting |
|---|---|---|
| Expenses | Expense Tracker | `MONEY_EXPENSES_DB` |
| Salary | Salary Tracker | `MONEY_SALARY_DB` |
| Utilities | Consumption Tracker | `MONEY_CONSUMPTION_DB` |
| Bills and loans | Bill Loan Tracker 2026 | `MONEY_BILLS_DB` |

## Expense Tracker

| Property | Type | Setting |
|---|---|---|
| Expense | Title | `MONEY_EXPENSE_TITLE` |
| Amount Paid | Number | `MONEY_EXPENSE_AMOUNT` |
| Date | Date | `MONEY_EXPENSE_DATE` |
| Category | Multi-select | `MONEY_EXPENSE_CATEGORY` |
| Payment Method | Multi-select | `MONEY_EXPENSE_PAYMENT` |
| Notes | Text | `MONEY_EXPENSE_NOTES` |
| Windfall Source | Select (optional: the extra money that paid for it, e.g. a bonus or a loan; still spending) | `MONEY_EXPENSE_WINDFALL` |

Capture and the expense form pick categories and payment methods from the options already in your database.

## Salary Tracker

| Property | Type | Setting |
|---|---|---|
| Pay Date | Date | `MONEY_SALARY_DATE` |
| Net Amount | Number or formula | `MONEY_SALARY_NET` |
| Gross Amount | Number | `MONEY_SALARY_GROSS` |

## Consumption Tracker (utilities)

One row per bill period, for each utility (electricity, water, fuel...).

| Property | Type | Setting |
|---|---|---|
| Bill Type | Select | `MONEY_CONSUMPTION_TYPE` |
| Covered Dates | Date range | `MONEY_CONSUMPTION_DATES` |
| Amt Consumed | Number (kWh, m³, litres) | `MONEY_CONSUMPTION_USED` |
| Rate | Number | `MONEY_CONSUMPTION_RATE` |
| Amount Due | Number or formula | `MONEY_CONSUMPTION_DUE` |

## Bill Loan Tracker (one per year)

One row per recurring bill or loan, with a checkbox per month that you tick when it's paid.

| Property | Type | Setting |
|---|---|---|
| Bill/Loan | Title | `MONEY_BILLS_TITLE` |
| 15th/30th | Select: `15th` or `30th`, the day it's due | `MONEY_BILLS_CYCLE` |
| Jan … Dec | Checkbox per month | `MONEY_BILLS_MONTHS` (comma-separated column names, January first) |

Reminders go out around the due day for rows that aren't ticked for the current month. When a new year starts, make that year's tracker, add it to `NOTION_DATABASES` and set `MONEY_BILLS_DB` to its label.
