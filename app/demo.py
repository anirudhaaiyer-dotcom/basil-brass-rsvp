"""Sample events so the desk can be tried without a real guest list.

Everything goes through the real engine (mock mailer, built-in reader) with back-dated clocks, so the
numbers on screen come from the same code that runs live. All addresses are @example.com, and the events
are marked as samples so Settings can remove them in one go.
"""
import random
from datetime import timedelta

from . import engine
from .excel import email_flag
from .interpret import rules_interpret
from .mailer import MockMailer

NAMES = ("Neha Joshi|Arjun Mehta|Priya Kulkarni|Rahul Deshpande|Sana Shaikh|Vikram Rao|Ananya Iyer|Kabir Singh|Meera Nair|"
         "Rohan Patil|Ishita Bhatt|Aditya Kapoor|Tanvi Gokhale|Siddharth Menon|Zoya Qureshi|Nikhil Joshi|Aarti Sawant|"
         "Karan Malhotra|Pooja Hegde|Varun Khanna|Riya Chatterjee|Omkar Pawar|Farah Siddiqui|Harsh Vardhan|Shruti Ranade|"
         "Dev Banerjee|Kavya Reddy|Manish Agarwal|Lakshmi Pillai|Yash Thakur|Ayesha Khan|Gaurav Bhosale|Divya Shetty|"
         "Rehan Mirza|Anjali Deo|Parth Shah|Nandini Rao|Akash Jadhav|Simran Gill|Tejas Kelkar|Bhavna Oak|Imran Sheikh|"
         "Sneha Apte|Rajat Sinha|Maya Fernandes|Kunal Bapat|Jaya Murthy|Abhay Chitale|Leela Kamat|Sameer Wagh").split("|")

YES = ["Yes, I'll be there.", "Yes! Count me in.", "Yes, coming with my wife.", "Yes, I'll bring my husband. I'm vegetarian.",
       "Happy to join, plus 1. No dairy please.", "Yes, we are three of us.", "Yes I will attend. Jain food please.",
       "Yes, I'll be there. Vegan, thanks.", "Yes, coming with my colleague.", "Haan ji, biwi ke saath aaunga"]
NO = ["Sorry, I cannot attend.", "Unfortunately I won't be able to make it.", "I regret I have to miss this one."]
MAYBE = ["Maybe, let me check my calendar.", "Not sure yet, will confirm later.", "Possibly, depends on my flight."]


def make_event(conn, code, name, capacity, gap, window, n_guests, vips, started_min_ago, plan, seed, is_demo=True):
    rnd = random.Random(seed)
    now = engine.utcnow()
    t0 = now - timedelta(minutes=started_min_ago)
    guests = []
    for i in range(1, n_guests + 1):
        nm = NAMES[(i - 1 + seed) % len(NAMES)]
        email = nm.lower().replace(" ", ".") + "@example.com"
        guests.append({"guest_code": f"G{i:03d}", "name": nm, "email": email, "vip": i in vips,
                       "phone": "" if i % 7 == 0 else f"+9198{(seed * 7919 + i * 104729) % 100000000:08d}",
                       "email_flag": email_flag(email)})
    parsed = {"event": {"event_code": code, "name": name, "venue_capacity": capacity, "host_email": "host@example.com",
                        "reminder_gap_minutes": gap, "rsvp_window_minutes": window, "plus_ones_allowed": 1}, "guests": guests}
    eid = engine.create_draft(conn, parsed, f"{code}.xlsx", t0, is_demo=is_demo)
    mailer = MockMailer()
    engine.activate(conn, eid, mailer, t0)
    by_min = {}
    for code_, kind, minute in plan:
        text = {"yes": rnd.choice(YES), "no": rnd.choice(NO), "maybe": rnd.choice(MAYBE),
                "stop": "Please stop emailing me.", "unsure": "Still not sure, sorry."}[kind]
        by_min.setdefault(minute, []).append((code_, text))
    n = 0
    for m in range(1, started_min_ago + 1):
        at = t0 + timedelta(minutes=m)
        for c, t in by_min.get(m, []):
            g = conn.execute("SELECT email FROM guests WHERE event_id=? AND guest_code=?", (eid, c)).fetchone()
            n += 1
            engine.ingest_reply(conn, rules_interpret, mailer, message_id=f"<seed-{code}-{n}-{seed}@example.com>",
                                from_addr=g["email"], subject=f"Re: [{code}] Invitation to {name}", body=t, now=at)
        engine.tick(conn, mailer, rules_interpret, at)
    return eid


def load_samples(conn, prefix="DEMO"):
    """Three sample events: one closed, one closing soon with people to chase, one just started."""
    clear_samples(conn)
    rnd = random.Random(7)
    plan = [(f"G{i:03d}", "yes" if i % 5 else "no", rnd.randint(1, 40)) for i in range(1, 19)]
    plan += [("G019", "maybe", 12), ("G019", "unsure", 30)]
    make_event(conn, f"{prefix}-02", "Partner Appreciation Lunch, Koregaon Park", 24, 15, 45, 22, {1, 4, 21}, 50, plan, 3)
    plan = []
    for i in range(1, 37):
        if i in (3, 9, 14, 22, 27, 31, 35, 36):
            continue  # silent
        kind = "no" if i % 7 == 0 else "maybe" if i in (11, 19) else "stop" if i == 24 else "yes"
        plan.append((f"G{i:03d}", kind, rnd.randint(1, 70)))
    plan.append(("G019", "yes", 74))
    make_event(conn, f"{prefix}-03", "Founders' Dinner, JW Marriott Pune", 30, 25, 180, 36, {1, 3, 9, 18}, 78, plan, 11)
    plan = [(f"G{i:03d}", "yes" if i % 6 else "no", rnd.randint(1, 18)) for i in range(1, 29) if i % 3 == 0 or i < 5]
    make_event(conn, f"{prefix}-04", "Leadership Offsite, Lonavala", 24, 30, 120, 28, {2, 7, 15}, 20, plan, 23)


def clear_samples(conn):
    with engine.tx(conn):
        n = conn.execute("DELETE FROM events WHERE is_demo=1").rowcount
    return n
