"""Storage: SQLite locally (one file, WAL), Postgres when DATABASE_URL is set (Vercel + Neon).
Schema is created on first connect."""
import os
import sqlite3
from decimal import Decimal

SCHEMA = """
CREATE TABLE IF NOT EXISTS events (
  id INTEGER PRIMARY KEY,
  event_code TEXT NOT NULL UNIQUE,
  name TEXT NOT NULL,
  venue_capacity INTEGER NOT NULL CHECK (venue_capacity > 0),
  host_email TEXT NOT NULL,
  reminder_gap_minutes INTEGER NOT NULL CHECK (reminder_gap_minutes > 0),
  rsvp_window_minutes INTEGER NOT NULL CHECK (rsvp_window_minutes > 0),
  plus_ones_allowed INTEGER NOT NULL DEFAULT 1,    -- default allowance per guest (0-5)
  is_demo INTEGER NOT NULL DEFAULT 0,              -- sample data, removable from Settings
  status TEXT NOT NULL DEFAULT 'DRAFT' CHECK (status IN ('DRAFT','ACTIVE','CLOSED')),
  source_filename TEXT,
  created_at TEXT NOT NULL,
  activated_at TEXT,
  deadline_at TEXT,
  finalized_at TEXT,
  final_report TEXT
);

CREATE TABLE IF NOT EXISTS guests (
  id INTEGER PRIMARY KEY,
  event_id INTEGER NOT NULL REFERENCES events(id) ON DELETE CASCADE,
  guest_code TEXT NOT NULL,
  name TEXT NOT NULL,
  email TEXT NOT NULL,
  vip INTEGER NOT NULL DEFAULT 0,
  phone TEXT NOT NULL DEFAULT '',             -- E.164, optional; for the host to call or WhatsApp
  allowance INTEGER,                           -- plus-ones this guest may bring; NULL = the event default
  seated_size INTEGER NOT NULL DEFAULT 0,      -- seats given at close (may be below party_size)
  email_flag TEXT,                             -- JSON {"kind","message","suggestion"} for a suspicious address
  status TEXT NOT NULL DEFAULT 'INVITED',
  party_size INTEGER NOT NULL DEFAULT 0,      -- guest + plus-ones requested (0 if not attending)
  dietary_json TEXT NOT NULL DEFAULT '[]',    -- [{"label": "Vegetarian", "people": 2}]
  do_not_contact INTEGER NOT NULL DEFAULT 0,
  reminders_sent INTEGER NOT NULL DEFAULT 0,
  last_reminder_at TEXT,
  clarification_sent INTEGER NOT NULL DEFAULT 0,
  first_reply_at TEXT,                         -- ordering reference for seat allocation
  last_reply_at TEXT,
  allocation_note TEXT,
  UNIQUE (event_id, guest_code),
  UNIQUE (event_id, email)
);

CREATE TABLE IF NOT EXISTS messages (
  id INTEGER PRIMARY KEY,
  event_id INTEGER REFERENCES events(id) ON DELETE CASCADE,
  guest_id INTEGER REFERENCES guests(id) ON DELETE CASCADE,
  direction TEXT NOT NULL CHECK (direction IN ('OUT','IN')),
  kind TEXT NOT NULL,
  idempotency_key TEXT UNIQUE,                 -- outbound dedup
  provider_message_id TEXT UNIQUE,             -- RFC 5322 Message-ID; inbound dedup
  in_reply_to TEXT,
  to_addr TEXT,
  from_addr TEXT,
  subject TEXT,
  body TEXT,
  status TEXT NOT NULL,
  attempts INTEGER NOT NULL DEFAULT 0,
  next_attempt_at TEXT,
  last_error TEXT,
  parsed_json TEXT,                            -- AI/rules interpretation of an inbound reply
  outcome TEXT,                                -- what the system did with an inbound reply
  created_at TEXT NOT NULL,
  sent_at TEXT
);

CREATE TABLE IF NOT EXISTS audit_log (
  id INTEGER PRIMARY KEY,
  event_id INTEGER REFERENCES events(id) ON DELETE CASCADE,
  guest_id INTEGER REFERENCES guests(id) ON DELETE CASCADE,
  at TEXT NOT NULL,
  action TEXT NOT NULL,
  detail TEXT
);

CREATE TABLE IF NOT EXISTS app_settings (
  id INTEGER PRIMARY KEY,
  key TEXT NOT NULL UNIQUE,                    -- e.g. gmail_refresh_token (from the host's own Google consent)
  value TEXT
);

CREATE INDEX IF NOT EXISTS ix_guests_event ON guests(event_id);
CREATE INDEX IF NOT EXISTS ix_messages_event ON messages(event_id);
CREATE INDEX IF NOT EXISTS ix_messages_status ON messages(status);
"""


def connect(path=None):
    url = os.environ.get("DATABASE_URL") or ""
    if path is None and url.startswith("postgres"):
        return PgConn(url)
    path = path or (os.environ.get("DB_PATH") or "data/basil.db")
    if path != ":memory:":
        os.makedirs(os.path.dirname(os.path.abspath(path)), exist_ok=True)
    conn = sqlite3.connect(path, check_same_thread=False, isolation_level=None, timeout=30)
    conn.row_factory = sqlite3.Row
    conn.execute("PRAGMA foreign_keys = ON")
    if path != ":memory:":
        conn.execute("PRAGMA journal_mode = WAL")
    conn.executescript(SCHEMA)
    # Upgrade databases created before a column existed.
    for table, col, ddl in MIGRATIONS:
        if col not in {r[1] for r in conn.execute(f"PRAGMA table_info({table})")}:
            conn.execute(f"ALTER TABLE {table} ADD COLUMN {col} {ddl}")
    return conn


MIGRATIONS = [
    ("guests", "phone", "TEXT NOT NULL DEFAULT ''"),
    ("guests", "allowance", "INTEGER"),
    ("guests", "seated_size", "INTEGER NOT NULL DEFAULT 0"),
    ("guests", "email_flag", "TEXT"),
    ("events", "plus_ones_allowed", "INTEGER NOT NULL DEFAULT 1"),
    ("events", "is_demo", "INTEGER NOT NULL DEFAULT 0"),
]


# ---------------------------------------------------------------- Postgres
class Row(dict):
    """dict row that also allows row[0], like sqlite3.Row."""
    def __getitem__(self, k):
        return list(self.values())[k] if isinstance(k, int) else dict.__getitem__(self, k)


class PgCursor:
    def __init__(self, cur, returning):
        self.cur, self.rowcount, self.lastrowid = cur, cur.rowcount, None
        if returning:
            r = cur.fetchone() if cur.rowcount > 0 else None
            self.lastrowid = r["id"] if r else None

    def _row(self, r):
        return None if r is None else Row({k: int(v) if isinstance(v, Decimal) else v for k, v in r.items()})

    def fetchone(self):
        return self._row(self.cur.fetchone()) if self.cur.description else None

    def fetchall(self):
        return [self._row(r) for r in self.cur.fetchall()] if self.cur.description else []

    def __iter__(self):
        return iter(self.fetchall())


def to_pg(sql):
    """Translate the SQLite dialect this app uses into Postgres."""
    sql = sql.replace("%", "%%").replace("?", "%s").replace("BEGIN IMMEDIATE", "BEGIN")
    if "INSERT OR IGNORE" in sql:
        sql = sql.replace("INSERT OR IGNORE", "INSERT") + " ON CONFLICT DO NOTHING"
    return sql


class PgConn:
    def __init__(self, url):
        import psycopg
        from psycopg.rows import dict_row
        # prepare_threshold=None: Neon's pooled endpoint (PgBouncer) can't keep prepared statements
        self.url, self.in_tx = url, False
        self._connect = lambda: psycopg.connect(url, autocommit=True, row_factory=dict_row, prepare_threshold=None)
        self._lost = psycopg.OperationalError
        self.c = self._connect()
        alters = "".join(f"ALTER TABLE {t} ADD COLUMN IF NOT EXISTS {c} {d};\n" for t, c, d in MIGRATIONS)
        # One transaction under a lock: cold starts arrive together and racing CREATE TABLEs collide.
        self.c.execute("BEGIN; SELECT pg_advisory_xact_lock(726201);\n"
                       + SCHEMA.replace("INTEGER PRIMARY KEY", "SERIAL PRIMARY KEY") + alters + "COMMIT;")

    def execute(self, sql, params=()):
        returning = sql.lstrip().upper().startswith("INSERT") and "RETURNING" not in sql.upper()
        q = to_pg(sql) + (" RETURNING id" if returning else "")
        head = sql.lstrip()[:8].upper()
        try:
            cur = self.c.execute(q, params or None)
        except self._lost:
            # Neon closes idle connections. Reconnect and retry once, but never mid-transaction:
            # its earlier statements are gone, so the caller must see the error and roll back.
            if self.in_tx:
                self.in_tx = False
                self.c = self._connect()
                raise
            self.c = self._connect()
            cur = self.c.execute(q, params or None)
        if head.startswith("BEGIN"):
            self.in_tx = True
        elif head.startswith(("COMMIT", "ROLLBACK")):
            self.in_tx = False
        return PgCursor(cur, returning)

    def executemany(self, sql, seq):
        with self.c.cursor() as cur:
            cur.executemany(to_pg(sql), list(seq))

    def close(self):
        self.c.close()
