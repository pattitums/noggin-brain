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
  utility  {id, url, type, period, start, due, used, rate}
"""

import json
from datetime import date

from ...core import db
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
CREATE TABLE IF NOT EXISTS money_utilities (
    id INTEGER PRIMARY KEY AUTOINCREMENT,
    type TEXT NOT NULL, start TEXT, end TEXT, due REAL, used REAL, rate REAL, ref TEXT, created_at TEXT NOT NULL
);
"""

_ready: set[tuple] = set()


def _db():
    """The current space's database, with Money's tables made on first use."""
    key = (str(db.path()), id(db.conn()))  # a new connection (a restore, another space) gets the tables too
    if key not in _ready:
        db.conn().executescript(SCHEMA)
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
        if not str(income_id).isdigit():
            return None
        rows = _db().query("SELECT * FROM money_income WHERE id = ?", (int(income_id),))
        return {**_income_row(rows[0]), "ref": rows[0]["ref"]} if rows else None

    async def update_income(self, income_id: str, changes: dict) -> dict:
        cols = [f"{k} = ?" for k in changes if k in INCOME_FIELDS]
        vals = [v for k, v in changes.items() if k in INCOME_FIELDS]
        if cols:
            _db().execute(f"UPDATE money_income SET {', '.join(cols)} WHERE id = ?", (*vals, int(income_id)))
        row = await self.get_income(income_id)
        if row is None:
            raise ConnectorError(f"No income with id {income_id}", status=404)
        return row

    async def delete_income(self, income_id: str) -> bool:
        if not str(income_id).isdigit():
            return False
        return _db().execute("DELETE FROM money_income WHERE id = ?", (int(income_id),)).rowcount > 0

    async def bills(self, month: str) -> list[dict]:
        rows = _db().query(
            "SELECT b.*, p.month IS NOT NULL AS paid FROM money_bills b "
            "LEFT JOIN money_bill_paid p ON p.bill_id = b.id AND p.month = ? WHERE b.active = 1", (month,))
        return [{"id": str(r["id"]), "url": None, "name": r["name"], "cycle": r["cycle"], "paid": bool(r["paid"])}
                for r in rows]

    async def utilities(self, limit: int) -> list[dict]:
        rows = _db().query("SELECT * FROM money_utilities ORDER BY COALESCE(start, end) DESC, id DESC LIMIT ?", (limit,))
        return [{"id": str(r["id"]), "url": None, "type": r["type"], "period": _period(r["start"], r["end"]),
                 "start": r["start"], "due": r["due"], "used": r["used"], "rate": r["rate"]} for r in rows]

    async def add_expense(self, e: dict) -> dict:
        cur = _db().execute(
            "INSERT INTO money_expenses (date, item, amount, category, payment, notes, windfall, ref, created_at) "
            "VALUES (?, ?, ?, ?, ?, ?, ?, ?, ?)",
            (e["date"], e["item"], float(e["amount"]), json.dumps(_list(e.get("category"))),
             json.dumps(_list(e.get("payment"))), e.get("notes"), e.get("windfall"), e.get("ref"), db.now_iso()))
        return {"id": str(cur.lastrowid), "url": None, **e}

    async def delete_expense(self, expense_id: str) -> bool:
        return _db().execute("DELETE FROM money_expenses WHERE id = ?", (int(expense_id),)).rowcount > 0

    async def get_expense(self, expense_id: str) -> dict | None:
        rows = _db().query("SELECT * FROM money_expenses WHERE id = ?", (int(expense_id),))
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
            _db().execute(f"UPDATE money_expenses SET {', '.join(cols)} WHERE id = ?", (*vals, int(expense_id)))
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
        return _db().execute("UPDATE money_bills SET active = 0 WHERE id = ?", (int(bill_id),)).rowcount > 0

    async def set_bill_paid(self, bill_id: str, month: str, paid: bool) -> dict:
        if paid:
            _db().execute("INSERT OR IGNORE INTO money_bill_paid (bill_id, month, paid_at) VALUES (?, ?, ?)",
                          (int(bill_id), month, db.now_iso()))
        else:
            _db().execute("DELETE FROM money_bill_paid WHERE bill_id = ? AND month = ?", (int(bill_id), month))
        rows = _db().query("SELECT name FROM money_bills WHERE id = ?", (int(bill_id),))
        if not rows:
            raise ValueError(f"No bill with id {bill_id}")
        return {"id": bill_id, "url": None, "name": rows[0]["name"], "month": month, "paid": paid}

    async def add_utility(self, u: dict) -> dict:
        cur = _db().execute(
            "INSERT INTO money_utilities (type, start, end, due, used, rate, ref, created_at) VALUES (?, ?, ?, ?, ?, ?, ?, ?)",
            (u["type"], u.get("start"), u.get("end"), u.get("due"), u.get("used"), u.get("rate"), u.get("ref"), db.now_iso()))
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
                 "net": _num(r["properties"].get(s.salary_net)), "gross": _num(r["properties"].get(s.salary_gross))}
                for r in rows]

    async def income(self, start: date, end: date) -> list[dict]:
        """Salary from the Salary Tracker, plus other money in, which only Noggin's database has a place for."""
        rows = [{"id": x["id"], "url": x["url"], "date": x["date"], "source": SALARY, "amount": x["net"],
                 "category": SALARY, "account": None, "gross": x["gross"] or None, "notes": None}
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
                "gross": p.get(s.salary_gross), "notes": None}

    async def update_income(self, income_id: str, changes: dict) -> dict:
        if str(income_id).isdigit():
            return await LocalStore().update_income(income_id, changes)
        s = settings()
        names = {"date": s.salary_date, "amount": s.salary_net, "gross": s.salary_gross}
        extra = [k for k in changes if k not in names and not (k == "category" and is_salary(changes[k]))]
        if extra:
            raise ConnectorError("Your Notion Salary Tracker keeps only the pay date, net and gross amounts, so "
                                 f"{', '.join(extra)} can't be changed there.", status=400)
        await _notion().update_page(s.salary_db, income_id, {names[k]: v for k, v in changes.items() if k in names})
        return await self.get_income(income_id) or {"id": income_id, **changes}

    async def delete_income(self, income_id: str) -> bool:
        if str(income_id).isdigit():
            return await LocalStore().delete_income(income_id)
        await _notion().trash_page(income_id)
        return True

    async def bills(self, month: str) -> list[dict]:
        s = settings()
        col = s.month_column(int(month[5:7]))
        rows = await _notion().query(s.bills_db, limit=200)
        return [{"id": r["id"], "url": r.get("url"), "name": r["properties"].get(s.bills_title),
                 "cycle": r["properties"].get(s.bills_cycle), "paid": bool(r["properties"].get(col))} for r in rows]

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
                        "rate": p.get(s.consumption_rate)})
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
        s = settings()
        return await _notion().create_page(s.salary_db, {s.salary_date: x["date"], s.salary_net: x["net"],
                                                         s.salary_gross: x.get("gross")})

    async def add_bill(self, b: dict) -> dict:
        s = settings()
        return await _notion().create_page(s.bills_db, {s.bills_title: b["name"], s.bills_cycle: b.get("cycle")})

    async def remove_bill(self, bill_id: str) -> bool:
        await _notion().trash_page(bill_id)
        return True

    async def set_bill_paid(self, bill_id: str, month: str, paid: bool) -> dict:
        s = settings()
        return await _notion().update_page(s.bills_db, bill_id, {s.month_column(int(month[5:7])): paid})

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
