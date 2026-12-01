"""HTTP API + background scheduler + static frontend."""
import hashlib
import io
import json
import logging
import os
import secrets
import threading
import time
from contextlib import asynccontextmanager
from pathlib import Path
from typing import List, Optional

from fastapi import APIRouter, Depends, FastAPI, File, HTTPException, Request, UploadFile
from fastapi.responses import FileResponse, PlainTextResponse, RedirectResponse, Response
from fastapi.security import HTTPBasic, HTTPBasicCredentials
from fastapi.staticfiles import StaticFiles
from starlette.concurrency import run_in_threadpool
from pydantic import BaseModel

from . import db, engine, gmail
from .excel import EMAIL_RE, EVENT_COLS, GUEST_COLS, annotate, email_flag, issues, parse_workbook
from .interpret import get_interpreter
from .mailer import get_mailer, new_message_id, parse_raw, parseaddr

def load_env_file(path):
    """Read KEY=VALUE lines from .env into os.environ without overriding variables already set.
    Values may be quoted; an unquoted value ends at ' #'. No shell expansion."""
    if not path or not os.path.isfile(path):
        return []
    loaded = []
    for line in open(path, encoding="utf-8"):
        line = line.strip()
        if not line or line.startswith("#") or "=" not in line:
            continue
        key, val = (x.strip() for x in line.split("=", 1))
        if key.startswith("export "):
            key = key[7:].strip()
        if val[:1] in ("'", '"') and val.find(val[0], 1) > 0:
            val = val[1:val.find(val[0], 1)]  # quoted: take what is inside, ignore any comment after it
        else:
            val = "" if val.startswith("#") else val.split(" #", 1)[0].strip()
        if key and key not in os.environ:
            os.environ[key] = val
            loaded.append(key)
    return loaded


load_env_file(os.environ.get("ENV_FILE", str(Path(__file__).resolve().parent.parent / ".env")))

logging.basicConfig(level=(os.environ.get("LOG_LEVEL") or "INFO"), format="%(asctime)s %(levelname)s %(name)s %(message)s")
log = logging.getLogger("basil.api")
MAX_UPLOAD_BYTES = 5 * 1024 * 1024
STATIC = Path(__file__).parent / "static"


class State:
    """Shared app state. SQLite connections are per thread (FastAPI runs sync endpoints in a thread pool,
    and one connection used from several threads at once can crash the process)."""
    local = threading.local()
    mailer = None
    interpreter = None
    lock = threading.Lock()  # one writer at a time across API + scheduler
    stop = threading.Event()
    last_tick = None
    last_tick_error = None
    last_lazy = float("-inf")  # so the first request after a cold start ticks


S = State()


def _conn():
    c = getattr(S.local, "c", None)
    if c is None:
        c = S.local.c = db.connect()
    return c


State.conn = property(lambda self: _conn())


ON_VERCEL = bool(os.environ.get("VERCEL"))
TICK_SECONDS = float(os.environ.get("TICK_SECONDS") or "10")
# Serverless (Vercel) has no long-lived process: tick on incoming API requests instead of a thread.
LAZY_TICK = (os.environ.get("LAZY_TICK") or ("1" if ON_VERCEL else "0")) == "1"


def tick_once(conn):
    try:
        with S.lock:
            engine.tick(conn, S.mailer, S.interpreter)
        S.last_tick, S.last_tick_error = engine.iso(engine.utcnow()), None
    except Exception as e:  # noqa: BLE001 - keep going; state lives in the DB
        S.last_tick, S.last_tick_error = engine.iso(engine.utcnow()), str(e)
        log.exception("scheduler tick failed")


def ensure_ready():
    if S.mailer is None:  # lifespan may not run on a serverless cold start
        S.mailer, S.interpreter = get_mailer(), get_interpreter()


def run_scheduler(interval):
    conn = db.connect()
    while not S.stop.wait(interval):
        tick_once(conn)


@asynccontextmanager
async def lifespan(app):
    S.local = threading.local()  # fresh connections for this app instance (tests start several)
    db.connect().close()          # create the schema once, up front
    S.mailer, S.interpreter = get_mailer(), get_interpreter()
    log.info("email: %s | interpreter: %s", S.mailer.provider, getattr(S.interpreter, "name", "?"))
    if not os.environ.get("APP_PASSWORD"):
        log.warning("APP_PASSWORD is not set: the app is unauthenticated. Only run it on localhost.")
    t = None
    if (os.environ.get("SCHEDULER_ENABLED") or ("0" if ON_VERCEL else "1")) == "1":
        S.stop.clear()
        t = threading.Thread(target=run_scheduler, args=(TICK_SECONDS,), daemon=True)
        t.start()
    yield
    S.stop.set()
    if t:
        t.join(timeout=5)


security = HTTPBasic(auto_error=False)


def auth(creds: HTTPBasicCredentials = Depends(security)):
    pw = os.environ.get("APP_PASSWORD")
    if not pw:
        return
    ok = creds and secrets.compare_digest(creds.username.encode(), b"host") and \
        secrets.compare_digest(creds.password.encode(), pw.encode())
    if not ok:
        raise HTTPException(401, "Sign in required", headers={"WWW-Authenticate": 'Basic realm="Basil & Brass"'})


app = FastAPI(title="Basil & Brass RSVP", lifespan=lifespan)


@app.middleware("http")
async def lazy_tick(request: Request, call_next):
    ensure_ready()
    path = request.url.path
    if LAZY_TICK and path.startswith("/api/") and not path.startswith(("/api/inbound", "/api/cron")) \
            and time.monotonic() - S.last_lazy >= TICK_SECONDS:
        S.last_lazy = time.monotonic()
        await run_in_threadpool(lambda: tick_once(_conn()))
    return await call_next(request)


@app.get("/api/cron/tick")
def cron_tick(request: Request):
    """Vercel Cron (or any free pinger) calls this so reminders and the close happen with nobody on the page."""
    secret = os.environ.get("CRON_SECRET")
    if secret and not secrets.compare_digest(request.headers.get("authorization", ""), f"Bearer {secret}"):
        raise HTTPException(401, "Bad cron secret")
    ensure_ready()
    tick_once(_conn())
    return {"ok": S.last_tick_error is None, "at": S.last_tick, "error": S.last_tick_error}
api = APIRouter(dependencies=[Depends(auth)])  # everything except the inbound webhook needs the host login


def rows(rs):
    return [dict(r) for r in rs]


def guest_out(g):
    d = dict(g)
    d["dietary"] = json.loads(d.pop("dietary_json"))
    d["email_flag"] = json.loads(d["email_flag"]) if d.get("email_flag") else None
    return d


UNDELIVERABLE = ("placeholder", "typo")


def rule_error(e):
    return HTTPException(409, str(e))


def now():
    return engine.utcnow()


@app.get("/api/health")
def health():
    return {"ok": True, "last_tick": S.last_tick, "last_tick_error": S.last_tick_error}


@api.get("/api/config")
def config():
    wa = S.mailer.whatsapp
    return {"whatsapp": "cloud" if (wa and wa.live) else "simulated" if wa else "none",
            "email_live": S.mailer.live, "provider": S.mailer.provider, "interpreter": getattr(S.interpreter, "name", "?"),
            "model": getattr(S.interpreter, "model", None), "from_addr": S.mailer.from_addr,
            "auth": bool(os.environ.get("APP_PASSWORD")), "tick_seconds": float((os.environ.get("TICK_SECONDS") or "10"))}


# ---------------------------------------------------------------- overview & follow-ups
def event_card(ev):
    s = engine.event_summary(S.conn, ev)
    s.pop("projected_waitlist_ids")
    nxt = {}
    if ev["status"] == "ACTIVE":
        for g in engine.guests_of(S.conn, ev["id"]):
            at = engine.next_reminder_at(ev, g)
            if at:
                nxt[at] = nxt.get(at, 0) + 1
    s["next_reminder"] = {"at": min(nxt), "count": nxt[min(nxt)]} if nxt else None
    s.pop("projected_seats", None)
    return {**{k: ev[k] for k in ("id", "event_code", "name", "status", "venue_capacity", "host_email",
                                   "reminder_gap_minutes", "rsvp_window_minutes", "activated_at", "deadline_at",
                                   "finalized_at", "created_at", "plus_ones_allowed", "is_demo")},
            "summary": s, "slots": engine.reply_slots(S.conn, ev)}


@api.get("/api/overview")
def overview():
    evs = S.conn.execute("SELECT * FROM events ORDER BY COALESCE(deadline_at, created_at) DESC").fetchall()
    cards = [event_card(ev) for ev in evs if ev["status"] != "DRAFT"]
    active = sorted([c for c in cards if c["status"] == "ACTIVE"], key=lambda c: c["deadline_at"])
    closed = [c for c in cards if c["status"] == "CLOSED"]
    fu = engine.followups(S.conn, now())
    needs_you = [f for f in fu if f["reason"] != "waiting"]
    recent = rows(S.conn.execute(
        "SELECT m.id, m.kind, m.created_at, m.outcome, m.status, m.body, g.guest_code, g.name, g.vip, e.event_code, e.id AS event_id"
        " FROM messages m JOIN guests g ON g.id=m.guest_id JOIN events e ON e.id=m.event_id"
        " WHERE m.direction='IN' ORDER BY m.id DESC LIMIT 6"))
    return {
        "totals": {
            "active": len(active), "closed": len(closed),
            "awaiting": sum(c["summary"]["pending"] for c in active),
            "invited_active": sum(c["summary"]["invited"] for c in active),
            "seated_active": sum(c["summary"]["headcount"] for c in active),
            "capacity_active": sum(c["venue_capacity"] for c in active),
            "needs_you": len(needs_you),
            "vip_silent": sum(1 for f in fu if f["reason"] in ("vip_silent", "vip_escalated")),
            "reasons": {k: sum(1 for f in needs_you if f["reason"] == k) for k in engine.FOLLOWUP if k != "waiting"},
        },
        "active": active, "closed": closed,
        "drafts": rows(S.conn.execute("SELECT e.id, e.event_code, e.name, e.created_at, e.venue_capacity, e.is_demo,"
                                      " (SELECT COUNT(*) FROM guests g WHERE g.event_id=e.id) AS guests"
                                      " FROM events e WHERE status='DRAFT' ORDER BY id DESC")),
        "followups": needs_you[:6], "recent_replies": recent,
    }


@api.get("/api/followups")
def followups_list():
    fu = engine.followups(S.conn, now())
    counts = {}
    for f in fu:
        counts[f["reason"]] = counts.get(f["reason"], 0) + 1
    return {"items": fu, "counts": counts, "labels": {k: v[1] for k, v in engine.FOLLOWUP.items()}}


# ---------------------------------------------------------------- upload & events
@api.post("/api/uploads")
async def upload(file: UploadFile = File(...)):
    data = await file.read(MAX_UPLOAD_BYTES + 1)
    name = Path(file.filename or "upload.xlsx").name
    if len(data) > MAX_UPLOAD_BYTES:
        raise HTTPException(413, {"errors": ["File is larger than 5 MB."]})
    if not name.lower().endswith((".xlsx", ".xlsm")):
        raise HTTPException(422, {"errors": [f'"{name}" is not an .xlsx file. Please upload the Excel template.'], "warnings": []})
    parsed = parse_workbook(data)
    with S.lock:
        if parsed["errors"]:
            notified = engine.send_validation_failure(S.conn, S.mailer, parsed, name, hashlib.sha256(data).hexdigest()[:16], now())
            raise HTTPException(422, {"errors": parsed["errors"], "warnings": parsed["warnings"], "host_notified": notified,
                                      "host_email": (parsed.get("event") or {}).get("host_email"), "issues": issues(parsed),
                                      "can_mark_up": annotate(data, parsed) is not None})
        try:
            eid = engine.create_draft(S.conn, parsed, name, now(), reuse_code=not S.mailer.live)
        except engine.RuleError as e:
            raise HTTPException(409, {"errors": [str(e)], "warnings": parsed["warnings"]})
    return {"id": eid, "warnings": parsed["warnings"]}


@api.post("/api/uploads/marked-up")
async def marked_up(file: UploadFile = File(...)):
    """The host's own workbook back, with every problem cell in red and a 'Problems found' sheet first."""
    data = await file.read(MAX_UPLOAD_BYTES + 1)
    if len(data) > MAX_UPLOAD_BYTES:
        raise HTTPException(413, "File is larger than 5 MB.")
    parsed = parse_workbook(data)
    out = annotate(data, parsed)
    if out is None:
        raise HTTPException(422, "This file can't be opened as an Excel workbook, so it can't be marked up.")
    stem = Path(file.filename or "guest-list").stem
    return Response(out, media_type="application/vnd.openxmlformats-officedocument.spreadsheetml.sheet",
                    headers={"Content-Disposition": f'attachment; filename="{stem}-to-fix.xlsx"'})


@api.post("/api/testlab")
async def testlab(files: List[UploadFile] = File(...)):
    """Check many workbooks at once, exactly like scripts/datasets.py. Nothing is saved or sent."""
    from .rehearsal import check_file
    if len(files) > 200:
        raise HTTPException(422, "Up to 200 files at a time.")
    out = []
    for f in files:
        data = await f.read(MAX_UPLOAD_BYTES + 1)
        name = Path(f.filename or "file.xlsx").name
        if len(data) > MAX_UPLOAD_BYTES:
            out.append({"file": name, "expected": None, "outcome": "rejected", "ok": False, "detail": "larger than 5 MB"})
            continue
        r = check_file(data, name)
        out.append({k: r[k] for k in ("file", "expected", "outcome", "ok", "detail")})
    return {"results": out, "passed": sum(r["ok"] for r in out), "total": len(out)}


@api.get("/api/template.xlsx")
def template():
    from openpyxl import Workbook
    wb = Workbook()
    ws = wb.active
    ws.title = "Guests"
    ws.append(GUEST_COLS + ["phone", "plus_ones"])
    ws.append(["G001", "Neha Joshi", "neha.joshi@example.com", "Yes", "+91 98765 43210", 2])
    ws.append(["G002", "Arjun Mehta", "arjun.mehta@example.com", "No", "", ""])
    ev = wb.create_sheet("Event")
    ev.append(EVENT_COLS + ["plus_ones_allowed"])
    ev.append(["EV-01", "Annual Client Dinner", 60, "host@example.com", 15, 45, 1])
    buf = io.BytesIO()
    wb.save(buf)
    return Response(buf.getvalue(), media_type="application/vnd.openxmlformats-officedocument.spreadsheetml.sheet",
                    headers={"Content-Disposition": 'attachment; filename="BasilBrass_Input_Template.xlsx"'})


@api.get("/api/events/{event_id}")
def event_detail(event_id: int):
    ev = engine.get_event(S.conn, event_id)
    if not ev:
        raise HTTPException(404, "Event not found")
    s = engine.event_summary(S.conn, ev)
    guests = [guest_out(g) for g in engine.guests_of(S.conn, event_id)]
    last_out = {r["guest_id"]: r for r in S.conn.execute(
        "SELECT guest_id, kind, created_at AS at FROM messages WHERE event_id=? AND direction='OUT' AND guest_id IS NOT NULL"
        " ORDER BY created_at, id", (event_id,))}  # later rows win: the latest email per guest
    raw = {g["id"]: g for g in engine.guests_of(S.conn, event_id)}
    contacts = engine.contact_log(S.conn, list(raw))
    for g in guests:
        lo = last_out.get(g["id"])
        g["last_email"] = {"kind": lo["kind"], "at": lo["at"]} if lo else None
        g["projected_waitlist"] = g["id"] in s["projected_waitlist_ids"]
        g["next_reminder_at"] = engine.next_reminder_at(ev, raw[g["id"]])
        g["can_nudge"] = engine.can_nudge(ev, raw[g["id"]])
        g["contact"] = contacts.get(g["id"])
        g["seats"] = g["seated_size"] if ev["status"] == "CLOSED" else s["projected_seats"].get(g["id"], 0)
        g["allowance_now"] = engine.allowance_of(raw[g["id"]], ev["plus_ones_allowed"])
    s.pop("projected_waitlist_ids")
    s.pop("projected_seats")
    audit = rows(S.conn.execute("SELECT a.*, g.guest_code FROM audit_log a LEFT JOIN guests g ON g.id=a.guest_id"
                                " WHERE a.event_id=? ORDER BY a.id DESC LIMIT 300", (event_id,)))
    failed = S.conn.execute("SELECT COUNT(*) FROM messages WHERE event_id=? AND status='FAILED'", (event_id,)).fetchone()[0]
    flagged = [g for g in guests if g["email_flag"]]
    return {"event": dict(ev), "summary": s, "guests": guests, "audit": audit,
            "slots": engine.reply_slots(S.conn, ev), "failed_emails": failed,
            "host_email_flag": email_flag(ev["host_email"]),
            "flags": {"undeliverable": sum(1 for g in flagged if g["email_flag"]["kind"] in UNDELIVERABLE),
                      "check": sum(1 for g in flagged if g["email_flag"]["kind"] not in UNDELIVERABLE)}}


@api.get("/api/events/{event_id}/messages")
def event_messages(event_id: int):
    ms = rows(S.conn.execute("SELECT m.*, g.guest_code, g.name AS guest_name FROM messages m LEFT JOIN guests g ON g.id=m.guest_id"
                             " WHERE m.event_id=? ORDER BY m.id DESC", (event_id,)))
    for m in ms:
        m["parsed"] = json.loads(m.pop("parsed_json")) if m.get("parsed_json") else None
    return ms


class ActivateIn(BaseModel):
    confirm_live: bool = False
    acknowledge_flags: bool = False


@api.post("/api/events/{event_id}/activate")
def activate(event_id: int, body: ActivateIn):
    if S.mailer.live and not body.confirm_live:
        raise HTTPException(400, "Live email is configured. Confirm that real invitations should be sent.")
    if S.mailer.live and not body.acknowledge_flags:
        bad = S.conn.execute("SELECT COUNT(*) FROM guests WHERE event_id=? AND (email_flag LIKE '%placeholder%' OR email_flag LIKE '%\"typo\"%')",
                             (event_id,)).fetchone()[0]
        if bad:
            raise HTTPException(400, f"{bad} guest email(s) look undeliverable. Fix the file, or confirm you want to send anyway.")
    with S.lock:
        try:
            engine.activate(S.conn, event_id, S.mailer, now())
        except engine.RuleError as e:
            raise rule_error(e)
    return {"ok": True}


@api.delete("/api/events/{event_id}")
def discard(event_id: int):
    with S.lock:
        try:
            engine.delete_draft(S.conn, event_id)
        except engine.RuleError as e:
            raise rule_error(e)
    return {"ok": True}


@api.post("/api/events/{event_id}/close")
def close(event_id: int):
    with S.lock:
        try:
            engine.close_now(S.conn, event_id, S.mailer, now())
        except engine.RuleError as e:
            raise rule_error(e)
    return {"ok": True}


class NudgeIn(BaseModel):
    guest_ids: List[int]
    channel: str = "email"


@api.post("/api/events/{event_id}/nudge")
def nudge(event_id: int, body: NudgeIn):
    if not body.guest_ids or len(body.guest_ids) > 500:
        raise HTTPException(422, "Choose between 1 and 500 guests.")
    with S.lock:
        try:
            sent = engine.nudge(S.conn, event_id, body.guest_ids, S.mailer, now(), body.channel)
        except engine.RuleError as e:
            raise rule_error(e)
    return {"sent": sent}


@api.post("/api/events/{event_id}/rehearse")
def rehearse_event(event_id: int):
    """Practice run of this event on a private copy: fake replies, fake clock, nothing is sent."""
    from .rehearsal import rehearse
    ev = engine.get_event(S.conn, event_id)
    if not ev:
        raise HTTPException(404, "Event not found")
    parsed = {"event": {k: ev[k] for k in ("event_code", "name", "venue_capacity", "host_email",
                                            "reminder_gap_minutes", "rsvp_window_minutes")},
              "guests": [{"guest_code": g["guest_code"], "name": g["name"], "email": g["email"], "vip": bool(g["vip"]),
                          "phone": g["phone"]} for g in engine.guests_of(S.conn, event_id)]}
    r = rehearse(parsed, seed=event_id)
    return {"ok": r["ok"], "checks": r["checks"], "summary": r["summary"], "report": r["report"]}


class ContactIn(BaseModel):
    guest_id: int
    channel: str
    note: str = ""


@api.post("/api/events/{event_id}/contact")
def contact(event_id: int, body: ContactIn):
    """The host tapped Call, WhatsApp or Email on a guest; keep a record so the list shows who was tried."""
    with S.lock:
        try:
            engine.record_contact(S.conn, event_id, body.guest_id, body.channel, now(), body.note)
        except engine.RuleError as e:
            raise rule_error(e)
    return {"ok": True}


class AllowanceIn(BaseModel):
    plus_ones: int


@api.post("/api/events/{event_id}/guests/{guest_id}/allowance")
def set_allowance(event_id: int, guest_id: int, body: AllowanceIn):
    """The host lets one guest bring more (or fewer) people than the event default."""
    if not 0 <= body.plus_ones <= engine.HARD_CAP_PLUS_ONES:
        raise HTTPException(422, f"Choose 0 to {engine.HARD_CAP_PLUS_ONES} extra guests.")
    with S.lock:
        with engine.tx(S.conn):
            ev = engine.get_event(S.conn, event_id)
            g = S.conn.execute("SELECT * FROM guests WHERE id=? AND event_id=?", (guest_id, event_id)).fetchone()
            if not ev or not g:
                raise HTTPException(404, "Guest not found")
            if ev["status"] == "CLOSED":
                raise HTTPException(409, "Seats were already allocated when replies closed.")
            S.conn.execute("UPDATE guests SET allowance=? WHERE id=?", (body.plus_ones, guest_id))
            engine.audit(S.conn, event_id, guest_id, "allowance", f"host set plus-ones allowed to {body.plus_ones}", now())
    return {"ok": True}


@api.post("/api/demo/load")
def demo_load():
    """Sample events to try the desk with. Test mode only, so nothing is ever sent to the sample addresses."""
    if S.mailer.live:
        raise HTTPException(403, "Sample events can only be loaded in test mode.")
    from .demo import load_samples
    with S.lock:
        load_samples(S.conn)
    return {"ok": True}


@api.post("/api/demo/clear")
def demo_clear():
    from .demo import clear_samples
    with S.lock:
        n = clear_samples(S.conn)
    return {"removed": n}


@api.post("/api/events/{event_id}/retry-failed")
def retry_failed(event_id: int):
    with S.lock:
        n = engine.retry_failed(S.conn, event_id, S.mailer, now())
    return {"retried": n}


class ReplyIn(BaseModel):
    guest_id: int
    body: str = ""
    source: Optional[str] = "phone"
    decision: Optional[str] = None      # ATTENDING | DECLINED: a structured answer picked by the host
    party_size: Optional[int] = None
    dietary: Optional[str] = None       # comma-separated labels


@api.post("/api/events/{event_id}/log-reply")
def log_reply(event_id: int, r: ReplyIn):
    """The host records an answer they got by phone, WhatsApp or in person."""
    source = r.source if r.source in ("phone", "whatsapp", "in person", "other") else "other"
    answer = None
    if r.decision:
        from .interpret import Dietary, Interpretation
        if r.decision not in ("ATTENDING", "DECLINED"):
            raise HTTPException(422, "Choose attending or declined.")
        party = r.party_size or 1
        if r.decision == "ATTENDING" and not 1 <= party <= 11:
            raise HTTPException(422, "Party size must be between 1 and 11 (the guest plus up to 10).")
        diet = [Dietary(label=d.strip()[:40], people=1) for d in (r.dietary or "").split(",") if d.strip()][:10]
        answer = Interpretation(attendance=r.decision, plus_ones=party - 1 if r.decision == "ATTENDING" else 0,
                                plus_ones_stated_clearly=True, dietary=diet, do_not_contact=False, contradictory=False,
                                confidence=1.0, reason=f"logged by host ({source})")
        summary = "Attending, party of %d" % party if r.decision == "ATTENDING" else "Declined"
        body = summary + (f". Dietary: {r.dietary}" if diet else "") + (f". Note: {r.body.strip()}" if r.body.strip() else "")
    else:
        body = r.body
        if not body.strip():
            raise HTTPException(422, "Pick an answer or write what the guest said.")
    if len(body) > 10000:
        raise HTTPException(422, "Keep the note under 10,000 characters.")
    with S.lock:
        try:
            outcome = engine.log_reply(S.conn, S.interpreter, S.mailer, event_id, r.guest_id, body, now(), source, answer)
        except engine.RuleError as e:
            raise rule_error(e)
    return {"outcome": outcome}


@api.post("/api/events/{event_id}/simulate-reply")
def simulate_reply(event_id: int, r: ReplyIn):
    """Test mode only: feed an email reply through the full inbound pipeline, matching included."""
    if S.mailer.live:
        raise HTTPException(403, "Simulated replies are disabled while live email is on. Use Log reply instead.")
    ev = engine.get_event(S.conn, event_id)
    g = S.conn.execute("SELECT * FROM guests WHERE id=? AND event_id=?", (r.guest_id, event_id)).fetchone()
    if not ev or not g:
        raise HTTPException(404, "Guest not found")
    if not r.body.strip() or len(r.body) > 10000:
        raise HTTPException(422, "Reply must be 1 to 10,000 characters.")
    with S.lock:
        outcome = engine.ingest_reply(S.conn, S.interpreter, S.mailer, message_id=new_message_id(),
                                      from_addr=g["email"], subject=f"Re: [{ev['event_code']}] Invitation to {ev['name']}",
                                      body=r.body, now=now())
    return {"outcome": outcome}


@api.get("/api/events/{event_id}/report.txt", response_class=PlainTextResponse)
def report(event_id: int):
    ev = engine.get_event(S.conn, event_id)
    if not ev or not ev["final_report"]:
        raise HTTPException(404, "The final report is generated when the RSVP window closes.")
    return PlainTextResponse(f"[{ev['event_code']}] Final headcount: {ev['name']}\n\n{ev['final_report']}\n",
                             headers={"Content-Disposition": f'attachment; filename="{ev["event_code"]}-final-headcount.txt"'})


# ---------------------------------------------------------------- settings
def _set(*names):
    return {n: bool(os.environ.get(n)) for n in names}


@api.get("/api/settings")
def settings():
    m = S.mailer
    return {
        "email": {"provider": m.provider, "live": m.live, "from": m.from_addr,
                  "keys": _set("RESEND_API_KEY", "MAIL_FROM", "MAIL_REPLY_TO", "SMTP_HOST", "SMTP_USER", "SMTP_PASSWORD", "SMTP_FROM")},
        "inbox": {"imap": bool(os.environ.get("IMAP_HOST")), "imap_host": os.environ.get("IMAP_HOST") or None,
                  "webhook": bool(os.environ.get("INBOUND_TOKEN")), "webhook_path": "/api/inbound?token=…"},
        "interpreter": {"name": getattr(S.interpreter, "name", "?"), "model": getattr(S.interpreter, "model", None),
                        "gemini_key": bool(os.environ.get("GEMINI_API_KEY")),
                        "paid_key": bool(os.environ.get("ANTHROPIC_API_KEY"))},
        "access": {"password_set": bool(os.environ.get("APP_PASSWORD"))},
        "gmail": {"on": m.provider == "gmail", "connected": bool(m.provider == "gmail" and m.load(S.conn)),
                  "account": getattr(m, "account", None), "allowed": os.environ.get("GMAIL_ACCOUNT") or None},
        "whatsapp": {"mode": "cloud" if (S.mailer.whatsapp and S.mailer.whatsapp.live) else "simulated" if S.mailer.whatsapp else "none",
                     "keys": _set("WHATSAPP_TOKEN", "WHATSAPP_PHONE_NUMBER_ID", "WHATSAPP_TEMPLATE")},
        "scheduler": {"tick_seconds": float((os.environ.get("TICK_SECONDS") or "10")), "last_tick": S.last_tick,
                      "last_error": S.last_tick_error},
    }


def _gmail_redirect(request: Request):
    proto = request.headers.get("x-forwarded-proto") or request.url.scheme
    return os.environ.get("GMAIL_REDIRECT_URI") or f"{proto}://{request.headers['host']}/api/gmail/callback"


@api.get("/api/gmail/connect")
def gmail_connect(request: Request):
    """Sends the host to Google's consent page. Only GMAIL_ACCOUNT can complete it (checked in the callback)."""
    if S.mailer.provider != "gmail":
        raise HTTPException(409, "Set EMAIL_MODE=gmail first")
    state = secrets.token_urlsafe(24)
    gmail.set_setting(S.conn, "oauth_state", state)
    return RedirectResponse(gmail.auth_url(_gmail_redirect(request), state))


@api.get("/api/gmail/callback")
def gmail_callback(request: Request, code: str = "", state: str = "", error: str = ""):
    expected = gmail.get_setting(S.conn, "oauth_state")
    if error or not code or not expected or not secrets.compare_digest(state, expected):
        return RedirectResponse("/#/settings?gmail=" + ("denied" if error else "bad-state"))
    gmail.set_setting(S.conn, "oauth_state", "")
    try:
        token, account = gmail.exchange_code(code, _gmail_redirect(request))
    except Exception as e:  # noqa: BLE001 - shown to the host, never the token
        log.warning("gmail connect failed: %s", e)
        return RedirectResponse("/#/settings?gmail=failed")
    gmail.set_setting(S.conn, "gmail_refresh_token", token)
    gmail.set_setting(S.conn, "gmail_account", account)
    S.mailer.connected(token, account)
    engine.audit(S.conn, None, None, "gmail_connected", account, now())
    return RedirectResponse("/#/settings?gmail=connected")


class TestEmailIn(BaseModel):
    to: str


@api.post("/api/settings/test-email")
def test_email(body: TestEmailIn):
    to = body.to.strip().lower()
    if not EMAIL_RE.match(to):
        raise HTTPException(422, "Enter a valid email address.")
    t = now()
    with S.lock:
        with engine.tx(S.conn):
            engine._queue(S.conn, None, None, "TEST", f"TEST:{engine.iso(t)}:{to}", to,
                          "[TEST] Basil & Brass RSVP email check",
                          "This is a test from your Basil & Brass RSVP desk. If you can read it, sending works.\n", t)
        engine.flush_outbox(S.conn, S.mailer, t)
        m = S.conn.execute("SELECT status, last_error FROM messages WHERE kind='TEST' ORDER BY id DESC LIMIT 1").fetchone()
    return {"status": m["status"], "error": m["last_error"], "live": S.mailer.live}


# ---------------------------------------------------------------- inbound webhook (no host login; token instead)
@app.post("/api/inbound")
async def inbound(request: Request, token: str = ""):
    """Guest replies forwarded by an email provider's inbound route (Resend, SendGrid Inbound Parse, Mailgun,
    Postmark...). Accepts JSON or a form post, or a raw RFC 822 message in an 'email' field."""
    expected = os.environ.get("INBOUND_TOKEN")
    if not expected:
        raise HTTPException(404, "Inbound webhook is not enabled")
    if not secrets.compare_digest(token.encode(), expected.encode()):
        raise HTTPException(401, "Bad token")
    ct = request.headers.get("content-type", "")
    data = await request.json() if "json" in ct else dict(await request.form())
    if isinstance(data.get("data"), dict):  # providers that wrap the email in {"type":..., "data": {...}}
        data = data["data"]
    if data.get("email") and isinstance(data["email"], str) and "\n" in data["email"]:
        item = parse_raw(data["email"].encode())
    else:
        sender = data.get("from") or data.get("sender") or data.get("From") or ""
        if isinstance(sender, dict):
            sender = sender.get("email", "")
        item = {"message_id": data.get("message_id") or data.get("Message-Id") or data.get("messageId") or new_message_id(),
                "from_addr": parseaddr(str(sender))[1].lower(),
                "subject": str(data.get("subject") or data.get("Subject") or ""),
                "body": str(data.get("text") or data.get("body-plain") or data.get("TextBody") or data.get("plain") or ""),
                "in_reply_to": data.get("in_reply_to") or data.get("In-Reply-To")}
    if not item["from_addr"] or not item["body"].strip():
        raise HTTPException(422, "Need at least a sender and a text body")
    with S.lock:
        outcome = engine.ingest_reply(S.conn, S.interpreter, S.mailer, message_id=item["message_id"],
                                      from_addr=item["from_addr"], subject=item["subject"], body=item["body"],
                                      in_reply_to=item.get("in_reply_to"), now=now())
    return {"outcome": outcome}


app.include_router(api)


@app.get("/", dependencies=[Depends(auth)])
def index():
    return FileResponse(STATIC / "index.html", headers={"Cache-Control": "no-cache"})  # always pick up new asset versions


app.mount("/static", StaticFiles(directory=STATIC), name="static")
