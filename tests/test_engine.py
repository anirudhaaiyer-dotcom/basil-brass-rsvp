import json
import os
import tempfile
import threading

import pytest

from app import db, engine
from app.excel import parse_workbook
from app.interpret import rules_interpret
from app.mailer import MockMailer
from tests.conftest import T0, G, World, make_xlsx


def statuses(w):
    return {g["guest_code"]: g["status"] for g in engine.guests_of(w.conn, w.eid)}


# ---------------------------------------------------------------- invitations
def test_initial_invitation_sent_once_with_event_id_subject():
    w = World([G(1), G(2)]).start()
    invites = w.sent("INVITE")
    assert len(invites) == 2
    assert all(m["subject"] == "[EV-01] Invitation to Client Dinner" for m in invites)
    assert all(m["status"] == "SIMULATED" for m in invites)  # mock mode never claims SENT
    body = invites[0]["body"]
    assert "attending" in body and "bringing anyone" in body and "dietary" in body
    with pytest.raises(engine.RuleError):
        engine.activate(w.conn, w.eid, w.mailer, w.now)
    w.tick(1)
    w.tick(2)
    assert len(w.sent("INVITE")) == 2 and len(w.mailer.sent) == 2


def test_every_subject_starts_with_event_id_and_nothing_goes_to_a_caterer():
    w = World([G(1, "Yes"), G(2), G(3)], capacity=1).start()
    w.reply("G002", "Yes, I'll be there", 1)
    w.reply("G003", "Maybe", 2)
    w.tick(60)
    sent = w.sent()
    assert sent and all(m["subject"].startswith("[EV-01]") for m in sent)
    allowed = {"host@example.com", "g001@example.com", "g002@example.com", "g003@example.com"}
    assert {m["to_addr"] for m in sent} <= allowed


# ---------------------------------------------------------------- replies
def test_guest_accepts():
    w = World([G(1)]).start()
    assert "Attending, party of 1" in w.reply("G001", "Yes, I'll be attending.", 5)
    assert w.guest("G001")["status"] == "ATTENDING"


def test_guest_declines_and_is_never_emailed_again():
    w = World([G(1)]).start()
    w.reply("G001", "Sorry, I cannot attend.", 1)
    for m in range(2, 60, 5):
        w.tick(m)
    assert w.guest("G001")["status"] == "DECLINED"
    assert [m["kind"] for m in w.sent(to="g001@example.com")] == ["INVITE"]


def test_plus_ones_one_and_many():
    w = World([G(1), G(2)]).start()
    w.reply("G001", "I'll bring my wife.", 1)
    w.reply("G002", "Yes, we are four of us coming", 2)
    assert w.guest("G001")["party_size"] == 2
    assert w.guest("G002")["party_size"] == 4


def test_dietary_extracted():
    w = World([G(1)]).start()
    w.reply("G001", "Yes, I'm vegetarian and no dairy please", 1)
    labels = {d["label"] for d in json.loads(w.guest("G001")["dietary_json"])}
    assert labels == {"Vegetarian", "Dairy-free"}


def test_maybe_gets_exactly_one_clarification_then_unclear():
    w = World([G(1)]).start()
    assert "clarification email sent" in w.reply("G001", "Maybe, I'll confirm.", 1)
    clar = w.sent("CLARIFY")
    assert len(clar) == 1 and clar[0]["subject"] == "[EV-01] Please confirm your attendance"
    assert "Could you please confirm whether you will be attending" in clar[0]["body"]
    assert w.guest("G001")["status"] == "CLARIFICATION_PENDING"
    assert "counted as not attending" in w.reply("G001", "Still not sure, sorry", 10)
    assert len(w.sent("CLARIFY")) == 1
    assert w.guest("G001")["status"] == "UNCLEAR"
    w.tick(60)
    assert "G001 | UNCLEAR | 0" in w.event()["final_report"]


def test_clear_answer_after_clarification_counts():
    w = World([G(1)]).start()
    w.reply("G001", "Not sure yet", 1)
    w.reply("G001", "Yes, I'll be there with my husband", 5)
    assert w.guest("G001")["status"] == "ATTENDING" and w.guest("G001")["party_size"] == 2


def test_clarification_pending_at_deadline_counts_as_not_attending():
    w = World([G(1)]).start()
    w.reply("G001", "possibly", 1)
    w.tick(46)
    assert w.guest("G001")["status"] == "UNCLEAR"


def test_contradictory_reply_gets_clarification():
    w = World([G(1)]).start()
    w.reply("G001", "Yes I'll come but I can't attend", 1)
    assert w.guest("G001")["status"] == "CLARIFICATION_PENDING"


def test_do_not_contact_suppresses_everything():
    w = World([G(1)], capacity=1).start()
    w.reply("G001", "Please don't email me again.", 1)
    g = w.guest("G001")
    assert g["do_not_contact"] == 1 and g["status"] == "UNCLEAR"  # no clarification to someone who opted out
    for m in range(2, 60, 3):
        w.tick(m)
    assert [m["kind"] for m in w.sent(to="g001@example.com")] == ["INVITE"]


def test_correction_latest_clear_answer_wins_but_reply_order_is_kept():
    w = World([G(1)]).start()
    w.reply("G001", "Yes, I'll be there", 1)
    w.reply("G001", "Sorry, I can't make it after all", 5)
    assert w.guest("G001")["status"] == "DECLINED"
    w.reply("G001", "Good news, yes I'll come after all, with my wife", 9)
    g = w.guest("G001")
    assert g["status"] == "ATTENDING" and g["party_size"] == 2 and g["first_reply_at"] == engine.iso(T0.replace(minute=1))


def test_unclear_followup_keeps_earlier_clear_answer():
    w = World([G(1)]).start()
    w.reply("G001", "Yes I'll be there", 1)
    w.reply("G001", "Thanks!", 2)
    assert w.guest("G001")["status"] == "ATTENDING" and not w.sent("CLARIFY")


# ---------------------------------------------------------------- reminders
def test_reminders_follow_gap_and_stop_at_two():
    w = World([G(1)], gap=15, window=60).start()
    w.tick(14)
    assert not w.sent("REMINDER")
    w.tick(15)
    assert len(w.sent("REMINDER")) == 1
    w.tick(16)
    assert len(w.sent("REMINDER", to="g001@example.com")) == 1
    w.tick(30)
    assert len(w.sent("REMINDER", to="g001@example.com")) == 2
    w.tick(45)
    w.tick(59)
    rem = w.sent("REMINDER")
    assert len(rem) == 2 and all(m["subject"].startswith("[EV-01] Reminder") for m in rem)
    assert "final reminder" in rem[1]["body"]


def test_no_reminder_after_reply_decline_or_dnc():
    w = World([G(1), G(2), G(3), G(4)], gap=10, window=60).start()
    w.reply("G001", "Yes I'll be there", 1)
    w.reply("G002", "Sorry, I cannot attend", 1)
    w.reply("G003", "Stop emailing me", 1)
    w.tick(10)
    w.tick(20)
    assert {m["to_addr"] for m in w.sent("REMINDER")} == {"g004@example.com"}


def test_reminders_stop_when_window_closes():
    w = World([G(1)], gap=40, window=45).start()
    w.tick(46)  # first reminder would be due at 40 but the window has closed
    assert not w.sent("REMINDER")


def test_downtime_does_not_burst_two_reminders():
    w = World([G(1)], gap=10, window=60).start()
    w.tick(35)  # server was down through both due times
    assert len(w.sent("REMINDER")) == 1
    w.tick(40)
    assert len(w.sent("REMINDER")) == 1
    w.tick(45)
    assert len(w.sent("REMINDER")) == 2


# ---------------------------------------------------------------- capacity
def test_vip_priority_and_reply_order_and_waitlist():
    w = World([G(1), G(2), G(3), G(4, "Yes")], capacity=4).start()
    w.reply("G001", "Yes, with my wife", 1)   # 2 seats, first non-VIP
    w.reply("G002", "Yes", 2)                # 1 seat
    w.reply("G003", "Yes, bringing my husband", 3)  # 2 seats -> doesn't fit
    w.reply("G004", "Yes I'll be there", 30)  # VIP replied last but goes first
    w.tick(45)
    s = statuses(w)
    assert s == {"G001": "CONFIRMED", "G002": "CONFIRMED", "G003": "WAITLISTED", "G004": "CONFIRMED"}
    wl = w.sent("WAITLIST")
    assert len(wl) == 1 and wl[0]["to_addr"] == "g003@example.com" and "NOT confirmed" in wl[0]["body"]
    assert "G003 | WAITLISTED | 0" in w.event()["final_report"]


def test_allowed_party_not_split_and_smaller_later_party_may_fit():
    w = World([G(1), G(2), G(3)], capacity=3).start()
    w.reply("G001", "Yes", 1)
    w.reply("G002", "Yes, with my wife", 2)   # allowed party of 2; seats left: 2 -> fits
    w.reply("G003", "Yes with my wife", 3)    # needs 2, only 0 left -> waitlisted whole
    w.tick(45)
    assert statuses(w) == {"G001": "CONFIRMED", "G002": "CONFIRMED", "G003": "WAITLISTED"}


def test_extras_beyond_allowance_never_take_an_invited_guests_seat():
    w = World([G(1), G(2), G(3)], capacity=4).start()   # default allowance: +1
    w.reply("G001", "Yes, we are four", 1)    # asks for 4: allowed 2, 2 extras
    w.reply("G002", "Yes", 2)
    w.reply("G003", "Yes", 3)
    w.tick(45)
    assert statuses(w) == {"G001": "CONFIRMED", "G002": "CONFIRMED", "G003": "CONFIRMED"}
    assert w.guest("G001")["seated_size"] == 2   # the two later invitees kept their seats
    part = w.sent("PARTIAL")
    assert len(part) == 1 and part[0]["to_addr"] == "g001@example.com" and "other 2 guests" in part[0]["body"]
    rep = w.event()["final_report"]
    assert "G001 | ATTENDING | 2" in rep and "Extra guests beyond allowances not seated: 2 (G001)" in rep


def test_extras_fill_seats_left_over_and_allowance_can_be_raised():
    w = World([G(1), G(2)], capacity=6).start()
    w.conn.execute("UPDATE guests SET allowance=0 WHERE guest_code='G002'")   # G002 invited alone
    w.reply("G001", "Yes, we are four", 1)
    w.reply("G002", "Yes, with my wife", 2)
    w.tick(45)
    # tier 1: G001 x2, G002 x1 (3 seats); tier 2 extras: G001 +2, G002 +1 -> 6
    assert w.guest("G001")["seated_size"] == 4 and w.guest("G002")["seated_size"] == 2


def test_invitation_states_the_allowance():
    w = World([G(1)]).start()
    assert "You are welcome to bring up to 1 guest." in w.sent("INVITE")[0]["body"]


def test_capacity_never_exceeded():
    guests = [G(i, "Yes" if i % 7 == 0 else "No") for i in range(1, 41)]
    w = World(guests, capacity=25).start()
    for i in range(1, 41):
        w.reply(f"G{i:03d}", ["Yes", "Yes, with my wife", "Yes, we are three"][i % 3], i % 40)
    w.tick(45)
    seated = [g for g in engine.guests_of(w.conn, w.eid) if g["status"] == "CONFIRMED"]
    assert sum(g["seated_size"] for g in seated) <= 25
    assert all(g["status"] == "CONFIRMED" for g in engine.guests_of(w.conn, w.eid) if g["vip"] and g["party_size"] <= 3)


def test_vip_allowed_party_too_big_is_waitlisted_whole():
    w = World([G(1, "Yes")], capacity=1).start()
    w.reply("G001", "Yes, with my wife", 1)   # allowed party of 2, one seat
    w.tick(45)
    assert w.guest("G001")["status"] == "WAITLISTED"


def test_concurrent_replies_competing_for_last_seat():
    """Seats are allocated once, at close, from persisted reply times, so arrival races can't overbook."""
    path = os.path.join(tempfile.mkdtemp(), "race.db")
    conn = db.connect(path)
    parsed = parse_workbook(make_xlsx([G(1), G(2), G(3)], ["EV-01", "D", 1, "host@example.com", 15, 45]))
    eid = engine.create_draft(conn, parsed, "t.xlsx", T0)
    mailer = MockMailer()
    engine.activate(conn, eid, mailer, T0)

    def reply(code, minute):
        c = db.connect(path)
        engine.ingest_reply(c, rules_interpret, mailer, message_id=f"<{code}@t>", from_addr=f"{code.lower()}@example.com",
                            subject="Re: [EV-01] x", body="Yes I'll be there", now=T0.replace(minute=minute))
    ts = [threading.Thread(target=reply, args=(f"G00{i}", 10 - i)) for i in (1, 2, 3)]
    [t.start() for t in ts]
    [t.join() for t in ts]
    engine.tick(conn, mailer, rules_interpret, T0.replace(minute=50))
    s = {g["guest_code"]: g["status"] for g in engine.guests_of(conn, eid)}
    assert s == {"G001": "WAITLISTED", "G002": "WAITLISTED", "G003": "CONFIRMED"}  # G003 replied first (minute 7)


# ---------------------------------------------------------------- close, escalation, report
def test_vip_no_reply_escalated_and_not_counted():
    w = World([G(1), G(4, "Yes")], capacity=10).start()
    w.reply("G001", "Yes with my wife", 1)
    w.tick(45)
    esc = w.sent("ESCALATION")
    assert len(esc) == 1
    assert esc[0]["subject"] == "[EV-01] ESCALATION [G004]" and esc[0]["to_addr"] == "host@example.com"
    assert "G004" in esc[0]["body"] and "Guest 4" in esc[0]["body"] and "not responded" in esc[0]["body"]
    assert w.guest("G004")["status"] == "NO_REPLY"
    assert "Total headcount (guests + plus-ones): 2" in w.event()["final_report"]


def test_final_report_format_and_counts():
    w = World([G(1), G(2), G(3), G(4)], capacity=3).start()
    w.reply("G001", "Yes, coming with my wife. I'm vegetarian.", 1)
    w.reply("G002", "Sorry, I cannot attend", 2)
    w.reply("G003", "Yes, we are three", 3)
    w.tick(44)
    assert w.event()["status"] == "ACTIVE" and not w.sent("FINAL_REPORT")
    w.tick(45)
    rep = w.sent("FINAL_REPORT")
    assert len(rep) == 1 and rep[0]["subject"] == "[EV-01] Final headcount" and rep[0]["to_addr"] == "host@example.com"
    body = rep[0]["body"]
    assert body.splitlines()[:4] == ["G001 | ATTENDING | 2", "G002 | DECLINED | 0", "G003 | WAITLISTED | 0", "G004 | NO_REPLY | 0"]
    for line in ["Total headcount (guests + plus-ones): 2", "Attending guests: 1", "Additional attendees (plus-ones): 1",
                 "Declined: 1", "Waitlisted: 1 (3 seats requested)", "No reply: 1", "  Vegetarian: 1",
                 "The caterer has not been contacted."]:
        assert line in body
    w.tick(50)
    w.tick(60)
    assert len(w.sent("FINAL_REPORT")) == 1


def test_dietary_counts_only_confirmed_attendees():
    w = World([G(1), G(2)], capacity=1).start()
    w.reply("G001", "Yes, vegan", 1)
    w.reply("G002", "Yes, I'm vegetarian", 2)  # waitlisted
    w.tick(45)
    body = w.event()["final_report"]
    assert "  Vegan: 1" in body and "Vegetarian" not in body


def test_late_reply_recorded_but_not_applied():
    w = World([G(1)]).start()
    w.tick(45)
    out = w.reply("G001", "Yes I'll be there", 50)
    assert "after the RSVP window closed" in out
    assert w.guest("G001")["status"] == "NO_REPLY"


def test_close_now_by_host():
    w = World([G(1)]).start()
    engine.close_now(w.conn, w.eid, w.mailer, w.at(5).now)
    assert w.event()["status"] == "CLOSED" and len(w.sent("FINAL_REPORT")) == 1


# ---------------------------------------------------------------- matching & idempotency
def test_duplicate_inbound_message_processed_once():
    w = World([G(1)]).start()
    w.reply("G001", "Maybe", 1, message_id="<same@x>")
    assert w.reply("G001", "Maybe", 2, message_id="<same@x>") == "duplicate"
    assert len(w.sent("CLARIFY")) == 1


def test_unrelated_sender_or_event_cannot_change_records():
    w = World([G(1)]).start()
    out = w.reply("G001", "Sorry I can't attend", 1, sender="stranger@example.com")
    assert "not a guest" in out
    out = w.reply("G001", "Sorry I can't attend", 2, subject="Lunch on Friday?")
    assert "No matching event" in out
    assert w.guest("G001")["status"] == "INVITED"


def test_reply_matched_by_thread_without_tag():
    w = World([G(1)]).start()
    invite = w.sent("INVITE")[0]
    g = w.guest("G001")
    engine.ingest_reply(w.conn, rules_interpret, w.mailer, message_id="<t@x>", from_addr=f"Guest <{g['email']}>",
                        subject="Re: invitation", body="Yes I'll be there", in_reply_to=invite["provider_message_id"], now=w.now)
    assert w.guest("G001")["status"] == "ATTENDING"


def test_duplicate_tick_and_finalize_are_harmless():
    w = World([G(1, "Yes")]).start()
    w.tick(45)
    assert engine.finalize(w.conn, w.eid, w.mailer, w.now) is False
    w.tick(45)
    assert len(w.sent("ESCALATION")) == 1 and len(w.sent("FINAL_REPORT")) == 1


def test_provider_outage_retries_without_duplicates():
    w = World([G(1), G(2)])
    w.mailer.fail = True
    w.start()
    assert {m["status"] for m in w.sent("INVITE")} == {"FAILED"}
    w.mailer.fail = False
    w.tick(1)  # backoff not elapsed yet
    assert {m["status"] for m in w.sent("INVITE")} == {"FAILED"}
    w.tick(3)
    assert {m["status"] for m in w.sent("INVITE")} == {"SIMULATED"}
    w.tick(10)
    assert len(w.mailer.sent) == 2


def test_server_restart_during_window_resumes_from_database():
    path = os.path.join(tempfile.mkdtemp(), "restart.db")
    conn = db.connect(path)
    parsed = parse_workbook(make_xlsx([G(1), G(2, "Yes")], ["EV-01", "D", 5, "host@example.com", 15, 45]))
    eid = engine.create_draft(conn, parsed, "t.xlsx", T0)
    engine.activate(conn, eid, MockMailer(), T0)
    conn.close()  # "crash"
    conn2, mailer2 = db.connect(path), MockMailer()
    engine.tick(conn2, mailer2, rules_interpret, T0.replace(minute=15))
    engine.tick(conn2, mailer2, rules_interpret, T0.replace(minute=46))
    kinds = sorted(m["subject"].split("] ")[1].split(" ")[0] for m in mailer2.sent)
    assert [m["subject"] for m in mailer2.sent if "ESCALATION" in m["subject"]] == ["[EV-01] ESCALATION [G002]"]
    assert sum("Reminder" in m["subject"] for m in mailer2.sent) == 2 and "Final" in kinds
    assert not any("Invitation" in m["subject"] for m in mailer2.sent)  # invites were not resent


def test_invalid_transition_rejected():
    w = World([G(1)]).start()
    with pytest.raises(engine.RuleError):
        engine.set_status(w.conn, w.guest("G001"), "CONFIRMED", w.now, "skip ahead")


def test_reupload_replaces_draft_but_not_active_event():
    w = World([G(1)])
    parsed = parse_workbook(make_xlsx([G(1), G(2)], ["EV-01", "D", 5, "host@example.com", 15, 45]))
    eid2 = engine.create_draft(w.conn, parsed, "fixed.xlsx", w.now)
    assert len(engine.guests_of(w.conn, eid2)) == 2
    engine.activate(w.conn, eid2, w.mailer, w.now)
    with pytest.raises(engine.RuleError):
        engine.create_draft(w.conn, parsed, "again.xlsx", w.now)
    # test mode: the earlier run steps aside so the same template can be tried again
    eid3 = engine.create_draft(w.conn, parsed, "again.xlsx", w.now, reuse_code=True)
    eid4 = engine.create_draft(w.conn, parsed, "third.xlsx", w.now, reuse_code=True)  # eid3 is a draft: replaced
    engine.activate(w.conn, eid4, w.mailer, w.now)
    eid5 = engine.create_draft(w.conn, parsed, "fourth.xlsx", w.now, reuse_code=True)
    codes = sorted(r["event_code"] for r in w.conn.execute("SELECT event_code FROM events"))
    assert codes == ["EV-01", "EV-01-run1", "EV-01-run2"]
    # live mode: a running event blocks the ID, a closed one steps aside
    engine.activate(w.conn, eid5, w.mailer, w.now)
    with pytest.raises(engine.RuleError):
        engine.create_draft(w.conn, parsed, "live.xlsx", w.now)
    w.conn.execute("UPDATE events SET status='CLOSED' WHERE event_code='EV-01'")
    engine.create_draft(w.conn, parsed, "live.xlsx", w.now)
    assert w.conn.execute("SELECT COUNT(*) FROM events WHERE event_code='EV-01-run3'").fetchone()[0] == 1


def test_resend_mailer_payload(monkeypatch):
    from app import mailer as M
    monkeypatch.setenv("RESEND_API_KEY", "re_test")
    monkeypatch.setenv("MAIL_FROM", "RSVP <rsvp@example.com>")
    monkeypatch.delenv("IMAP_HOST", raising=False)
    seen = {}

    class R:
        def __enter__(self): return self
        def __exit__(self, *a): pass
        def read(self): return b'{"id":"1"}'

    def fake(req, timeout):
        seen.update(url=req.full_url, auth=req.get_header("Authorization"), body=json.loads(req.data))
        return R()
    monkeypatch.setattr(M.urllib.request, "urlopen", fake)
    monkeypatch.setenv("EMAIL_MODE", "resend")
    m = M.get_mailer()
    m.send("g@example.com", "[EV-01] Hi", "Body", "<id@x>", in_reply_to="<p@x>")
    assert seen["url"] == "https://api.resend.com/emails" and seen["auth"] == "Bearer re_test"
    assert seen["body"]["to"] == ["g@example.com"] and seen["body"]["subject"] == "[EV-01] Hi"
    assert seen["body"]["headers"]["In-Reply-To"] == "<p@x>" and m.live and m.fetch() == []


def test_followups_and_nudge_rules():
    w = World([G(1), G(2, "Yes"), G(3), G(4)], capacity=2, gap=15, window=45).start()
    w.reply("G003", "Maybe", 1)
    w.reply("G004", "Yes, we are three", 2)  # asks for more than the +1 allowed
    reasons = {f["guest_code"]: f["reason"] for f in engine.followups(w.conn, w.now)}
    assert reasons == {"G001": "waiting", "G002": "vip_silent", "G003": "clarifying", "G004": "extras"}
    g1 = w.guest("G001")
    assert engine.next_reminder_at(w.event(), g1) == engine.iso(T0.replace(minute=15))
    assert engine.nudge(w.conn, w.eid, [g1["id"], w.guest("G003")["id"]], w.mailer, w.at(5).now) == ["G001"]
    # reminder 2 keeps its slot on the schedule (minute 30); nothing extra goes out at 15
    assert engine.next_reminder_at(w.event(), w.guest("G001")) == engine.iso(T0.replace(minute=30))
    w.tick(16)
    assert len(w.sent("REMINDER", to="g001@example.com")) == 1
    w.tick(30)
    assert len(w.sent("REMINDER", to="g001@example.com")) == 2


def test_processed_reply_is_linked_to_event_and_guest():
    w = World([G(1)]).start()
    w.reply("G001", "Yes, I'll be there", 1)
    m = w.conn.execute("SELECT event_id, guest_id, status FROM messages WHERE direction='IN'").fetchone()
    assert (m["event_id"], m["guest_id"], m["status"]) == (w.eid, w.guest("G001")["id"], "PROCESSED")


def test_inbox_marks_only_rsvp_replies_as_read():
    w = World([G(1)]).start()
    acked = []
    w.mailer.ack = acked.append
    w.mailer.inbox = [
        {"message_id": "<a@x>", "from_addr": "g001@example.com", "subject": "Re: [EV-01] Invitation", "body": "Yes I'll be there", "ref": "1"},
        {"message_id": "<b@x>", "from_addr": "boss@example.com", "subject": "Lunch?", "body": "Free on Friday?", "ref": "2"},
    ]
    w.tick(1)
    assert acked == ["1"] and w.guest("G001")["status"] == "ATTENDING"
    w.mailer.inbox = [{"message_id": "<b@x>", "from_addr": "boss@example.com", "subject": "Lunch?", "body": "Free on Friday?", "ref": "2"}]
    w.tick(2)  # the unrelated email is seen again, recognised as a duplicate, and still left unread
    assert acked == ["1"]


def test_inbox_outage_does_not_block_reminders_or_close():
    w = World([G(1, "Yes")], gap=15, window=45).start()

    def down():
        raise ConnectionError("imap down")
    w.mailer.fetch = down
    with pytest.raises(RuntimeError, match="Could not read the inbox"):
        w.tick(15)
    assert len(w.sent("REMINDER")) == 1
    with pytest.raises(RuntimeError):
        w.tick(45)
    assert w.event()["status"] == "CLOSED" and len(w.sent("FINAL_REPORT")) == 1 and len(w.sent("ESCALATION")) == 1



def PG(n, vip="No", phone="98765 4321" ):
    return [f"G{n:03d}", f"Guest {n}", f"g{n:03d}@example.com", vip, phone + str(n % 10)]


def _world_with_phones(guests, **kw):
    from openpyxl import Workbook
    import io
    wb = Workbook(); wb.remove(wb.active)
    ws = wb.create_sheet("Guests"); ws.append(["guest_id", "name", "email", "vip", "phone"]); [ws.append(g) for g in guests]
    ev = wb.create_sheet("Event"); ev.append(["event_id", "event_name", "venue_capacity", "host_email", "reminder_gap_minutes", "rsvp_window_minutes"])
    ev.append(["EV-01", "Client Dinner", kw.get("capacity", 10), "host@example.com", 15, 45])
    b = io.BytesIO(); wb.save(b)
    w = World.__new__(World)
    w.conn, w.mailer, w.now, w.n = db.connect(":memory:"), MockMailer(), T0, 0
    parsed = parse_workbook(b.getvalue())
    assert parsed["errors"] == [], parsed["errors"]
    w.eid = engine.create_draft(w.conn, parsed, "t.xlsx", w.now)
    return w.start()


def test_whatsapp_reminder_counts_as_one_of_two_and_respects_rules():
    w = _world_with_phones([PG(1), PG(2), PG(3)])
    g1, g2, g3 = (w.guest(c)["id"] for c in ("G001", "G002", "G003"))
    w.reply("G002", "Sorry, I cannot attend", 1)
    w.reply("G003", "Please stop emailing me", 1)
    assert engine.nudge(w.conn, w.eid, [g1, g2, g3], w.mailer, w.at(2).now, channel="whatsapp") == ["G001"]
    wa = w.sent("WHATSAPP")
    assert len(wa) == 1 and wa[0]["to_addr"] == "+919876543211" and wa[0]["subject"] == "[EV-01] WhatsApp reminder 1"
    assert w.mailer.whatsapp.sent and "Client Dinner" in json.loads(w.mailer.whatsapp.sent[0]["body"])["text"]
    assert w.guest("G001")["reminders_sent"] == 1
    w.tick(30)  # the scheduler sends the second (and last) reminder by email
    w.tick(44)
    assert w.guest("G001")["reminders_sent"] == 2 and len(w.sent("REMINDER", to="g001@example.com")) == 1


def test_whatsapp_needs_setup_in_live_mode():
    w = _world_with_phones([PG(1)])
    w.mailer.whatsapp = None
    with pytest.raises(engine.RuleError, match="not set up"):
        engine.nudge(w.conn, w.eid, [w.guest("G001")["id"]], w.mailer, w.now, channel="whatsapp")


def test_contact_attempts_are_logged_and_dnc_is_refused():
    w = _world_with_phones([PG(1, "Yes"), PG(2)])
    g1 = w.guest("G001")["id"]
    engine.record_contact(w.conn, w.eid, g1, "call", w.at(3).now)
    engine.record_contact(w.conn, w.eid, g1, "whatsapp", w.at(4).now)
    f = next(x for x in engine.followups(w.conn, w.now) if x["guest_code"] == "G001")
    assert f["phone"] == "+919876543211" and f["contact"]["count"] == 2 and f["contact"]["last_channel"] == "whatsapp"
    w.reply("G002", "Don't email me again", 5)
    with pytest.raises(engine.RuleError, match="asked not to be contacted"):
        engine.record_contact(w.conn, w.eid, w.guest("G002")["id"], "call", w.now)


def test_vip_escalation_and_report_include_phone():
    w = _world_with_phones([PG(1, "Yes")])
    w.tick(45)
    esc = w.sent("ESCALATION")[0]
    assert "Phone: +919876543211" in esc["body"] and "Email: g001@example.com" in esc["body"]
    assert "G001 Guest 1 (+919876543211)" in w.event()["final_report"]


def test_old_database_gets_phone_column(tmp_path):
    import sqlite3
    path = str(tmp_path / "old.db")
    c = sqlite3.connect(path)
    c.execute("CREATE TABLE guests (id INTEGER PRIMARY KEY, event_id INTEGER, guest_code TEXT, name TEXT, email TEXT, vip INTEGER)")
    c.commit(); c.close()
    conn = db.connect(path)
    assert "phone" in {r[1] for r in conn.execute("PRAGMA table_info(guests)")}


def test_flush_stops_at_time_budget_and_recovers_stuck_sends(monkeypatch):
    """Serverless: a request must finish; the rest goes next tick. A send killed mid-way is retried later."""
    w = World([G(i) for i in range(1, 6)])
    monkeypatch.setenv("FLUSH_BUDGET_SECONDS", "0")   # time is up after the first email
    engine.activate(w.conn, w.eid, w.mailer, w.now)
    statuses = [m["status"] for m in w.sent("INVITE")]
    assert statuses.count("SIMULATED") == 1 and statuses.count("PENDING") == 4
    monkeypatch.delenv("FLUSH_BUDGET_SECONDS")
    w.tick(1)
    assert all(m["status"] == "SIMULATED" for m in w.sent("INVITE"))
    # a worker died after claiming a row
    w.conn.execute("UPDATE messages SET status='SENDING', next_attempt_at=? WHERE id=?",
                   (engine.iso(w.now), w.sent("INVITE")[0]["id"]))
    w.tick(5)
    assert w.sent("INVITE")[0]["status"] == "SENDING"      # too soon: it may still be sending
    w.tick(12)
    assert w.sent("INVITE")[0]["status"] == "SIMULATED"    # retried after 10 minutes


def test_smtp_mailer_reuses_one_connection(monkeypatch):
    from app import mailer as M
    for k, v in {"SMTP_HOST": "smtp.test", "SMTP_USER": "u", "SMTP_PASSWORD": "p", "SMTP_FROM": "u@test",
                 "IMAP_HOST": "imap.test"}.items():
        monkeypatch.setenv(k, v)
    logins = []

    class FakeSMTP:
        def __init__(self, *a, **k): self.sent = 0
        def starttls(self): pass
        def login(self, u, p): logins.append(u)
        def noop(self): return (250, b"ok")
        def send_message(self, msg): self.sent += 1

    monkeypatch.setattr(M.smtplib, "SMTP", FakeSMTP)
    m = M.SmtpMailer()
    for i in range(3):
        m.send("g@test", "[EV-01] Hi", "body", f"<{i}@test>")
    assert logins == ["u"] and m._s.sent == 3


def test_every_reply_gets_an_answer_except_decline_and_opt_out():
    """Professor's report: guests who replied heard nothing back."""
    w = World([G(1), G(2), G(3), G(4), G(5)], window=30).start()
    w.reply("G001", "Yes, coming with my wife. She is vegetarian.", minutes=1)
    conf = w.sent("CONFIRM", to="g001@example.com")
    assert len(conf) == 1 and conf[0]["subject"].startswith("[EV-01]")
    assert "2 seats requested" in conf[0]["body"] and "Vegetarian" in conf[0]["body"]
    w.reply("G001", "Actually it will be just me.", minutes=2)          # a changed answer is confirmed again
    assert len(w.sent("CONFIRM", to="g001@example.com")) == 2
    w.reply("G002", "Sorry, can't make it.", minutes=3)                   # brief: a decliner is never emailed again
    w.reply("G003", "Please stop emailing me, not coming.", minutes=3)    # nor anyone who asks to be left alone
    assert w.sent(to="g002@example.com")[-1]["kind"] != "CONFIRM"
    assert [m["kind"] for m in w.sent(to="g003@example.com")] == ["INVITE"]
    w.reply("G004", "maybe", minutes=4)
    w.reply("G004", "not sure yet", minutes=5)                            # still unclear: counted out, and told
    assert [m["kind"] for m in w.sent(to="g004@example.com")] == ["INVITE", "CLARIFY", "NOTED"]
    w.tick(31)                                                            # window closes
    out = w.reply("G005", "Yes I'll come!", minutes=40)                   # late: guest told, host gets the message
    assert "forwarded to the host" in out
    assert [m["kind"] for m in w.sent(to="g005@example.com")][-1] == "LATE"
    fwd = w.sent("LATE_REPLY", to="host@example.com")
    assert len(fwd) == 1 and "Yes I'll come!" in fwd[0]["body"] and fwd[0]["subject"].startswith("[EV-01]")
    assert w.guest("G005")["status"] == "NO_REPLY"                        # final report unchanged
