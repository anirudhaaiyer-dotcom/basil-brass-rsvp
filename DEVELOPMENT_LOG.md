# Development log

## 2026-12-01: first build

**Done**
- Read the brief (PDF) and the template: sheets `Guests` (guest_id, name, email, vip) and `Event` (event_id, event_name, venue_capacity, host_email, reminder_gap_minutes, rsvp_window_minutes).
- Noted a conflict in the brief: the owner wants the headcount sent to the caterer, but the constraints say the system never contacts the caterer. The constraint wins; the report goes to the host only.
- Built the Excel validation, the interpreter (Claude plus a rules fallback), the rules engine, mock and SMTP/IMAP mailers, the API, the scheduler and the frontend.
- Tests: 92 pass (`pytest -q`). They cover all 36 required scenarios plus matching, threading, re-upload and transition guards.
- Ran it end to end in a browser in test mode: uploaded the real template and a demo file, sent invitations, simulated replies (UI and API), closed the window and checked the report, waitlist and escalations.
- Ran the web-design-guidelines review. Fixed: Title Case buttons, a visible focus ring on the upload drop zone, focus moved to the upload error.

**Bugs found while building**
- Test helper emails didn't match the guest IDs (fixed in tests).
- The rules interpreter missed "I'll come…" (added it to the acceptance patterns).
- "No dairy, please" was read as a decline (the bare "No" pattern now needs a full "no / no, sorry" reply).

**Decisions**: see the policy table in README.md. Confirmed by the owner on 2026-12-01.

**Blockers / pending**
- No `ANTHROPIC_API_KEY` here, so the Claude path is untested against the live API.
- No mailbox credentials, so live SMTP/IMAP is untested.
- Docker isn't installed, so the image wasn't built.

## 2026-12-01: dashboard and follow-up redesign

**Asked for:** a follow-up tracker on the dashboard (who is pending, who hasn't got back), sending through an email API key, a design following the supplied reference, and a phone-friendly app.

**Done**
- Backend:
  - A follow-up list with reasons and priorities: send failed, VIP silent, VIP escalated, reminders used, clarifying, over capacity, waiting.
  - **Remind now**, singly or in bulk; it still counts toward the two-reminder limit.
  - **Log reply**: structured or free text, by phone, WhatsApp or in person.
  - Retry for failed emails.
  - A Resend API-key sender.
  - An inbound webhook with a token.
  - A settings endpoint that reports which keys are set, never their values, plus a test email.
  - A template download.
  - A demo seeder.
- Frontend rebuilt: overview, follow-ups, events, event detail, new event, settings, and a bottom tab bar on phones.
- Design checks (taste-skill app rules): 0 FAIL on all six screens at 1440, 768 and 390. The remaining warnings are listed in the hand-over.

**Bugs found and fixed**
- Processed replies were never linked to their event and guest, so they were missing from each event's email list. Fixed, with a test.
- The server segfaulted (exit 139) under parallel requests because one SQLite connection was shared across threads. Connections are now per thread, with a concurrency regression test.
- The browser cached the old page. The HTML page is now `no-cache` and the assets carry a version string.
- The table's screen-reader label caused sideways scroll at 768px. Fixed.

**Tests:** 100 passing.

## 2026-12-01: Gmail / Google Workspace chosen as the provider

- Settings shows the Gmail/SMTP keys when `EMAIL_MODE=smtp`, with step-by-step Gmail setup and the `.env` lines.
- `.env` is now loaded on start (quoted values, inline comments, `export`), without overriding real environment variables. Tests switch it off.
- Only RSVP replies are marked read in the shared inbox; other mail stays unread (test added).
- Bug found while previewing SMTP mode: an unreachable inbox stopped the whole scheduler pass, which would have blocked reminders and the deadline close. Inbox errors are now isolated and reported (test added).
- The SMTP preview ran against a closed local port only; no real Gmail account was contacted.
- Tests: 103 passing.

## 2026-12-01: hardening for 90+ test datasets; calls and WhatsApp

- **Excel reader made tolerant** of real-world sheets (header variants, title rows, extra columns, notes rows, sideways Event sheet, unnamed sheets, `Name <email>`, "60 seats", Y/N/TRUE/1/✓). Everything in the brief's invalid list is still rejected; a clear message for old `.xls` files. 11 new tests.
- **Optional phone column**, normalised to +91 for Indian numbers. A bad number is a warning, never a rejection. Existing databases get the column automatically.
- **Lifecycle checker** (`app/rehearsal.py`) with 21 rule checks, plus `scripts/datasets.py` to generate 120 workbooks and check any folder. 120/120 pass across 11 different reply mixes. Mutation tests prove the checker catches overbooking, a third reminder and mail to a caterer.
- **Calls to make**: tap-to-call, WhatsApp click-to-chat with a written message, email; each tap logged. Phone numbers in the VIP escalation email and the final report. No contact buttons for opted-out guests.
- **WhatsApp reminders** through the Cloud API when keys are set (simulated in test mode). Each one counts as one of the guest's two reminders.
- **Practice run** button on drafts: the full checker on that guest list, nothing sent.
- Tests: 129 passing. Design inspector: 0 FAIL on the changed screens at 1440/768/390.

## 2026-12-01: free-only setup

- Decision (user): only free keys. Free: the Gmail app password, the built-in reader, Gemini's free tier, and the call/WhatsApp/email buttons. Paid and optional: Anthropic, and automatic WhatsApp (Meta charges per message).
- **Built-in reader rewritten** as a staged parser: it ignores questions, sets aside clauses like "my wife can't come" or "may be late", finds a decline before an acceptance, counts the party from totals, plus-ones and companions, sends vague counts to clarification, and understands common Hinglish.
  - Tuning set (167 replies): 74% correct with 20 wrong, then 100% with 0 wrong.
  - Held-out set (60 replies): 91% with 4 wrong before its fixes; now 0 wrong.
  - `tests/test_reply_eval.py` enforces zero wrong answers.
- **Optional free Gemini** second opinion, used only for replies the built-in reader can't settle and only when it is confident. A rate limit (10-minute pause), an error or a low-confidence answer keeps the safe built-in answer. Tested against a stub; not run against Google, since there is no key here.
- The rehearsal now draws guest replies from the full reply bank. 120/120 datasets pass across 5 reply mixes.
- Tests: 135 passing.

## 2026-12-01: plus-one allowance, email checks, caterer sheet, District-style redesign

- **Seating policy changed (owner request):** per-guest plus-one allowance (default 1, hard limit 5). Seats are given in tiers: allowed parties first, then extras from leftover seats. New "Your places" email for trimmed parties. The rehearsal checker re-implements the tiers independently, and has 2 new checks (no invited guest waitlisted while extras are seated; trimmed guests are told).
- **Suspicious emails flagged:** placeholder, typo (with suggestion), disposable, shared. Live sending requires acknowledging them.
- **Rejected uploads** return structured issues and a marked-up copy of the host's own workbook.
- **Caterer:** the brief forbids the system contacting the caterer, so the host gets a printable caterer sheet with copy, email and WhatsApp actions from their own apps.
- **Sample events and test lab** in Settings; `scripts/seed_demo.py` now uses `app/demo.py`.
- **Redesign** (design-taste-frontend, app rules, style true-black-flat, seed 816656338): upload-first Today, 4-step new event with an automatic practice run, ticket cards, a live seat board with VIP holds, a countdown, Do now, a wrap-up screen, and plain-language statuses.
- Checks: 153 tests pass; 120/120 datasets; inspector 0 FAIL on all 10 screens at 1440/768/390; lint 0 FAIL.

## 2026-12-01: deploy to Vercel + Neon

- **Postgres path** in `app/db.py` (`PgConn`): used when `DATABASE_URL` is set. Translates `?` placeholders, `INSERT OR IGNORE`, `BEGIN IMMEDIATE`, `lastrowid` (via `RETURNING id`) and `row[0]`. Two queries were made portable instead (retry cap, latest email per guest). SQLite stays the default and is what the tests use; `tests/pg_plugin.py` runs the same tests on Postgres.
- **Serverless scheduler:** no thread on Vercel; the tick runs on API requests (at most every `TICK_SECONDS`) and at `/api/cron/tick` (bearer `CRON_SECRET`, called by Vercel Cron daily).
- The supplied template is bundled in `samples/` so the template test runs anywhere.

## 2026-12-01: live email on the deployed app

- **Gmail API with Google sign-in** (`app/gmail.py`): Settings › Connect Gmail; only `GMAIL_ACCOUNT` can connect; refresh token stored in `app_settings`. Reader limited to unread replies to open events (first version opened all unread mail, hit Gmail's per-minute quota and stored 50 unrelated emails; fixed and those rows deleted).
- **Serverless hardening:** send time budget per round, stuck "sending" rows retried after 10 min, one SMTP connection per round, Postgres reconnect after Neon idles, schema setup under an advisory lock, test mode lets the same event ID be uploaded again.
- **Verified live:** two real guests invited, reminded, one reply read, final headcount delivered. 157 tests pass; 120/120 datasets.

## 2026-12-11: every reply gets an answer

Professor's report: guests who replied sometimes heard nothing back. Causes and fixes:
- A clear "yes" got no email. Now a **confirmation** ("Thank you, we have your RSVP") restates the party size and dietary needs and says seats are allocated at close. A vague follow-up from a guest who already said yes gets their current RSVP back, so they can correct it.
- A reply still unclear after the one clarification was counted out silently. Now the guest is told ("noted as not attending", reply yes to change).
- Replies after the window closed were never read (the Gmail reader only searched open events). It now also reads events closed in the last 3 days: the guest is told RSVPs have closed and the reply is forwarded to the host. The final report is not changed.
- The Gmail reader remembered a message as handled before it was processed; a failure lost that reply until the server restarted. Now it retries after 10 minutes.
- Unchanged by design (brief): a guest who declines or asks to be left alone is never emailed again.
