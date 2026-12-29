"""IMAP, read-only: the folder is opened read-only and messages are fetched with BODY.PEEK,
so nothing is marked as read, moved or deleted. Blocking (imaplib); call it in a thread."""

import email
import email.policy
import imaplib
import re
from datetime import date
from email.message import EmailMessage

from .settings import MailSettings


class MailError(Exception):
    pass


def _quote(value: str) -> str:
    return '"' + value.replace("\\", "\\\\").replace('"', '\\"') + '"'


def _connect(s: MailSettings) -> imaplib.IMAP4_SSL:
    try:
        m = imaplib.IMAP4_SSL(s.imap_host, s.imap_port, timeout=30)
        m.login(s.user, s.password)
    except imaplib.IMAP4.error as e:
        raise MailError(f"Sign-in to {s.imap_host} failed: {e}. Check MAIL_USER and the app password.") from e
    except OSError as e:
        raise MailError(f"Can't reach {s.imap_host}:{s.imap_port}: {e}") from e
    return m


def _status(m: imaplib.IMAP4_SSL, folder: str) -> tuple[int, int]:
    """(UIDVALIDITY, highest UID so far) of a folder."""
    typ, data = m.status(_quote(folder), "(UIDNEXT UIDVALIDITY)")
    if typ != "OK":
        raise MailError(f"Can't open the folder {folder}")
    text = data[0].decode() if isinstance(data[0], bytes) else str(data[0])
    validity = int(re.search(r"UIDVALIDITY (\d+)", text).group(1))
    nxt = int(re.search(r"UIDNEXT (\d+)", text).group(1))
    return validity, nxt - 1


def _select(m: imaplib.IMAP4_SSL, folder: str) -> None:
    typ, _ = m.select(_quote(folder), readonly=True)
    if typ != "OK":
        raise MailError(f"Can't open the folder {folder}")


def _search(m: imaplib.IMAP4_SSL, criteria: str) -> list[int]:
    typ, data = m.uid("SEARCH", None, criteria)
    if typ != "OK":
        raise MailError(f"Search failed: {data}")
    return [int(x) for x in (data[0] or b"").split()]


def _fetch(m: imaplib.IMAP4_SSL, uid: int) -> EmailMessage | None:
    typ, data = m.uid("FETCH", str(uid), "(BODY.PEEK[])")
    if typ != "OK":
        return None
    for part in data:
        if isinstance(part, tuple):
            return email.message_from_bytes(part[1], policy=email.policy.default)
    return None


def latest(s: MailSettings) -> tuple[int, int]:
    """(UIDVALIDITY, highest UID): where "from now on" starts."""
    m = _connect(s)
    try:
        return _status(m, s.folder)
    finally:
        _logout(m)


def new_since(s: MailSettings, validity: int, last_uid: int) -> tuple[int, int, list[tuple[int, EmailMessage]]]:
    """Messages from MAIL_SENDERS with a UID above last_uid. Returns (validity, highest UID
    looked at, [(uid, message)]). When the folder's UIDVALIDITY changed, UIDs mean nothing
    any more: returns no messages and the new starting point."""
    m = _connect(s)
    try:
        now_validity, top = _status(m, s.folder)
        if now_validity != validity:
            return now_validity, top, []
        if top <= last_uid:
            return validity, last_uid, []
        _select(m, s.folder)
        uids: set[int] = set()
        for addr in s.sender_list:
            # "UID n:*" always includes the newest message, so keep only the ones in range.
            uids.update(u for u in _search(m, f"UID {last_uid + 1}:{top} FROM {_quote(addr)}") if last_uid < u <= top)
        out = []
        for uid in sorted(uids):
            msg = _fetch(m, uid)
            if msg is not None:
                out.append((uid, msg))
        return validity, top, out
    finally:
        _logout(m)


def since(s: MailSettings, day: date, limit: int = 50) -> list[EmailMessage]:
    """Messages from MAIL_SENDERS since a day, newest last (for a preview; nothing is recorded)."""
    m = _connect(s)
    try:
        _select(m, s.folder)
        uids: set[int] = set()
        for addr in s.sender_list:
            uids.update(_search(m, f"SINCE {day.strftime('%d-%b-%Y')} FROM {_quote(addr)}"))
        out = []
        for uid in sorted(uids)[-limit:]:
            msg = _fetch(m, uid)
            if msg is not None:
                out.append(msg)
        return out
    finally:
        _logout(m)


def _logout(m: imaplib.IMAP4_SSL) -> None:
    try:
        m.logout()
    except Exception:
        pass
