"""Email transport.

EMAIL_MODE=mock (default): nothing leaves the machine. Messages are stored with status
SIMULATED, never SENT, so the UI cannot be mistaken for real delivery.
EMAIL_MODE=resend: real email through the Resend API with an API key (RESEND_API_KEY).
EMAIL_MODE=smtp: real SMTP for sending and IMAP for reading replies (works with Gmail /
Google Workspace app passwords, Microsoft 365, Zoho, etc.).
"""
import email
import email.policy
import imaplib
import json
import logging
import os
import smtplib
import urllib.error
import urllib.request
from email.message import EmailMessage
from email.utils import formatdate, make_msgid, parseaddr, parsedate_to_datetime

log = logging.getLogger("basil.mailer")


class MockWhatsApp:
    live = False
    status_on_success = "SIMULATED"

    def __init__(self):
        self.sent = []

    def send(self, to, subject, body, message_id, in_reply_to=None):
        self.sent.append({"to": to, "body": body})


class WhatsAppCloud:
    """WhatsApp Business Cloud API (Meta). Business-started messages must use an approved template
    with three body variables: {{1}} first name, {{2}} event name, {{3}} reply-by time."""
    live = True
    status_on_success = "SENT"

    def __init__(self):
        env = os.environ
        self.token, self.phone_id = env["WHATSAPP_TOKEN"], env["WHATSAPP_PHONE_NUMBER_ID"]
        self.template = env.get("WHATSAPP_TEMPLATE") or "rsvp_reminder"
        self.lang = env.get("WHATSAPP_TEMPLATE_LANG") or "en"
        self.url = f"https://graph.facebook.com/{env.get('WHATSAPP_API_VERSION') or 'v21.0'}/{self.phone_id}/messages"

    def send(self, to, subject, body, message_id, in_reply_to=None):
        params = json.loads(body)["params"]
        payload = {"messaging_product": "whatsapp", "to": to.lstrip("+"), "type": "template",
                   "template": {"name": self.template, "language": {"code": self.lang},
                                "components": [{"type": "body", "parameters": [{"type": "text", "text": p} for p in params]}]}}
        req = urllib.request.Request(self.url, data=json.dumps(payload).encode(), method="POST", headers={
            "Authorization": f"Bearer {self.token}", "Content-Type": "application/json", "User-Agent": "basil-brass-rsvp/1.0"})
        try:
            with urllib.request.urlopen(req, timeout=30) as r:
                r.read()
        except urllib.error.HTTPError as e:
            raise RuntimeError(f"WhatsApp {e.code}: {e.read()[:300].decode('utf-8', 'replace')}") from None


def get_whatsapp(live_email):
    """WhatsApp Cloud API if its keys are set; simulated in test mode; otherwise none (click-to-chat only)."""
    if os.environ.get("WHATSAPP_TOKEN") and os.environ.get("WHATSAPP_PHONE_NUMBER_ID"):
        return WhatsAppCloud()
    return None if live_email else MockWhatsApp()


class MockMailer:
    live = False
    provider = "mock"
    status_on_success = "SIMULATED"

    def __init__(self, from_addr="rsvp@basil-brass.local"):
        self.from_addr = from_addr
        self.whatsapp = MockWhatsApp()
        self.fail = False       # tests flip this to simulate a provider outage
        self.sent = []          # what would have gone out
        self.inbox = []         # tests may push inbound dicts here

    def send(self, to, subject, body, message_id, in_reply_to=None):
        if self.fail:
            raise ConnectionError("simulated provider outage")
        self.sent.append({"to": to, "subject": subject, "body": body, "message_id": message_id})

    def fetch(self):
        items, self.inbox = self.inbox, []
        return items

    def ack(self, ref):
        pass


class ImapInbox:
    """Reads guest replies from a mailbox over IMAP. Used by both live senders."""

    def __init__(self, default_user=None, default_password=None):
        env = os.environ
        self.imap_host, self.imap_port = env["IMAP_HOST"], int((env.get("IMAP_PORT") or "993"))
        self.imap_user = env.get("IMAP_USER") or default_user
        self.imap_password = env.get("IMAP_PASSWORD") or default_password
        self.mailbox = (env.get("IMAP_MAILBOX") or "INBOX")
        if not (self.imap_user and self.imap_password):
            raise RuntimeError("IMAP_HOST is set but IMAP_USER / IMAP_PASSWORD are missing")

    def fetch(self):
        """Unseen messages, read with BODY.PEEK so they stay unseen until ack() after we stored them."""
        out = []
        with imaplib.IMAP4_SSL(self.imap_host, self.imap_port) as m:
            m.login(self.imap_user, self.imap_password)
            m.select(self.mailbox)
            _, data = m.uid("search", None, "UNSEEN")
            for uid in (data[0] or b"").split()[:200]:
                _, parts = m.uid("fetch", uid, "(BODY.PEEK[])")
                raw = next((p[1] for p in parts if isinstance(p, tuple)), None)
                if raw:
                    out.append(dict(parse_raw(raw), ref=uid.decode()))
        return out

    def ack(self, ref):
        with imaplib.IMAP4_SSL(self.imap_host, self.imap_port) as m:
            m.login(self.imap_user, self.imap_password)
            m.select(self.mailbox)
            m.uid("store", ref, "+FLAGS", "(\\Seen)")


class SmtpMailer:
    live = True
    provider = "smtp"
    status_on_success = "SENT"

    def __init__(self):
        env = os.environ
        missing = [k for k in ("SMTP_HOST", "SMTP_USER", "SMTP_PASSWORD", "SMTP_FROM", "IMAP_HOST") if not env.get(k)]
        if missing:
            raise RuntimeError("EMAIL_MODE=smtp needs: " + ", ".join(missing))
        self.smtp_host, self.smtp_port = env["SMTP_HOST"], int((env.get("SMTP_PORT") or "587"))
        self.user, self.password = env["SMTP_USER"], env["SMTP_PASSWORD"]
        self.from_addr = env["SMTP_FROM"]
        self.inbox = ImapInbox(self.user, self.password)

    def send(self, to, subject, body, message_id, in_reply_to=None):
        msg = EmailMessage()
        msg["From"], msg["To"], msg["Subject"] = self.from_addr, to, subject
        msg["Message-ID"], msg["Date"] = message_id, formatdate(localtime=True)
        if in_reply_to:
            msg["In-Reply-To"] = msg["References"] = in_reply_to
        msg.set_content(body)
        try:
            self._smtp().send_message(msg)
        except (smtplib.SMTPServerDisconnected, OSError):  # Gmail drops idle connections: reconnect once
            self._s = None
            self._smtp().send_message(msg)

    _s = None

    def _smtp(self):
        """One logged-in connection reused across sends (a fresh login per email is ~1s; 100 guests would
        outrun a serverless request)."""
        if self._s is not None:
            try:
                if self._s.noop()[0] == 250:
                    return self._s
            except (smtplib.SMTPException, OSError):
                pass
        s = smtplib.SMTP(self.smtp_host, self.smtp_port, timeout=30)
        s.starttls()
        s.login(self.user, self.password)
        self._s = s
        return s

    def fetch(self):
        return self.inbox.fetch()

    def ack(self, ref):
        self.inbox.ack(ref)


class ResendMailer:
    """Sends through the Resend HTTP API with an API key. Replies come back over IMAP (if configured)
    or through the inbound webhook /api/inbound."""
    live = True
    provider = "resend"
    status_on_success = "SENT"
    URL = "https://api.resend.com/emails"

    def __init__(self):
        env = os.environ
        missing = [k for k in ("RESEND_API_KEY", "MAIL_FROM") if not env.get(k)]
        if missing:
            raise RuntimeError("EMAIL_MODE=resend needs: " + ", ".join(missing))
        self.key, self.from_addr = env["RESEND_API_KEY"], env["MAIL_FROM"]
        self.reply_to = env.get("MAIL_REPLY_TO") or None
        self.inbox = ImapInbox() if env.get("IMAP_HOST") else None

    def send(self, to, subject, body, message_id, in_reply_to=None):
        payload = {"from": self.from_addr, "to": [to], "subject": subject, "text": body,
                   "headers": {"X-Basil-Message-ID": message_id}}
        if in_reply_to:
            payload["headers"].update({"In-Reply-To": in_reply_to, "References": in_reply_to})
        if self.reply_to:
            payload["reply_to"] = self.reply_to
        req = urllib.request.Request(self.URL, data=json.dumps(payload).encode(), method="POST", headers={
            "Authorization": f"Bearer {self.key}", "Content-Type": "application/json",
            "Idempotency-Key": message_id.strip("<>")[:256], "User-Agent": "basil-brass-rsvp/1.0"})
        try:
            with urllib.request.urlopen(req, timeout=30) as r:
                r.read()
        except urllib.error.HTTPError as e:  # surface the provider's reason, never the key
            raise RuntimeError(f"Resend {e.code}: {e.read()[:300].decode('utf-8', 'replace')}") from None

    def fetch(self):
        return self.inbox.fetch() if self.inbox else []

    def ack(self, ref):
        if self.inbox:
            self.inbox.ack(ref)

def parse_raw(raw: bytes):
    msg = email.message_from_bytes(raw, policy=email.policy.default)
    part = msg.get_body(preferencelist=("plain",)) if msg.is_multipart() else msg
    body = part.get_content() if part is not None else ""
    try:
        received = parsedate_to_datetime(msg["Date"]) if msg["Date"] else None
    except (TypeError, ValueError):
        received = None
    return {
        "message_id": (msg["Message-ID"] or "").strip() or make_msgid(domain="no-id.invalid"),
        "from_addr": parseaddr(msg["From"] or "")[1].lower(),
        "subject": str(msg["Subject"] or ""),
        "body": body if isinstance(body, str) else "",
        "in_reply_to": (msg["In-Reply-To"] or "").strip() or None,
        "received_at": received,
    }


def get_mailer():
    m = _get_mailer()
    m.whatsapp = get_whatsapp(m.live)
    return m


def _get_mailer():
    mode = (os.environ.get("EMAIL_MODE") or "mock").lower()
    if mode == "smtp":
        return SmtpMailer()
    if mode == "resend":
        return ResendMailer()
    if mode == "gmail":
        from .gmail import GmailApiMailer
        return GmailApiMailer()
    if mode != "mock":
        raise RuntimeError(f"Unknown EMAIL_MODE={mode!r}; use mock, gmail, resend or smtp")
    return MockMailer(os.environ.get("MAIL_FROM") or os.environ.get("SMTP_FROM") or "rsvp@basil-brass.local")


def new_message_id():
    return make_msgid(domain=(os.environ.get("MESSAGE_ID_DOMAIN") or "basil-brass.local"))


__all__ = ["MockMailer", "SmtpMailer", "ResendMailer", "ImapInbox", "get_mailer", "new_message_id", "parse_raw", "parseaddr"]
