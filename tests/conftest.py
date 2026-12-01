import os

os.environ["ENV_FILE"] = ""  # never read a developer's real .env during tests

import io
from datetime import datetime, timedelta, timezone

import pytest
from openpyxl import Workbook

from app import db, engine
from app.excel import parse_workbook
from app.interpret import rules_interpret
from app.mailer import MockMailer

T0 = datetime(2026, 12, 1, 6, 0, tzinfo=timezone.utc)
TEMPLATE = os.path.join(os.path.dirname(__file__), "..", "samples", "BasilBrass_Input_Template.xlsx")


def make_xlsx(guests=None, event=None, sheets=("Guests", "Event"), guest_header=None, event_header=None):
    wb = Workbook()
    wb.remove(wb.active)
    if "Guests" in sheets:
        ws = wb.create_sheet("Guests")
        ws.append(guest_header or ["guest_id", "name", "email", "vip"])
        for g in guests if guests is not None else [["G001", "Neha Joshi", "neha.joshi@example.com", "Yes"]]:
            ws.append(g)
    if "Event" in sheets:
        ws = wb.create_sheet("Event")
        ws.append(event_header or ["event_id", "event_name", "venue_capacity", "host_email",
                                   "reminder_gap_minutes", "rsvp_window_minutes"])
        ws.append(event if event is not None else ["EV-01", "Annual Client Dinner", 60, "host@example.com", 15, 45])
    buf = io.BytesIO()
    wb.save(buf)
    return buf.getvalue()


class World:
    """An event with a fake clock and a mock mailer."""

    def __init__(self, guests, capacity=10, gap=15, window=45):
        self.conn = db.connect(":memory:")
        self.mailer = MockMailer()
        self.now = T0
        parsed = parse_workbook(make_xlsx(guests, ["EV-01", "Client Dinner", capacity, "host@example.com", gap, window]))
        assert parsed["errors"] == [], parsed["errors"]
        self.eid = engine.create_draft(self.conn, parsed, "t.xlsx", self.now)
        self.n = 0

    def start(self):
        engine.activate(self.conn, self.eid, self.mailer, self.now)
        return self

    def at(self, minutes):
        self.now = T0 + timedelta(minutes=minutes)
        return self

    def reply(self, code, body, minutes=None, message_id=None, sender=None, subject=None):
        if minutes is not None:
            self.at(minutes)
        g = self.guest(code)
        self.n += 1
        return engine.ingest_reply(self.conn, rules_interpret, self.mailer,
                                   message_id=message_id or f"<r{self.n}@test>", from_addr=sender or g["email"],
                                   subject=subject or "Re: [EV-01] Invitation to Client Dinner", body=body, now=self.now)

    def tick(self, minutes=None):
        if minutes is not None:
            self.at(minutes)
        engine.tick(self.conn, self.mailer, rules_interpret, self.now)

    def guest(self, code):
        return self.conn.execute("SELECT * FROM guests WHERE guest_code=?", (code,)).fetchone()

    def event(self):
        return engine.get_event(self.conn, self.eid)

    def sent(self, kind=None, to=None):
        q = "SELECT * FROM messages WHERE direction='OUT'" + (" AND kind=?" if kind else "")
        ms = self.conn.execute(q, (kind,) if kind else ()).fetchall()
        return [m for m in ms if to is None or m["to_addr"] == to]


def G(n, vip="No"):
    return [f"G{n:03d}", f"Guest {n}", f"g{n:03d}@example.com", vip]


@pytest.fixture
def world():
    return World
