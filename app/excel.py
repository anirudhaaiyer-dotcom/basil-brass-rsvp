"""Parse and validate the Basil & Brass input workbook (sheets: Guests, Event).

Strict about what the brief requires (both sheets, guests with ID, name and email, an event with ID,
name, capacity, host email and sane timings). Tolerant about how a real spreadsheet spells them:
header variants ("Email Address", "VIP?", "Capacity"), title rows above the header, extra columns,
notes or total rows, a sideways key/value Event sheet, "Name <email>" cells, "60 seats".

Returns every problem at once. Nothing is written and no email is sent unless `errors` is empty.
"""
import difflib
import io
import re
import zipfile

from openpyxl import load_workbook

EMAIL_RE = re.compile(r"^[^@\s<>\"',;]+@[A-Za-z0-9-]+(\.[A-Za-z0-9-]+)*\.[A-Za-z]{2,}$")
CODE_RE = re.compile(r"^[A-Za-z0-9_-]{1,40}$")  # used inside [..] subject tags, so keep it plain
GUEST_COLS = ["guest_id", "name", "email", "vip"]
EVENT_COLS = ["event_id", "event_name", "venue_capacity", "host_email",
              "reminder_gap_minutes", "rsvp_window_minutes"]
VIP_VALUES = {"yes": True, "y": True, "true": True, "1": True, "vip": True, "✓": True, "✔": True,
              "no": False, "n": False, "false": False, "0": False, "": False, "-": False}
MAX_GUESTS = 2000

GUEST_ALIASES = {
    "guest_id": {"guest_id", "guestid", "id", "guest_no", "guest_number", "guest_code", "guest_ref"},
    "name": {"name", "guest_name", "full_name", "guest_full_name"},
    "email": {"email", "email_address", "e_mail", "e_mail_address", "email_id", "mail", "guest_email", "emailid"},
    "vip": {"vip", "is_vip", "vip_guest", "vip_status", "vip_y_n", "vip_yes_no"},
    "phone": {"phone", "phone_number", "phone_no", "mobile", "mobile_number", "mobile_no", "whatsapp",
              "whatsapp_number", "whatsapp_no", "contact", "contact_number", "contact_no", "cell", "telephone"},
    "plus_ones": {"plus_ones", "plus_ones_allowed", "allowance", "guests_allowed", "max_plus_ones", "plus_one", "extra_guests_allowed"},
}
EVENT_ALIASES = {
    "event_id": {"event_id", "eventid", "event_code", "event_no", "event_ref"},
    "event_name": {"event_name", "event", "event_title", "name", "title"},
    "venue_capacity": {"venue_capacity", "capacity", "seats", "max_guests", "venue_seats", "max_capacity", "venue_size"},
    "host_email": {"host_email", "host", "host_e_mail", "host_mail", "organiser_email", "organizer_email", "report_to"},
    "reminder_gap_minutes": {"reminder_gap_minutes", "reminder_gap", "reminder_minutes", "reminder_interval",
                             "reminder_interval_minutes", "reminder_gap_mins", "reminder_after_minutes", "reminder_after"},
    "rsvp_window_minutes": {"rsvp_window_minutes", "rsvp_window", "rsvp_minutes", "rsvp_window_mins", "window_minutes",
                            "rsvp_deadline_minutes", "window", "rsvp_window_mins"},
    "plus_ones_allowed": {"plus_ones_allowed", "plus_ones", "plus_one_allowance", "allowed_plus_ones", "guests_allowed",
                          "plus_ones_per_guest", "max_plus_ones"},
}
MAX_PLUS_ONES = 5

# ---------------------------------------------------------------- suspicious addresses
PLACEHOLDER = {"example.com", "example.org", "example.net", "test.com", "email.com", "domain.com", "mail.com.invalid"}
POPULAR = ["gmail.com", "yahoo.com", "yahoo.co.in", "hotmail.com", "outlook.com", "icloud.com", "rediffmail.com", "live.com",
           "protonmail.com", "zoho.com", "ymail.com", "aol.com"]
TYPOS = {"gmial.com": "gmail.com", "gamil.com": "gmail.com", "gmai.com": "gmail.com", "gmail.co": "gmail.com",
         "gmail.cm": "gmail.com", "gmaill.com": "gmail.com", "gnail.com": "gmail.com", "gmali.com": "gmail.com",
         "gmal.com": "gmail.com", "gmail.om": "gmail.com", "yaho.com": "yahoo.com", "yahooo.com": "yahoo.com",
         "yhoo.com": "yahoo.com", "yahoo.co": "yahoo.com", "hotmial.com": "hotmail.com", "hotmal.com": "hotmail.com",
         "hotmai.com": "hotmail.com", "hotmail.co": "hotmail.com", "outlok.com": "outlook.com", "outloo.com": "outlook.com",
         "outlook.co": "outlook.com", "iclod.com": "icloud.com", "icloud.co": "icloud.com", "rediffmai.com": "rediffmail.com"}
BAD_TLD = {".con": ".com", ".cmo": ".com", ".ocm": ".com", ".comm": ".com", ".coom": ".com", ".vom": ".com",
           ".xom": ".com", ".cpm": ".com", ".cim": ".com", ".co.inn": ".co.in"}
DISPOSABLE = {"mailinator.com", "10minutemail.com", "guerrillamail.com", "tempmail.com", "temp-mail.org", "yopmail.com",
              "trashmail.com", "getnada.com", "sharklasers.com", "dispostable.com", "maildrop.cc", "throwawaymail.com"}
SHARED = {"info", "admin", "noreply", "no-reply", "donotreply", "do-not-reply", "support", "sales", "contact", "hello",
          "office", "team", "enquiries", "enquiry", "reception", "hr", "accounts", "events"}


def email_flag(email):
    """-> None or {"kind", "message", "suggestion"}.
    placeholder/typo: the email will not reach anyone; disposable/shared: it may not reach the guest."""
    if "@" not in email:
        return None
    local, domain = email.rsplit("@", 1)
    if domain in PLACEHOLDER or domain.endswith((".example", ".test", ".invalid", ".localhost")) or domain == "localhost":
        return {"kind": "placeholder", "message": f"{domain} is a placeholder domain; nothing sent there arrives", "suggestion": None}
    if domain in TYPOS:
        fix = f"{local}@{TYPOS[domain]}"
        return {"kind": "typo", "message": f"looks like a typo for {fix}", "suggestion": fix}
    for bad, good in BAD_TLD.items():
        if domain.endswith(bad):
            fix = f"{local}@{domain[: -len(bad)]}{good}"
            return {"kind": "typo", "message": f"looks like a typo for {fix}", "suggestion": fix}
    if domain not in POPULAR:
        near = difflib.get_close_matches(domain, POPULAR, n=1, cutoff=0.86)
        if near:
            fix = f"{local}@{near[0]}"
            return {"kind": "typo", "message": f"looks like a typo for {fix}", "suggestion": fix}
    if ".." in local or local.startswith(".") or local.endswith("."):
        return {"kind": "typo", "message": "has dots in the wrong place", "suggestion": None}
    if domain in DISPOSABLE:
        return {"kind": "disposable", "message": f"{domain} is a throwaway inbox", "suggestion": None}
    if local in SHARED:
        return {"kind": "shared", "message": f"{local}@ is usually a shared inbox, not a person", "suggestion": None}
    return None


FLAG_WORDS = {"placeholder": "won't arrive (placeholder domain)", "typo": "probably a typo",
              "disposable": "throwaway inbox", "shared": "shared inbox, not a person"}
SHEET_ALIASES = {"guests": {"guests", "guest", "guest_list", "guestlist", "invitees", "guest_details", "attendees"},
                 "event": {"event", "events", "event_details", "event_info", "event_detail", "details"}}


def _norm(h):
    h = re.sub(r"\(.*?\)", "", str(h or "").lower())
    return re.sub(r"[^a-z0-9]+", "_", h).strip("_")


def _text(v):
    if v is None:
        return ""
    if isinstance(v, float) and v.is_integer():
        v = int(v)
    return re.sub(r"\s+", " ", str(v).replace("\xa0", " ")).strip()


NUM_RE = re.compile(r"^(\d[\d,]*)\s*(guests?|seats?|people|pax|persons?|minutes?|mins?|m)?$", re.I)


def _positive_int(v):
    if isinstance(v, bool):
        return None
    if isinstance(v, int):
        return v if v > 0 else None
    if isinstance(v, float):
        return int(v) if v.is_integer() and v > 0 else None
    m = NUM_RE.match(_text(v))
    if not m:
        return None
    n = int(m.group(1).replace(",", ""))
    return n if n > 0 else None


def _email(v):
    s = _text(v).replace(" ", "")
    s = re.sub(r"^mailto:", "", s, flags=re.I)
    m = re.search(r"<([^<>]+)>", s)
    if m:
        s = m.group(1)
    return s.strip(".,;").lower()


def _code(v, what, where, warnings):
    s = _text(v)
    if re.search(r"\s", s):
        fixed = re.sub(r"\s+", "-", s)
        warnings.append(f'{where}: {what} "{s}" was read as "{fixed}".')
        s = fixed
    return s


def normalize_phone(raw, default_cc="91"):
    """-> (E.164 string or '', ok). Indian 10-digit mobiles get +91."""
    s = _text(raw)
    if not s:
        return "", True
    digits = re.sub(r"\D", "", s)
    if s.startswith("+"):
        pass
    elif s.startswith("00"):
        digits = digits[2:]
    elif len(digits) == 10:
        digits = default_cc + digits
    elif len(digits) == 11 and digits.startswith("0"):
        digits = default_cc + digits[1:]
    ok = 8 <= len(digits) <= 15
    return ("+" + digits, True) if ok else ("", False)


def _find_header(ws, aliases, need):
    """Look at the first 10 rows for the header; -> (row_number, {col_index: field}) or (None, {})."""
    for i, row in enumerate(ws.iter_rows(min_row=1, max_row=10, values_only=True), start=1):
        mapping = {}
        for j, h in enumerate(row or ()):
            key = _norm(h)
            for field, names in aliases.items():
                if key in names and field not in mapping.values():
                    mapping[j] = field
                    break
        found = set(mapping.values())
        if len(found) >= 3 and found & set(need):
            return i, mapping
    return None, {}


def _rows(ws, aliases, need, layout=None):
    """-> (fields found, [(excel_row, {field: value})], header_found)."""
    hr, mapping = _find_header(ws, aliases, need)
    if hr is None:
        return set(), [], False
    if layout is not None:
        layout.update(sheet=ws.title, header_row=hr, cols={f: j + 1 for j, f in mapping.items()})
    out = []
    for i, row in enumerate(ws.iter_rows(min_row=hr + 1, values_only=True), start=hr + 1):
        if row is None or all(_text(c) == "" for c in row):
            continue
        out.append((i, {f: row[j] for j, f in mapping.items() if j < len(row)}))
    return set(mapping.values()), out, True


def _key_value(ws, aliases):
    """A sideways Event sheet: field names down column A, values in column B."""
    found, first = {}, None
    for i, row in enumerate(ws.iter_rows(min_row=1, max_row=40, values_only=True), start=1):
        if not row or len(row) < 2:
            continue
        key = _norm(row[0])
        for field, names in aliases.items():
            if key in names and field not in found:
                found[field] = row[1]
                first = first or i
    return found, first


def _sheet(wb, kind):
    for ws in wb.worksheets:
        if _norm(ws.title) in SHEET_ALIASES[kind]:
            return ws
    return None


def parse_workbook(data: bytes):
    """-> dict(event=..., guests=[...], errors=[...], warnings=[...])"""
    errors, warnings = [], []
    layout = {"guests": {}, "event": {}}
    result = {"event": None, "guests": [], "errors": errors, "warnings": warnings, "layout": layout}
    if data[:8] == b"\xd0\xcf\x11\xe0\xa1\xb1\x1a\xe1":
        errors.append("This is an old Excel 97-2003 (.xls) file. Open it in Excel or Google Sheets and save it as .xlsx, then upload again.")
        return result
    try:
        wb = load_workbook(io.BytesIO(data), read_only=True, data_only=True)
    except (zipfile.BadZipFile, KeyError, ValueError, OSError, TypeError, IndexError) as e:
        errors.append(f"The file could not be opened as an Excel .xlsx workbook ({type(e).__name__}). "
                      "Please upload the Basil & Brass template saved as .xlsx.")
        return result

    guests_ws, event_ws = _sheet(wb, "guests"), _sheet(wb, "event")
    # Sheets with unexpected names: recognise them by their headers.
    for ws in wb.worksheets:
        if guests_ws is None and ws is not event_ws and _find_header(ws, GUEST_ALIASES, ["guest_id", "name", "email"])[0]:
            guests_ws = ws
            warnings.append(f'Used sheet "{ws.title}" as the Guests sheet.')
        elif event_ws is None and ws is not guests_ws and (
                _find_header(ws, EVENT_ALIASES, ["event_id", "host_email", "venue_capacity"])[0]
                or len(_key_value(ws, EVENT_ALIASES)[0]) >= 3):
            event_ws = ws
            warnings.append(f'Used sheet "{ws.title}" as the Event sheet.')
    if guests_ws is None:
        errors.append('Missing sheet "Guests".')
    if event_ws is not None and event_ws is guests_ws:
        event_ws = None
    if event_ws is None:
        errors.append('Missing sheet "Event".')

    # ---- Event sheet
    if event_ws is not None:
        fields, rows, has_header = _rows(event_ws, EVENT_ALIASES, ["event_id", "host_email", "venue_capacity"], layout["event"])
        if not has_header:
            kv, first = _key_value(event_ws, EVENT_ALIASES)
            if len(kv) >= 3:
                fields, rows = set(kv), [(first, kv)]
                kv_rows = {}
                for i, row in enumerate(event_ws.iter_rows(min_row=1, max_row=40, values_only=True), start=1):
                    for field, names in EVENT_ALIASES.items():
                        if row and _norm(row[0]) in names:
                            kv_rows.setdefault(field, i)
                layout["event"].update(sheet=event_ws.title, kv_rows=kv_rows)
        missing = [c for c in EVENT_COLS if c not in fields]
        if missing:
            errors.append(f'Event sheet is missing column(s): {", ".join(missing)}.')
        elif not rows:
            errors.append("Event sheet has no event row.")
        else:
            if len(rows) > 1:
                errors.append(f"Event sheet must have exactly one event row; found {len(rows)}.")
            rn, r = rows[0]
            where = f"Event sheet row {rn}"
            ev = {
                "event_code": _code(r.get("event_id"), "event_id", where, warnings),
                "name": _text(r.get("event_name")),
                "venue_capacity": _positive_int(r.get("venue_capacity")),
                "host_email": _email(r.get("host_email")),
                "reminder_gap_minutes": _positive_int(r.get("reminder_gap_minutes")),
                "rsvp_window_minutes": _positive_int(r.get("rsvp_window_minutes")),
                "plus_ones_allowed": 1,
            }
            if _text(r.get("plus_ones_allowed")):
                a = _positive_int(r.get("plus_ones_allowed")) if _text(r.get("plus_ones_allowed")) not in ("0", "0.0") else 0
                if a is None:
                    errors.append(f'{where}: plus_ones_allowed must be a whole number from 0 to {MAX_PLUS_ONES} '
                                  f'(got "{_text(r.get("plus_ones_allowed"))}").')
                elif a > MAX_PLUS_ONES:
                    warnings.append(f"plus_ones_allowed is {a}; it was capped at {MAX_PLUS_ONES} guests each.")
                    ev["plus_ones_allowed"] = MAX_PLUS_ONES
                else:
                    ev["plus_ones_allowed"] = a
            if not ev["event_code"]:
                errors.append(f"{where}: event_id is empty.")
            elif not CODE_RE.match(ev["event_code"]):
                errors.append(f'{where}: event_id "{ev["event_code"]}" may only use letters, digits, "-" and "_".')
            if not ev["name"]:
                errors.append(f"{where}: event_name is empty.")
            if ev["venue_capacity"] is None:
                errors.append(f'{where}: venue_capacity must be a whole number above 0 (got "{_text(r.get("venue_capacity"))}").')
            if not ev["host_email"]:
                errors.append(f"{where}: host_email is empty.")
            elif not EMAIL_RE.match(ev["host_email"]):
                errors.append(f'{where}: host_email "{ev["host_email"]}" is not a valid email address.')
            elif email_flag(ev["host_email"]):
                f = email_flag(ev["host_email"])
                ev["host_email_flag"] = f
                warnings.append(f'The host email {ev["host_email"]} {f["message"]}: the final report would not reach the host.')
            if ev["reminder_gap_minutes"] is None:
                errors.append(f'{where}: reminder_gap_minutes must be a whole number above 0 (got "{_text(r.get("reminder_gap_minutes"))}").')
            if ev["rsvp_window_minutes"] is None:
                errors.append(f'{where}: rsvp_window_minutes must be a whole number above 0 (got "{_text(r.get("rsvp_window_minutes"))}").')
            gap, win = ev["reminder_gap_minutes"], ev["rsvp_window_minutes"]
            if gap and win:
                if gap >= win:
                    errors.append(f"{where}: reminder_gap_minutes ({gap}) must be shorter than rsvp_window_minutes ({win}), "
                                  "otherwise no reminder could ever be sent.")
                elif 2 * gap >= win:
                    warnings.append(f"Only one reminder fits in the RSVP window ({gap} min gap, {win} min window).")
                if win > 120:
                    warnings.append(f"The RSVP window is {win} minutes; the owner expects the final report within 2 hours.")
            result["event"] = ev

    # ---- Guests sheet
    if guests_ws is not None:
        fields, rows, has_header = _rows(guests_ws, GUEST_ALIASES, ["guest_id", "name", "email"], layout["guests"])
        missing = [c for c in GUEST_COLS if c not in fields]
        if not has_header:
            errors.append('Guests sheet has no header row with guest_id, name, email and vip.')
        elif missing:
            errors.append(f'Guests sheet is missing column(s): {", ".join(missing)}.')
        else:
            # A row with no ID, name or email (a note, a total) is skipped, not an error.
            kept = []
            for rn, r in rows:
                if not any(_text(r.get(k)) for k in ("guest_id", "name", "email")):
                    warnings.append(f"Guests sheet row {rn} has no ID, name or email and was skipped.")
                else:
                    kept.append((rn, r))
            if not kept:
                errors.append("Guests sheet has no guests.")
            elif len(kept) > MAX_GUESTS:
                errors.append(f"Guests sheet has {len(kept)} rows; the maximum is {MAX_GUESTS}.")
            else:
                seen_ids, seen_emails, bad_phones = {}, {}, []
                for rn, r in kept:
                    where = f"Guests sheet row {rn}"
                    g = {"guest_code": _code(r.get("guest_id"), "guest_id", where, warnings), "name": _text(r.get("name")),
                         "email": _email(r.get("email")), "vip_raw": _text(r.get("vip")).lower()}
                    if not g["guest_code"]:
                        errors.append(f"{where}: guest_id is empty.")
                    elif not CODE_RE.match(g["guest_code"]):
                        errors.append(f'{where}: guest_id "{g["guest_code"]}" may only use letters, digits, "-" and "_".')
                    elif g["guest_code"].upper() in seen_ids:
                        errors.append(f'{where}: duplicate guest_id "{g["guest_code"]}" (also on row {seen_ids[g["guest_code"].upper()]}).')
                    else:
                        seen_ids[g["guest_code"].upper()] = rn
                    if not g["name"]:
                        errors.append(f"{where}: name is empty.")
                    if not g["email"]:
                        errors.append(f"{where}: email is empty.")
                    elif not EMAIL_RE.match(g["email"]):
                        errors.append(f'{where}: email "{g["email"]}" is not a valid email address.')
                    elif g["email"] in seen_emails:
                        # Replies are matched by sender address, so two guests on one address can't be told apart.
                        errors.append(f'{where}: email "{g["email"]}" is already used on row {seen_emails[g["email"]]}; '
                                      "each guest needs their own address so replies can be matched.")
                    else:
                        seen_emails[g["email"]] = rn
                    if g["vip_raw"] not in VIP_VALUES:
                        errors.append(f'{where}: vip must be Yes or No (got "{g["vip_raw"]}").')
                    g["vip"] = VIP_VALUES.get(g["vip_raw"], False)
                    del g["vip_raw"]
                    g["email_flag"] = email_flag(g["email"]) if EMAIL_RE.match(g["email"] or "") else None
                    raw_allow = _text(r.get("plus_ones"))
                    g["plus_ones"] = None
                    if raw_allow:
                        a = 0 if raw_allow in ("0", "0.0") else _positive_int(r.get("plus_ones"))
                        if a is None:
                            errors.append(f'{where}: plus_ones must be a whole number from 0 to {MAX_PLUS_ONES} (got "{raw_allow}").')
                        else:
                            g["plus_ones"] = min(a, MAX_PLUS_ONES)
                            if a > MAX_PLUS_ONES:
                                warnings.append(f"{where}: plus_ones {a} was capped at {MAX_PLUS_ONES}.")
                    g["phone"], ok = normalize_phone(r.get("phone"))
                    if not ok:
                        bad_phones.append(f'row {rn} ("{_text(r.get("phone"))}")')
                    result["guests"].append(g)
                if bad_phones:
                    warnings.append("These phone numbers look wrong and were left out (email still works): "
                                    + ", ".join(bad_phones[:10]) + (" …" if len(bad_phones) > 10 else "") + ".")
                ev = result["event"]
                if ev and ev.get("venue_capacity") and len(result["guests"]) > ev["venue_capacity"]:
                    warnings.append(f'{len(result["guests"])} guests are invited for {ev["venue_capacity"]} seats; '
                                    "a waitlist is likely.")
                kinds = {}
                for g in result["guests"]:
                    if g.get("email_flag"):
                        kinds.setdefault(g["email_flag"]["kind"], []).append(g["guest_code"])
                for kind, codes in kinds.items():
                    warnings.append(f"{len(codes)} guest email(s) look suspicious, {FLAG_WORDS[kind]}: "
                                    + ", ".join(codes[:8]) + (" …" if len(codes) > 8 else "") + ".")
                vips_without_phone = sum(1 for g in result["guests"] if g["vip"] and not g["phone"])
                if vips_without_phone and "phone" in fields:
                    warnings.append(f"{vips_without_phone} VIP(s) have no phone number, so you can only email them if they go quiet.")
    wb.close()
    return result


# ---------------------------------------------------------------- a marked-up copy for the host
ISSUE_RE = re.compile(r"^(Guests|Event) sheet row (\d+): (.*)$")
ALL_FIELDS = sorted(set(GUEST_ALIASES) | set(EVENT_ALIASES), key=len, reverse=True)


def issues(result):
    """Turn error lines into {sheet, row, field, message} so they can be pointed at in the file."""
    out = []
    for e in result["errors"]:
        m = ISSUE_RE.match(e)
        if not m:
            out.append({"sheet": None, "row": None, "field": None, "message": e})
            continue
        text = m.group(3)
        field = next((f for f in ALL_FIELDS if re.search(r"\b" + f + r"\b", text)), None)
        if field == "email" and "host_email" in text:
            field = "host_email"
        out.append({"sheet": m.group(1).lower(), "row": int(m.group(2)), "field": field, "message": text})
    return out


def annotate(data, result):
    """-> bytes of the host's own workbook with each problem cell filled red and commented,
    plus a first sheet listing every problem. None if the file can't be opened at all."""
    from openpyxl import load_workbook as _load
    from openpyxl.comments import Comment
    from openpyxl.styles import Font, PatternFill
    try:
        wb = _load(io.BytesIO(data))
    except Exception:  # noqa: BLE001 - a file openpyxl can't read can't be marked up
        return None
    red = PatternFill("solid", fgColor="FFD9D5")
    items = issues(result)
    for it in items:
        lay = result["layout"].get(it["sheet"] or "", {})
        if not it["row"] or not lay.get("sheet") or lay["sheet"] not in wb.sheetnames:
            continue
        ws = wb[lay["sheet"]]
        if "kv_rows" in lay:
            row, col = lay["kv_rows"].get(it["field"]), 2
        else:
            row, col = it["row"], lay.get("cols", {}).get(it["field"])
        if row and col:
            cell = ws.cell(row=row, column=col)
            cell.fill = red
            cell.comment = Comment(it["message"], "Basil & Brass")
    ws = wb.create_sheet("Problems found", 0)
    ws.append(["Sheet", "Row", "Column", "What to fix"])
    for c in ws[1]:
        c.font = Font(bold=True)
    for it in items:
        ws.append([(it["sheet"] or "").title(), it["row"] or "", it["field"] or "", it["message"]])
    ws.column_dimensions["D"].width = 90
    out = io.BytesIO()
    wb.save(out)
    return out.getvalue()
