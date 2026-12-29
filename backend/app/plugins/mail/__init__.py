"""Email payments: watches your mailbox (IMAP, read-only) for your bank's payment
confirmation emails and records each payment as an expense in Money. Only mail that
arrives after you set it up is read; transfers and other notices are skipped by subject."""

from datetime import datetime
from zoneinfo import ZoneInfo

from ...core import db
from ...core.config import get_settings
from ...core.plugin import Job, Plugin, SetupGuide, Status
from . import service
from .routes import router
from .settings import settings


def status() -> Status:
    s = settings()
    if s.missing():
        return Status("needs_setup", "Set " + ", ".join(s.missing()))
    error = db.kv_get(service.ERROR_KEY)
    if error:  # stays "ready" so the scheduler keeps trying; the next good check clears it
        return Status("ready", "Last check failed: " + error)
    checked = db.kv_get(service.CHECKED_KEY)
    if not checked:
        return Status("ready", "Starts watching at the next check")
    at = datetime.fromisoformat(checked).astimezone(ZoneInfo(get_settings().timezone)).strftime("%H:%M")
    n = len(s.sender_list)
    return Status("ready", f"Watching {n} sender{'s' if n != 1 else ''}; last checked {at}")


def setup_guide() -> SetupGuide:
    return SetupGuide(
        steps=[
            "Make an app password for your mailbox. Gmail: turn on 2-Step Verification, then open "
            "[App passwords](https://myaccount.google.com/apppasswords), name it Noggin and copy the 16 letters.",
            "Put your email address in MAIL_USER and the app password in MAIL_PASSWORD. Gmail is the default "
            "server; for another, set MAIL_IMAP_HOST.",
            "In MAIL_SENDERS, put the address your bank's payment emails come from.",
            "In MAIL_PAYMENT_SUBJECTS, list the subjects of payment emails, with * for the payee: "
            "`Pay * via QR,Bills Payment Confirmation to *`. Transfers and notices don't match, so they're skipped.",
            "Save, then open the **Bank emails** tab: it shows what your bank's recent emails would give, without "
            "recording anything. From then on, each new payment email becomes an expense paid by MAIL_PAYMENT_METHOD.",
        ],
        fields=["MAIL_USER", "MAIL_PASSWORD", "MAIL_SENDERS", "MAIL_PAYMENT_SUBJECTS", "MAIL_PAYMENT_METHOD"],
    )


plugin = Plugin(
    id="mail",
    name="Email payments",
    description="Records payments from your bank's confirmation emails in Money.",
    router=router,              # mounted at /api/mail/
    jobs=[Job("mail-payments", "Record payments from new bank emails", "00:00", service.job, every_minutes=5)],
    requires=["money"],
    setup=setup_guide,
    status=status,
)
