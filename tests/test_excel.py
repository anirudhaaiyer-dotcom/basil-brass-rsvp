import io
import os

import pytest

from app.excel import parse_workbook
from tests.conftest import TEMPLATE, make_xlsx


def errs(data):
    return parse_workbook(data)["errors"]


@pytest.mark.skipif(not os.path.exists(TEMPLATE), reason="supplied template not on this machine")
def test_supplied_template_is_valid():
    r = parse_workbook(open(TEMPLATE, "rb").read())
    assert r["errors"] == []
    ev = {k: r["event"][k] for k in ("event_code", "name", "venue_capacity", "host_email", "reminder_gap_minutes", "rsvp_window_minutes", "plus_ones_allowed")}
    assert ev == {"event_code": "EV-01", "name": "Annual Client Dinner", "venue_capacity": 60, "host_email": "host@example.com",
                  "reminder_gap_minutes": 15, "rsvp_window_minutes": 45, "plus_ones_allowed": 1}
    g = r["guests"][0]
    assert (g["guest_code"], g["name"], g["email"], g["vip"], g["phone"], g["plus_ones"]) == ("G001", "Neha Joshi", "neha.joshi@example.com", True, "", None)
    # the template's own addresses are placeholders: accepted, but flagged so nobody mistakes them for real ones
    assert g["email_flag"]["kind"] == "placeholder" and r["event"]["host_email_flag"]["kind"] == "placeholder"


def test_valid_upload():
    r = parse_workbook(make_xlsx())
    assert r["errors"] == [] and len(r["guests"]) == 1


def test_missing_guests_sheet():
    assert 'Missing sheet "Guests".' in errs(make_xlsx(sheets=("Event",)))


def test_missing_event_sheet():
    assert 'Missing sheet "Event".' in errs(make_xlsx(sheets=("Guests",)))


def test_empty_guest_list():
    assert "Guests sheet has no guests." in errs(make_xlsx(guests=[]))


def test_missing_guest_email():
    e = errs(make_xlsx(guests=[["G001", "Neha", None, "Yes"]]))
    assert any("row 2: email is empty" in x for x in e)


def test_missing_guest_id_and_name():
    e = errs(make_xlsx(guests=[[None, None, "a@example.com", "No"]]))
    assert any("guest_id is empty" in x for x in e) and any("name is empty" in x for x in e)


def test_invalid_guest_email():
    assert any("not a valid email" in x for x in errs(make_xlsx(guests=[["G001", "N", "neha.example.com", "No"]])))


def test_missing_host_email():
    e = errs(make_xlsx(event=["EV-01", "Dinner", 60, None, 15, 45]))
    assert any("host_email is empty" in x for x in e)


def test_duplicate_guest_id():
    e = errs(make_xlsx(guests=[["G001", "A", "a@example.com", "No"], ["g001", "B", "b@example.com", "No"]]))
    assert any('duplicate guest_id "g001"' in x for x in e)


def test_duplicate_email_rejected():
    e = errs(make_xlsx(guests=[["G001", "A", "a@example.com", "No"], ["G002", "B", "A@example.com", "No"]]))
    assert any("already used on row 2" in x for x in e)


@pytest.mark.parametrize("cap", [0, -5, "sixty", 12.5, None])
def test_invalid_venue_capacity(cap):
    assert any("venue_capacity" in x for x in errs(make_xlsx(event=["EV-01", "D", cap, "h@example.com", 15, 45])))


def test_missing_event_id_and_name():
    e = errs(make_xlsx(event=[None, None, 60, "h@example.com", 15, 45]))
    assert any("event_id is empty" in x for x in e) and any("event_name is empty" in x for x in e)


def test_invalid_reminder_and_window():
    assert any("reminder_gap_minutes must be" in x for x in errs(make_xlsx(event=["EV-01", "D", 60, "h@example.com", 0, 45])))
    assert any("rsvp_window_minutes must be" in x for x in errs(make_xlsx(event=["EV-01", "D", 60, "h@example.com", 15, "x"])))
    assert any("must be shorter than" in x for x in errs(make_xlsx(event=["EV-01", "D", 60, "h@example.com", 45, 45])))


def test_bad_vip_value():
    assert any("vip must be Yes or No" in x for x in errs(make_xlsx(guests=[["G001", "A", "a@example.com", "Maybe"]])))


def test_missing_columns():
    e = errs(make_xlsx(guest_header=["guest_id", "name", "vip"]))
    assert any("missing column(s): email" in x for x in e)


def test_two_event_rows_rejected():
    from openpyxl import load_workbook
    import io
    wb = load_workbook(io.BytesIO(make_xlsx()))
    wb["Event"].append(["EV-02", "Other", 10, "h@example.com", 5, 20])
    buf = io.BytesIO()
    wb.save(buf)
    assert any("exactly one event row" in x for x in errs(buf.getvalue()))


def test_corrupted_file():
    e = errs(b"this is not an excel file")
    assert len(e) == 1 and "could not be opened" in e[0]


def test_reports_all_errors_at_once():
    e = errs(make_xlsx(guests=[["G001", "", "", "x"]], event=["EV-01", "", 0, "", 15, 45]))
    assert len(e) >= 5


def test_sheet_names_case_insensitive_and_blank_rows_skipped():
    r = parse_workbook(make_xlsx(guests=[["G001", "A", "a@example.com", "yes"], [None, None, None, None]]))
    assert r["errors"] == [] and len(r["guests"]) == 1


# ---------------------------------------------------------------- tolerance for real-world sheets
import io as _io
from openpyxl import Workbook as _WB
from app.excel import normalize_phone


def _book(sheets):
    wb = _WB()
    wb.remove(wb.active)
    for title, rows in sheets.items():
        ws = wb.create_sheet(title)
        for r in rows:
            ws.append(r)
    b = _io.BytesIO()
    wb.save(b)
    return b.getvalue()


def test_header_variants_title_rows_extra_columns_and_notes():
    data = _book({
        "Guest List": [["Basil & Brass guest list"], [], ["Guest ID", "Full Name", "Email Address", "VIP?", "Mobile", "Notes"],
                       ["G001", "  Neha   Joshi ", "Neha Joshi <Neha.Joshi@Example.com>", "✓", "98765 43210", "table 1"],
                       ["G 002", "Arjun Mehta", "mailto:arjun@example.com", "No", "", ""],
                       [None, None, None, None, None, "Total: 2"]],
        "Event Details": [["Event ID", "Event Name", "Capacity", "Host Email", "Reminder gap (minutes)", "RSVP window (minutes)"],
                          ["EV-07", "Gala", "60 seats", "HOST@example.com", "15 mins", 45]],
    })
    r = parse_workbook(data)
    assert r["errors"] == []
    assert {k: r["event"][k] for k in ("event_code", "name", "venue_capacity", "host_email", "reminder_gap_minutes", "rsvp_window_minutes")} == \
        {"event_code": "EV-07", "name": "Gala", "venue_capacity": 60, "host_email": "host@example.com", "reminder_gap_minutes": 15, "rsvp_window_minutes": 45}
    g = r["guests"][0]
    assert (g["guest_code"], g["name"], g["email"], g["vip"], g["phone"]) == ("G001", "Neha Joshi", "neha.joshi@example.com", True, "+919876543210")
    assert r["guests"][1]["guest_code"] == "G-002" and r["guests"][1]["email"] == "arjun@example.com"
    assert any('was read as "G-002"' in w for w in r["warnings"]) and any("skipped" in w for w in r["warnings"])


def test_sideways_event_sheet():
    data = _book({"Guests": [["guest_id", "name", "email", "vip"], ["G001", "A", "a@example.com", "Yes"]],
                  "Event": [["event_id", "EV-09"], ["event_name", "Offsite"], ["venue_capacity", 30], ["host_email", "h@example.com"],
                            ["reminder_gap_minutes", 10], ["rsvp_window_minutes", 40]]})
    r = parse_workbook(data)
    assert r["errors"] == [] and r["event"]["event_code"] == "EV-09" and r["event"]["venue_capacity"] == 30


def test_unnamed_sheets_found_by_headers():
    data = _book({"Sheet1": [["guest_id", "name", "email", "vip"], ["G001", "A", "a@example.com", "Yes"]],
                  "Sheet2": [["event_id", "event_name", "venue_capacity", "host_email", "reminder_gap_minutes", "rsvp_window_minutes"],
                             ["EV-01", "D", 10, "h@example.com", 15, 45]]})
    r = parse_workbook(data)
    assert r["errors"] == [] and any('as the Guests sheet' in w for w in r["warnings"])


def test_old_xls_gets_a_clear_message():
    assert "save it as .xlsx" in parse_workbook(b"\xd0\xcf\x11\xe0\xa1\xb1\x1a\xe1" + b"\0" * 100)["errors"][0]


def test_bad_phone_is_a_warning_not_an_error():
    data = _book({"Guests": [["guest_id", "name", "email", "vip", "phone"], ["G001", "A", "a@example.com", "Yes", "12"]],
                  "Event": [EVENT, ["EV-01", "D", 10, "h@example.com", 15, 45]]})
    r = parse_workbook(data)
    assert r["errors"] == [] and r["guests"][0]["phone"] == "" and any("phone numbers look wrong" in w for w in r["warnings"])


EVENT = ["event_id", "event_name", "venue_capacity", "host_email", "reminder_gap_minutes", "rsvp_window_minutes"]


@pytest.mark.parametrize("raw,expected", [("9876543210", "+919876543210"), ("+44 20 7946 0958", "+442079460958"),
                                          ("09876543210", "+919876543210"), ("0091 98765 43210", "+919876543210"),
                                          ("", ""), ("123", "")])
def test_normalize_phone(raw, expected):
    assert normalize_phone(raw)[0] == expected



@pytest.mark.parametrize("email,kind,fix", [
    ("neha@example.com", "placeholder", None), ("a@gmial.com", "typo", "a@gmail.com"), ("a@gmail.con", "typo", "a@gmail.com"),
    ("a@gmal.com", "typo", "a@gmail.com"), ("a@hotmial.com", "typo", "a@hotmail.com"), ("info@company.in", "shared", None),
    ("x@mailinator.com", "disposable", None), ("a@yahoo.co.in", None, None), ("riya.k@tcs.com", None, None)])
def test_suspicious_emails_are_flagged(email, kind, fix):
    from app.excel import email_flag
    f = email_flag(email)
    assert (f["kind"] if f else None) == kind and (f["suggestion"] if f else None) == fix


def test_plus_one_allowances_read_and_capped():
    data = _book({"Guests": [["guest_id", "name", "email", "vip", "plus ones"], ["G001", "A", "a@x.com", "Yes", 3], ["G002", "B", "b@x.com", "No", 9],
                             ["G003", "C", "c@x.com", "No", ""], ["G004", "D", "d@x.com", "No", 0]],
                  "Event": [EVENT + ["plus_ones_allowed"], ["EV-01", "D", 10, "h@x.com", 15, 45, 2]]})
    r = parse_workbook(data)
    assert r["errors"] == [] and r["event"]["plus_ones_allowed"] == 2
    assert [g["plus_ones"] for g in r["guests"]] == [3, 5, None, 0] and any("capped at 5" in w for w in r["warnings"])


def test_rejected_file_comes_back_marked_up():
    from openpyxl import load_workbook
    from app.excel import annotate
    data = make_xlsx(guests=[["G001", "A", "", "Yes"], ["G001", "B", "b@x.com", "No"]], event=["EV-01", "D", 0, "h@x.com", 15, 45])
    r = parse_workbook(data)
    wb = load_workbook(io.BytesIO(annotate(data, r)))
    assert wb.sheetnames[0] == "Problems found" and wb["Problems found"].max_row == 1 + len(r["errors"])
    assert wb["Guests"]["C2"].comment and "email is empty" in wb["Guests"]["C2"].comment.text
    assert wb["Guests"]["A3"].comment and "duplicate guest_id" in wb["Guests"]["A3"].comment.text
    assert wb["Event"]["C2"].comment and "venue_capacity" in wb["Event"]["C2"].comment.text
