"""Rehearse an event end to end, offline, and check every rule of the brief.

Runs on an in-memory database with the mock mailer and a fake clock: invitations, realistic guest
replies (yes with plus-ones and dietary needs, no, maybe then clear or still unclear, "stop emailing
me", silence, a change of mind, a late reply), a duplicate delivery, an email from a stranger and a
three-minute email outage, then the close. Nothing is sent anywhere.

Used by `scripts/datasets.py check` for whole folders of test workbooks and by the app's
"Rehearse" button on a draft event.
"""
import random
import re
from datetime import datetime, timedelta, timezone

from . import db, engine
from .interpret import rules_interpret
from .mailer import MockMailer

T0 = datetime(2026, 1, 15, 4, 30, tzinfo=timezone.utc)  # 10:00 IST
FINAL = {"CONFIRMED", "DECLINED", "WAITLISTED", "NO_REPLY", "UNCLEAR"}
LINE_RE = re.compile(r"^(\S+) \| (ATTENDING|DECLINED|WAITLISTED|NO_REPLY|UNCLEAR) \| (\d+)$")

from .reply_bank import CASES as BANK  # realistic replies (formal, casual, Hinglish, emoji, signatures)

# (text, party size, dietary labels)
YES = [(t, p, d) for t, k, p, d, dnc in BANK if k == "A" and not dnc and p <= 5]
NO = [t for t, k, p, d, dnc in BANK if k == "D" and not dnc]
MAYBE = [t for t, k, p, d, dnc in BANK if k == "U" and not dnc and not d]
STOP = [t for t, k, p, d, dnc in BANK if k == "U" and dnc]
PLANS = [("yes", 40), ("no", 14), ("maybe_yes", 7), ("maybe_unclear", 5), ("maybe_silent", 3), ("dnc", 4),
         ("silent", 19), ("yes_then_no", 3), ("late", 3), ("no_then_yes", 2)]


def _plan(rng, guests, window):
    kinds = [k for k, w in PLANS for _ in range(w)]
    plan = {}
    for g in guests:
        kind = rng.choice(kinds)
        t1 = rng.randint(1, max(1, window - 2))
        t2 = min(window - 1, t1 + rng.randint(1, max(1, window // 3)))
        steps = []
        expect = {}
        if kind == "yes":
            text, party, diet = rng.choice(YES)
            steps = [(t1, text)]
            expect = {"intent": "coming", "party": party, "diet": diet}
        elif kind == "no":
            steps, expect = [(t1, rng.choice(NO))], {"intent": "not_coming"}
        elif kind == "maybe_yes":
            text, party, diet = rng.choice(YES)
            steps = [(t1, rng.choice(MAYBE)), (t2, text)] if t2 > t1 else [(t1, text)]
            expect = {"intent": "coming", "party": party, "diet": diet} if t2 > t1 else {"intent": "coming", "party": party, "diet": diet}
        elif kind == "maybe_unclear":
            steps = [(t1, rng.choice(MAYBE)), (t2, "Still not sure, sorry.")] if t2 > t1 else [(t1, rng.choice(MAYBE))]
            expect = {"intent": "unclear"}
        elif kind == "maybe_silent":
            steps, expect = [(t1, rng.choice(MAYBE))], {"intent": "unclear"}
        elif kind == "dnc":
            steps, expect = [(t1, rng.choice(STOP))], {"intent": "unclear", "dnc": True}
        elif kind == "silent":
            expect = {"intent": "no_reply"}
        elif kind == "yes_then_no":
            text, party, diet = rng.choice(YES)
            steps = [(t1, text), (t2, rng.choice(NO))] if t2 > t1 else [(t1, rng.choice(NO))]
            expect = {"intent": "not_coming"}
        elif kind == "no_then_yes":
            text, party, diet = rng.choice(YES)
            steps = [(t1, rng.choice(NO)), (t2, text)] if t2 > t1 else [(t1, text)]
            expect = {"intent": "coming", "party": party, "diet": diet}
        elif kind == "late":
            steps, expect = [(window + 3, rng.choice(YES)[0])], {"intent": "no_reply"}
        plan[g["guest_code"]] = {"kind": kind, "steps": steps, **expect}
    return plan


def _expected_allocation(rows, capacity, default_allowance):
    """Independent re-computation of the seating policy: VIPs first, then first reply; each guest with
    their allowance as one unbroken party; extras beyond allowances only from the seats left. -> {code: seats}"""
    want = sorted([r for r in rows if r["status"] in ("CONFIRMED", "WAITLISTED")],
                  key=lambda r: (-r["vip"], r["first_reply_at"] or "9", r["guest_code"]))
    allow = {r["guest_code"]: min(5, r["allowance"] if r["allowance"] is not None else default_allowance) for r in want}
    left, seats = capacity, {}
    for r in want:
        core = min(r["party_size"], 1 + allow[r["guest_code"]])
        if core <= left:
            left -= core
            seats[r["guest_code"]] = core
    for r in want:
        if r["guest_code"] in seats and r["party_size"] > seats[r["guest_code"]]:
            take = min(r["party_size"] - seats[r["guest_code"]], left)
            left -= take
            seats[r["guest_code"]] += take
    return seats


def rehearse(parsed, seed=1, outage=True):
    """-> {"ok": bool, "checks": [{"name", "ok", "detail"}], "summary": {...}, "report": str}"""
    rng = random.Random(seed)
    ev_in, guests = parsed["event"], parsed["guests"]
    code, window, cap = ev_in["event_code"], ev_in["rsvp_window_minutes"], ev_in["venue_capacity"]
    conn = db.connect(":memory:")
    mailer = MockMailer()
    eid = engine.create_draft(conn, parsed, "rehearsal.xlsx", T0)
    engine.activate(conn, eid, mailer, T0)
    plan = _plan(rng, guests, window)
    by_minute = {}
    for gc, p in plan.items():
        for t, text in p["steps"]:
            by_minute.setdefault(t, []).append((gc, text))
    emails = {g["guest_code"]: g["email"] for g in guests}
    dup_target = next(((m, gc, t) for m, lst in sorted(by_minute.items()) for gc, t in lst), None)
    n = 0
    outage_at = 2 if outage and window > 6 else None
    for minute in range(1, window + 25):
        now = T0 + timedelta(minutes=minute)
        mailer.fail = outage_at is not None and outage_at <= minute < outage_at + 3
        for gc, text in by_minute.get(minute, []):
            n += 1
            mid = f"<r{n}@guest.example.com>"
            engine.ingest_reply(conn, rules_interpret, mailer, message_id=mid, from_addr=emails[gc],
                                subject=f"Re: [{code}] Invitation to {ev_in['name']}", body=text, now=now)
            if dup_target and (minute, gc, text) == dup_target:  # the same email delivered twice
                engine.ingest_reply(conn, rules_interpret, mailer, message_id=mid, from_addr=emails[gc],
                                    subject=f"Re: [{code}] Invitation", body=text, now=now)
        if minute == 1:  # a stranger writes in about the event
            engine.ingest_reply(conn, rules_interpret, mailer, message_id="<stranger@x.example.com>",
                                from_addr="stranger@elsewhere.example.com", subject=f"Re: [{code}] Invitation",
                                body="Sorry, I cannot attend.", now=now)
        engine.tick(conn, mailer, rules_interpret, now)

    ev = engine.get_event(conn, eid)
    rows = engine.guests_of(conn, eid)
    out = conn.execute("SELECT * FROM messages WHERE direction='OUT' ORDER BY id").fetchall()
    inbound = conn.execute("SELECT * FROM messages WHERE direction='IN'").fetchall()
    deadline = engine.parse_iso(ev["deadline_at"])
    checks = []

    def check(name, ok, detail=""):
        checks.append({"name": name, "ok": bool(ok), "detail": "" if ok else detail})

    by_guest = {r["guest_code"]: r for r in rows}
    to_guest = {}
    for m in out:
        if m["guest_id"]:
            to_guest.setdefault(m["guest_id"], []).append(m)
    host = ev["host_email"]
    allowed = set(emails.values()) | {host}
    first_reply = {r["guest_code"]: r["first_reply_at"] for r in rows}

    invites = [m for m in out if m["kind"] == "INVITE"]
    check("Every guest invited exactly once", len(invites) == len(rows) and
          {m["to_addr"] for m in invites} == set(emails.values()), f"{len(invites)} invitations for {len(rows)} guests")
    bad_subj = [m["subject"] for m in out if not m["subject"].startswith(f"[{code}]")]
    check("Every email subject starts with the event ID", not bad_subj, f"{bad_subj[:3]}")
    stray = sorted({m["to_addr"] for m in out} - allowed)
    check("Only guests and the host are emailed (never the caterer)", not stray, f"{stray[:3]}")
    over, late_rem, after_reply, after_stop = [], [], [], []
    for r in rows:
        rem = [m for m in to_guest.get(r["id"], []) if m["kind"] == "REMINDER"]
        if len(rem) > 2:
            over.append(r["guest_code"])
        for m in rem:
            at = m["created_at"]
            if engine.parse_iso(at) >= deadline:
                late_rem.append(r["guest_code"])
            if first_reply[r["guest_code"]] and at > first_reply[r["guest_code"]]:
                after_reply.append(r["guest_code"])
        if r["do_not_contact"]:
            stop_at = conn.execute("SELECT MIN(at) a FROM audit_log WHERE guest_id=? AND action='do_not_contact'", (r["id"],)).fetchone()["a"]
        elif r["status"] == "DECLINED":  # their final answer is no (an earlier no that became yes doesn't count)
            stop_at = conn.execute("SELECT MAX(at) a FROM audit_log WHERE guest_id=? AND detail LIKE '%-> DECLINED%'", (r["id"],)).fetchone()["a"]
        else:
            stop_at = None
        if stop_at and any(m["created_at"] > stop_at for m in to_guest.get(r["id"], [])):
            after_stop.append(r["guest_code"])
    check("No guest gets more than two reminders", not over, f"{over[:5]}")
    check("No reminder after the RSVP window closes", not late_rem, f"{late_rem[:5]}")
    check("No reminder after a guest has replied", not after_reply, f"{after_reply[:5]}")
    check("Nothing sent after a decline or a do-not-contact request", not after_stop, f"{after_stop[:5]}")
    multi_clar = [r["guest_code"] for r in rows if sum(m["kind"] == "CLARIFY" for m in to_guest.get(r["id"], [])) > 1]
    check("At most one clarification email per guest", not multi_clar, f"{multi_clar[:5]}")
    check("Window closed and every guest has a final status", ev["status"] == "CLOSED" and all(r["status"] in FINAL for r in rows),
          f"event {ev['status']}, statuses {sorted({r['status'] for r in rows} - FINAL)}")
    seated_seats = sum(r["seated_size"] for r in rows if r["status"] == "CONFIRMED")
    check("Venue capacity is never exceeded (plus-ones included)", seated_seats <= cap, f"{seated_seats} seated for {cap}")
    expected = _expected_allocation(rows, cap, ev["plus_ones_allowed"])
    actual = {r["guest_code"]: r["seated_size"] for r in rows if r["status"] == "CONFIRMED"}
    check("Seats follow VIP first, then reply order; allowances before extras", expected == actual,
          f"differs for {sorted(k for k in set(expected) | set(actual) if expected.get(k) != actual.get(k))[:5]}")
    allow = lambda r: min(5, r["allowance"] if r["allowance"] is not None else ev["plus_ones_allowed"])  # noqa: E731
    cores = sum(min(r["seated_size"], 1 + allow(r)) for r in rows if r["status"] == "CONFIRMED")
    could_fit = [r["guest_code"] for r in rows if r["status"] == "WAITLISTED" and min(r["party_size"], 1 + allow(r)) <= cap - cores]
    check("No invited guest is waitlisted while extra guests take seats", not could_fit, f"{could_fit[:5]}")
    part_mail = {m["to_addr"] for m in out if m["kind"] == "PARTIAL"}
    part_expect = {r["email"] for r in rows if r["status"] == "CONFIRMED" and r["seated_size"] < r["party_size"] and not r["do_not_contact"]}
    check("Guests whose extra guests didn't fit are told", part_mail == part_expect, f"sent {len(part_mail)}, expected {len(part_expect)}")
    wl_mail = {m["to_addr"] for m in out if m["kind"] == "WAITLIST"}
    wl_expect = {r["email"] for r in rows if r["status"] == "WAITLISTED" and not r["do_not_contact"]}
    check("Every waitlisted guest is told (unless they opted out)", wl_mail == wl_expect, f"sent {len(wl_mail)}, expected {len(wl_expect)}")
    esc = [m for m in out if m["kind"] == "ESCALATION"]
    silent_vips = {r["guest_code"] for r in rows if r["vip"] and r["status"] == "NO_REPLY"}
    check("One escalation per silent VIP, to the host, titled [ID] ESCALATION [guest]",
          {m["subject"] for m in esc} == {f"[{code}] ESCALATION [{g}]" for g in silent_vips} and all(m["to_addr"] == host for m in esc)
          and len(esc) == len(silent_vips), f"{len(esc)} escalations for {len(silent_vips)} silent VIPs")
    rep = [m for m in out if m["kind"] == "FINAL_REPORT"]
    check("Exactly one final report, to the host, titled [ID] Final headcount",
          len(rep) == 1 and rep[0]["to_addr"] == host and rep[0]["subject"] == f"[{code}] Final headcount", f"{len(rep)} reports")
    if rep:
        lines = rep[0]["body"].splitlines()[:len(rows)]
        parsed_lines = [LINE_RE.match(x) for x in lines]
        order_ok = [m.group(1) if m else None for m in parsed_lines] == sorted(by_guest)
        vals_ok = all(m and int(m.group(3)) == (by_guest[m.group(1)]["seated_size"] if by_guest[m.group(1)]["status"] == "CONFIRMED" else 0)
                      and (m.group(2) == "ATTENDING") == (by_guest[m.group(1)]["status"] == "CONFIRMED") for m in parsed_lines)
        total = re.search(r"Total headcount \(guests \+ plus-ones\): (\d+)", rep[0]["body"])
        check("Report: one 'ID | STATUS | party' line per guest", order_ok and vals_ok, "line format or values differ")
        check("Report: total headcount equals the seated party sizes", total and int(total.group(1)) == seated_seats,
              f"report says {total and total.group(1)}, seated {seated_seats}")
        diet = {}
        for r in rows:
            if r["status"] == "CONFIRMED":
                for d in __import__("json").loads(r["dietary_json"]):
                    diet[d["label"]] = diet.get(d["label"], 0) + max(1, min(int(d.get("people") or 1), r["seated_size"]))
        got = dict(re.findall(r"^  ([^:\n]+): (\d+)$", rep[0]["body"].split("Dietary requirements")[1].split("\n\n")[0], re.M))
        check("Report: dietary counts come from seated guests only", {k: int(v) for k, v in got.items()} == diet, f"{got} vs {diet}")
    ids = [m["provider_message_id"] for m in inbound]
    check("A reply delivered twice is processed once", len(ids) == len(set(ids)))
    stranger = [m for m in inbound if m["from_addr"] == "stranger@elsewhere.example.com"]
    check("An email from a stranger changes nothing", stranger and stranger[0]["status"] == "IGNORED")
    stuck = [m["kind"] for m in out if m["status"] not in ("SIMULATED", "SENT")]
    check("Every email went out, including after the outage", not stuck, f"{len(stuck)} not sent: {stuck[:3]}")
    wrong = []
    for gc, p in plan.items():
        r = by_guest[gc]
        intent = p.get("intent")
        if intent == "coming" and not (r["status"] in ("CONFIRMED", "WAITLISTED") and r["party_size"] == p["party"]
                                       and sorted(d["label"] for d in __import__("json").loads(r["dietary_json"])) == sorted(p["diet"])):
            wrong.append(f"{gc} {p['kind']}: {r['status']} party {r['party_size']}")
        elif intent == "not_coming" and r["status"] != "DECLINED":
            wrong.append(f"{gc} {p['kind']}: {r['status']}")
        elif intent == "unclear" and r["status"] != "UNCLEAR":
            wrong.append(f"{gc} {p['kind']}: {r['status']}")
        elif intent == "no_reply" and r["status"] != "NO_REPLY":
            wrong.append(f"{gc} {p['kind']}: {r['status']}")
    check("Every reply was understood as the guest meant it", not wrong, "; ".join(wrong[:5]))

    count = lambda s: sum(r["status"] == s for r in rows)  # noqa: E731
    summary = {"event": code, "guests": len(rows), "capacity": cap, "seated_seats": seated_seats,
               "confirmed": count("CONFIRMED"), "declined": count("DECLINED"), "waitlisted": count("WAITLISTED"),
               "no_reply": count("NO_REPLY"), "unclear": count("UNCLEAR"), "vip_escalations": len(esc),
               "emails_out": len(out), "replies_in": len(inbound)}
    return {"ok": all(c["ok"] for c in checks), "checks": checks, "summary": summary,
            "report": ev["final_report"] or ""}


def check_file(data, name, seed=1):
    """One workbook through upload checks and, if accepted, the full rehearsal.
    A name starting with "valid"/"invalid" states what should happen. -> result row"""
    from .excel import parse_workbook
    low = name.lower()
    expect = "valid" if low.startswith("valid") else "invalid" if low.startswith("invalid") else None
    try:
        parsed = parse_workbook(data)
    except Exception as e:  # noqa: BLE001 - a crash is itself a failure to report
        return {"file": name, "expected": expect, "outcome": "CRASH", "ok": False, "detail": f"reading crashed: {e!r}"}
    if parsed["errors"]:
        return {"file": name, "expected": expect, "outcome": "rejected", "ok": expect != "valid",
                "detail": " | ".join(parsed["errors"][:3]) + (" …" if len(parsed["errors"]) > 3 else ""),
                "errors": parsed["errors"]}
    if expect == "invalid":
        return {"file": name, "expected": expect, "outcome": "accepted", "ok": False, "detail": "should have been rejected"}
    try:
        r = rehearse(parsed, seed=seed)
    except Exception as e:  # noqa: BLE001
        return {"file": name, "expected": expect, "outcome": "CRASH", "ok": False, "detail": f"rehearsal crashed: {e!r}"}
    failed = [c for c in r["checks"] if not c["ok"]]
    s = r["summary"]
    flagged = sum(1 for g in parsed["guests"] if g.get("email_flag"))
    return {"file": name, "expected": expect, "outcome": "rehearsed", "ok": not failed,
            "detail": "; ".join(f"{c['name']}: {c['detail']}" for c in failed) or
            f"{s['guests']} guests, {s['seated_seats']}/{s['capacity']} seats, {s['waitlisted']} waitlisted, "
            f"{s['vip_escalations']} VIP escalations, {len(r['checks'])} checks passed"
            + (f", {flagged} suspicious emails flagged" if flagged else ""),
            "warnings": parsed["warnings"]}
