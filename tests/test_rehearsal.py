"""The rehearsal checker must pass on correct behaviour and must catch broken behaviour."""
import pytest

from app import engine
from app.excel import parse_workbook
from app.rehearsal import rehearse
from tests.conftest import G, make_xlsx


def parsed(n=40, cap=20, vip_every=5, window=45):
    guests = [G(i, "Yes" if i % vip_every == 0 else "No") for i in range(1, n + 1)]
    p = parse_workbook(make_xlsx(guests, ["EV-01", "Dinner", cap, "host@example.com", 15, window]))
    assert p["errors"] == []
    return p


def failed(r):
    return {c["name"] for c in r["checks"] if not c["ok"]}


@pytest.mark.parametrize("seed", range(1, 6))
def test_correct_build_passes_every_check(seed):
    r = rehearse(parsed(), seed=seed)
    assert r["ok"], failed(r)
    assert len(r["checks"]) >= 20


def test_catches_overbooking(monkeypatch):
    def everyone(guests, cap, allowance=1):
        want = [g for g in guests if g["status"] in ("ATTENDING", "CONFIRMED", "WAITLISTED")]
        return {g["id"]: g["party_size"] for g in want}, [], {g["id"]: "seated" for g in want}
    monkeypatch.setattr(engine, "allocate", everyone)
    r = rehearse(parsed(cap=5), seed=1)
    assert "Venue capacity is never exceeded (plus-ones included)" in failed(r)


def test_catches_a_third_reminder(monkeypatch):
    monkeypatch.setattr(engine, "MAX_REMINDERS", 3)
    r = rehearse(parsed(window=60), seed=1)
    assert "No guest gets more than two reminders" in failed(r)


def test_catches_mail_to_the_caterer(monkeypatch):
    real = engine.finalize

    def leaky(conn, event_id, mailer, now):
        done = real(conn, event_id, mailer, now)
        if done:
            with engine.tx(conn):
                engine._queue(conn, event_id, None, "FINAL_REPORT", "leak", "caterer@example.com", "[EV-01] Final headcount", "x", now)
            engine.flush_outbox(conn, mailer, now)
        return done
    monkeypatch.setattr(engine, "finalize", leaky)
    r = rehearse(parsed(), seed=1)
    assert "Only guests and the host are emailed (never the caterer)" in failed(r)
