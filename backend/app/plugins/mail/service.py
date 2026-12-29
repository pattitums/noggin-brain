"""Checks the mailbox for new payment emails and records each as an expense in Money.

Only mail that arrives after the plugin is first set up is read: the first check notes
where the folder is and records nothing (no backfill). Each email is recorded once: its
Message-ID is remembered, and the starting point only moves past an email once it's done."""

import asyncio
import json
import logging
from datetime import timedelta

from ...core import db
from ...core.config import get_settings, local_today, money
from ...core.errors import ConnectorError
from . import client, parse
from .settings import settings

log = logging.getLogger("kms.mail")

STATE_KEY = "mail:state"        # {"validity": int, "uid": int}
SEEN_KEY = "mail:seen"          # Message-IDs already recorded (newest last)
RECENT_KEY = "mail:recent"      # what was recorded or skipped lately, for the status and /recent
ERROR_KEY = "mail:last_error"
CHECKED_KEY = "mail:last_checked"
KEEP = 300


def _load(key: str, default):
    raw = db.kv_get(key)
    return json.loads(raw) if raw else default


def _remember(entry: dict) -> None:
    recent = _load(RECENT_KEY, [])
    recent.append(entry)
    db.kv_set(RECENT_KEY, json.dumps(recent[-50:]))


def recent() -> list[dict]:
    return list(reversed(_load(RECENT_KEY, [])))


async def _options() -> dict:
    from ..money import service as money_service
    try:
        return await money_service.expense_options()
    except Exception:
        return {}


def _spelled(want: str, options: list[str]) -> str:
    """`want` spelled as in your Money options when one matches in any case, or with or without a final s."""
    key = want.lower().rstrip("s")
    for o in options:
        if o.lower() == want.lower():
            return o
    for o in options:
        if o.lower().rstrip("s") == key:
            return o
    return want


async def _record(p: dict, options: dict) -> dict:
    from ..money import service as money_service
    s = settings()
    method = _spelled(s.payment_method.strip(), options.get("payments", []))
    category = p.get("category") or s.category_for(p["subject"])
    category = _spelled(category, options.get("categories", [])) if category else ""
    notes = "From email: " + p["subject"] + (f" (ref {p['ref']})" if p.get("ref") else "")
    row = await money_service.add_expense(p["item"], p["amount"], [category] if category else None,
                                          [method] if method else None, p["date"], notes)
    if s.notify:
        db.notify("mail", f"Recorded {money(p['amount'], 2)} to {p['item']}",
                  f"{p['date']}, paid by {method}. From the email \"{p['subject']}\".")
    return row


async def check() -> str:
    """One round: record new payment emails. Returns a line for the job log."""
    s = settings()
    if s.missing():
        return "Not set up: " + ", ".join(s.missing())
    state = _load(STATE_KEY, None)
    try:
        if state is None:
            validity, top = await asyncio.to_thread(client.latest, s)
            db.kv_set(STATE_KEY, json.dumps({"validity": validity, "uid": top}))
            db.kv_set(ERROR_KEY, "")
            db.kv_set(CHECKED_KEY, db.now_iso())
            return "Started watching. Payment emails from now on will be recorded."
        validity, top, messages = await asyncio.to_thread(client.new_since, s, state["validity"], state["uid"])
    except client.MailError as e:
        db.kv_set(ERROR_KEY, str(e))
        raise ConnectorError(str(e), status=502) from e
    db.kv_set(ERROR_KEY, "")
    db.kv_set(CHECKED_KEY, db.now_iso())
    if validity != state["validity"]:
        db.kv_set(STATE_KEY, json.dumps({"validity": validity, "uid": top}))
        return "The mail folder was reset by the server; watching again from now on."

    seen = _load(SEEN_KEY, [])
    tz = get_settings().timezone
    options = await _options() if messages else {}
    recorded, skipped, last_ok = 0, 0, top
    for uid, msg in messages:
        if parse.sender(msg) not in s.sender_list:
            continue  # IMAP FROM also matches display names; check the address itself
        mid = str(msg.get("Message-ID", "")).strip() or f"uid:{validity}:{uid}"
        if mid in seen:
            continue
        p = parse.payment(msg, s.payment_list, s.skip_list, tz, s.payee_rules)
        if p["action"] == "record":
            try:
                await _record(p, options)
            except Exception as e:  # Notion down, say: try this email again next round
                log.warning("couldn't record a payment email: %s", e)
                db.kv_set(ERROR_KEY, f"Couldn't record \"{p['subject']}\": {e}")
                last_ok = uid - 1
                break
            recorded += 1
            _remember({"at": db.now_iso(), "action": "recorded", "subject": p["subject"], "item": p["item"],
                       "amount": p["amount"], "date": p["date"]})
        elif p["action"] == "unreadable":
            skipped += 1
            db.notify("mail", "Couldn't read a payment email",
                      f"\"{p['subject']}\" looks like a payment but has no amount Noggin could find. Add it by hand.",
                      key=f"mail:unreadable:{mid}")
            _remember({"at": db.now_iso(), "action": "unreadable", "subject": p["subject"]})
        else:
            skipped += 1
        seen.append(mid)
    db.kv_set(SEEN_KEY, json.dumps(seen[-KEEP:]))
    db.kv_set(STATE_KEY, json.dumps({"validity": validity, "uid": max(state["uid"], last_ok)}))
    if not messages:
        return "No new emails from your bank."
    return f"Recorded {recorded} payment{'s' if recorded != 1 else ''}, skipped {skipped} other email{'s' if skipped != 1 else ''}."


async def job() -> str:
    return await check()


async def preview(days: int = 30) -> list[dict]:
    """What the last `days` of email from MAIL_SENDERS would give, without recording anything."""
    s = settings()
    if s.missing():
        raise ConnectorError("Email payments is not set up: set " + ", ".join(s.missing()), status=503)
    try:
        messages = await asyncio.to_thread(client.since, s, local_today() - timedelta(days=days))
    except client.MailError as e:
        raise ConnectorError(str(e), status=502) from e
    tz = get_settings().timezone
    out = []
    for msg in messages:
        if parse.sender(msg) not in s.sender_list:
            continue
        p = parse.payment(msg, s.payment_list, s.skip_list, tz, s.payee_rules)
        row = {k: p.get(k) for k in ("action", "reason", "subject", "item", "payee", "amount", "date")}
        if p["action"] == "record":
            row["category"] = p.get("category") or s.category_for(p["subject"]) or None
        out.append(row)
    return out


def rules() -> dict:
    """The payee and subject rules, as the Bank emails tab edits them."""
    s = settings()
    return {"payees": s.payee_list, "categories": s.category_list}


def save_rules(payees: list[dict] | None, categories: list[dict] | None) -> dict:
    """Save the rules as Settings-tab overrides (MAIL_PAYEES, MAIL_CATEGORIES) for this space."""
    from ...core import overrides, spaces
    if not get_settings().api_token:
        raise ConnectorError("Set a password for Noggin first (the setup guide does it); then rules can be saved here.",
                             status=403)
    prefix = "" if spaces.is_main() else f"{spaces.current().upper()}_"
    changes = {}
    if payees is not None:
        clean = [{k: str(r.get(k) or "").strip() for k in ("payee", "name", "category")} for r in payees]
        changes[prefix + "MAIL_PAYEES"] = json.dumps([r for r in clean if r["payee"]], ensure_ascii=False)
    if categories is not None:
        clean = [{k: str(r.get(k) or "").strip() for k in ("subject", "category")} for r in categories]
        changes[prefix + "MAIL_CATEGORIES"] = json.dumps([r for r in clean if r["subject"] and r["category"]],
                                                         ensure_ascii=False)
    overrides.update(changes)
    log.info("email payment rules saved: %s", ", ".join(sorted(changes)))
    return rules()
