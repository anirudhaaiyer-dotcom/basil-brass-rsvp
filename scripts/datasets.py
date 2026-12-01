"""Generate test workbooks and check a whole folder of them, end to end, offline.

    .venv/bin/python -m scripts.datasets make  datasets/generated          # 120 varied workbooks
    .venv/bin/python -m scripts.datasets check datasets/generated          # run every file, write a report
    .venv/bin/python -m scripts.datasets check path/to/your/90-files       # the same, on your own files

A file whose name starts with "valid" must be accepted and must pass every lifecycle check; a file
whose name starts with "invalid" must be rejected (and nothing may be sent). Other names: accepted
files are rehearsed and checked, rejected files are listed with their reasons.
Writes <folder>/_report.md and <folder>/_report.csv. Exit code 1 if anything failed.
"""
import csv
import io
import os
import random
import sys
import time

sys.path.insert(0, os.path.dirname(os.path.dirname(os.path.abspath(__file__))))

from openpyxl import Workbook  # noqa: E402

from app.rehearsal import check_file  # noqa: E402

FIRST = ["Neha", "Arjun", "Priya", "Rahul", "Sana", "Vikram", "Ananya", "Kabir", "Meera", "Rohan", "Ishita", "Aditya",
         "Tanvi", "Siddharth", "Zoya", "Nikhil", "Aarti", "Karan", "Pooja", "Varun", "Riya", "Omkar", "Farah", "Harsh"]
LAST = ["Joshi", "Mehta", "Kulkarni", "Deshpande", "Shaikh", "Rao", "Iyer", "Singh", "Nair", "Patil", "Bhatt", "Kapoor",
        "Gokhale", "Menon", "Qureshi", "Sawant", "Malhotra", "Hegde", "Khanna", "Pawar", "Siddiqui", "Ranade"]
EVENT_HDR = ["event_id", "event_name", "venue_capacity", "host_email", "reminder_gap_minutes", "rsvp_window_minutes"]
GUEST_HDR = ["guest_id", "name", "email", "vip"]


def _save(path, sheets):
    wb = Workbook()
    wb.remove(wb.active)
    for title, rows in sheets:
        ws = wb.create_sheet(title)
        for r in rows:
            ws.append(r)
    wb.save(path)


def _guests(rng, n, vip_share, phone=False, style=0):
    rows = []
    for i in range(1, n + 1):
        f, l = rng.choice(FIRST), rng.choice(LAST)
        email = f"{f}.{l}.{i}@example.com".lower()
        if style == 1 and i % 3 == 0:
            email = email.upper()
        if style == 2 and i % 4 == 0:
            email = f"{f} {l} <{email}>"
        vip = rng.random() < vip_share
        vip_val = (["Yes", "No"], ["Y", "N"], ["TRUE", "FALSE"], [1, 0], ["✓", ""])[style % 5][0 if vip else 1]
        row = [f"G{i:03d}", f"{f} {l}", email, vip_val]
        if phone:
            row.append(rng.choice([f"98{rng.randint(10000000, 99999999)}", f"+91 9{rng.randint(100000000, 999999999)}", ""]))
        rows.append(row)
    return rows


def make(out, count=120, seed=42):
    os.makedirs(out, exist_ok=True)
    rng = random.Random(seed)
    sizes = [1, 3, 8, 15, 25, 40, 60, 80, 100, 120, 150]
    timings = [(15, 45), (10, 60), (20, 120), (5, 20), (30, 90), (2, 10), (15, 31), (40, 100), (1, 5), (25, 75)]
    made = 0
    # ---------------- valid workbooks, many shapes
    for i in range(count - 30):
        n = sizes[i % len(sizes)]
        gap, win = timings[i % len(timings)]
        cap = max(1, int(n * rng.choice([0.4, 0.7, 1.0, 1.5, 2.5])))
        vip_share = rng.choice([0, 0.05, 0.15, 0.3, 1.0 if n <= 3 else 0.2])
        style = i % 8
        code = f"EV-{i + 1:03d}"
        ev = [code, f"Client Dinner {i + 1}", cap, "host@example.com", gap, win]
        phone = style in (3, 5, 7)
        guests = _guests(rng, n, vip_share, phone, style)
        ghdr = GUEST_HDR + (["phone"] if phone else [])
        if style == 0:
            sheets = [("Guests", [ghdr] + guests), ("Event", [EVENT_HDR, ev])]
        elif style == 1:  # title rows, a notes column and blank rows
            sheets = [("Guests", [["Basil & Brass guest list"], [], ghdr + ["notes"]] + [g + [""] for g in guests] + [[], [None, None, None, None, None, "Total"]]),
                      ("Event", [EVENT_HDR, ev])]
        elif style == 2:  # friendly headers
            sheets = [("Guest List", [["Guest ID", "Full Name", "Email Address", "VIP?"]] + guests),
                      ("Event Details", [["Event ID", "Event Name", "Capacity", "Host Email", "Reminder gap (minutes)", "RSVP window (minutes)"], ev])]
        elif style == 3:  # sideways event sheet, mobile column
            sheets = [("Guests", [GUEST_HDR + ["Mobile"]] + guests), ("Event", [[h, v] for h, v in zip(EVENT_HDR, ev)])]
        elif style == 4:  # unnamed sheets, event first
            sheets = [("Sheet1", [EVENT_HDR, ev]), ("Sheet2", [ghdr] + guests)]
        elif style == 5:  # numbers written as text
            ev2 = ev[:2] + [f"{cap} seats", "Host@Example.com", f"{gap} mins", f"{win} minutes"]
            sheets = [("guests", [ghdr] + guests), ("event", [EVENT_HDR, ev2])]
        elif style == 6:  # extra columns in between
            sheets = [("Guests", [["guest_id", "salutation", "name", "company", "email", "vip"]] +
                       [[g[0], "Mr/Ms", g[1], "Acme Pvt Ltd", g[2], g[3]] for g in guests]), ("Event", [EVENT_HDR + ["notes"], ev + ["rooftop"]])]
        else:  # canonical with phone
            sheets = [("Guests", [ghdr] + guests), ("Event", [EVENT_HDR, ev])]
        _save(os.path.join(out, f"valid-{i + 1:03d}-{n}guests-style{style}.xlsx"), sheets)
        made += 1

    # ---------------- invalid workbooks: one rule broken each (some broken in several ways)
    base_g = _guests(random.Random(7), 6, 0.3)
    base_e = ["EV-900", "Broken Dinner", 20, "host@example.com", 15, 45]

    def inv(name, sheets=None, raw=None):
        nonlocal made
        p = os.path.join(out, f"invalid-{made + 1:03d}-{name}.xlsx")
        if raw is not None:
            open(p, "wb").write(raw)
        else:
            _save(p, sheets)
        made += 1

    G = lambda rows: ("Guests", [GUEST_HDR] + rows)  # noqa: E731
    E = lambda row: ("Event", [EVENT_HDR, row])  # noqa: E731
    cases = [
        ("missing-guests-sheet", [E(base_e)]),
        ("missing-event-sheet", [G(base_g)]),
        ("empty-guest-list", [G([]), E(base_e)]),
        ("guest-without-email", [G(base_g[:2] + [["G010", "No Mail", "", "No"]]), E(base_e)]),
        ("guest-without-id", [G(base_g[:2] + [["", "No Id", "noid@example.com", "No"]]), E(base_e)]),
        ("guest-without-name", [G(base_g[:2] + [["G011", "", "noname@example.com", "No"]]), E(base_e)]),
        ("host-email-missing", [G(base_g), E(base_e[:3] + ["", 15, 45])]),
        ("host-email-malformed", [G(base_g), E(base_e[:3] + ["host.example.com", 15, 45])]),
        ("guest-email-malformed", [G(base_g[:2] + [["G012", "Bad Mail", "bad@", "No"]]), E(base_e)]),
        ("duplicate-guest-id", [G(base_g + [[base_g[0][0], "Copy", "copy@example.com", "No"]]), E(base_e)]),
        ("duplicate-email", [G(base_g + [["G013", "Twin", base_g[0][2], "No"]]), E(base_e)]),
        ("capacity-zero", [G(base_g), E(base_e[:2] + [0] + base_e[3:])]),
        ("capacity-text", [G(base_g), E(base_e[:2] + ["lots"] + base_e[3:])]),
        ("capacity-missing", [G(base_g), E(base_e[:2] + [None] + base_e[3:])]),
        ("capacity-negative", [G(base_g), E(base_e[:2] + [-5] + base_e[3:])]),
        ("gap-not-shorter-than-window", [G(base_g), E(base_e[:4] + [45, 45])]),
        ("gap-missing", [G(base_g), E(base_e[:4] + [None, 45])]),
        ("window-missing", [G(base_g), E(base_e[:4] + [15, None])]),
        ("window-fraction", [G(base_g), E(base_e[:4] + [15, 44.5])]),
        ("event-id-missing", [G(base_g), E([None] + base_e[1:])]),
        ("event-id-bad-characters", [G(base_g), E(["[EV]/1"] + base_e[1:])]),
        ("event-name-missing", [G(base_g), E(base_e[:1] + [None] + base_e[2:])]),
        ("two-event-rows", [G(base_g), ("Event", [EVENT_HDR, base_e, ["EV-901"] + base_e[1:]])]),
        ("vip-value-unknown", [G(base_g[:2] + [["G014", "Maybe Vip", "mv@example.com", "perhaps"]]), E(base_e)]),
        ("email-column-missing", [("Guests", [["guest_id", "name", "vip"]] + [[g[0], g[1], g[3]] for g in base_g]), E(base_e)]),
        ("event-columns-missing", [G(base_g), ("Event", [["event_id", "event_name"], ["EV-1", "X"]])]),
        ("many-problems-at-once", [G([["", "", "", "x"], ["G1", "A", "a@", "Yes"]]), E([None, None, 0, "", 0, 0])]),
    ]
    for name, sheets in cases:
        inv(name, sheets)
    inv("corrupted-file", raw=bytes(random.Random(3).getrandbits(8) for _ in range(2000)))
    inv("old-xls-format", raw=b"\xd0\xcf\x11\xe0\xa1\xb1\x1a\xe1" + b"\0" * 512)
    inv("empty-file", raw=b"")
    return made


def check(folder, seed=1):
    files = sorted(f for f in os.listdir(folder) if f.lower().endswith((".xlsx", ".xlsm", ".xls")) and not f.startswith(("~$", "_")))
    results = []
    t0 = time.time()
    for f in files:
        r = check_file(open(os.path.join(folder, f), "rb").read(), f, seed)
        results.append({k: r[k] for k in ("file", "expected", "outcome", "ok", "detail")})
    took = time.time() - t0
    bad = [r for r in results if not r["ok"]]
    with open(os.path.join(folder, "_report.csv"), "w", newline="") as fh:
        w = csv.DictWriter(fh, fieldnames=["file", "expected", "outcome", "ok", "detail"])
        w.writeheader()
        w.writerows(results)
    with open(os.path.join(folder, "_report.md"), "w") as fh:
        fh.write(f"# Dataset check: {folder}\n\n{len(results)} files in {took:.1f}s. "
                 f"**{len(results) - len(bad)} passed, {len(bad)} failed.**\n\n")
        fh.write("| File | Expected | Outcome | OK | Detail |\n|---|---|---|---|---|\n")
        for r in results:
            fh.write(f"| {r['file']} | {r['expected'] or '—'} | {r['outcome']} | {'yes' if r['ok'] else '**NO**'} | {r['detail'].replace('|', '/')} |\n")
    print(f"{len(results)} files, {len(results) - len(bad)} passed, {len(bad)} failed ({took:.1f}s). Report: {folder}/_report.md")
    for r in bad[:20]:
        print(f"  FAIL {r['file']}: {r['detail']}")
    return 0 if not bad else 1


if __name__ == "__main__":
    if len(sys.argv) < 3 or sys.argv[1] not in ("make", "check"):
        print(__doc__)
        sys.exit(2)
    if sys.argv[1] == "make":
        print(f"wrote {make(sys.argv[2])} workbooks to {sys.argv[2]}")
    else:
        sys.exit(check(sys.argv[2], seed=int(sys.argv[3]) if len(sys.argv) > 3 else 1))
