import asyncio
import json
from email.message import EmailMessage

import pytest

from app.core import db
from app.plugins.mail import client, parse, service
from app.plugins.mail.settings import MailSettings
from app.plugins.money import service as money
from app.plugins.money import store

BANK = "alerts@bank.example"
PAYS = ["Pay * via QR", "Bills Payment Confirmation to *"]
SKIPS = ["*to Example Card"]


def _html(title: str, rows: dict[str, str]) -> str:
    cells = "".join(f"<tr><td>{k}</td><td>{v}</td></tr>" for k, v in rows.items())
    return (f"<html><body><p>Dear Sam Example,</p><p>You have successfully completed your {title}:</p>"
            f"<table><tr><th colspan='4'><strong>{title} Details</strong></th></tr>{cells}</table>"
            "<p>Earn points for every transaction worth at least Php 400.</p></body></html>")


def mail(subject: str, rows: dict[str, str] | None = None, sender: str = BANK, mid: str | None = None,
         text: str | None = None) -> EmailMessage:
    m = EmailMessage()
    m["From"] = f"Example Bank <{sender}>"
    m["To"] = "sam@example.com"
    m["Subject"] = subject
    m["Date"] = "Tue, 08 Dec 2026 12:11:48 +0000"
    m["Message-ID"] = mid or f"<{abs(hash(subject))}@bank.example>"
    if text is not None:
        m.set_content(text)
    else:
        m.set_content("See the HTML part.")
        m.add_alternative(_html("Pay via QR", rows or {}), subtype="html")
    return m


QR = {"Confirmation Number": "R100200300", "Date and Time": "Tuesday, Dec 08 2026; 08:11:38 PM (GMT+8)",
      "Pay From": "XXXX-XXX-999 (Savings)", "Pay To": "CORNER FUEL STATION", "Amount": "PHP 2,024.30",
      "Transaction Ref No.": "0046", "Notes": ""}
BILL = {"Confirmation Number": "R555", "Transaction Date and Time": "Saturday, Dec 05 2026; 04:47:18 PM (GMT+8)",
        "Pay From": "XXXX-XXX-999 (Savings)", "Pay To": "City Water (City Water)",
        "Merchant Reference Number": "XXXX1659 (City Water)", "Amount": "PHP 3,500.00", "Notes": ""}


def test_qr_payment_is_read():
    p = parse.payment(mail("Pay CORNER FUEL STATION via QR", QR), PAYS, SKIPS, "Asia/Manila")
    assert p["action"] == "record"
    assert p["item"] == "CORNER FUEL STATION"
    assert p["amount"] == 2024.30
    assert p["date"] == "2026-12-08"
    assert p["ref"] == "R100200300"


def test_bill_payment_cleans_payee():
    p = parse.payment(mail("Bills Payment Confirmation to City Water", BILL), PAYS, SKIPS)
    assert (p["action"], p["item"], p["amount"], p["date"]) == ("record", "City Water", 3500.0, "2026-12-05")


def test_transfers_and_notices_are_skipped():
    for subject in ("Funds Transfer Confirmation", "Interbank Funds Transfer Confirmation",
                    "Added Other Bank Account to Favorites"):
        assert parse.payment(mail(subject, QR), PAYS, SKIPS)["action"] == "skip"
    p = parse.payment(mail("Bills Payment Confirmation to Example Card", BILL), PAYS, SKIPS)
    assert (p["action"], p["reason"]) == ("skip", "matches MAIL_SKIP_SUBJECTS")


def test_plain_text_email_and_subject_fallback():
    text = "Payment details\nAmount: PHP 150.50\nDate: 2026-12-01\n"
    p = parse.payment(mail("Pay Night Market via QR", text=text), PAYS, [])
    assert (p["action"], p["item"], p["amount"], p["date"]) == ("record", "Night Market", 150.5, "2026-12-01")


def test_no_amount_is_unreadable():
    p = parse.payment(mail("Pay Somewhere via QR", text="Thanks for paying."), PAYS, [])
    assert p["action"] == "unreadable"


def test_subject_patterns():
    assert parse.match_subject("Pay  A B via QR", PAYS) == "A B"
    assert parse.match_subject("pay x VIA qr", PAYS) == "x"
    assert parse.match_subject("Payment received", PAYS) is None
    assert parse.match_subject("Exact", ["Exact"]) == ""


@pytest.fixture
def mailbox(monkeypatch, tmp_path):
    """Money kept in a fresh Noggin database, and a fake mailbox in place of IMAP."""
    from app.core import config
    monkeypatch.setattr(store, "which", lambda: "local")
    monkeypatch.setattr(config.get_settings(), "data_dir", str(tmp_path))
    monkeypatch.setattr(db, "_conns", {})
    s = MailSettings(user="sam@example.com", password="x", senders=BANK, payment_subjects=",".join(PAYS),
                     skip_subjects=",".join(SKIPS), payment_method="bank account",
                     categories="*to Other Card=loan,Pay * via QR=Fuel")
    monkeypatch.setattr(service, "settings", lambda: s)
    box = {"validity": 7, "messages": []}  # [(uid, message)]

    def latest(_s):
        return box["validity"], max([u for u, _ in box["messages"]] or [0])

    def new_since(_s, validity, last):
        top = max([u for u, _ in box["messages"]] or [0])
        if validity != box["validity"]:
            return box["validity"], top, []
        return validity, top, [(u, m) for u, m in box["messages"] if u > last]

    monkeypatch.setattr(client, "latest", latest)
    monkeypatch.setattr(client, "new_since", new_since)
    return box


def _expenses():
    return [dict(r) for r in store._db().query("SELECT item, amount, category, payment, notes FROM money_expenses ORDER BY id")]


def test_check_records_only_new_payments(mailbox, monkeypatch):
    async def options():
        return {"categories": ["Food", "Loans"], "payments": ["Cash", "Bank Account"]}
    monkeypatch.setattr(money, "expense_options", options)

    mailbox["messages"] = [(5, mail("Pay Old Shop via QR", QR))]
    assert "Started watching" in asyncio.run(service.check())
    assert asyncio.run(money.expense_options())  # sanity
    assert store.LocalStore().counts().get("expenses", 0) == 0  # no backfill

    mailbox["messages"] += [
        (6, mail("Pay CORNER FUEL STATION via QR", QR)),
        (7, mail("Funds Transfer Confirmation", QR)),
        (8, mail("Pay CORNER FUEL STATION via QR", QR, sender="someone@else.example")),
        (9, mail("Bills Payment Confirmation to City Water", BILL)),
        (10, mail("Bills Payment Confirmation to Example Card", BILL)),
        (11, mail("Bills Payment Confirmation to Other Card", BILL)),
    ]
    line = asyncio.run(service.check())
    assert line.startswith("Recorded 3 payments")
    rows = _expenses()
    assert [(r["item"], r["amount"]) for r in rows] == [("CORNER FUEL STATION", 2024.3), ("City Water", 3500.0),
                                                        ("City Water", 3500.0)]
    assert [json.loads(r["category"]) for r in rows] == [["Fuel"], [], ["Loans"]]  # "loan" spelled as the option
    assert json.loads(rows[0]["payment"]) == ["Bank Account"]  # matched to the existing option's spelling
    assert "R100200300" in rows[0]["notes"]

    assert asyncio.run(service.check()) == "No new emails from your bank."
    assert len(_expenses()) == 3
    assert [r["item"] for r in service.recent()] == ["City Water", "City Water", "CORNER FUEL STATION"]


def test_failed_record_is_retried(mailbox, monkeypatch):
    asyncio.run(service.check())
    mailbox["messages"] = [(1, mail("Pay A Shop via QR", QR, mid="<a@x>")), (2, mail("Pay B Shop via QR", QR, mid="<b@x>"))]
    real = money.add_expense
    calls = {"n": 0}

    async def flaky(item, *a, **k):
        calls["n"] += 1
        if item == "CORNER FUEL STATION" and calls["n"] == 2:
            raise RuntimeError("Notion is down")
        return await real(item, *a, **k)
    monkeypatch.setattr(money, "add_expense", flaky)
    asyncio.run(service.check())
    assert len(_expenses()) == 1
    asyncio.run(service.check())
    assert len(_expenses()) == 2  # the second one went in on the next round, the first wasn't repeated


def test_folder_reset_starts_again(mailbox):
    asyncio.run(service.check())
    mailbox["validity"] = 8
    mailbox["messages"] = [(1, mail("Pay CORNER FUEL STATION via QR", QR))]
    assert "reset" in asyncio.run(service.check())
    assert _expenses() == []


def test_category_per_subject():
    s = MailSettings(category="Bills", categories="*to Example Card=Loans, Pay * via QR=Food")
    assert s.category_for("Bills Payment Confirmation to Example Card") == "Loans"
    assert s.category_for("Pay Night Market via QR") == "Food"
    assert s.category_for("Bills Payment Confirmation to City Water") == "Bills"
    assert service._spelled("loan", ["Food", "Loans"]) == "Loans"
    assert service._spelled("bank account", ["Bank Account"]) == "Bank Account"
    assert service._spelled("New", ["Food"]) == "New"


TRANSFER = {"Confirmation Number": "R777", "Transaction Date and Time": "Monday, Dec 28 2026; 05:42:15 PM (GMT +8)",
            "Transfer From": "XXXX-XXXX-111 (Savings)", "Transfer To": "09XXXXX1234", "Bank Name": "Example Wallet",
            "Transfer Amount": "PHP 500.00", "Service Fee": "PHP 15.00", "Total Amount": "PHP 515.00",
            "Transfer Service": "INSTAPAY", "Transaction Ref No.": "820731", "Notes": ""}


def test_transfer_to_a_listed_payee_is_recorded():
    s = MailSettings(payees="09xxxxx 1234=Allowance|Family Allowances")
    p = parse.payment(mail("Interbank Funds Transfer Confirmation", TRANSFER), PAYS, SKIPS, "Asia/Manila", s.payee_rules)
    assert (p["action"], p["item"], p["category"], p["amount"], p["date"], p["ref"]) == \
        ("record", "Allowance", "Family Allowances", 515.0, "2026-12-28", "R777")
    other = dict(TRANSFER, **{"Transfer To": "09XXXXX9999"})
    p = parse.payment(mail("Interbank Funds Transfer Confirmation", other), PAYS, SKIPS, "Asia/Manila", s.payee_rules)
    assert p["action"] == "skip"  # transfers to anyone else stay out


def test_payee_rule_renames_a_payment_and_sets_its_category(mailbox, monkeypatch):
    async def options():
        return {"categories": ["Family Allowances"], "payments": ["Bank Account"]}
    monkeypatch.setattr(money, "expense_options", options)
    s = service.settings()
    s.payees = "09XXXXX1234=Allowance|family allowance,CORNER FUEL STATION=Fuel stop"
    asyncio.run(service.check())
    mailbox["messages"] = [(1, mail("Interbank Funds Transfer Confirmation", TRANSFER, mid="<t@x>")),
                           (2, mail("Pay CORNER FUEL STATION via QR", QR, mid="<q@x>"))]
    asyncio.run(service.check())
    rows = _expenses()
    assert [(r["item"], r["amount"], json.loads(r["category"])) for r in rows] == \
        [("Allowance", 515.0, ["Family Allowances"]), ("Fuel stop", 2024.3, ["Fuel"])]


def test_rules_read_text_or_json():
    old = MailSettings(payees="09XXXXX1234=Allowance|Family", categories="*to My Card=Loans")
    assert old.payee_list == [{"payee": "09XXXXX1234", "name": "Allowance", "category": "Family"}]
    assert old.category_list == [{"subject": "*to My Card", "category": "Loans"}]
    new = MailSettings(payees=json.dumps([{"payee": "ACME, Inc.", "name": "Water, home", "category": "Bills|House"}]),
                       categories=json.dumps([{"subject": "Pay * via QR", "category": "Food"}]))
    assert new.payee_rules == {"acme,inc": ("Water, home", "Bills|House")}  # commas and bars are fine in JSON
    assert new.category_for("Pay Night Market via QR") == "Food"
    assert MailSettings(payees="[not json").payee_list == []


def test_save_rules_from_the_tab(monkeypatch, tmp_path):
    from app.core import config, overrides
    monkeypatch.setenv("DATA_DIR", str(tmp_path))
    monkeypatch.setattr(config.get_settings(), "api_token", "secret")
    try:
        out = service.save_rules([{"payee": " 09XXXXX1234 ", "name": "Allowance", "category": "Family"}, {"payee": ""}],
                                 [{"subject": "*to My Card", "category": "Loans"}])
        assert out["payees"] == [{"payee": "09XXXXX1234", "name": "Allowance", "category": "Family"}]
        assert MailSettings().category_list == [{"subject": "*to My Card", "category": "Loans"}]
        assert json.loads(overrides.load()["MAIL_PAYEES"])[0]["name"] == "Allowance"
    finally:
        overrides.update({"MAIL_PAYEES": None, "MAIL_CATEGORIES": None})


def test_save_rules_needs_a_password(monkeypatch):
    from app.core import config
    from app.core.errors import ConnectorError
    monkeypatch.setattr(config.get_settings(), "api_token", "")
    with pytest.raises(ConnectorError):
        service.save_rules([], None)
