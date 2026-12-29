"""Settings for the Email payments plugin, read from MAIL_* in .env (WORK_MAIL_* in a Work space)."""

import json

from pydantic_settings import BaseSettings, SettingsConfigDict

from ...core.spaces import per_space


def _split(value: str) -> list[str]:
    return [p.strip() for p in value.split(",") if p.strip()]


def _json_list(value: str) -> list[dict]:
    value = value.strip()
    if not value.startswith("["):
        return []
    try:
        data = json.loads(value)
    except ValueError:
        return []
    return [r for r in data if isinstance(r, dict)] if isinstance(data, list) else []


class MailSettings(BaseSettings):
    model_config = SettingsConfigDict(env_file=".env", env_prefix="MAIL_", extra="ignore")

    imap_host: str = "imap.gmail.com"  # MAIL_IMAP_HOST: Your mail server's IMAP address (Gmail: imap.gmail.com, Outlook: outlook.office365.com)
    imap_port: int = 993               # MAIL_IMAP_PORT: IMAP over SSL, almost always 993
    user: str = ""                     # MAIL_USER: Your email address
    password: str = ""                 # MAIL_PASSWORD: An app password (Gmail: Google Account > Security > App passwords), not your normal password
    folder: str = "INBOX"              # MAIL_FOLDER: The folder to watch. For Gmail with filters that skip the inbox, use [Gmail]/All Mail
    senders: str = ""                  # MAIL_SENDERS: Addresses your bank's payment emails come from, comma-separated
    payment_subjects: str = ""         # MAIL_PAYMENT_SUBJECTS: Subjects of payment emails, comma-separated; * stands for the payee, e.g. "Pay * via QR,Bills Payment Confirmation to *"
    skip_subjects: str = ""            # MAIL_SKIP_SUBJECTS: Subjects to skip even when they match above, e.g. "*to My Credit Card"
    payment_method: str = "Bank account"  # MAIL_PAYMENT_METHOD: The payment method to record (matched to your Money options, any case)
    category: str = ""                 # MAIL_CATEGORY: Optional category for these expenses; empty leaves it blank
    categories: str = ""               # MAIL_CATEGORIES: A category per subject, comma-separated subject=category pairs, e.g. "*to My Card=Loans"; first match wins, else MAIL_CATEGORY
    payees: str = ""                   # MAIL_PAYEES: Payees to record with their own name and category, even from emails such as transfers that aren't payment subjects: payee=name|category, comma-separated, e.g. "09XXXXX1234=Allowance|Family"
    notify: bool = True                # MAIL_NOTIFY: Send a notification for each payment recorded

    @property
    def sender_list(self) -> list[str]:
        return [s.lower() for s in _split(self.senders)]

    @property
    def payment_list(self) -> list[str]:
        return _split(self.payment_subjects)

    @property
    def skip_list(self) -> list[str]:
        return _split(self.skip_subjects)

    @property
    def category_list(self) -> list[dict]:
        """MAIL_CATEGORIES as [{"subject", "category"}]. The Bank emails tab saves JSON; the
        text form "subject=category,..." works too."""
        out = []
        for r in _json_list(self.categories):
            if str(r.get("subject", "")).strip() and str(r.get("category", "")).strip():
                out.append({"subject": str(r["subject"]).strip(), "category": str(r["category"]).strip()})
        if out or self.categories.strip().startswith("["):
            return out
        for part in _split(self.categories):
            pattern, sep, category = part.rpartition("=")
            if sep and pattern.strip() and category.strip():
                out.append({"subject": pattern.strip(), "category": category.strip()})
        return out

    @property
    def category_rules(self) -> list[tuple[str, str]]:
        return [(r["subject"], r["category"]) for r in self.category_list]

    @property
    def payee_list(self) -> list[dict]:
        """MAIL_PAYEES as [{"payee", "name", "category"}]. The Bank emails tab saves JSON; the
        text form "payee=name|category,..." works too."""
        out = []
        for r in _json_list(self.payees):
            if str(r.get("payee", "")).strip():
                out.append({k: str(r.get(k) or "").strip() for k in ("payee", "name", "category")})
        if out or self.payees.strip().startswith("["):
            return out
        for part in _split(self.payees):
            payee, sep, rest = part.partition("=")
            if not sep or not payee.strip():
                continue
            name, _, category = rest.partition("|")
            out.append({"payee": payee.strip(), "name": name.strip(), "category": category.strip()})
        return out

    @property
    def payee_rules(self) -> dict[str, tuple[str, str]]:
        """Payee (normalised, see parse.payee_key) -> (expense name, category)."""
        from .parse import payee_key
        return {payee_key(r["payee"]): (r["name"], r["category"]) for r in self.payee_list}

    def category_for(self, subject: str) -> str:
        from .parse import match_subject
        for pattern, category in self.category_rules:
            if match_subject(subject, [pattern]) is not None:
                return category
        return self.category.strip()

    def missing(self) -> list[str]:
        need = {"MAIL_USER": self.user, "MAIL_PASSWORD": self.password, "MAIL_SENDERS": self.senders,
                "MAIL_PAYMENT_SUBJECTS": self.payment_subjects}
        return [k for k, v in need.items() if not v.strip()]


settings = per_space(MailSettings)  # each space (Personal, Work...) has its own copy


# Plain-word help for the Settings tab (core/settings_page.py): name, what it does, example, where to get it.
EXPLAIN = {
    "imap_host": {
        "label": "Email server",
        "what": "Your email provider's address for reading mail (IMAP). Noggin only reads; it never sends or deletes.",
        "example": "imap.gmail.com, outlook.office365.com, imap.mail.me.com",
        "get": "Search \"<your email provider> IMAP settings\". Gmail and Outlook are in the example.",
    },
    "imap_port": {
        "label": "Email server port",
        "what": "A number that goes with the email server. Leave it at 993 unless your provider says otherwise.",
        "example": "993",
    },
    "user": {
        "label": "Your email address",
        "what": "The mailbox your bank sends payment emails to.",
        "example": "alex@example.com",
    },
    "password": {
        "label": "Email app password",
        "what": "A separate password just for Noggin, not the one you sign in with. You can remove it any time "
                "without changing your real password.",
        "get": "Gmail: turn on 2-Step Verification, then Google Account > Security > App passwords. "
               "iCloud: appleid.apple.com > App-Specific Passwords. Outlook: account.microsoft.com > Security.",
    },
    "folder": {
        "label": "Folder to read",
        "what": "Which mail folder to look in. If a Gmail filter moves bank emails out of the inbox, "
                "use [Gmail]/All Mail.",
        "example": "INBOX",
    },
    "senders": {
        "label": "Bank email addresses",
        "what": "Only emails from these addresses are read, separated by commas. Everything else is ignored.",
        "example": "alerts@examplebank.com,noreply@examplewallet.com",
        "get": "Open one of your bank's payment emails and copy the address it came from.",
    },
    "payment_subjects": {
        "label": "Payment email subjects",
        "what": "The subject lines of payment emails, separated by commas. Put * where the shop or payee name goes, "
                "and Noggin records it as the expense.",
        "example": "You paid * via QR,Bills Payment Confirmation to *",
    },
    "skip_subjects": {
        "label": "Subjects to skip",
        "what": "Payment emails to ignore even when they match, such as paying your own credit card. Use * the same way.",
        "example": "*to My Credit Card",
    },
    "payment_method": {
        "label": "Paid with",
        "what": "The payment method recorded for these expenses. It should match one in your Money list.",
        "example": "Bank account",
    },
    "category": {
        "label": "Category for these expenses",
        "what": "A category to give every expense from email. Leave it empty to fill it in yourself later.",
        "example": "Bills",
    },
    "categories": {
        "label": "Category by subject",
        "what": "A different category for different emails: a subject (with *), =, and the category. "
                "The first match wins; others get the category above.",
        "example": "*to My Card=Loans,*Electric*=Utilities",
    },
    "payees": {
        "label": "Payees to always record",
        "what": "Money you send to these payees is recorded, even from emails that aren't payment subjects, such as "
                "transfers. Write the payee as the email shows it, =, the expense name, |, and the category. "
                "Transfers to anyone else are still skipped.",
        "example": "09XXXXX1234=Allowance|Family,ACME WATER=Water bill|Utilities",
        "get": "Easier: the Bank emails tab lists recent emails with an Always record button next to each transfer.",
    },
    "notify": {
        "label": "Tell me about each payment",
        "what": "Sends a notification each time a payment from email is added to Money.",
    },
}
