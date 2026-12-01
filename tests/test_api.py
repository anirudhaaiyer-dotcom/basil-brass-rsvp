import os
import tempfile

import pytest
from fastapi.testclient import TestClient

from tests.conftest import G, make_xlsx


@pytest.fixture
def client(monkeypatch):
    monkeypatch.setenv("DB_PATH", os.path.join(tempfile.mkdtemp(), "api.db"))
    monkeypatch.setenv("SCHEDULER_ENABLED", "0")
    monkeypatch.setenv("EMAIL_MODE", "mock")
    monkeypatch.setenv("APP_PASSWORD", "test-pass")
    monkeypatch.delenv("ANTHROPIC_API_KEY", raising=False)
    from app.main import app
    with TestClient(app) as c:
        c.auth = ("host", "test-pass")
        yield c


def up(c, data, name="guests.xlsx"):
    return c.post("/api/uploads", files={"file": (name, data, "application/octet-stream")})


def test_requires_auth(client):
    assert client.get("/api/overview", auth=("host", "wrong")).status_code == 401
    assert client.get("/api/overview").status_code == 200


def test_invalid_upload_sends_nothing_to_guests_and_tells_host(client):
    r = up(client, make_xlsx(guests=[["G001", "A", None, "No"]]))
    assert r.status_code == 422
    d = r.json()["detail"]
    assert any("email is empty" in e for e in d["errors"]) and d["host_notified"] is True
    from app.main import S
    msgs = S.conn.execute("SELECT kind, to_addr, subject FROM messages").fetchall()
    assert [(m["kind"], m["to_addr"]) for m in msgs] == [("VALIDATION_ERROR", "host@example.com")]
    assert msgs[0]["subject"].startswith("[EV-01]")
    assert client.get("/api/overview").json()["drafts"] == []


def test_non_xlsx_rejected(client):
    assert up(client, b"a,b", "guests.csv").status_code == 422


def test_full_flow(client):
    r = up(client, make_xlsx([G(1), G(2, "Yes"), G(3)], ["EV-07", "Offsite", 2, "host@example.com", 15, 45]))
    assert r.status_code == 200, r.text
    eid = r.json()["id"]
    d = client.get(f"/api/events/{eid}").json()
    assert d["event"]["status"] == "DRAFT" and len(d["guests"]) == 3
    assert client.post(f"/api/events/{eid}/activate", json={}).status_code == 200
    ids = {g["guest_code"]: g["id"] for g in client.get(f"/api/events/{eid}").json()["guests"]}
    out = client.post(f"/api/events/{eid}/simulate-reply", json={"guest_id": ids["G001"], "body": "Yes, with my wife. Vegetarian."}).json()
    assert "party of 2" in out["outcome"]
    client.post(f"/api/events/{eid}/simulate-reply", json={"guest_id": ids["G003"], "body": "Yes I'll be there"})
    d = client.get(f"/api/events/{eid}").json()
    assert d["summary"]["waitlist"] == 1 and d["summary"]["headcount"] == 2
    assert client.post(f"/api/events/{eid}/close").status_code == 200
    rep = client.get(f"/api/events/{eid}/report.txt")
    assert rep.status_code == 200 and "G001 | ATTENDING | 2" in rep.text and "G002 | NO_REPLY | 0" in rep.text
    kinds = [m["kind"] for m in client.get(f"/api/events/{eid}/messages").json()]
    assert kinds.count("ESCALATION") == 1 and kinds.count("FINAL_REPORT") == 1 and kinds.count("WAITLIST") == 1
    dash = client.get("/api/overview").json()
    assert dash["totals"]["closed"] == 1 and dash["closed"][0]["summary"]["headcount"] == 2
    assert [f["guest_code"] for f in dash["followups"]] == ["G002"]  # silent VIP stays on the host's list
    # test mode: the same event id can be uploaded again; the run that was sent becomes EV-07-run1
    assert up(client, make_xlsx([G(1)], ["EV-07", "Offsite", 2, "host@example.com", 15, 45])).status_code == 200
    assert client.get(f"/api/events/{eid}").json()["event"]["event_code"] == "EV-07-run1"


def test_index_served(client):
    assert "Basil" in client.get("/").text


def test_followups_nudge_and_log_reply(client):
    eid = up(client, make_xlsx([G(1), G(2, "Yes"), G(3)], ["EV-08", "Dinner", 10, "host@example.com", 15, 45])).json()["id"]
    client.post(f"/api/events/{eid}/activate", json={})
    ids = {g["guest_code"]: g["id"] for g in client.get(f"/api/events/{eid}").json()["guests"]}
    fu = client.get("/api/followups").json()
    assert fu["counts"] == {"vip_silent": 1, "waiting": 2}
    assert fu["items"][0]["guest_code"] == "G002" and fu["items"][0]["can_nudge"]
    # nudge twice uses both reminders; a third is refused silently
    for expected in (["G001"], ["G001"], []):
        assert client.post(f"/api/events/{eid}/nudge", json={"guest_ids": [ids["G001"]]}).json()["sent"] == expected
    fu = client.get("/api/followups").json()
    assert fu["counts"]["reminders_used"] == 1
    out = client.post(f"/api/events/{eid}/log-reply", json={"guest_id": ids["G001"], "decision": "ATTENDING",
                      "party_size": 2, "dietary": "Vegetarian", "body": "called him"}).json()
    assert "party of 2" in out["outcome"]
    g1 = next(g for g in client.get(f"/api/events/{eid}").json()["guests"] if g["guest_code"] == "G001")
    assert g1["dietary"] == [{"label": "Vegetarian", "people": 1}]
    out = client.post(f"/api/events/{eid}/log-reply", json={"guest_id": ids["G003"], "body": "Sorry, I cannot attend"}).json()
    assert out["outcome"].startswith("Declined")
    assert client.post(f"/api/events/{eid}/log-reply", json={"guest_id": ids["G003"], "decision": "ATTENDING", "party_size": 40}).status_code == 422
    kinds = [m["kind"] for m in client.get(f"/api/events/{eid}/messages").json()]
    assert kinds.count("REMINDER") == 2 and "LOGGED" in kinds


def test_inbound_webhook(client, monkeypatch):
    eid = up(client, make_xlsx([G(1)], ["EV-09", "Dinner", 10, "host@example.com", 15, 45])).json()["id"]
    client.post(f"/api/events/{eid}/activate", json={})
    assert client.post("/api/inbound?token=x", json={}).status_code == 404  # disabled without INBOUND_TOKEN
    monkeypatch.setenv("INBOUND_TOKEN", "s3cret")
    assert client.post("/api/inbound?token=wrong", json={}, auth=None).status_code == 401
    r = client.post("/api/inbound?token=s3cret", auth=None, json={"from": "Guest One <g001@example.com>",
                    "subject": "Re: [EV-09] Invitation", "text": "Sorry, I can't make it", "message_id": "<w1@x>"})
    assert r.status_code == 200 and "Declined" in r.json()["outcome"]
    r = client.post("/api/inbound?token=s3cret", auth=None, data={"from": "g001@example.com", "subject": "Re: [EV-09]",
                    "text": "Sorry, I can't make it", "message_id": "<w1@x>"})
    assert r.json()["outcome"] == "duplicate"


def test_settings_never_expose_secrets_and_test_email(client, monkeypatch):
    monkeypatch.setenv("RESEND_API_KEY", "re_should_not_leak")
    s = client.get("/api/settings")
    assert "re_should_not_leak" not in s.text and s.json()["email"]["keys"]["RESEND_API_KEY"] is True
    r = client.post("/api/settings/test-email", json={"to": "me@example.com"}).json()
    assert r["status"] == "SIMULATED" and r["live"] is False
    assert client.post("/api/settings/test-email", json={"to": "nope"}).status_code == 422


def test_template_download_is_valid(client):
    from app.excel import parse_workbook
    r = client.get("/api/template.xlsx")
    assert r.status_code == 200 and parse_workbook(r.content)["errors"] == []


def test_concurrent_requests_do_not_share_a_connection(client):
    """Regression: one SQLite connection shared by the request thread pool crashed the server (exit 139)."""
    import threading
    eid = up(client, make_xlsx([G(i) for i in range(1, 30)], ["EV-10", "Dinner", 20, "host@example.com", 15, 45])).json()["id"]
    client.post(f"/api/events/{eid}/activate", json={})
    errors = []

    def hit():
        for path in ["/api/overview", "/api/followups", f"/api/events/{eid}", f"/api/events/{eid}/messages"] * 5:
            r = client.get(path)
            if r.status_code != 200:
                errors.append((path, r.status_code))
    ts = [threading.Thread(target=hit) for _ in range(8)]
    [t.start() for t in ts]
    [t.join() for t in ts]
    assert errors == []


def test_env_file_loader(tmp_path, monkeypatch):
    from app.main import load_env_file
    f = tmp_path / ".env"
    f.write_text('# comment\nSMTP_FROM="Basil & Brass RSVP <rsvp@example.com>"   # sender\nSMTP_PORT=587          # tls\n'
                 "export IMAP_HOST=imap.gmail.com\nAPP_PASSWORD=keep-me\nEMPTY=\nBLANK=          # only a comment\n")
    monkeypatch.setenv("APP_PASSWORD", "already-set")
    for k in ("SMTP_FROM", "SMTP_PORT", "IMAP_HOST", "EMPTY", "BLANK"):
        monkeypatch.delenv(k, raising=False)
    loaded = load_env_file(str(f))
    assert os.environ["SMTP_FROM"] == "Basil & Brass RSVP <rsvp@example.com>"
    assert os.environ["SMTP_PORT"] == "587" and os.environ["IMAP_HOST"] == "imap.gmail.com"
    assert os.environ["APP_PASSWORD"] == "already-set" and "APP_PASSWORD" not in loaded
    assert os.environ["BLANK"] == "" and os.environ["EMPTY"] == ""
    for k in loaded:
        monkeypatch.delenv(k, raising=False)



def test_contact_and_whatsapp_endpoints(client):
    from openpyxl import Workbook
    import io
    wb = Workbook(); wb.remove(wb.active)
    ws = wb.create_sheet("Guests"); ws.append(["guest_id", "name", "email", "vip", "mobile"])
    ws.append(["G001", "Neha Joshi", "neha@example.com", "Yes", "98765 43210"])
    ev = wb.create_sheet("Event"); ev.append(["event_id", "event_name", "venue_capacity", "host_email", "reminder_gap_minutes", "rsvp_window_minutes"])
    ev.append(["EV-11", "Dinner", 10, "host@example.com", 15, 45])
    b = io.BytesIO(); wb.save(b)
    eid = up(client, b.getvalue()).json()["id"]
    client.post(f"/api/events/{eid}/activate", json={})
    gid = client.get(f"/api/events/{eid}").json()["guests"][0]["id"]
    assert client.get("/api/config").json()["whatsapp"] == "simulated"
    assert client.post(f"/api/events/{eid}/contact", json={"guest_id": gid, "channel": "call"}).status_code == 200
    assert client.post(f"/api/events/{eid}/contact", json={"guest_id": gid, "channel": "pigeon"}).status_code == 409
    g = client.get(f"/api/events/{eid}").json()["guests"][0]
    assert g["phone"] == "+919876543210" and g["contact"]["count"] == 1
    assert client.post(f"/api/events/{eid}/nudge", json={"guest_ids": [gid], "channel": "whatsapp"}).json()["sent"] == ["G001"]
    f = client.get("/api/followups").json()["items"][0]
    assert f["phone"] == "+919876543210" and f["reminders_sent"] == 1


def test_practice_run_on_a_draft_sends_nothing(client):
    eid = up(client, make_xlsx([G(i, "Yes" if i % 4 == 0 else "No") for i in range(1, 25)],
                               ["EV-12", "Dinner", 15, "host@example.com", 15, 45])).json()["id"]
    r = client.post(f"/api/events/{eid}/rehearse").json()
    assert r["ok"] and r["summary"]["guests"] == 24 and len(r["checks"]) >= 20
    assert client.get(f"/api/events/{eid}/messages").json() == []          # nothing queued or sent
    assert client.get(f"/api/events/{eid}").json()["event"]["status"] == "DRAFT"



def test_marked_up_file_and_issues_for_a_rejected_upload(client):
    from openpyxl import load_workbook
    import io
    bad = make_xlsx(guests=[["G001", "A", "", "Yes"]])
    d = up(client, bad).json()["detail"]
    assert d["can_mark_up"] and d["issues"][0]["field"] == "email" and d["issues"][0]["row"] == 2
    r = client.post("/api/uploads/marked-up", files={"file": ("list.xlsx", bad, "application/octet-stream")})
    assert r.status_code == 200 and "list-to-fix.xlsx" in r.headers["content-disposition"]
    assert load_workbook(io.BytesIO(r.content)).sheetnames[0] == "Problems found"


def test_testlab_checks_many_files(client):
    files = [("files", ("valid-a.xlsx", make_xlsx([G(i) for i in range(1, 9)], ["EV-20", "D", 6, "host@example.com", 15, 45]), "application/octet-stream")),
             ("files", ("invalid-b.xlsx", make_xlsx(guests=[]), "application/octet-stream"))]
    r = client.post("/api/testlab", files=files).json()
    assert r["total"] == 2 and r["passed"] == 2 and [x["outcome"] for x in r["results"]] == ["rehearsed", "rejected"]


def test_allowance_override_and_flags_in_detail(client):
    eid = up(client, make_xlsx([["G001", "A", "a@gmial.com", "Yes"], ["G002", "B", "b@example.com", "No"]],
                               ["EV-21", "D", 10, "host@company.in", 15, 45])).json()["id"]
    d = client.get(f"/api/events/{eid}").json()
    assert d["flags"] == {"undeliverable": 2, "check": 0}
    assert d["guests"][0]["email_flag"]["suggestion"] == "a@gmail.com"
    gid = d["guests"][0]["id"]
    assert client.post(f"/api/events/{eid}/guests/{gid}/allowance", json={"plus_ones": 3}).status_code == 200
    assert client.get(f"/api/events/{eid}").json()["guests"][0]["allowance_now"] == 3
    assert client.post(f"/api/events/{eid}/guests/{gid}/allowance", json={"plus_ones": 9}).status_code == 422


def test_sample_events_load_and_clear(client):
    assert client.post("/api/demo/load").status_code == 200
    ov = client.get("/api/overview").json()
    assert len(ov["active"]) == 2 and len(ov["closed"]) == 1 and all(e["is_demo"] for e in ov["active"])
    assert client.post("/api/demo/clear").json()["removed"] == 3
    assert client.get("/api/overview").json()["active"] == []


def test_serverless_tick_on_request_and_cron(client, monkeypatch):
    """On Vercel there is no scheduler thread: API requests and the cron endpoint run the tick."""
    from app import main
    r = up(client, make_xlsx([G(1)], ["EV-09", "Lunch", 5, "host@example.com", 15, 45]))
    eid = r.json()["id"]
    client.post(f"/api/events/{eid}/activate", json={})
    main.S.conn.execute("UPDATE messages SET status='PENDING' WHERE kind='INVITE'")  # as if not yet flushed
    monkeypatch.setattr(main, "LAZY_TICK", True)
    monkeypatch.setattr(main.S, "last_lazy", float("-inf"))
    client.get("/api/overview")
    assert main.S.conn.execute("SELECT status FROM messages WHERE kind='INVITE'").fetchone()["status"] == "SIMULATED"
    monkeypatch.setenv("CRON_SECRET", "c1")
    client.auth = None  # the cron caller sends only its bearer token
    assert client.get("/api/cron/tick").status_code == 401
    assert client.get("/api/cron/tick", headers={"authorization": "Bearer c1"}).json()["ok"] is True


def test_gmail_oauth_connect_send_and_read(monkeypatch):
    """Connect Gmail with Google sign-in: only GMAIL_ACCOUNT may connect; then mail goes out via the Gmail API."""
    import base64
    from app import gmail
    monkeypatch.setenv("DB_PATH", os.path.join(tempfile.mkdtemp(), "g.db"))
    monkeypatch.setenv("SCHEDULER_ENABLED", "0")
    for k, v in {"EMAIL_MODE": "gmail", "GOOGLE_CLIENT_ID": "cid", "GOOGLE_CLIENT_SECRET": "cs",
                 "GMAIL_ACCOUNT": "host@school.test"}.items():
        monkeypatch.setenv(k, v)
    monkeypatch.delenv("APP_PASSWORD", raising=False)
    who, calls = {"email": "intruder@gmail.com"}, []

    def fake(url, data=None, token=None, body=None):
        calls.append((url, body))
        if url == gmail.TOKEN:
            return {"access_token": "at", "refresh_token": "rt", "expires_in": 3600}
        if url.endswith("/profile"):
            return {"emailAddress": who["email"]}
        if "/messages?" in url:
            return {"messages": [{"id": "m1"}]}
        if url.endswith("format=raw"):
            raw = b"From: Riya <riya@x.test>\r\nSubject: Re: [EV-01] Hi\r\nMessage-ID: <r1@x>\r\n\r\nYes!"
            return {"raw": base64.urlsafe_b64encode(raw).decode().rstrip("=")}
        return {}
    monkeypatch.setattr(gmail, "_post", fake)
    from app.main import app, S
    with TestClient(app) as c:
        assert c.get("/api/settings").json()["gmail"] == {"on": True, "connected": False, "account": None, "allowed": "host@school.test"}
        r = c.get("/api/gmail/connect", follow_redirects=False)
        assert r.status_code == 307 and "login_hint=host%40school.test" in r.headers["location"]
        state = gmail.get_setting(S.conn, "oauth_state")
        assert "bad-state" in c.get("/api/gmail/callback?code=x&state=nope", follow_redirects=False).headers["location"]
        assert "failed" in c.get(f"/api/gmail/callback?code=x&state={state}", follow_redirects=False).headers["location"]  # wrong account
        c.get("/api/gmail/connect", follow_redirects=False)
        who["email"] = "host@school.test"
        r = c.get(f"/api/gmail/callback?code=x&state={gmail.get_setting(S.conn, 'oauth_state')}", follow_redirects=False)
        assert r.headers["location"].endswith("gmail=connected")
        assert c.get("/api/settings").json()["gmail"]["account"] == "host@school.test"
        S.mailer.send("g@x.test", "[EV-01] Hi", "Hello", "<m@x>")
        sent = [b for u, b in calls if u.endswith("/messages/send")][0]
        assert b"To: g@x.test" in base64.urlsafe_b64decode(sent["raw"])
        assert S.mailer.fetch() == [] and not any("/messages?" in u for u, _ in calls)  # no open event: no calls
        S.conn.execute("INSERT INTO events(event_code, name, venue_capacity, host_email, reminder_gap_minutes,"
                       " rsvp_window_minutes, status, created_at) VALUES ('EV-01','D',5,'h@x.test',15,45,'ACTIVE','t')")
        S.mailer._last_fetch = 0
        got = S.mailer.fetch()
        q = [u for u, _ in calls if "/messages?" in u][0]
        assert got[0]["subject"] == "Re: [EV-01] Hi" and "subject%3A%22EV-01%22" in q
        S.mailer._last_fetch = 0
        assert S.mailer.fetch() == []          # the same message is not opened twice
