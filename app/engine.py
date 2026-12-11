"""RSVP business rules. Deterministic; the LLM never decides seats or emails.

Every function takes `now` (aware UTC datetime) so the whole lifecycle can be tested
with a fake clock. The scheduler is stateless: each tick re-derives what is due from
the database, so restarts and duplicate ticks are safe (outbound emails also carry a
unique idempotency key).
"""
import json
import logging
import os
import re
import time
from contextlib import contextmanager
from datetime import datetime, timedelta, timezone

try:
    from zoneinfo import ZoneInfo
    IST = ZoneInfo("Asia/Kolkata")
except Exception:  # noqa: BLE001 - tzdata missing on some systems
    IST = timezone(timedelta(hours=5, minutes=30))

from . import interpret as nlp
from .mailer import new_message_id, parseaddr

log = logging.getLogger("basil.engine")

MAX_REMINDERS = 2
MAX_SEND_ATTEMPTS = 5
HARD_CAP_PLUS_ONES = 5   # no guest may bring more than this, whatever the sheet says

# Guest state machine. WAITLISTED / CONFIRMED / NO_REPLY are only set when the window closes.
TRANSITIONS = {
    "INVITED": {"ATTENDING", "DECLINED", "CLARIFICATION_PENDING", "UNCLEAR", "NO_REPLY"},
    "CLARIFICATION_PENDING": {"ATTENDING", "DECLINED", "UNCLEAR"},
    "UNCLEAR": {"ATTENDING", "DECLINED"},           # a clear answer after clarification still counts
    "ATTENDING": {"DECLINED", "CONFIRMED", "WAITLISTED"},
    "DECLINED": {"ATTENDING"},                      # guest changed their mind before the deadline
}
REPORT_STATUS = {"CONFIRMED": "ATTENDING", "WAITLISTED": "WAITLISTED", "DECLINED": "DECLINED",
                 "NO_REPLY": "NO_REPLY", "UNCLEAR": "UNCLEAR"}


class RuleError(Exception):
    pass


# ---------------------------------------------------------------- helpers
def utcnow():
    return datetime.now(timezone.utc)


def iso(dt):
    return dt.astimezone(timezone.utc).strftime("%Y-%m-%dT%H:%M:%S.%fZ")


def parse_iso(s):
    return datetime.strptime(s, "%Y-%m-%dT%H:%M:%S.%fZ").replace(tzinfo=timezone.utc) if s else None


def ist(s):
    return parse_iso(s).astimezone(IST).strftime("%d %b %Y, %I:%M %p IST")


@contextmanager
def tx(conn):
    conn.execute("BEGIN IMMEDIATE")
    try:
        yield
        conn.execute("COMMIT")
    except BaseException:
        conn.execute("ROLLBACK")
        raise


def audit(conn, event_id, guest_id, action, detail, now):
    conn.execute("INSERT INTO audit_log(event_id, guest_id, at, action, detail) VALUES (?,?,?,?,?)",
                 (event_id, guest_id, iso(now), action, detail))


def set_status(conn, guest, new, now, why):
    old = guest["status"]
    if new == old:
        return
    if new not in TRANSITIONS.get(old, set()):
        raise RuleError(f"invalid transition {old} -> {new} for {guest['guest_code']}")
    conn.execute("UPDATE guests SET status=? WHERE id=?", (new, guest["id"]))
    audit(conn, guest["event_id"], guest["id"], "status", f"{old} -> {new}: {why}", now)


def get_event(conn, event_id):
    return conn.execute("SELECT * FROM events WHERE id=?", (event_id,)).fetchone()


def guests_of(conn, event_id):
    return conn.execute("SELECT * FROM guests WHERE event_id=? ORDER BY guest_code", (event_id,)).fetchall()


# ---------------------------------------------------------------- events
def create_draft(conn, parsed, filename, now, is_demo=False, reuse_code=False):
    """A CLOSED event with the same event_id is renamed EV-01-run1, -run2... so the same template can be
    uploaded again (every reviewer uploads EV-01). An ACTIVE one is only renamed with reuse_code (test mode):
    in live mode its guests' replies are still arriving under that ID."""
    ev = parsed["event"]
    with tx(conn):
        existing = conn.execute("SELECT id, status FROM events WHERE event_code=?", (ev["event_code"],)).fetchone()
        if existing and (existing["status"] == "CLOSED" or (existing["status"] != "DRAFT" and reuse_code)):
            n = conn.execute("SELECT COUNT(*) FROM events WHERE event_code LIKE ?", (ev["event_code"] + "-run%",)).fetchone()[0]
            old = f'{ev["event_code"]}-run{n + 1}'
            conn.execute("UPDATE events SET event_code=? WHERE id=?", (old, existing["id"]))
            audit(conn, existing["id"], None, "renamed", f'{ev["event_code"]} -> {old}: the same event_id was uploaded again', now)
            existing = None
        if existing and existing["status"] != "DRAFT":
            raise RuleError(f'Event {ev["event_code"]} is still running. Close it from Events first, '
                            "or use a new event_id in the Event sheet.")
        if existing:  # re-upload of a corrected file replaces the unsent draft
            conn.execute("DELETE FROM events WHERE id=?", (existing["id"],))
        cur = conn.execute(
            "INSERT INTO events(event_code, name, venue_capacity, host_email, reminder_gap_minutes, rsvp_window_minutes,"
            " source_filename, created_at, plus_ones_allowed, is_demo) VALUES (?,?,?,?,?,?,?,?,?,?)",
            (ev["event_code"], ev["name"], ev["venue_capacity"], ev["host_email"], ev["reminder_gap_minutes"],
             ev["rsvp_window_minutes"], filename, iso(now), ev.get("plus_ones_allowed", 1), int(is_demo)))
        eid = cur.lastrowid
        conn.executemany("INSERT INTO guests(event_id, guest_code, name, email, vip, phone, allowance, email_flag)"
                         " VALUES (?,?,?,?,?,?,?,?)",
                         [(eid, g["guest_code"], g["name"], g["email"], int(g["vip"]), g.get("phone") or "",
                           g.get("plus_ones"), json.dumps(g["email_flag"]) if g.get("email_flag") else None)
                          for g in parsed["guests"]])
        audit(conn, eid, None, "uploaded", f"{len(parsed['guests'])} guests from {filename}", now)
    return eid


def delete_draft(conn, event_id):
    with tx(conn):
        ev = get_event(conn, event_id)
        if not ev:
            raise RuleError("Event not found.")
        if ev["status"] != "DRAFT":
            raise RuleError("Only events that have not started can be discarded.")
        conn.execute("DELETE FROM events WHERE id=?", (event_id,))


def activate(conn, event_id, mailer, now):
    """Start the RSVP window and send every guest one invitation."""
    with tx(conn):
        ev = get_event(conn, event_id)
        if not ev:
            raise RuleError("Event not found.")
        if ev["status"] != "DRAFT":
            raise RuleError(f"Event is already {ev['status'].lower()}.")
        deadline = now + timedelta(minutes=ev["rsvp_window_minutes"])
        conn.execute("UPDATE events SET status='ACTIVE', activated_at=?, deadline_at=? WHERE id=?",
                     (iso(now), iso(deadline), event_id))
        ev = get_event(conn, event_id)
        for g in guests_of(conn, event_id):
            queue_guest_email(conn, ev, g, "INVITE", now)
        audit(conn, event_id, None, "activated", f"RSVP window closes {ist(iso(deadline))}"
              f" ({'live email' if mailer.live else 'simulated email, nothing leaves this machine'})", now)
    flush_outbox(conn, mailer, now)


# ---------------------------------------------------------------- email content
def _sign():
    return "\nWarm regards,\nBasil & Brass Events, on behalf of your host"


def guest_email(ev, g, kind, n=0):
    code, name, first = ev["event_code"], ev["name"], g["name"].split()[0]
    ask = ("1. Will you be attending?\n"
           "2. Will you be bringing anyone? If so, how many people?\n"
           "3. Do you, or anyone you bring, have any dietary requirements?\n")
    if kind == "INVITE":
        return (f"[{code}] Invitation to {name}",
                f"Dear {first},\n\nYou are warmly invited to {name}.\n\n"
                f"Please reply to this email in your own words and let us know:\n{ask}\n"
                f"{allowance_line(ev, g)}\n"
                f"Please reply by {ist(ev['deadline_at'])}.\n"
                "If you would rather not receive further emails about this event, simply reply saying so.\n" + _sign())
    if kind == "REMINDER":
        return (f"[{code}] Reminder: please RSVP for {name}",
                f"Dear {first},\n\nWe haven't heard back from you yet about {name}"
                f"{' and this is our final reminder' if n == MAX_REMINDERS else ''}.\n\n"
                f"Just reply to this email and tell us:\n{ask}\n"
                f"Replies close at {ist(ev['deadline_at'])}.\n" + _sign())
    if kind == "CLARIFY":
        return (f"[{code}] Please confirm your attendance",
                f"Dear {first},\n\nThank you for your response.\n\n"
                "Could you please confirm whether you will be attending the event?\n\n"
                "Please also confirm whether you will be bringing anyone and whether you have any dietary requirements.\n\n"
                f"A clear yes or no by {ist(ev['deadline_at'])} helps us hold the right number of seats; "
                "if we don't receive one, we will not be able to count you as attending.\n" + _sign())
    if kind == "PARTIAL":
        seats, extra = g["seated_size"], g["party_size"] - g["seated_size"]
        return (f"[{code}] Your places for {name}",
                f"Dear {first},\n\nThank you for replying. Your place"
                f"{f' and {seats - 1} guest' + ('s' if seats > 2 else '') if seats > 1 else ''} "
                f"{'are' if seats > 1 else 'is'} confirmed for {name}.\n\n"
                f"We couldn't fit your other {extra} guest{'s' if extra > 1 else ''}: the venue is full. "
                "The host will contact you directly if space opens up.\n" + _sign())
    if kind == "CONFIRM":  # every clear "yes" gets an answer back
        party = g["party_size"]
        diet = ", ".join(f"{d['label']}" + (f" x{d['people']}" if d.get("people", 1) > 1 else "")
                         for d in json.loads(g["dietary_json"] or "[]"))
        return (f"[{code}] Thank you, we have your RSVP for {name}",
                f"Dear {first},\n\nThank you for replying. We have you down as attending {name}"
                f"{f', with {party - 1} guest' + ('s' if party > 2 else '') if party > 1 else ''}"
                f" ({party} {'seat' if party == 1 else 'seats'} requested).\n"
                f"{f'Dietary requirements noted: {diet}.' if diet else 'No dietary requirements noted.'}\n\n"
                f"Seats are allocated when replies close at {ist(ev['deadline_at'])}: VIPs first, then in the order "
                "replies came in. If the venue fills up before your turn, we will tell you straight away.\n\n"
                "To change anything, just reply to this email.\n" + _sign())
    if kind == "NOTED":  # still unclear after the one clarification: counted as not attending, and told so
        return (f"[{code}] We have noted you as not attending {name}",
                f"Dear {first},\n\nThank you for your reply. As we could not get a clear yes, we have noted you as "
                f"not attending {name}.\n\nIf you would like to attend, reply \"Yes, I'll attend\" before "
                f"{ist(ev['deadline_at'])} and we will update your RSVP.\n" + _sign())
    if kind == "LATE":  # replied after the window closed
        return (f"[{code}] RSVPs for {name} have closed",
                f"Dear {first},\n\nThank you for your reply. RSVPs for {name} closed at {ist(ev['deadline_at'])}, "
                "so we could not change your RSVP automatically.\n\n"
                "We have passed your message to the host, who will contact you directly if anything can be arranged.\n"
                + _sign())
    if kind == "WAITLIST":
        party = g["party_size"]
        return (f"[{code}] You are on the waitlist for {name}",
                f"Dear {first},\n\nThank you for replying. Unfortunately {name} is fully booked, and we could not "
                f"reserve {'a seat' if party == 1 else f'{party} seats'} for you.\n\n"
                "You are on the waitlist. Your seat is NOT confirmed. "
                "The host will contact you directly if a place becomes available.\n\n"
                "We're sorry we couldn't do more this time.\n" + _sign())
    raise ValueError(kind)


def allowance_of(g, default):
    a = g["allowance"] if g["allowance"] is not None else default
    return max(0, min(int(a), HARD_CAP_PLUS_ONES))


def allowance_line(ev, g):
    a = allowance_of(g, ev["plus_ones_allowed"])
    if a == 0:
        return "This invitation is for you personally."
    return f"You are welcome to bring up to {a} guest{'s' if a > 1 else ''}."


def queue_guest_email(conn, ev, g, kind, now, n=0):
    """Queue one guest email. Do-not-contact and declined guests are never emailed."""
    if g["do_not_contact"]:
        audit(conn, ev["id"], g["id"], "suppressed", f"{kind} not sent: guest asked not to be contacted", now)
        return False
    if g["status"] == "DECLINED":
        audit(conn, ev["id"], g["id"], "suppressed", f"{kind} not sent: guest declined", now)
        return False
    subject, body = guest_email(ev, g, kind, n)
    key = f"{ev['event_code']}:{g['guest_code']}:{kind}" + (f":{n}" if n else "")
    invite = conn.execute("SELECT provider_message_id FROM messages WHERE guest_id=? AND kind='INVITE'",
                          (g["id"],)).fetchone()
    return _queue(conn, ev["id"], g["id"], kind, key, g["email"], subject, body, now,
                  in_reply_to=invite["provider_message_id"] if invite and kind != "INVITE" else None)


def _queue(conn, event_id, guest_id, kind, key, to, subject, body, now, in_reply_to=None):
    cur = conn.execute(
        "INSERT OR IGNORE INTO messages(event_id, guest_id, direction, kind, idempotency_key, provider_message_id,"
        " in_reply_to, to_addr, subject, body, status, next_attempt_at, created_at)"
        " VALUES (?,?,'OUT',?,?,?,?,?,?,?,'PENDING',?,?)",
        (event_id, guest_id, kind, key, new_message_id(), in_reply_to, to, subject, body, iso(now), iso(now)))
    return cur.rowcount == 1


def flush_outbox(conn, mailer, now):
    """Send due PENDING/FAILED messages. Each row is claimed atomically, so two workers can't double-send.
    Stops after FLUSH_BUDGET_SECONDS so a serverless request finishes; the next tick sends the rest."""
    started, budget = time.monotonic(), float(os.environ.get("FLUSH_BUDGET_SECONDS") or "25")
    # A row claimed by a worker that was killed mid-send (e.g. a serverless timeout) is retried after 10 min.
    # shortcut: if that worker did send before dying, the guest gets the email twice; rare, better than never.
    conn.execute("UPDATE messages SET status='FAILED', last_error='Interrupted while sending; retrying'"
                 " WHERE direction='OUT' AND status='SENDING' AND next_attempt_at <= ?",
                 (iso(now - timedelta(minutes=10)),))
    rows = conn.execute("SELECT * FROM messages WHERE direction='OUT' AND status IN ('PENDING','FAILED')"
                        " AND attempts < ? AND next_attempt_at <= ? ORDER BY id",
                        (MAX_SEND_ATTEMPTS, iso(now))).fetchall()
    sent = 0
    for k, m in enumerate(rows):
        if k and time.monotonic() - started > budget:  # always make progress: at least one per call
            break
        claimed = conn.execute("UPDATE messages SET status='SENDING', attempts=attempts+1, next_attempt_at=?"
                               " WHERE id=? AND status=?", (iso(now), m["id"], m["status"])).rowcount
        if not claimed:
            continue
        sender = getattr(mailer, "whatsapp", None) if m["kind"] == "WHATSAPP" else mailer
        try:
            if sender is None:
                raise RuntimeError("WhatsApp sending is not set up (see Settings)")
            sender.send(m["to_addr"], m["subject"], m["body"], m["provider_message_id"], m["in_reply_to"])
        except Exception as e:  # noqa: BLE001 - provider errors are retried with backoff
            attempts = m["attempts"] + 1
            give_up = attempts >= MAX_SEND_ATTEMPTS
            conn.execute("UPDATE messages SET status=?, last_error=?, next_attempt_at=? WHERE id=?",
                         ("FAILED", f"{type(e).__name__}: {e}"[:500],
                          iso(now + timedelta(minutes=2 ** attempts)), m["id"]))
            audit(conn, m["event_id"], m["guest_id"], "send_failed",
                  f"{m['kind']} attempt {attempts}{' (giving up)' if give_up else ''}: {e}", now)
            continue
        conn.execute("UPDATE messages SET status=?, sent_at=?, last_error=NULL WHERE id=?",
                     (sender.status_on_success, iso(now), m["id"]))
        sent += 1
    return sent


# ---------------------------------------------------------------- inbound
SUBJECT_TAG = re.compile(r"\[([A-Za-z0-9_-]{1,40})\]")


def ingest_reply(conn, interpreter, mailer, *, message_id, from_addr, subject, body, in_reply_to=None, now):
    """Store and act on one inbound email. Returns a short outcome string. Safe to call twice."""
    sender = parseaddr(from_addr or "")[1].lower()
    with tx(conn):
        cur = conn.execute(
            "INSERT OR IGNORE INTO messages(direction, kind, provider_message_id, in_reply_to, from_addr, subject, body,"
            " status, created_at) VALUES ('IN','REPLY',?,?,?,?,?,'RECEIVED',?)",
            (message_id, in_reply_to, sender, subject, body, iso(now)))
        if cur.rowcount == 0:
            return "duplicate"  # same Message-ID already processed
        msg_id = cur.lastrowid

        # Match: thread first, then the [EVENT-ID] tag in the subject. The sender must be that event's guest.
        ev = None
        if in_reply_to:
            parent = conn.execute("SELECT event_id FROM messages WHERE direction='OUT' AND provider_message_id=?",
                                  (in_reply_to.strip(),)).fetchone()
            ev = parent and get_event(conn, parent["event_id"])
        if ev is None:
            for code in SUBJECT_TAG.findall(subject or ""):
                ev = conn.execute("SELECT * FROM events WHERE event_code=?", (code,)).fetchone()
                if ev:
                    break
        g = ev and conn.execute("SELECT * FROM guests WHERE event_id=? AND email=?", (ev["id"], sender)).fetchone()

        def done(status, outcome):
            conn.execute("UPDATE messages SET status=?, outcome=?, event_id=?, guest_id=? WHERE id=?",
                         (status, outcome, ev and ev["id"], g and g["id"], msg_id))
            return outcome

        if not ev:
            return done("IGNORED", "No matching event (no known [EVENT-ID] in subject or thread). Nothing changed.")
        if not g:
            return done("IGNORED", f"Sender {sender} is not a guest of {ev['event_code']}. Nothing changed.")
        if ev["status"] != "ACTIVE":
            audit(conn, ev["id"], g["id"], "late_reply", "reply arrived after the RSVP window closed; not applied", now)
            queue_guest_email(conn, ev, g, "LATE", now, n=msg_id)
            _queue(conn, ev["id"], g["id"], "LATE_REPLY", f"{ev['event_code']}:{g['guest_code']}:LATE_REPLY:{msg_id}",
                   ev["host_email"], f"[{ev['event_code']}] Late reply from {g['guest_code']} ({g['name']})",
                   f"{g['name']} ({g['guest_code']}, {g['email']}) replied after RSVPs closed at "
                   f"{ist(ev['deadline_at'])}. The final headcount was not changed.\n\nTheir message:\n\n"
                   f"{nlp.strip_quoted(body or '') or body}\n", now)
            return done("LATE", "Arrived after the RSVP window closed. Guest told; reply forwarded to the host. "
                                "The final report is unchanged.")
        conn.execute("UPDATE messages SET event_id=?, guest_id=? WHERE id=?", (ev["id"], g["id"], msg_id))

    return _interpret_and_apply(conn, interpreter, mailer, ev["id"], g["id"], msg_id, body, now)


def _interpret_and_apply(conn, interpreter, mailer, event_id, guest_id, msg_id, body, now, preset=None):
    # Interpret outside the transaction: an LLM call must not hold the database lock.
    if preset is not None:
        it, used = preset, "host (structured)"
    else:
        it, used = nlp.interpret(interpreter, nlp.strip_quoted(body) or (body or ""))
    decision, party = nlp.decide(it)
    parsed = dict(it.model_dump(), interpreter=used, decision=decision, party_size=party)

    with tx(conn):
        ev = get_event(conn, event_id)
        g = conn.execute("SELECT * FROM guests WHERE id=?", (guest_id,)).fetchone()
        if ev["status"] != "ACTIVE":  # window closed while we were interpreting
            conn.execute("UPDATE messages SET status='LATE', parsed_json=?, outcome=? WHERE id=?",
                         (json.dumps(parsed), "Arrived after the RSVP window closed. Recorded only.", msg_id))
            return "late"
        outcome = _apply(conn, ev, g, it, decision, party, now, ref=msg_id)
        conn.execute("UPDATE messages SET status='PROCESSED', parsed_json=?, outcome=? WHERE id=?",
                     (json.dumps(parsed), outcome, msg_id))
    flush_outbox(conn, mailer, now)
    return outcome


def log_reply(conn, interpreter, mailer, event_id, guest_id, text, now, source="phone", answer=None):
    """The host records an answer they got another way (phone, WhatsApp, in person).
    Free text goes through the same interpreter and rules as an emailed reply; a structured
    `answer` (an Interpretation the host picked in the form) skips the interpreter."""
    with tx(conn):
        ev = get_event(conn, event_id)
        g = conn.execute("SELECT * FROM guests WHERE id=? AND event_id=?", (guest_id, event_id)).fetchone()
        if not ev or not g:
            raise RuleError("Guest not found.")
        if ev["status"] != "ACTIVE":
            raise RuleError("The RSVP window has closed; the final report can no longer change.")
        cur = conn.execute(
            "INSERT INTO messages(event_id, guest_id, direction, kind, provider_message_id, from_addr, subject, body,"
            " status, created_at) VALUES (?,?,'IN','LOGGED',?,?,?,?,'RECEIVED',?)",
            (event_id, guest_id, new_message_id(), ev["host_email"],
             f"Logged by host ({source}): {g['guest_code']} {g['name']}", text, iso(now)))
        audit(conn, event_id, guest_id, "reply_logged", f"host logged a {source} reply", now)
    return _interpret_and_apply(conn, interpreter, mailer, event_id, guest_id, cur.lastrowid, text, now, preset=answer)


def next_reminder_at(ev, g):
    """When the scheduler will next remind this guest, or None."""
    if ev["status"] != "ACTIVE" or g["status"] != "INVITED" or g["do_not_contact"] or g["reminders_sent"] >= MAX_REMINDERS:
        return None
    gap = timedelta(minutes=ev["reminder_gap_minutes"])
    due = parse_iso(ev["activated_at"]) + (g["reminders_sent"] + 1) * gap
    last = parse_iso(g["last_reminder_at"])
    if last and last + gap > due:
        due = last + gap
    return iso(due) if due < parse_iso(ev["deadline_at"]) else None


def can_nudge(ev, g):
    return (ev["status"] == "ACTIVE" and g["status"] == "INVITED" and not g["do_not_contact"]
            and g["reminders_sent"] < MAX_REMINDERS)


def nudge(conn, event_id, guest_ids, mailer, now, channel="email"):
    """Host sends the next reminder now instead of waiting, by email or WhatsApp.
    Either way it is one of the guest's two reminders."""
    if channel not in ("email", "whatsapp"):
        raise RuleError("Unknown channel.")
    if channel == "whatsapp" and getattr(mailer, "whatsapp", None) is None:
        raise RuleError("WhatsApp sending is not set up. Use the WhatsApp button to message from your own phone instead.")
    sent = []
    with tx(conn):
        ev = get_event(conn, event_id)
        if not ev or ev["status"] != "ACTIVE":
            raise RuleError("Reminders can only be sent while the RSVP window is open.")
        for gid in guest_ids:
            g = conn.execute("SELECT * FROM guests WHERE id=? AND event_id=?", (gid, event_id)).fetchone()
            if not g or not can_nudge(ev, g) or (channel == "whatsapp" and not g["phone"]):
                continue
            k = g["reminders_sent"] + 1
            conn.execute("UPDATE guests SET reminders_sent=?, last_reminder_at=? WHERE id=?", (k, iso(now), gid))
            if channel == "whatsapp":
                queue_whatsapp(conn, ev, g, k, now)
            else:
                queue_guest_email(conn, ev, g, "REMINDER", now, n=k)
            audit(conn, event_id, gid, "nudged", f"host sent reminder {k} of {MAX_REMINDERS} early by {channel}", now)
            sent.append(g["guest_code"])
    flush_outbox(conn, mailer, now)
    return sent


def whatsapp_text(ev, g):
    first = g["name"].split()[0]
    return (f"Hi {first}, this is Basil & Brass Events about {ev['name']}. Could you reply to our email "
            f"(subject [{ev['event_code']}]) to say if you're coming, if you're bringing anyone, and any dietary needs? "
            f"Replies close at {ist(ev['deadline_at'])}. Thank you!")


def queue_whatsapp(conn, ev, g, k, now):
    """A WhatsApp reminder. Same suppression rules and the same idempotency slot as an email reminder."""
    if g["do_not_contact"] or g["status"] == "DECLINED" or not g["phone"]:
        return False
    body = json.dumps({"text": whatsapp_text(ev, g),
                       "params": [g["name"].split()[0], ev["name"], ist(ev["deadline_at"])]})
    return _queue(conn, ev["id"], g["id"], "WHATSAPP", f"{ev['event_code']}:{g['guest_code']}:REMINDER:{k}",
                  g["phone"], f"[{ev['event_code']}] WhatsApp reminder {k}", body, now)


CONTACT_CHANNELS = {"call": "Called", "whatsapp": "WhatsApp from your phone", "email": "Emailed personally"}


def record_contact(conn, event_id, guest_id, channel, now, note=""):
    """The host tried to reach a guest personally (tapped Call, WhatsApp or Email). Kept for the follow-up list."""
    if channel not in CONTACT_CHANNELS:
        raise RuleError("Unknown channel.")
    with tx(conn):
        g = conn.execute("SELECT * FROM guests WHERE id=? AND event_id=?", (guest_id, event_id)).fetchone()
        if not g:
            raise RuleError("Guest not found.")
        if g["do_not_contact"]:
            raise RuleError(f"{g['name']} asked not to be contacted.")
        audit(conn, event_id, guest_id, "contact", f"{channel}" + (f": {note[:200]}" if note else ""), now)


def contact_log(conn, guest_ids):
    """-> {guest_id: {"count": n, "last_at": iso, "last_channel": str}}"""
    out = {}
    if not guest_ids:
        return out
    q = ",".join("?" * len(guest_ids))
    for r in conn.execute(f"SELECT guest_id, at, detail FROM audit_log WHERE action='contact' AND guest_id IN ({q}) ORDER BY id",
                          list(guest_ids)):
        d = out.setdefault(r["guest_id"], {"count": 0})
        d.update(count=d["count"] + 1, last_at=r["at"], last_channel=r["detail"].split(":")[0])
    return out


def retry_failed(conn, event_id, mailer, now):
    with tx(conn):
        n = conn.execute("UPDATE messages SET status='FAILED', attempts=CASE WHEN attempts > ? THEN ? ELSE attempts END, next_attempt_at=?"
                         " WHERE event_id=? AND direction='OUT' AND status='FAILED'",
                         (MAX_SEND_ATTEMPTS - 1, MAX_SEND_ATTEMPTS - 1, iso(now), event_id)).rowcount
    flush_outbox(conn, mailer, now)
    return n


FOLLOWUP = {  # reason -> (priority, label)
    "send_failed": (0, "Email failed to send"),
    "vip_silent": (1, "VIP hasn't replied"),
    "vip_escalated": (1, "VIP never replied: your call"),
    "reminders_used": (2, "Both reminders sent, still no reply"),
    "clarifying": (3, "Unclear reply, waiting on clarification"),
    "over_capacity": (4, "Wants to come, but no seat if it closed now"),
    "extras": (4, "Asked to bring more guests than allowed"),
    "waiting": (5, "Waiting for a first reply"),
}


def followups(conn, now):
    """Everyone the host may need to chase, most urgent first."""
    out = []
    failed = {r["guest_id"]: r for r in conn.execute(
        "SELECT guest_id, kind, last_error FROM messages WHERE direction='OUT' AND status='FAILED' AND guest_id IS NOT NULL")}
    for ev in conn.execute("SELECT * FROM events WHERE status IN ('ACTIVE','CLOSED')").fetchall():
        guests = guests_of(conn, ev["id"])
        seats, waiting, _ = allocate(guests, ev["venue_capacity"], ev["plus_ones_allowed"]) if ev["status"] == "ACTIVE" else ({}, [], {})
        over = set(waiting)
        for g in guests:
            reason = None
            if g["id"] in failed and ev["status"] == "ACTIVE":
                reason = "send_failed"
            elif ev["status"] == "CLOSED":
                reason = "vip_escalated" if g["vip"] and g["status"] == "NO_REPLY" else None
            elif g["status"] == "INVITED":
                reason = "vip_silent" if g["vip"] else ("reminders_used" if g["reminders_sent"] >= MAX_REMINDERS else "waiting")
            elif g["status"] == "CLARIFICATION_PENDING":
                reason = "clarifying"
            elif g["status"] == "ATTENDING" and g["id"] in over:
                reason = "over_capacity"
            elif g["status"] == "ATTENDING" and g["party_size"] > 1 + allowance_of(g, ev["plus_ones_allowed"]):
                reason = "extras"
            if not reason:
                continue
            out.append({
                "reason": reason, "priority": FOLLOWUP[reason][0], "label": FOLLOWUP[reason][1],
                "event_id": ev["id"], "event_code": ev["event_code"], "event_name": ev["name"],
                "event_status": ev["status"], "deadline_at": ev["deadline_at"],
                "guest_id": g["id"], "guest_code": g["guest_code"], "name": g["name"], "email": g["email"],
                "vip": bool(g["vip"]), "status": g["status"], "reminders_sent": g["reminders_sent"],
                "party_size": g["party_size"], "last_reply_at": g["last_reply_at"],
                "next_reminder_at": next_reminder_at(ev, g), "can_nudge": can_nudge(ev, g),
                "error": failed[g["id"]]["last_error"] if reason == "send_failed" else None,
                "phone": g["phone"], "do_not_contact": bool(g["do_not_contact"]),
                "allowance": allowance_of(g, ev["plus_ones_allowed"]), "seats_if_closed_now": seats.get(g["id"], 0),
            })
    log = contact_log(conn, [f["guest_id"] for f in out])
    for f in out:
        f["contact"] = log.get(f["guest_id"])
    out.sort(key=lambda f: (f["priority"], f["deadline_at"] or "", f["guest_code"]))
    return out


def reply_slots(conn, ev, slots=12):
    """First replies per equal slot of the RSVP window (for the activity grid)."""
    if not ev["activated_at"]:
        return None
    start, end = parse_iso(ev["activated_at"]), parse_iso(ev["deadline_at"])
    width = (end - start) / slots
    counts = [0] * slots
    for r in conn.execute("SELECT first_reply_at FROM guests WHERE event_id=? AND first_reply_at IS NOT NULL", (ev["id"],)):
        i = int((parse_iso(r["first_reply_at"]) - start) / width)
        counts[min(max(i, 0), slots - 1)] += 1
    return {"counts": counts, "start": ev["activated_at"], "end": ev["deadline_at"],
            "reminders": [iso(start + k * timedelta(minutes=ev["reminder_gap_minutes"])) for k in range(1, MAX_REMINDERS + 1)
                          if start + k * timedelta(minutes=ev["reminder_gap_minutes"]) < end]}


def _apply(conn, ev, g, it, decision, party, now, ref=0):
    gid, notes = g["id"], []
    conn.execute("UPDATE guests SET first_reply_at=COALESCE(first_reply_at, ?), last_reply_at=? WHERE id=?",
                 (iso(now), iso(now), gid))
    if it.do_not_contact and not g["do_not_contact"]:
        conn.execute("UPDATE guests SET do_not_contact=1 WHERE id=?", (gid,))
        audit(conn, ev["id"], gid, "do_not_contact", "guest asked not to be emailed again", now)
        notes.append("Guest asked not to be contacted; no further emails will be sent.")
    g = conn.execute("SELECT * FROM guests WHERE id=?", (gid,)).fetchone()

    if decision == "ATTENDING":
        dietary = [d.model_dump() for d in it.dietary if d.label.strip()]
        set_status(conn, g, "ATTENDING", now, f"party of {party}")
        conn.execute("UPDATE guests SET party_size=?, dietary_json=? WHERE id=?", (party, json.dumps(dietary), gid))
        notes.insert(0, f"Attending, party of {party}.")
        if queue_guest_email(conn, ev, conn.execute("SELECT * FROM guests WHERE id=?", (gid,)).fetchone(),
                             "CONFIRM", now, n=ref):
            notes.append("Confirmation email sent.")
    elif decision == "DECLINED":
        set_status(conn, g, "DECLINED", now, "guest declined")
        conn.execute("UPDATE guests SET party_size=0 WHERE id=?", (gid,))
        notes.insert(0, "Declined. No further emails will be sent.")
    elif g["status"] in ("ATTENDING", "DECLINED"):
        notes.insert(0, f"Reply was unclear; keeping the earlier clear answer ({g['status']}).")
        audit(conn, ev["id"], gid, "unclear_followup", f"kept {g['status']}: {it.reason}", now)
        # tell an attending guest what we have, so they can correct it (a decliner is never emailed again)
        if g["status"] == "ATTENDING" and queue_guest_email(conn, ev, g, "CONFIRM", now, n=ref):
            notes.append("Their current RSVP was sent back to them.")
    elif g["clarification_sent"] or g["do_not_contact"]:
        set_status(conn, g, "UNCLEAR", now, "still unclear after clarification" if g["clarification_sent"]
                   else "unclear and guest asked not to be contacted")
        notes.insert(0, "Still unclear, so counted as not attending.")
        if g["clarification_sent"] and queue_guest_email(
                conn, ev, conn.execute("SELECT * FROM guests WHERE id=?", (gid,)).fetchone(), "NOTED", now, n=ref):
            notes.append("Guest told.")
    else:
        set_status(conn, g, "CLARIFICATION_PENDING", now, f"unclear reply: {it.reason}")
        conn.execute("UPDATE guests SET clarification_sent=1 WHERE id=?", (gid,))
        queue_guest_email(conn, ev, conn.execute("SELECT * FROM guests WHERE id=?", (gid,)).fetchone(), "CLARIFY", now)
        notes.insert(0, "Unclear; one clarification email sent.")
    return " ".join(notes)


# ---------------------------------------------------------------- scheduler work
def send_due_reminders(conn, ev, now):
    if now >= parse_iso(ev["deadline_at"]):
        return 0
    gap = timedelta(minutes=ev["reminder_gap_minutes"])
    start = parse_iso(ev["activated_at"])
    n = 0
    with tx(conn):
        for g in conn.execute("SELECT * FROM guests WHERE event_id=? AND status='INVITED' AND do_not_contact=0"
                              " AND reminders_sent < ?", (ev["id"], MAX_REMINDERS)).fetchall():
            k = g["reminders_sent"] + 1
            due = start + k * gap
            last = parse_iso(g["last_reminder_at"])
            # After downtime, still keep one full gap between reminders instead of sending two at once.
            if now >= due and (last is None or now >= last + gap):
                conn.execute("UPDATE guests SET reminders_sent=?, last_reminder_at=? WHERE id=?", (k, iso(now), g["id"]))
                queue_guest_email(conn, ev, g, "REMINDER", now, n=k)
                n += 1
    return n


def allocate(guests, capacity, default_allowance=1):
    """Seat attending parties in tiers, VIPs first and then by first reply time in each tier:
      1. each guest with the plus-ones their invitation allows (the guest and allowance are never split);
         a party whose allowed size doesn't fit is waitlisted, and smaller later parties may still fit;
      2. only then, extra guests beyond an allowance, as many as the seats left allow.
    No invited guest loses a seat to someone else's extras.
    -> ({guest_id: seats}, [waitlisted ids], {guest_id: note})"""
    want = [g for g in guests if g["status"] in ("ATTENDING", "CONFIRMED", "WAITLISTED")]
    want.sort(key=lambda g: (-g["vip"], g["first_reply_at"] or "9999", g["guest_code"]))
    left, seated, waitlisted, notes = capacity, {}, [], {}
    for g in want:
        core = 1 + min(max(g["party_size"] - 1, 0), allowance_of(g, default_allowance))
        if core <= left:
            left -= core
            seated[g["id"]] = core
            notes[g["id"]] = f"Seated ({'VIP priority' if g['vip'] else 'reply order'}), {core} seat(s)."
        else:
            waitlisted.append(g["id"])
            notes[g["id"]] = f"Party of {core} did not fit; {left} seat(s) were left when their turn came."
    for g in want:
        extra = g["party_size"] - seated.get(g["id"], g["party_size"])
        if extra > 0:
            take = min(extra, left)
            left -= take
            seated[g["id"]] += take
            notes[g["id"]] += (f" {take} of {extra} extra guest(s) beyond the allowance also seated." if take
                               else f" {extra} extra guest(s) beyond the allowance could not be seated.")
    return seated, waitlisted, notes


def finalize(conn, event_id, mailer, now):
    """Close the window once: allocate seats, tell the waitlist, escalate silent VIPs, report to the host."""
    with tx(conn):
        ev = get_event(conn, event_id)
        if ev["status"] != "ACTIVE":
            return False
        for g in guests_of(conn, event_id):
            if g["status"] == "INVITED":
                set_status(conn, g, "NO_REPLY", now, "no reply by the deadline")
            elif g["status"] == "CLARIFICATION_PENDING":
                set_status(conn, g, "UNCLEAR", now, "no clear answer after clarification by the deadline")
        guests = guests_of(conn, event_id)
        seated, waitlisted, notes = allocate(guests, ev["venue_capacity"], ev["plus_ones_allowed"])
        confirmed = list(seated)
        by_id = {g["id"]: g for g in guests}
        for gid in confirmed + waitlisted:
            set_status(conn, by_id[gid], "CONFIRMED" if gid in seated else "WAITLISTED", now, notes[gid])
            conn.execute("UPDATE guests SET allocation_note=?, seated_size=? WHERE id=?", (notes[gid], seated.get(gid, 0), gid))
        conn.execute("UPDATE events SET status='CLOSED', finalized_at=? WHERE id=?", (iso(now), event_id))
        ev = get_event(conn, event_id)
        guests = guests_of(conn, event_id)
        for g in guests:
            if g["status"] == "WAITLISTED":
                queue_guest_email(conn, ev, g, "WAITLIST", now)
            elif g["status"] == "CONFIRMED" and g["seated_size"] < g["party_size"]:
                queue_guest_email(conn, ev, g, "PARTIAL", now)
            if g["vip"] and g["status"] == "NO_REPLY":
                _queue(conn, ev["id"], g["id"], "ESCALATION", f"{ev['event_code']}:{g['guest_code']}:ESCALATION",
                       ev["host_email"], f"[{ev['event_code']}] ESCALATION [{g['guest_code']}]",
                       escalation_body(ev, g), now)
                audit(conn, ev["id"], g["id"], "escalated", "VIP did not reply by the deadline; host alerted", now)
        report = build_report(ev, guests)
        conn.execute("UPDATE events SET final_report=? WHERE id=?", (report, event_id))
        _queue(conn, ev["id"], None, "FINAL_REPORT", f"{ev['event_code']}:FINAL_REPORT", ev["host_email"],
               f"[{ev['event_code']}] Final headcount", report, now)
        audit(conn, event_id, None, "finalized", f"{len(confirmed)} parties seated, {len(waitlisted)} waitlisted", now)
    flush_outbox(conn, mailer, now)
    return True


def close_now(conn, event_id, mailer, now):
    """Host chose to close the RSVP window early."""
    with tx(conn):
        ev = get_event(conn, event_id)
        if not ev or ev["status"] != "ACTIVE":
            raise RuleError("Only an active event can be closed.")
        conn.execute("UPDATE events SET deadline_at=? WHERE id=?", (iso(now), event_id))
        audit(conn, event_id, None, "closed_early", "host closed the RSVP window", now)
    finalize(conn, event_id, mailer, now)


def escalation_body(ev, g):
    reach = f"Phone: {g['phone']}\n" if g["phone"] else ""
    return (f"VIP guest {g['guest_code']} ({g['name']}) has not responded to the invitation for "
            f"{ev['name']} ({ev['event_code']}).\n\n"
            f"{reach}Email: {g['email']}\n\n"
            f"The RSVP window closed at {ist(ev['deadline_at'])}. They received the invitation and "
            f"{g['reminders_sent']} reminder(s).\n\n"
            "They are NOT counted in the final headcount. Whether to follow up personally or hold a seat is your call.\n")


def build_report(ev, guests):
    lines = [f"{g['guest_code']} | {REPORT_STATUS.get(g['status'], g['status'])} | "
             f"{g['seated_size'] if g['status'] == 'CONFIRMED' else 0}" for g in guests]
    seated = [g for g in guests if g["status"] == "CONFIRMED"]
    count = lambda s: sum(1 for g in guests if g["status"] == s)  # noqa: E731
    headcount = sum(g["seated_size"] for g in seated)
    trimmed = [g for g in seated if g["seated_size"] < g["party_size"]]
    diet, detail = {}, []
    for g in seated:
        items = json.loads(g["dietary_json"])
        for d in items:
            diet[d["label"]] = diet.get(d["label"], 0) + max(1, min(int(d.get("people") or 1), g["seated_size"]))
        if items:
            detail.append(f"  {g['guest_code']} {g['name']}: " + ", ".join(f"{d['label']} x{d.get('people') or 1}" for d in items))
    vips = [g for g in guests if g["vip"] and g["status"] == "NO_REPLY"]
    wl = [g for g in guests if g["status"] == "WAITLISTED"]
    out = lines + [
        "",
        f"Total headcount (guests + plus-ones): {headcount}",
        f"Venue capacity: {ev['venue_capacity']} ({headcount * 100 // ev['venue_capacity']}% used)",
        f"Attending guests: {len(seated)}",
        f"Additional attendees (plus-ones): {headcount - len(seated)}",
        f"Declined: {count('DECLINED')}",
        f"Waitlisted: {len(wl)} ({sum(g['party_size'] for g in wl)} seats requested)",
        f"Extra guests beyond allowances not seated: {sum(g['party_size'] - g['seated_size'] for g in trimmed)}"
        + (f" ({', '.join(g['guest_code'] for g in trimmed)})" if trimmed else ""),
        f"No reply: {count('NO_REPLY')}",
        f"Unclear after clarification (counted as not attending): {count('UNCLEAR')}",
        "",
        "Dietary requirements (confirmed attendees only):",
    ] + ([f"  {k}: {v}" for k, v in sorted(diet.items())] or ["  None stated"]) + (
        ["", "Dietary detail by guest:"] + detail if detail else []) + [
        "",
        "VIP escalations: " + (", ".join(f"{g['guest_code']} {g['name']}" + (f" ({g['phone']})" if g["phone"] else "") for g in vips)
                               + " (separate email sent for each)"
                              if vips else "none"),
    ]
    dnc = [g["guest_code"] for g in guests if g["do_not_contact"]]
    if dnc:
        out.append("Asked not to be contacted: " + ", ".join(dnc))
    out += ["", "This report was sent to the host only. The caterer has not been contacted."]
    return "\n".join(out)


def tick(conn, mailer, interpreter, now=None):
    """One pass of background work. Safe to run repeatedly or concurrently."""
    now = now or utcnow()
    inbox_error = None
    try:
        items = mailer.fetch()
    except Exception as e:  # noqa: BLE001 - an unreachable inbox must not stop reminders or the deadline
        items, inbox_error = [], e
        log.warning("could not read the inbox: %s", e)
    for item in items:
        ingest_reply(conn, interpreter, mailer, message_id=item["message_id"], from_addr=item["from_addr"],
                     subject=item["subject"], body=item["body"], in_reply_to=item.get("in_reply_to"), now=now)
        stored = conn.execute("SELECT status FROM messages WHERE provider_message_id=?", (item["message_id"],)).fetchone()
        # Mark read only after it is stored, and only if it was an RSVP reply: in a shared Gmail inbox,
        # the host's unrelated mail stays unread for them. (Unmatched mail is skipped as a duplicate next time.)
        if item.get("ref") and stored and stored["status"] != "IGNORED":
            mailer.ack(item["ref"])
    for ev in conn.execute("SELECT * FROM events WHERE status='ACTIVE'").fetchall():
        if now >= parse_iso(ev["deadline_at"]):
            finalize(conn, ev["id"], mailer, now)
        else:
            send_due_reminders(conn, ev, now)
    flush_outbox(conn, mailer, now)
    if inbox_error:  # reported to Settings after the rest of the work is done
        raise RuntimeError(f"Could not read the inbox: {inbox_error}")


# ---------------------------------------------------------------- read models
def event_summary(conn, ev):
    guests = guests_of(conn, ev["id"])
    by = {}
    for g in guests:
        by[g["status"]] = by.get(g["status"], 0) + 1
    attending = [g for g in guests if g["status"] in ("ATTENDING", "CONFIRMED")]
    seats, projected_waitlist, _ = allocate(guests, ev["venue_capacity"], ev["plus_ones_allowed"])
    headcount = sum(seats.values())
    silent_vips = [g for g in guests if g["vip"] and g["status"] in ("INVITED", "CLARIFICATION_PENDING")]
    return {
        "invited": len(guests),
        "by_status": by,
        "attending_guests": len(attending),
        "plus_ones": headcount - len(seats),
        "requested_seats": sum(g["party_size"] for g in attending),
        "extras_unseated": sum(g["party_size"] - seats[g["id"]] for g in guests if g["id"] in seats),
        "vip_hold": sum(1 + allowance_of(g, ev["plus_ones_allowed"]) for g in silent_vips),
        "projected_seats": seats,
        "plus_ones_allowed": ev["plus_ones_allowed"],
        "pending": by.get("INVITED", 0) + by.get("CLARIFICATION_PENDING", 0),
        "headcount": headcount,
        "waitlist": len(projected_waitlist),
        "vip_total": sum(g["vip"] for g in guests),
        "vip_replied": sum(1 for g in guests if g["vip"] and g["first_reply_at"]),
        "vip_no_reply": [g["guest_code"] for g in guests if g["vip"] and not g["first_reply_at"]],
        "projected_waitlist_ids": projected_waitlist,
    }


def send_validation_failure(conn, mailer, parsed, filename, digest, now):
    """Tell the host what is wrong with the file (only if the file gave us a usable host address)."""
    ev = parsed.get("event") or {}
    host, code = ev.get("host_email"), ev.get("event_code")
    from .excel import CODE_RE, EMAIL_RE
    if not host or not EMAIL_RE.match(host) or not code or not CODE_RE.match(code):
        return False
    body = (f"The guest list {filename!r} for {code} could not be accepted, so no emails were sent to any guest.\n\n"
            "Please fix the following and upload it again:\n\n" + "\n".join(f"- {e}" for e in parsed["errors"]))
    with tx(conn):
        _queue(conn, None, None, "VALIDATION_ERROR", f"{code}:VALIDATION_ERROR:{digest}", host,
               f"[{code}] Guest list rejected: nothing was sent to guests", body, now)
    flush_outbox(conn, mailer, now)
    return True
