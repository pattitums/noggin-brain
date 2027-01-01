"""Money: monthly summary, quick entry, bills paid or not, utilities and the month-end review.
The data lives in store.py: Noggin's database, or your Notion trackers (MONEY_STORE)."""

import asyncio
import json
import logging
from collections import defaultdict
from datetime import date

from ...core import db
from ...core.config import local_today, money, personalize
from ...core.errors import ConnectorError
from . import store

log = logging.getLogger("kms.money")


def month_range(month: str | None) -> tuple[date, date, int]:
    """'2026-12' -> (2026-12-01, 2027-01-01, 12). Defaults to this month."""
    d = date.fromisoformat(month + "-01") if month else local_today().replace(day=1)
    nxt = date(d.year + (d.month == 12), d.month % 12 + 1, 1)
    return d, nxt, d.month


def _num(v) -> float:
    try:
        return float(v or 0)
    except (TypeError, ValueError):
        return 0.0


def where() -> dict:
    """Where Money keeps its data, for the tab and the brain."""
    w = store.which()
    out = {"store": w}
    if w == "local":
        out["counts"] = store.LocalStore().counts()
    return out


async def _together(*lookups) -> list:
    """Runs lookups at the same time (each is a trip to Notion when money is kept there). One that
    fails gives its exception instead of a result, so the others still count."""
    return await asyncio.gather(*lookups, return_exceptions=True)


async def expenses(month: str | None = None) -> dict:
    start, end, _ = month_range(month)
    rows = await store.current().expenses(start, end)
    by_cat: dict[str, float] = defaultdict(float)
    spent = windfall = 0.0
    items = []
    for r in rows:
        amt = _num(r["amount"])
        cats = r["category"] or ["Uncategorised"]
        # A windfall source says which extra money (a bonus, a loan) paid for this: it is still spending.
        spent += amt
        by_cat[cats[0]] += amt  # first category, so totals add up
        if r.get("windfall"):
            windfall += amt
        items.append({"id": r["id"], "url": r["url"], "date": r["date"], "item": r["item"], "amount": amt,
                      "category": cats, "payment": r["payment"], "notes": r.get("notes"), "windfall": r.get("windfall")})
    top = sorted(by_cat.items(), key=lambda kv: kv[1], reverse=True)
    return {"month": start.strftime("%Y-%m"), "spent": round(spent, 2), "windfall": round(windfall, 2),
            "by_category": [{"category": k, "amount": round(v, 2)} for k, v in top], "items": items}


async def salary(month: str | None = None) -> dict:
    start, end, _ = month_range(month)
    rows = await store.current().salary(start, end)
    net = sum(_num(r["net"]) for r in rows)
    gross = sum(_num(r["gross"]) for r in rows)
    return {"net": round(net, 2), "gross": round(gross, 2), "payslips": len(rows)}


async def income(month: str | None = None) -> dict:
    """Money in for a month: every entry, the total and the total per category."""
    start, end, _ = month_range(month)
    rows = await store.current().income(start, end)
    by_cat: dict[str, float] = defaultdict(float)
    for r in rows:
        r["amount"] = _num(r["amount"])
        by_cat[r["category"] or "Other"] += r["amount"]
    top = sorted(by_cat.items(), key=lambda kv: kv[1], reverse=True)
    return {"month": start.strftime("%Y-%m"), "total": round(sum(r["amount"] for r in rows), 2),
            "by_category": [{"category": k, "amount": round(v, 2)} for k, v in top], "items": rows}


async def journal(month: str | None = None) -> dict:
    """Every entry of a month, money in and money out together, newest first (like a bank register).
    Each entry has kind "in" or "out". Totals: in, out, left (in minus out), and per account (where
    the money came in or went out: cash, a card, a bank, an e-wallet)."""
    exp, inc = await _together(expenses(month), income(month))
    if isinstance(exp, Exception):
        raise exp
    if isinstance(inc, Exception):  # the Salary Tracker failing shouldn't hide spending
        inc = {"total": 0, "items": [], "error": str(inc)}
    return _register(exp, inc)


def _register(exp: dict, inc: dict) -> dict:
    """The journal from a month's expenses() and income()."""
    rows = [{**r, "kind": "out", "account": (r["payment"] or [None])[0]} for r in exp["items"]]
    rows += [{**r, "kind": "in", "item": r["source"], "category": [r["category"]] if r["category"] else [],
              "payment": [r["account"]] if r["account"] else []} for r in inc["items"]]
    rows.sort(key=lambda r: str(r["date"] or ""), reverse=True)
    by_account: dict[str, dict] = {}
    for r in rows:
        a = by_account.setdefault(r["account"] or "Unassigned", {"in": 0.0, "out": 0.0})
        a[r["kind"]] += r["amount"]
    accounts = [{"account": k, "in": round(v["in"], 2), "out": round(v["out"], 2), "net": round(v["in"] - v["out"], 2)}
                for k, v in sorted(by_account.items(), key=lambda kv: -(kv[1]["in"] + kv[1]["out"]))]
    out = {"month": exp["month"], "in": inc["total"], "out": exp["spent"], "left": round(inc["total"] - exp["spent"], 2),
           "accounts": accounts, "items": rows}
    if inc.get("error"):
        out["income_error"] = inc["error"]
    return out


async def bills(month: str | None = None) -> dict:
    """Bills/loans for the month, split into paid and unpaid, by 15th/30th cycle."""
    start, _, m = month_range(month)
    key = start.strftime("%Y-%m")
    where = store.current()
    rows = await where.bills(key)
    out = {"month": key, "month_column": store.settings().month_column(m), "unpaid": [], "paid": []}
    for r in rows:
        out["paid" if r["paid"] else "unpaid"].append({"id": r["id"], "url": r["url"], "name": r["name"],
                                                       "cycle": r["cycle"],
                                                       **({"since": r["since"]} if r.get("since") else {})})
    for k in ("paid", "unpaid"):
        out[k].sort(key=lambda e: (e["cycle"] or "zz", e["name"] or ""))
    if note := where.bills_note(key):
        out["note"] = note
    return out


async def utilities() -> list[dict]:
    """Latest entry per bill type (water, electricity, fuel)."""
    latest: dict[str, dict] = {}
    for r in await store.current().utilities(60):
        kind = r["type"] or "Other"
        if kind not in latest:
            latest[kind] = {"type": kind, "period": r["period"], "due": r["due"], "used": r["used"], "url": r["url"]}
    return list(latest.values())


async def summary(month: str | None = None) -> dict:
    exp, inc, sal, bil, uti = await _together(expenses(month), income(month), salary(month), bills(month),
                                              utilities())
    if isinstance(exp, Exception):
        raise exp
    out = {k: v for k, v in exp.items() if k != "items"}
    out["store"] = store.which()
    out["recent"] = exp["items"][:10]
    if isinstance(inc, Exception):
        out["income"] = {"error": str(inc)}
    else:
        out["income"] = {k: v for k, v in inc.items() if k != "items"}
        out["left"] = round(inc["total"] - exp["spent"], 2)
        j = _register(exp, inc)
        out["journal"] = j["items"][:25]
        out["accounts"] = j["accounts"]
    for key, got in (("salary", sal), ("bills", bil), ("utilities", uti)):  # one failing doesn't hide the rest
        out[key] = {"error": str(got)} if isinstance(got, Exception) else got
    return out


async def add_expense(item: str, amount: float, category: list[str] | str | None = None,
                      payment: list[str] | str | None = None, on: str | None = None, notes: str | None = None,
                      windfall: str | None = None) -> dict:
    """Logs an expense. `windfall` names the extra money that paid for it (a bonus, a gift, a loan); the row
    is still spending, and the month's `windfall` total sums what was paid from such money."""
    e = {"item": item, "amount": amount, "date": on or local_today().isoformat(), "category": category,
         "payment": payment, "notes": notes or None, "windfall": (windfall or "").strip() or None}
    row = await store.current().add_expense(e)
    db.log_activity("money", "expense", f"{money(amount, 2)} {item} ({category or 'no category'})", row)
    return row


async def update_expense(expense_id: str, changes: dict) -> dict:
    """Changes an expense: any of item, amount, date, category, payment, notes, windfall. Fields left
    out stay as they are. With money in Notion the change goes to the tracker row. With money in
    Noggin, a row copied from Notion ("Copy into Noggin") is changed in Notion too, when Notion is
    set up, so the two stay in step; `notion` in the answer says how that went."""
    changes = {k: v for k, v in changes.items() if k in store.EXPENSE_FIELDS}
    if "item" in changes and not str(changes["item"] or "").strip():
        raise ConnectorError("An expense needs a name", status=400)
    if "amount" in changes:
        try:
            changes["amount"] = float(changes["amount"])
        except (TypeError, ValueError):
            raise ConnectorError("The amount must be a number", status=400) from None
    if "date" in changes:
        try:
            changes["date"] = date.fromisoformat(str(changes["date"])[:10]).isoformat()
        except ValueError:
            raise ConnectorError("The date must be YYYY-MM-DD", status=400) from None
    for k in ("notes", "windfall"):
        if k in changes:
            changes[k] = (changes[k] or "").strip() or None
    if not changes:
        raise ConnectorError("Nothing to change", status=400)
    st = store.current()
    before = await st.get_expense(expense_id)
    if before is None:
        raise ConnectorError(f"No expense with id {expense_id}", status=404)
    row = await st.update_expense(expense_id, changes)
    notion = None
    if st.name == "local" and before.get("ref") and store.notion_set_up():
        try:
            await store.NotionStore().update_expense(before["ref"], changes)
            notion = "synced"
        except Exception as e:  # the change is kept in Noggin either way
            log.warning("Expense %s changed in Noggin but not in Notion: %s", expense_id, e)
            notion = f"not synced: {e}"
    elif st.name == "notion":
        notion = "synced"
    what = ", ".join(sorted(changes))
    db.log_activity("money", "expense", f"Changed {row.get('item') or 'an expense'} ({what})",
                    {"id": expense_id, "changes": changes})
    old = {k: before.get(k) for k in changes}
    return {**{k: v for k, v in row.items() if k != "ref"}, "before": old, "notion": notion}


async def delete_expense(expense_id: str) -> dict:
    ok = await store.current().delete_expense(expense_id)
    if ok:
        db.log_activity("money", "expense", f"Deleted expense {expense_id}", {"id": expense_id})
    return {"deleted": ok}


async def add_salary(net: float, on: str | None = None, gross: float | None = None, notes: str | None = None) -> dict:
    row = await store.current().add_salary({"date": on or local_today().isoformat(), "net": net, "gross": gross,
                                            "notes": notes})
    db.log_activity("money", "salary", f"Salary {money(net, 2)} received", row)
    return row


def _clean_income(changes: dict) -> dict:
    out = {k: v for k, v in changes.items() if k in store.INCOME_FIELDS}
    if "source" in out and not str(out["source"] or "").strip():
        raise ConnectorError("Say where the money came from", status=400)
    for k in ("amount", "gross"):
        if k in out and out[k] not in (None, ""):
            try:
                out[k] = float(out[k])
            except (TypeError, ValueError):
                raise ConnectorError(f"The {k} must be a number", status=400) from None
        elif k in out:
            out[k] = None
    if "amount" in out and (out["amount"] is None or out["amount"] <= 0):
        raise ConnectorError("Money in needs an amount above zero", status=400)
    if "date" in out:
        try:
            out["date"] = date.fromisoformat(str(out["date"])[:10]).isoformat()
        except ValueError:
            raise ConnectorError("The date must be YYYY-MM-DD", status=400) from None
    for k in ("source", "category", "account", "notes"):
        if k in out:
            out[k] = str(out[k] or "").strip() or None
    return out


async def add_income(source: str, amount: float, category: str | None = None, account: str | None = None,
                     on: str | None = None, notes: str | None = None, gross: float | None = None) -> dict:
    """Logs money in: salary, freelance pay, a bonus, a gift, a refund, interest. `account` is where it
    went (cash, a bank, an e-wallet), from the same list as the ways you pay."""
    x = _clean_income({"source": source, "amount": amount, "category": category, "account": account,
                       "date": on or local_today().isoformat(), "notes": notes, "gross": gross})
    row = await store.current().add_income(x)
    db.log_activity("money", "income", f"{money(x['amount'], 2)} in from {x['source']} ({x['category'] or 'no category'})", row)
    return row


async def update_income(income_id: str, changes: dict) -> dict:
    """Changes money in: any of source, amount, date, category, account, notes, gross. Answers with
    the row and `before`, the old values, for undo."""
    changes = _clean_income(changes)
    if not changes:
        raise ConnectorError("Nothing to change", status=400)
    st = store.current()
    before = await st.get_income(income_id)
    if before is None:
        raise ConnectorError(f"No income with id {income_id}", status=404)
    row = await st.update_income(income_id, changes)
    db.log_activity("money", "income", f"Changed money in from {row.get('source') or 'somewhere'} ({', '.join(sorted(changes))})",
                    {"id": income_id, "changes": changes})
    return {**{k: v for k, v in row.items() if k != "ref"}, "before": {k: before.get(k) for k in changes}}


async def delete_income(income_id: str) -> dict:
    ok = await store.current().delete_income(income_id)
    if ok:
        db.log_activity("money", "income", f"Deleted money in {income_id}", {"id": income_id})
    return {"deleted": ok}


async def add_bill(name: str, cycle: str | None = None) -> dict:
    row = await store.current().add_bill({"name": name, "cycle": cycle})
    db.log_activity("money", "bill", f"Added bill {name}" + (f" ({cycle})" if cycle else ""), row)
    return row


async def remove_bill(bill_id: str) -> dict:
    ok = await store.current().remove_bill(bill_id)
    if ok:
        db.log_activity("money", "bill", f"Removed bill {bill_id}", {"id": bill_id})
    return {"removed": ok}


async def add_utility(kind: str, start: str | None = None, end: str | None = None, due: float | None = None,
                      used: float | None = None, rate: float | None = None) -> dict:
    row = await store.current().add_utility({"type": kind, "start": start, "end": end, "due": due, "used": used,
                                             "rate": rate})
    db.log_activity("money", "utility", f"{kind} bill" + (f" {money(due, 2)}" if due else ""), row)
    return row


async def remove_expense(expense_id: str) -> None:
    """Take back an expense logged by mistake (the undo of add_expense)."""
    await delete_expense(expense_id)


async def mark_bill_paid(bill_id: str, month: str | None = None, paid: bool = True) -> dict:
    key = month_range(month)[0].strftime("%Y-%m")
    row = await store.current().set_bill_paid(bill_id, key, paid)
    db.log_activity("money", "bill", f"Marked bill {'paid' if paid else 'unpaid'} for {key}", row)
    return {**row, "month": key, "paid": paid}  # undo flips it back for the same month


async def expense_options() -> dict:
    return await store.current().options()


async def import_from_notion() -> dict:
    """Copies the Notion trackers into Noggin's database, notes included. It can be run again: new rows
    are added, and while money is still kept in Notion, rows copied before are brought up to date (changed,
    or removed when they're gone from Notion). Once money is kept in Noggin, rows copied before are left
    as they are. Bills come from this year's tracker, and payments from the month checkboxes of every
    year's tracker listed plus the ticks Noggin keeps for a year without one. Files (payslips) stay in Notion."""
    n, local = store.NotionStore(), store.LocalStore()
    s = store.settings()
    fresh_copy = store.which() == "notion"
    out = {"expenses": 0, "salary": 0, "bills": 0, "bill_months": 0, "utilities": 0, "changed": 0, "removed": 0,
           "no_date": 0}
    store._db()  # makes the tables, and moves salary kept the old way into income first

    def bring_up_to_date(table: str, rows: dict[str, dict]) -> None:
        if fresh_copy:
            changed, removed = local.refresh(table, rows)
            out["changed"] += changed
            out["removed"] += removed

    rows = {}
    for e in await n.all_expenses():
        if not e["date"]:
            out["no_date"] += 1
            continue
        rows[e["id"]] = {"date": str(e["date"])[:10], "item": e["item"] or "(untitled)", "amount": _num(e["amount"]),
                         "category": e["category"], "payment": e["payment"], "notes": e["notes"] or None,
                         "windfall": e["windfall"] or None}
    have = local.has_refs("money_expenses")
    bring_up_to_date("money_expenses", {k: {**e, "category": json.dumps(e["category"]),
                                            "payment": json.dumps(e["payment"])} for k, e in rows.items()})
    for ref, e in rows.items():
        if ref not in have:
            await local.add_expense({**e, "ref": ref})
            out["expenses"] += 1

    rows = {}
    for x in await n.salary(None, None):
        if not x["date"]:
            out["no_date"] += 1
            continue
        rows[x["id"]] = {"date": str(x["date"])[:10], "amount": x["net"], "gross": x["gross"] or None,
                         "notes": x["notes"]}
    have = local.has_refs("money_income")
    bring_up_to_date("money_income", rows)
    for ref, x in rows.items():
        if ref not in have:
            await local.add_salary({**x, "net": x["amount"], "ref": ref})
            out["salary"] += 1

    rows = {}
    for u in await n.utilities(100000):
        parts = str(u["period"] or "").split(" → ")
        rows[u["id"]] = {"type": u["type"], "start": parts[0][:10] or None,
                         "end": parts[-1][:10] if len(parts) > 1 else None,
                         "due": u["due"], "used": u["used"], "rate": u["rate"], "notes": u["notes"]}
    have = local.has_refs("money_utilities")
    bring_up_to_date("money_utilities", rows)
    for ref, u in rows.items():
        if ref not in have:
            await local.add_utility({**u, "ref": ref})
            out["utilities"] += 1

    year = local_today().year
    kept = {int(r["month"][:4]) for r in store._db().query("SELECT DISTINCT month FROM money_notion_bill_paid")}
    copied = store._db().query("SELECT id, name, cycle, ref FROM money_bills WHERE ref IS NOT NULL")
    known = {r["ref"]: r["id"] for r in copied}
    same = {store.bill_key(r["name"], r["cycle"]): r["id"] for r in copied}  # the same bill in another year's tracker
    paid_before = {(r["bill_id"], r["month"]) for r in store._db().query("SELECT bill_id, month FROM money_bill_paid")}
    fresh, now, paid, unpaid = {}, {}, set(), set()
    for y in [year] + sorted((set(store.bill_trackers()) | kept) - {year}, reverse=True):
        for m in range(1, 13):
            key = f"{y}-{m:02d}"
            for b in await n.bills(key):
                bill = known.get(b["id"]) or same.get(store.bill_key(b["name"], b["cycle"]))
                if bill is None:
                    if y != year:
                        continue  # a bill that ended in another year isn't tracked again
                    bill = (await local.add_bill({"name": b["name"] or "(untitled)", "cycle": b["cycle"],
                                                  "ref": b["id"]}))["id"]
                    out["bills"] += 1
                bill = int(bill)
                known[b["id"]] = bill
                if y == year:
                    fresh[store.bill_key(b["name"], b["cycle"])] = bill
                    now[bill] = {"name": b["name"] or "(untitled)", "cycle": b["cycle"]}
                (paid if b["paid"] else unpaid).add((bill, key))
        same = {**same, **fresh}
    for bill, key in sorted(paid - paid_before):
        await local.set_bill_paid(bill, key, True)
        out["bill_months"] += 1
    if fresh_copy and now:
        for bill, key in (unpaid - paid) & paid_before:  # unticked in Notion since the last copy
            await local.set_bill_paid(bill, key, False)
            out["changed"] += 1
        for r in copied:
            if r["id"] not in now:  # no longer in this year's tracker
                out["removed"] += bool(store._db().execute(
                    "UPDATE money_bills SET active = 0 WHERE id = ? AND active = 1", (r["id"],)).rowcount)
            elif (r["name"], r["cycle"]) != (now[r["id"]]["name"], now[r["id"]]["cycle"]):
                store._db().execute("UPDATE money_bills SET name = ?, cycle = ? WHERE id = ?",
                                    (now[r["id"]]["name"], now[r["id"]]["cycle"], r["id"]))
                out["changed"] += 1
    db.log_activity("money", "import", "Copied Notion money trackers into Noggin: " +
                    ", ".join(f"{v} {k.replace('_', ' ')}" for k, v in out.items()), out)
    out["note"] = (f"Copied from {s.expenses_db}, {s.salary_db}, {s.consumption_db} and {s.bills_db}. "
                   "Set MONEY_STORE=local to use the copy.")
    return out


def prev_month(month: str | None = None) -> str:
    start, _, _ = month_range(month)
    p = date(start.year - (start.month == 1), (start.month - 2) % 12 + 1, 1)
    return p.strftime("%Y-%m")


async def compare(month: str | None = None) -> dict:
    """This month vs the month before, by category, plus salary for both."""
    cur_m = month_range(month)[0].strftime("%Y-%m")
    prev_m = prev_month(cur_m)
    cur, prev, *rest = await _together(expenses(cur_m), expenses(prev_m), salary(cur_m), salary(prev_m),
                                       income(cur_m), income(prev_m))
    for got in (cur, prev):
        if isinstance(got, Exception):
            raise got
    a = {c["category"]: c["amount"] for c in cur["by_category"]}
    b = {c["category"]: c["amount"] for c in prev["by_category"]}
    rows = [{"category": k, "this": a.get(k, 0), "last": b.get(k, 0), "change": round(a.get(k, 0) - b.get(k, 0), 2)}
            for k in set(a) | set(b)]
    rows.sort(key=lambda r: abs(r["change"]), reverse=True)
    out = {"month": cur_m, "previous": prev_m, "spent": cur["spent"], "spent_previous": prev["spent"],
           "change": round(cur["spent"] - prev["spent"], 2), "by_category": rows}
    for (key, field), got in zip((("salary", "net"), ("salary_previous", "net"), ("income", "total"),
                                  ("income_previous", "total")), rest):
        if isinstance(got, Exception):
            out[key] = None
            out.setdefault("errors", []).append(str(got))
        else:
            out[key] = got[field]
    return out


async def utility_history(limit: int = 36) -> dict:
    """Usage and amount due over time, per bill type (electricity, water, fuel...)."""
    by_type: dict[str, list] = defaultdict(list)
    for r in await store.current().utilities(limit):
        by_type[r["type"] or "Other"].append({"period": r["period"], "used": r["used"], "rate": r["rate"],
                                              "due": r["due"], "notes": r["notes"], "url": r["url"]})
    return {k: list(reversed(v)) for k, v in by_type.items()}  # oldest first, for charts


REVIEW_INSTRUCTIONS = """Write {owner}'s month-end money review in Markdown, under 180 words. Cover: total spent vs the
month before and vs money received (income: salary and any other money in); the 3 categories that changed most and a plain reason if the data suggests one;
bills or loans still unpaid for the month; one practical suggestion for next month. Amounts in {currency}. No preamble."""


async def review(month: str | None = None) -> dict:
    """Month-end review, written by the brain (plain fallback), saved to Capacities and notifications."""

    from ...core.plugin import plugin_ready

    m = month or prev_month()  # on the 1st, review the month that just ended
    data = await compare(m)
    try:
        data["bills"] = await bills(m)
        data["bills"] = {"unpaid": [b["name"] for b in data["bills"]["unpaid"]]}
    except Exception:
        pass
    text, by = _plain_review(data), "template"
    try:
        from ...core.brain import brain
        written = await brain.write(personalize(REVIEW_INSTRUCTIONS), "Data (JSON):\n" + json.dumps(data, default=str),
                                      task="money_review", tier="local")
        if written:
            text, by = written, "brain"
    except Exception as e:
        log.warning("brain could not write the review: %s", e)
    saved_to = ["dashboard"]
    if plugin_ready("capacities"):
        from ..capacities import client as capacities
        try:
            await capacities.append_daily_note(f"## Monthly review for {m}\n\n{text}", "Money")
            saved_to.append("capacities")
        except Exception as e:
            log.warning("could not write the review to Capacities: %s", e)
    out = {"month": m, "markdown": text, "written_by": by, "saved_to": saved_to}
    db.kv_set(f"money:review:{m}", json.dumps(out))
    db.notify("money", f"Money review for {m}", text, "/?tab=money", key=f"money-review:{m}")
    return out


def stored_review(month: str) -> dict | None:
    raw = db.kv_get(f"money:review:{month}")
    return json.loads(raw) if raw else None


def _plain_review(d: dict) -> str:
    lines = [f"**Spent {money(d['spent'])}** in {d['month']} ({money(d['change'], sign=True)} vs {d['previous']})."]
    got = d.get("income") or d.get("salary")
    if got:
        left = got - d["spent"]
        lines.append(f"Money in: {money(got)}, so {money(abs(left))} {'left over' if left >= 0 else 'over'}.")
    if d["by_category"]:
        lines.append("Biggest changes:")
        lines += [f"- {r['category']}: {money(r['this'])} ({money(r['change'], sign=True)})" for r in d["by_category"][:3]]
    unpaid = d.get("bills", {}).get("unpaid")
    if unpaid:
        lines.append("Still unpaid: " + ", ".join(unpaid))
    return "\n".join(lines)


async def review_job() -> str:
    r = await review()
    return f"Review for {r['month']} written by {r['written_by']}, saved to {', '.join(r['saved_to'])}"
