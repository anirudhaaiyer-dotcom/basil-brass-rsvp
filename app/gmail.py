"""Gmail API sender + inbox reader, signed in with Google (OAuth). No password is stored: only a refresh token
from the host's own "Connect Gmail" consent, kept in the app_settings table.

Setup (Google Cloud Console): enable the Gmail API, create an OAuth client of type "Web application" with the
redirect URI <APP_URL>/api/gmail/callback, then set GOOGLE_CLIENT_ID, GOOGLE_CLIENT_SECRET, EMAIL_MODE=gmail and
GMAIL_ACCOUNT (the only address allowed to connect, so a visitor can't swap in their own mailbox)."""
import base64
import json
import os
import time
import urllib.error
import urllib.parse
import urllib.request
from email.message import EmailMessage
from email.utils import formatdate

from . import db

SCOPES = "openid email https://www.googleapis.com/auth/gmail.send https://www.googleapis.com/auth/gmail.modify"
AUTH = "https://accounts.google.com/o/oauth2/v2/auth"
TOKEN = "https://oauth2.googleapis.com/token"
API = "https://gmail.googleapis.com/gmail/v1/users/me"


def get_setting(conn, key):
    r = conn.execute("SELECT value FROM app_settings WHERE key=?", (key,)).fetchone()
    return r["value"] if r else None


def set_setting(conn, key, value):
    conn.execute("INSERT INTO app_settings(key, value) VALUES (?, ?) ON CONFLICT(key) DO UPDATE SET value=excluded.value",
                 (key, value))


def _post(url, data=None, token=None, body=None):
    headers = {"User-Agent": "basil-brass-rsvp/1.0"}
    if token:
        headers["Authorization"] = f"Bearer {token}"
    if body is not None:
        payload, headers["Content-Type"] = json.dumps(body).encode(), "application/json"
    else:
        payload = urllib.parse.urlencode(data).encode() if data is not None else None
    req = urllib.request.Request(url, data=payload, headers=headers, method="POST" if payload is not None else "GET")
    try:
        with urllib.request.urlopen(req, timeout=30) as r:
            return json.loads(r.read() or b"{}")
    except urllib.error.HTTPError as e:  # Google's reason, never our tokens
        raise RuntimeError(f"Google {e.code}: {e.read()[:300].decode('utf-8', 'replace')}") from None


def auth_url(redirect_uri, state):
    acct = os.environ.get("GMAIL_ACCOUNT") or ""
    return AUTH + "?" + urllib.parse.urlencode({
        "client_id": os.environ["GOOGLE_CLIENT_ID"], "redirect_uri": redirect_uri, "response_type": "code",
        "scope": SCOPES, "access_type": "offline", "prompt": "consent", "state": state, "login_hint": acct})


def exchange_code(code, redirect_uri):
    """Returns (refresh_token, email). Raises if the signed-in account isn't GMAIL_ACCOUNT."""
    t = _post(TOKEN, {"code": code, "client_id": os.environ["GOOGLE_CLIENT_ID"],
                      "client_secret": os.environ["GOOGLE_CLIENT_SECRET"], "redirect_uri": redirect_uri,
                      "grant_type": "authorization_code"})
    email = _post(f"{API}/profile", token=t["access_token"])["emailAddress"].lower()
    allowed = (os.environ.get("GMAIL_ACCOUNT") or "").lower()
    if allowed and email != allowed:
        raise PermissionError(f"Signed in as {email}; only {allowed} may be connected.")
    if not t.get("refresh_token"):
        raise RuntimeError("Google returned no refresh token; remove the app's access in your Google Account and connect again.")
    return t["refresh_token"], email


class GmailApiMailer:
    live = True
    provider = "gmail"
    status_on_success = "SENT"

    def __init__(self):
        missing = [k for k in ("GOOGLE_CLIENT_ID", "GOOGLE_CLIENT_SECRET") if not os.environ.get(k)]
        if missing:
            raise RuntimeError("EMAIL_MODE=gmail needs: " + ", ".join(missing))
        self.refresh_token, self.account, self._token, self._exp = None, None, None, 0.0
        self.from_addr = os.environ.get("GMAIL_ACCOUNT") or "(connect Gmail in Settings)"

    def load(self, conn=None):
        if self.refresh_token is None:
            c = conn or db.connect()
            self.refresh_token, self.account = get_setting(c, "gmail_refresh_token"), get_setting(c, "gmail_account")
            if self.account:
                self.from_addr = f"Basil & Brass RSVP <{self.account}>"
        return self.refresh_token

    def connected(self, refresh_token, account):
        self.refresh_token, self.account, self._token = refresh_token, account, None
        self.from_addr = f"Basil & Brass RSVP <{account}>"

    def _access(self):
        if not self.load():
            raise RuntimeError("Gmail is not connected yet (Settings › Connect Gmail)")
        if not self._token or time.time() > self._exp - 60:
            t = _post(TOKEN, {"refresh_token": self.refresh_token, "client_id": os.environ["GOOGLE_CLIENT_ID"],
                              "client_secret": os.environ["GOOGLE_CLIENT_SECRET"], "grant_type": "refresh_token"})
            self._token, self._exp = t["access_token"], time.time() + int(t.get("expires_in", 3600))
        return self._token

    def send(self, to, subject, body, message_id, in_reply_to=None):
        msg = EmailMessage()
        msg["From"], msg["To"], msg["Subject"] = self.from_addr, to, subject
        msg["Message-ID"], msg["Date"] = message_id, formatdate(localtime=True)
        if in_reply_to:
            msg["In-Reply-To"] = msg["References"] = in_reply_to
        msg.set_content(body)
        raw = base64.urlsafe_b64encode(msg.as_bytes()).decode()
        _post(f"{API}/messages/send", token=self._access(), body={"raw": raw})

    FETCH_EVERY = 20  # seconds; Gmail's per-user quota is per minute and ticks come from several places
    _seen, _last_fetch, _db = None, 0.0, None

    def fetch(self):
        """Unread inbox replies to OPEN events only: the search asks Gmail for subjects carrying an open
        event's ID, so the host's other mail is never opened or stored, and nothing is called when no
        event is open. Each message is opened once per instance. It stays unread until ack()."""
        from .mailer import parse_raw
        if not self.load() or time.time() - self._last_fetch < self.FETCH_EVERY:
            return []
        now = time.time()
        self._last_fetch = now
        # id -> when opened; forgotten after 10 min so a reply whose processing failed is tried again
        self._seen = {k: t for k, t in (self._seen or {}).items() if now - t < 600}
        self._db = self._db or db.connect()
        # open events, plus events closed in the last 3 days so late replies still get an answer
        since = time.strftime("%Y-%m-%dT%H:%M:%S", time.gmtime(now - 3 * 86400))
        codes = [r["event_code"] for r in self._db.execute(
            "SELECT event_code FROM events WHERE status='ACTIVE' OR (status='CLOSED' AND finalized_at >= ?)", (since,))]
        if not codes:
            return []
        tok = self._access()
        q = "in:inbox is:unread newer_than:7d {" + " ".join(f'subject:"{c}"' for c in codes) + "}"
        out = []
        for m in _post(f"{API}/messages?" + urllib.parse.urlencode({"q": q, "maxResults": 25}), token=tok).get("messages", []):
            if m["id"] in self._seen:
                continue
            self._seen[m["id"]] = now
            raw = _post(f"{API}/messages/{m['id']}?format=raw", token=tok)["raw"]
            out.append(dict(parse_raw(base64.urlsafe_b64decode(raw + "=" * (-len(raw) % 4))), ref=m["id"]))
        return out

    def ack(self, ref):
        _post(f"{API}/messages/{ref}/modify", token=self._access(), body={"removeLabelIds": ["UNREAD"]})
