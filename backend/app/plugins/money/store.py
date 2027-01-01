"""Where Money keeps its data: in Noggin's database (the default) or in your Notion trackers.

MONEY_STORE picks it:
  local   expenses, income, bills and utilities in Noggin's database (one copy per space)
  notion  the four Notion trackers in docs/money.md, through the Notion plugin. Notion has a
          place for salary only, so other money in (freelance pay, a gift, a refund) is kept
          in Noggin's database even then.
  auto    (default) Notion when the Notion plugin is on and NOTION_DATABASES lists the
          expense tracker, otherwise local

Both stores return the same plain rows, so service.py does the sums once:
  expense  {id, url, date, item, amount, category: [..], payment: [..], notes, windfall}
  income   {id, url, date, source, amount, category, account, gross, notes}   (money in)
  salary   {id, url, date, net, gross}       (income whose category is Salary)
  bill     {id, url, name, cycle, paid}           (paid for the month asked about)
  utility  {id, url, type, period, start, due, used, rate, notes}
"""

import json
import re
from datetime import date

from ...core import db
from ...core.config import local_today
from ...core.errors import ConnectorError
from ...core.plugin import active_plugins, plugin_ready
from .settings import settings


def which() -> str:
    """'local' or 'notion'. Decided from settings, not from whether Notion answers right now,
    so a Notion outage never sends new expenses to the other store."""
    want = settings().store.strip().lower()
    if want in ("local", "notion"):
        return want
    if "notion" not in active_plugins():
        return "local"
    from ..notion.settings import settings as notion_settings
    ns = notion_settings()
    return "notion" if ns.token and settings().expenses_db in ns.db_map else "local"


def notion_set_up() -> bool:
    """Whether the Notion expense tracker can be reached from here (the plugin is on and set up,
    and NOTION_DATABASES lists MONEY_EXPENSES_DB)."""
    if not plugin_ready("notion"):
        return False
    from ..notion.settings import settings as notion_settings
    return settings().expenses_db in notion_settings().db_map


def current():
    return NotionStore() if which() == "notion" else LocalStore()


def _list(v) -> list[str]:
    if v is None or v == "":
        return []
    if isinstance(v, str):
        return [x.strip() for x in v.split(",") if x.strip()]
    return [str(x) for x in v if str(x).strip()]


def _num(v) -> float:
    try:
        return float(v or 0)
    except (TypeError, ValueError):
        return 0.0


# ---------------------------------------------------------------- local (Noggin's database)

SCHEMA = """
CREATE TABLE IF NOT EXISTS money_expenses (
    id INTEGER PRIMARY KEY AUTOINCREMENT,
    date TEXT NOT NULL, item TEXT NOT NULL, amount REAL NOT NULL,
    category TEXT NOT NULL DEFAULT '[]', payment TEXT NOT NULL DEFAULT '[]',
    notes TEXT, windfall TEXT, ref TEXT, created_at TEXT NOT NULL
);
CREATE INDEX IF NOT EXISTS money_expenses_date ON money_expenses(date);
CREATE TABLE IF NOT EXISTS money_salary (
    id INTEGER PRIMARY KEY AUTOINCREMENT,
    date TEXT NOT NULL, net REAL NOT NULL DEFAULT 0, gross REAL, notes TEXT, ref TEXT, created_at TEXT NOT NULL
);
CREATE TABLE IF NOT EXISTS money_income (
    id INTEGER PRIMARY KEY AUTOINCREMENT,
    date TEXT NOT NULL, source TEXT NOT NULL, amount REAL NOT NULL, category TEXT, account TEXT,
    gross REAL, notes TEXT, ref TEXT, created_at TEXT NOT NULL
);
CREATE INDEX IF NOT EXISTS money_income_date ON money_income(date);
CREATE TABLE IF NOT EXISTS money_bills (
    id INTEGER PRIMARY KEY AUTOINCREMENT,
    name TEXT NOT NULL, cycle TEXT, active INTEGER NOT NULL DEFAULT 1, ref TEXT, created_at TEXT NOT NULL
);
CREATE TABLE IF NOT EXISTS money_bill_paid (
    bill_id INTEGER NOT NULL, month TEXT NOT NULL, paid_at TEXT NOT NULL, PRIMARY KEY (bill_id, month)
);
CREATE TABLE IF NOT EXISTS money_notion_bill_paid (  -- ticks for a year that has no Notion bill tracker yet
    page_id TEXT NOT NULL, month TEXT NOT NULL, name TEXT NOT NULL, cycle TEXT NOT NULL, paid_at TEXT NOT NULL,
    PRIMARY KEY (page_id, month)
);
CREATE TABLE IF NOT EXISTS money_utilities (
    id INTEGER PRIMARY KEY AUTOINCREMENT,
    type TEXT NOT NULL, start TEXT, end TEXT, due REAL, used REAL, rate REAL, ref TEXT, created_at TEXT NOT NULL,
    notes TEXT
);
"""

_ready: set[tuple] = set()


def _db():
    """The current space's database, with Money's tables made on first use."""
    key = (str(db.path()), id(db.conn()))  # a new connection (a restore, another space) gets the tables too
    if key not in _ready:
        db.conn().executescript(SCHEMA)
        if "notes" not in {r["name"] for r in db.query("PRAGMA table_info(money_utilities)")}:  # made before notes
            db.execute("ALTER TABLE money_utilities ADD COLUMN notes TEXT")
        _move_salary()
        _ready.add(key)
    return db


SALARY = "Salary"  # the income category salary is kept under


def _move_salary():
    """Salary used to have a table of its own; it is income now. Copies payslips not copied yet
    (the old rows stay, unused, so an older Noggin still shows them)."""
    db.conn().execute(
        "INSERT INTO money_income (date, source, amount, category, gross, notes, ref, created_at) "
        "SELECT s.date, ?, s.net, ?, s.gross, s.notes, COALESCE(s.ref, 'salary:' || s.id), s.created_at "
        "FROM money_salary s WHERE COALESCE(s.ref, 'salary:' || s.id) NOT IN "
        "(SELECT ref FROM money_income WHERE ref IS NOT NULL)", (SALARY, SALARY))
    db.conn().commit()


def is_salary(category) -> bool:
    return str(category or "").strip().lower() in ("salary", "salaries", "pay", "payslip")


def _income_row(r) -> dict:
    return {"id": str(r["id"]), "url": None, "date": r["date"], "source": r["source"], "amount": r["amount"],
            "category": r["category"], "account": r["account"], "gross": r["gross"], "notes": r["notes"]}


INCOME_FIELDS = ("source", "amount", "date", "category", "account", "gross", "notes")


def _period(start: str | None, end: str | None) -> str | None:
    if start and end and end != start:
        return f"{start} → {end}"
    return start or end


def _row_id(table: str, row_id) -> int:
    """The row's number here. A Notion id finds the row copied from it, so an undo, or a change that
    waited offline, from before Money moved to Noggin still reaches the right row. 0 when there is none."""
    if str(row_id).isdigit():
        return int(row_id)
    rows = _db().query(f"SELECT id FROM {table} WHERE ref = ?", (str(row_id),))
    return rows[0]["id"] if rows else 0


class LocalStore:
    name = "local"

    async def expenses(self, start: date, end: date) -> list[dict]:
        rows = _db().query("SELECT * FROM money_expenses WHERE date >= ? AND date < ? ORDER BY date DESC, id DESC",
                           (start.isoformat(), end.isoformat()))
        return [{"id": str(r["id"]), "url": None, "date": r["date"], "item": r["item"], "amount": r["amount"],
                 "category": json.loads(r["category"]), "payment": json.loads(r["payment"]),
                 "notes": r["notes"], "windfall": r["windfall"]} for r in rows]

    async def income(self, start: date, end: date) -> list[dict]:
        rows = _db().query("SELECT * FROM money_income WHERE date >= ? AND date < ? ORDER BY date DESC, id DESC",
                           (start.isoformat(), end.isoformat()))
        return [_income_row(r) for r in rows]

    async def salary(self, start: date, end: date) -> list[dict]:
        return [{"id": r["id"], "url": None, "date": r["date"], "net": r["amount"], "gross": r["gross"]}
                for r in reversed(await self.income(start, end)) if is_salary(r["category"])]

    async def add_income(self, x: dict) -> dict:
        cur = _db().execute(
            "INSERT INTO money_income (date, source, amount, category, account, gross, notes, ref, created_at) "
            "VALUES (?, ?, ?, ?, ?, ?, ?, ?, ?)",
            (x["date"], x["source"], float(x["amount"]), x.get("category"), x.get("account"), x.get("gross"),
             x.get("notes"), x.get("ref"), db.now_iso()))
        return {"id": str(cur.lastrowid), "url": None, **{k: v for k, v in x.items() if k != "ref"}}

    async def get_income(self, income_id: str) -> dict | None:
        rows = _db().query("SELECT * FROM money_income WHERE id = ?", (_row_id("money_income", income_id),))
        return {**_income_row(rows[0]), "ref": rows[0]["ref"]} if rows else None

    async def update_income(self, income_id: str, changes: dict) -> dict:
        cols = [f"{k} = ?" for k in changes if k in INCOME_FIELDS]
        vals = [v for k, v in changes.items() if k in INCOME_FIELDS]
        if cols:
            _db().execute(f"UPDATE money_income SET {', '.join(cols)} WHERE id = ?", (*vals, _row_id("money_income", income_id)))
        row = await self.get_income(income_id)
        if row is None:
            raise ConnectorError(f"No income with id {income_id}", status=404)
        return row

    async def delete_income(self, income_id: str) -> bool:
        n = _row_id("money_income", income_id)
        rows = _db().query("SELECT ref FROM money_income WHERE id = ?", (n,))
        if rows and rows[0]["ref"]:  # else _move_salary would bring back a payslip kept the old way
            _db().execute("DELETE FROM money_salary WHERE COALESCE(ref, 'salary:' || id) = ?", (rows[0]["ref"],))
        return _db().execute("DELETE FROM money_income WHERE id = ?", (n,)).rowcount > 0

    async def bills(self, month: str) -> list[dict]:
        rows = _db().query(
            "SELECT b.*, p.month IS NOT NULL AS paid FROM money_bills b "
            "LEFT JOIN money_bill_paid p ON p.bill_id = b.id AND p.month = ? WHERE b.active = 1", (month,))
        return [{"id": str(r["id"]), "url": None, "name": r["name"], "cycle": r["cycle"], "paid": bool(r["paid"]),
                 # the month it was first tracked; a bill copied from Notion is older than its row here
                 "since": None if r["ref"] else r["created_at"][:7]} for r in rows]

    def bills_note(self, month: str) -> str | None:
        return None

    async def utilities(self, limit: int) -> list[dict]:
        rows = _db().query("SELECT * FROM money_utilities ORDER BY COALESCE(start, end) DESC, id DESC LIMIT ?", (limit,))
        return [{"id": str(r["id"]), "url": None, "type": r["type"], "period": _period(r["start"], r["end"]),
                 "start": r["start"], "due": r["due"], "used": r["used"], "rate": r["rate"], "notes": r["notes"]}
                for r in rows]

    async def add_expense(self, e: dict) -> dict:
        cur = _db().execute(
            "INSERT INTO money_expenses (date, item, amount, category, payment, notes, windfall, ref, created_at) "
            "VALUES (?, ?, ?, ?, ?, ?, ?, ?, ?)",
            (e["date"], e["item"], float(e["amount"]), json.dumps(_list(e.get("category"))),
             json.dumps(_list(e.get("payment"))), e.get("notes"), e.get("windfall"), e.get("ref"), db.now_iso()))
        return {"id": str(cur.lastrowid), "url": None, **e}

    async def delete_expense(self, expense_id: str) -> bool:
        return _db().execute("DELETE FROM money_expenses WHERE id = ?",
                             (_row_id("money_expenses", expense_id),)).rowcount > 0

    async def get_expense(self, expense_id: str) -> dict | None:
        rows = _db().query("SELECT * FROM money_expenses WHERE id = ?", (_row_id("money_expenses", expense_id),))
        if not rows:
            return None
        r = rows[0]
        return {"id": str(r["id"]), "url": None, "date": r["date"], "item": r["item"], "amount": r["amount"],
                "category": json.loads(r["category"]), "payment": json.loads(r["payment"]),
                "notes": r["notes"], "windfall": r["windfall"], "ref": r["ref"]}

    async def update_expense(self, expense_id: str, changes: dict) -> dict:
        """Changes the fields given (item, amount, date, category, payment, notes, windfall)."""
        cols, vals = [], []
        for k, v in changes.items():
            if k in ("category", "payment"):
                v = json.dumps(_list(v))
            elif k == "amount":
                v = float(v)
            elif k in ("notes", "windfall"):
                v = (v or "").strip() or None
            cols.append(f"{k} = ?")
            vals.append(v)
        if cols:
            _db().execute(f"UPDATE money_expenses SET {', '.join(cols)} WHERE id = ?",
                          (*vals, _row_id("money_expenses", expense_id)))
        row = await self.get_expense(expense_id)
        if row is None:
            raise ConnectorError(f"No expense with id {expense_id}", status=404)
        return row

    async def add_salary(self, s: dict) -> dict:
        row = await self.add_income({"date": s["date"], "source": SALARY, "amount": float(s["net"]), "category": SALARY,
                                     "account": s.get("account"), "gross": s.get("gross"), "notes": s.get("notes"),
                                     "ref": s.get("ref")})
        return {**row, "net": row["amount"]}

    async def add_bill(self, b: dict) -> dict:
        cur = _db().execute("INSERT INTO money_bills (name, cycle, ref, created_at) VALUES (?, ?, ?, ?)",
                            (b["name"], b.get("cycle"), b.get("ref"), db.now_iso()))
        return {"id": str(cur.lastrowid), "url": None, "name": b["name"], "cycle": b.get("cycle")}

    async def remove_bill(self, bill_id: str) -> bool:
        """Stops listing a bill (paid months are kept for history)."""
        return _db().execute("UPDATE money_bills SET active = 0 WHERE id = ?",
                             (_row_id("money_bills", bill_id),)).rowcount > 0

    async def set_bill_paid(self, bill_id: str, month: str, paid: bool) -> dict:
        n = _row_id("money_bills", bill_id)
        rows = _db().query("SELECT name FROM money_bills WHERE id = ?", (n,))
        if not rows:
            raise ConnectorError(f"No bill with id {bill_id}", status=404)
        if paid:
            _db().execute("INSERT OR IGNORE INTO money_bill_paid (bill_id, month, paid_at) VALUES (?, ?, ?)",
                          (n, month, db.now_iso()))
        else:
            _db().execute("DELETE FROM money_bill_paid WHERE bill_id = ? AND month = ?", (n, month))
        return {"id": str(n), "url": None, "name": rows[0]["name"], "month": month, "paid": paid}

    async def add_utility(self, u: dict) -> dict:
        cur = _db().execute(
            "INSERT INTO money_utilities (type, start, end, due, used, rate, notes, ref, created_at) "
            "VALUES (?, ?, ?, ?, ?, ?, ?, ?, ?)",
            (u["type"], u.get("start"), u.get("end"), u.get("due"), u.get("used"), u.get("rate"),
             u.get("notes"), u.get("ref"), db.now_iso()))
        return {"id": str(cur.lastrowid), "url": None, **u}

    async def options(self) -> dict:
        s = settings()
        used_c, used_p, used_w = set(), set(), set()
        for r in _db().query("SELECT category, payment, windfall FROM money_expenses ORDER BY id DESC LIMIT 2000"):
            used_c.update(json.loads(r["category"]))
            used_p.update(json.loads(r["payment"]))
            if r["windfall"]:
                used_w.add(r["windfall"])
        used_i = set()
        for r in _db().query("SELECT category, account FROM money_income ORDER BY id DESC LIMIT 2000"):
            if r["category"]:
                used_i.add(r["category"])
            if r["account"]:
                used_p.add(r["account"])
        cats = _list(s.categories)
        pays = _list(s.payment_methods)
        inc = _list(s.income_categories)
        return {"categories": cats + sorted(used_c - set(cats)), "payments": pays + sorted(used_p - set(pays)),
                "windfalls": sorted(used_w), "income_categories": inc + sorted(used_i - set(inc))}

    def has_refs(self, table: str) -> set[str]:
        return {r["ref"] for r in _db().query(f"SELECT ref FROM {table} WHERE ref IS NOT NULL")}

    def refresh(self, table: str, rows: dict[str, dict]) -> tuple[int, int]:
        """Makes rows copied before match `rows` ({Notion id: {column: value}}): changes the ones that
        differ and drops the ones no longer there. Rows made in Noggin aren't touched. Gives
        (changed, removed). For while Notion is still where money is kept: later, Noggin's rows count."""
        changed = removed = 0
        for r in _db().query(f"SELECT * FROM {table} WHERE ref IS NOT NULL AND ref NOT LIKE 'salary:%'"):
            new = rows.get(r["ref"])
            if new is None:
                if rows:  # an empty answer is more likely a wrong database than everything deleted
                    if table == "money_income":
                        _db().execute("DELETE FROM money_salary WHERE ref = ?", (r["ref"],))
                    removed += _db().execute(f"DELETE FROM {table} WHERE id = ?", (r["id"],)).rowcount
                continue
            diff = {k: v for k, v in new.items() if r[k] != v}
            if diff:
                _db().execute(f"UPDATE {table} SET {', '.join(f'{k} = ?' for k in diff)} WHERE id = ?",
                              (*diff.values(), r["id"]))
                changed += 1
        return changed, removed

    def counts(self) -> dict:
        return {t: _db().query(f"SELECT COUNT(*) AS n FROM money_{t}")[0]["n"]
                for t in ("expenses", "income", "bills", "utilities")}


# ---------------------------------------------------------------- Notion trackers

def _in_range(prop: str, start: date, end: date) -> dict:
    return {"and": [
        {"property": prop, "date": {"on_or_after": start.isoformat()}},
        {"property": prop, "date": {"before": end.isoformat()}},
    ]}


def _notion():
    """The Notion plugin's client. When MONEY_STORE says Notion but Notion isn't on or set up,
    this fails rather than quietly keeping the data somewhere else."""
    if not plugin_ready("notion"):
        raise ConnectorError("Money keeps its data in your Notion trackers, but the Notion plugin isn't on or "
                             "set up. Set it up, or set MONEY_STORE=local to keep money in Noggin.")
    from ..notion import client
    return client


_YEAR = re.compile(r"(?<!\d)20\d\d(?!\d)")


def bill_trackers() -> dict[int, str]:
    """The Notion bill trackers by year. A tracker holds one checkbox per month, so it covers one year:
    the year in its label. With MONEY_BILLS_DB "Bill Loan Tracker 2026", a "Bill Loan Tracker 2027" in
    NOTION_DATABASES is 2027's. Empty when the label has no year: that one tracker is used for every year."""
    label = settings().bills_db
    if not _YEAR.search(label):
        return {}
    try:
        from ..notion.settings import settings as notion_settings
        listed = notion_settings().db_map
    except ImportError:  # the Notion plugin was removed; _notion() says so when the tracker is needed
        listed = {}
    shape = _YEAR.sub("#", label)
    found = {int(_YEAR.search(x)[0]): x for x in listed
             if _YEAR.search(x) and _YEAR.sub("#", x) == shape}
    return found or {int(_YEAR.search(label)[0]): label}


def bill_tracker(year: int) -> tuple[str | None, bool]:
    """(label, whether its ticks are for that year). A year with no tracker of its own yet borrows the
    list of bills from the latest one before it; a year before the first tracker has none."""
    trackers = bill_trackers()
    if not trackers:
        return settings().bills_db, True
    if year in trackers:
        return trackers[year], True
    earlier = [y for y in trackers if y < year]
    return (trackers[max(earlier)], False) if earlier else (None, False)


def bill_key(name, cycle) -> tuple[str, str]:
    """What makes a bill the same one in next year's tracker, where its Notion id is different."""
    return str(name or "").strip().lower(), str(cycle or "").strip().lower()


EXPENSE_FIELDS = ("item", "amount", "date", "category", "payment", "notes", "windfall")


def notion_values(changes: dict) -> dict:
    """Expense fields named as the Notion tracker names them (MONEY_EXPENSE_* settings)."""
    s = settings()
    names = {"item": s.expense_title, "amount": s.expense_amount, "date": s.expense_date,
             "category": s.expense_category, "payment": s.expense_payment, "notes": s.expense_notes,
             "windfall": s.expense_windfall}
    return {names[k]: v for k, v in changes.items() if k in names}


class NotionStore:
    name = "notion"

    async def expenses(self, start: date, end: date) -> list[dict]:
        s = settings()
        rows = await _notion().query(s.expenses_db, limit=2000, filter=_in_range(s.expense_date, start, end),
                                     sorts=[{"property": s.expense_date, "direction": "descending"},
                                            {"timestamp": "created_time", "direction": "descending"}])
        return [self._expense(r) for r in rows]

    def _expense(self, r: dict) -> dict:
        s, p = settings(), r["properties"]
        return {"id": r["id"], "url": r.get("url"), "date": p.get(s.expense_date), "item": p.get(s.expense_title),
                "amount": _num(p.get(s.expense_amount)), "category": _list(p.get(s.expense_category)),
                "payment": _list(p.get(s.expense_payment)), "notes": p.get(s.expense_notes),
                "windfall": p.get(s.expense_windfall)}

    async def all_expenses(self) -> list[dict]:
        s = settings()
        rows = await _notion().query(s.expenses_db, limit=100000,
                                     sorts=[{"property": s.expense_date, "direction": "ascending"}])
        return [self._expense(r) for r in rows]

    async def salary(self, start: date | None, end: date | None) -> list[dict]:
        s = settings()
        f = _in_range(s.salary_date, start, end) if start else None
        rows = await _notion().query(s.salary_db, limit=50 if start else 100000, filter=f)
        return [{"id": r["id"], "url": r.get("url"), "date": r["properties"].get(s.salary_date),
                 "net": _num(r["properties"].get(s.salary_net)), "gross": _num(r["properties"].get(s.salary_gross)),
                 "notes": r["properties"].get(s.salary_notes) or None}
                for r in rows]

    async def income(self, start: date, end: date) -> list[dict]:
        """Salary from the Salary Tracker, plus other money in, which only Noggin's database has a place for."""
        rows = [{"id": x["id"], "url": x["url"], "date": x["date"], "source": SALARY, "amount": x["net"],
                 "category": SALARY, "account": None, "gross": x["gross"] or None, "notes": x["notes"]}
                for x in await self.salary(start, end)]
        rows += [r for r in await LocalStore().income(start, end) if not is_salary(r["category"])]
        return sorted(rows, key=lambda r: str(r["date"] or ""), reverse=True)

    async def add_income(self, x: dict) -> dict:
        if not is_salary(x.get("category")):
            return await LocalStore().add_income(x)
        row = await self.add_salary({"date": x["date"], "net": x["amount"], "gross": x.get("gross")})
        return {**row, **x, "id": row.get("id"), "url": row.get("url")}

    async def get_income(self, income_id: str) -> dict | None:
        if str(income_id).isdigit():
            return await LocalStore().get_income(income_id)
        s = settings()
        page = await _notion().live_page(income_id)
        if page is None:
            return None
        p = page["properties"]
        return {"id": income_id, "url": page.get("url"), "date": p.get(s.salary_date), "source": SALARY,
                "amount": _num(p.get(s.salary_net)), "category": SALARY, "account": None,
                "gross": p.get(s.salary_gross), "notes": p.get(s.salary_notes) or None}

    async def update_income(self, income_id: str, changes: dict) -> dict:
        if str(income_id).isdigit():
            return await LocalStore().update_income(income_id, changes)
        s = settings()
        names = {"date": s.salary_date, "amount": s.salary_net, "gross": s.salary_gross}
        extra = [k for k in changes if k not in names and not (k == "category" and is_salary(changes[k]))]
        if extra:
            raise ConnectorError("Your Notion Salary Tracker keeps only the pay date, net and gross amounts, so "
                                 f"{', '.join(extra)} can't be changed there.", status=400)
        values = {names[k]: v for k, v in changes.items() if k in names}
        if ("amount" in changes or "gross" in changes) and await self._net_is_formula():
            now = await self.get_income(income_id) or {}
            old_net, net = _num(now.get("amount")), _num(changes.get("amount", now.get("amount")))
            gross = changes.get("gross") if "gross" in changes else now.get("gross")
            if "gross" not in changes and _num(gross) == old_net:
                gross = None  # there were no deductions, so gross follows the net
            values.pop(s.salary_net, None)
            values.update(await self._net_parts(net, gross))
        await _notion().update_page(s.salary_db, income_id, values)
        return await self.get_income(income_id) or {"id": income_id, **changes}

    async def delete_income(self, income_id: str) -> bool:
        if str(income_id).isdigit():
            return await LocalStore().delete_income(income_id)
        await _notion().trash_page(income_id)
        return True

    async def bills(self, month: str) -> list[dict]:
        s = settings()
        label, own_year = bill_tracker(int(month[:4]))
        if label is None:
            return []
        col = s.month_column(int(month[5:7]))
        rows = await _notion().query(label, limit=200)
        kept = _db().query("SELECT page_id, name, cycle FROM money_notion_bill_paid WHERE month = ?", (month,))
        ids, keys = {k["page_id"] for k in kept}, {(k["name"], k["cycle"]) for k in kept}
        out = []
        for r in rows:
            p = r["properties"]
            name, cycle = p.get(s.bills_title), p.get(s.bills_cycle)
            # Ticks made before this year's tracker existed still count once it does.
            paid = bool(p.get(col)) or bill_key(name, cycle) in keys if own_year else r["id"] in ids
            out.append({"id": r["id"], "url": r.get("url"), "name": name, "cycle": cycle, "paid": paid})
        return out

    def bills_note(self, month: str) -> str | None:
        year = int(month[:4])
        label, own_year = bill_tracker(year)
        if own_year:
            return None
        wanted = _YEAR.sub(str(year), settings().bills_db)
        if label is None:
            return f"There's no {year} bill tracker. To see that year's bills, add {wanted}=<id> to NOTION_DATABASES."
        return (f"There's no {year} bill tracker in Notion yet, so this lists the bills in {label} and Noggin keeps "
                f"your {year} ticks. To tick them in Notion, make the new tracker and add {wanted}=<id> to "
                "NOTION_DATABASES.")

    async def utilities(self, limit: int) -> list[dict]:
        s = settings()
        rows = await _notion().query(s.consumption_db, limit=limit,
                                     sorts=[{"property": s.consumption_dates, "direction": "descending"}])
        out = []
        for r in rows:
            p = r["properties"]
            period = p.get(s.consumption_dates)
            out.append({"id": r["id"], "url": r.get("url"), "type": p.get(s.consumption_type) or "Other",
                        "period": period, "start": str(period).split(" → ")[0] if period else None,
                        "due": p.get(s.consumption_due), "used": p.get(s.consumption_used),
                        "rate": p.get(s.consumption_rate), "notes": p.get(s.consumption_notes) or None})
        return out

    async def add_expense(self, e: dict) -> dict:
        s = settings()
        values = {s.expense_title: e["item"], s.expense_amount: e["amount"], s.expense_date: e["date"],
                  s.expense_category: e.get("category"), s.expense_payment: e.get("payment"),
                  s.expense_notes: e.get("notes"), s.expense_windfall: e.get("windfall")}
        return await _notion().create_page(s.expenses_db, values)

    async def delete_expense(self, expense_id: str) -> bool:
        await _notion().trash_page(expense_id)
        return True

    async def get_expense(self, expense_id: str) -> dict | None:
        page = await _notion().live_page(expense_id)
        if page is None:
            return None
        return self._expense({"id": expense_id, "url": page.get("url"), "properties": page["properties"]})

    async def update_expense(self, expense_id: str, changes: dict) -> dict:
        """Changes the given fields on the expense's Notion row. A field left out stays as it is;
        an empty one (notes "") is cleared in Notion."""
        await _notion().update_page(settings().expenses_db, expense_id, notion_values(changes))
        return await self.get_expense(expense_id) or {"id": expense_id, **changes}

    async def add_salary(self, x: dict) -> dict:
        s, n = settings(), _notion()
        if not await self._net_is_formula():
            return await n.create_page(s.salary_db, {s.salary_date: x["date"], s.salary_net: x["net"],
                                                     s.salary_gross: x.get("gross")})
        row = await n.create_page(s.salary_db, {s.salary_date: x["date"],
                                                **await self._net_parts(x["net"], x.get("gross"))})
        page = await n.live_page(row["id"])
        got = _num(page["properties"].get(s.salary_net)) if page else 0.0
        if abs(got - x["net"]) >= 0.01:  # the formula is the owner's own: don't leave a wrong amount behind
            await n.trash_page(row["id"])
            raise ConnectorError(f"{s.salary_net} in your Notion {s.salary_db} is a formula that doesn't come to "
                                 f"{s.salary_gross} minus {s.salary_deductions}, so this salary wasn't logged. "
                                 "Add it in Notion, or make that column a number.", status=400)
        return row

    async def _net_is_formula(self) -> bool:
        s, n = settings(), _notion()
        return n.schema(await n.data_source(s.salary_db)).get(s.salary_net, {}).get("type") == "formula"

    async def _net_parts(self, net: float, gross: float | None) -> dict:
        """Notion can't be given a formula's value, so this gives the numbers it is worked out from:
        gross and deductions. With no gross, the net is the gross and nothing was deducted."""
        s, n = settings(), _notion()
        gross = gross or net
        off = round(gross - net, 2)
        if off < 0:
            raise ConnectorError("The amount received can't be more than the gross amount. Change the gross too.",
                                 status=400)
        if s.salary_deductions in n.schema(await n.data_source(s.salary_db)):
            return {s.salary_gross: gross, s.salary_deductions: off}
        if off:
            raise ConnectorError(f"Your Notion {s.salary_db} has no {s.salary_deductions} column. Set "
                                 "MONEY_SALARY_DEDUCTIONS to its name, or leave out the gross amount.", status=400)
        return {s.salary_gross: gross}

    async def add_bill(self, b: dict) -> dict:
        s = settings()
        label = bill_tracker(local_today().year)[0] or s.bills_db
        return await _notion().create_page(label, {s.bills_title: b["name"], s.bills_cycle: b.get("cycle")})

    async def remove_bill(self, bill_id: str) -> bool:
        await _notion().trash_page(bill_id)
        return True

    async def set_bill_paid(self, bill_id: str, month: str, paid: bool) -> dict:
        s = settings()
        label, own_year = bill_tracker(int(month[:4]))
        if label is None:
            raise ConnectorError(self.bills_note(month), status=400)
        if own_year:
            out = await _notion().update_page(label, bill_id, {s.month_column(int(month[5:7])): paid})
            if not paid and _db().query("SELECT 1 FROM money_notion_bill_paid WHERE month = ? LIMIT 1", (month,)):
                bill = next((b for b in await self.bills(month) if b["id"] == bill_id), None)
                if bill:  # it may also be ticked from before this year's tracker existed
                    _db().execute("DELETE FROM money_notion_bill_paid WHERE month = ? AND name = ? AND cycle = ?",
                                  (month, *bill_key(bill["name"], bill["cycle"])))
            return out
        # No tracker for that year yet: ticking this one would change the same month of another year.
        bill = next((b for b in await self.bills(month) if b["id"] == bill_id), None)
        if bill is None:
            raise ConnectorError(f"No bill with id {bill_id} in {label}", status=404)
        if paid:
            _db().execute("INSERT OR IGNORE INTO money_notion_bill_paid (page_id, month, name, cycle, paid_at) "
                          "VALUES (?, ?, ?, ?, ?)",
                          (bill_id, month, *bill_key(bill["name"], bill["cycle"]), db.now_iso()))
        else:
            _db().execute("DELETE FROM money_notion_bill_paid WHERE page_id = ? AND month = ?", (bill_id, month))
        return {"id": bill_id, "url": bill["url"], "name": bill["name"]}

    async def add_utility(self, u: dict) -> dict:
        s = settings()
        dates = _period(u.get("start"), u.get("end"))
        return await _notion().create_page(s.consumption_db, {
            s.consumption_type: u["type"], s.consumption_dates: dates, s.consumption_due: u.get("due"),
            s.consumption_used: u.get("used"), s.consumption_rate: u.get("rate")})

    async def options(self) -> dict:
        s = settings()
        n = _notion()
        schema = n.schema(await n.data_source(s.expenses_db))
        local = await LocalStore().options()
        return {"categories": schema.get(s.expense_category, {}).get("options", []),
                "payments": schema.get(s.expense_payment, {}).get("options", []),
                "windfalls": schema.get(s.expense_windfall, {}).get("options", []),
                "income_categories": local["income_categories"]}
