# Basil & Brass: RSVP & headcount desk

The host uploads the guest list (the Excel template). The app emails every guest, chases the ones who don't reply, reads their replies, allocates seats and emails the host one final headcount. It talks to guests and the host only. **It never contacts the caterer.**

## Run it locally

```bash
python3 -m venv .venv && .venv/bin/pip install -r requirements.txt
.venv/bin/uvicorn app.main:app --port 8765          # open http://localhost:8765
.venv/bin/python -m pytest -q                        # 157 tests
```

### Checking many datasets at once

Every workbook is run through the whole lifecycle offline: upload checks, invitations, realistic replies (yes with plus-ones and dietary needs, no, maybe then clear or still unclear, "stop emailing me", silence, a change of mind, a late reply), a duplicate email, a stranger's email, a three-minute email outage, reminders and the close. Then 21 rules from the brief are checked: one invitation each, subjects start with the event ID, nobody but guests and the host is emailed, at most two reminders and none after a reply, decline, opt-out or the close, one clarification at most, capacity never exceeded, VIPs first then reply order with parties never split, waitlist told, one escalation per silent VIP, one final report in the exact format with correct totals and dietary counts from seated guests only, duplicates and strangers ignored, every email delivered after the outage, and every reply read as the guest meant it.

```bash
.venv/bin/python -m scripts.datasets make  datasets/generated      # 120 varied workbooks (90 valid, 30 broken)
.venv/bin/python -m scripts.datasets check datasets/generated      # writes datasets/generated/_report.md and .csv
.venv/bin/python -m scripts.datasets check path/to/your/folder     # the same on your own files
```

Name a file `valid-….xlsx` or `invalid-….xlsx` to say what it should do; other files are checked and reported either way. The checker is itself tested: deliberately broken rules (overbooking, a third reminder, mail to a caterer) make it fail (`tests/test_rehearsal.py`). In the app, a draft event has a **Practice run first** button that runs the same checks on that guest list without sending anything.

### What a guest list may look like

The template's columns are required: `guest_id, name, email, vip` and `event_id, event_name, venue_capacity, host_email, reminder_gap_minutes, rsvp_window_minutes`. The reader also accepts the way real spreadsheets drift from a template, so a tester's file isn't rejected for cosmetic reasons:

- headers like "Guest ID", "Full Name", "Email Address", "VIP?", "Capacity", "Reminder gap (minutes)"; any column order; extra columns;
- title rows above the header, blank rows, a notes or total row at the bottom (skipped with a note);
- sheets named "Guest List", "Event Details", or unnamed sheets recognised by their headers; a sideways Event sheet (field names down column A);
- emails written as `Name <email>`, `mailto:…`, in capitals or with stray spaces; VIP as Yes/No, Y/N, TRUE/FALSE, 1/0 or ✓;
- numbers written as "60 seats" or "15 mins"; IDs with a space ("G 001" is read as "G-001", with a note);
- an optional **phone / mobile / WhatsApp** column. Indian 10-digit numbers get +91; a number that looks wrong is left out with a warning, never a rejection.

Everything the brief lists as invalid is still rejected, with every problem listed at once and nothing sent.

To see every screen with realistic volume (three events, about 90 guests, replies, reminders, a closed event):

```bash
DB_PATH=data/demo.db .venv/bin/python -m scripts.seed_demo
DB_PATH=data/demo.db .venv/bin/uvicorn app.main:app --port 8765
```

Configuration lives in a `.env` file next to this README (copy `.env.example`); the app reads it on start, and real environment variables win over it. With no configuration the app runs in **test mode**: nothing leaves your computer, every outgoing email is stored and labelled *Simulated*, and the **Log reply** dialog has a *Test email* mode that pushes a reply through the same pipeline a real email takes. `samples/` has a valid demo workbook, an invalid one, and `EV-GALA_200_guests.xlsx`: a messy 200-guest list (title rows, a blank row, CAPS and `Name <email>` addresses, phones, plus-ones, 22 VIPs, 150 seats so a waitlist forms). Its addresses are `@example.com`, so use it with **Practice run**; for a live send, put real addresses in first.

## How it works

```
upload .xlsx ─► validate whole file ─► DRAFT (host reviews) ─► "Send Invitations" ─► ACTIVE
                   │ errors: nothing sent to guests,                                 │
                   │ host shown (and emailed) the exact list                          ▼
                                       scheduler tick (every TICK_SECONDS, state lives in the DB):
                                         • read new replies (IMAP) → interpret → apply rules
                                         • send reminders that are due (max 2, never after decline/opt-out)
                                         • retry failed sends with backoff
                                         • at the deadline: allocate seats → waitlist notices →
                                           VIP escalations → "[EV-01] Final headcount" to host → CLOSED
```

| Piece | File |
|---|---|
| Excel parsing + validation | `app/excel.py` |
| Reply interpretation (Claude structured output, keyword-rules fallback) | `app/interpret.py` |
| Business rules: state machine, reminders, allocation, report | `app/engine.py` |
| Email transport: mock, Resend API key, SMTP; replies over IMAP or the inbound webhook | `app/mailer.py`, `POST /api/inbound` |
| SQLite schema | `app/db.py` |
| HTTP API, auth, scheduler thread | `app/main.py` (interactive docs at `/docs`) |
| Frontend (no build step) | `app/static/` |

## Calling, WhatsApp and personal follow-up

The brief makes a silent VIP "the host's call". The desk makes that call one tap:

- **Calls to make** (top of Follow-ups, and the black queue on the overview): VIPs who haven't replied and guests who ignored both reminders, each with their number in large type. Tapping the number dials it on a phone (or hands it to FaceTime, Skype or a softphone on a computer). Next to it, **WhatsApp** opens a chat with a polite message already written, and **Email** opens the host's own mail app with a note. Each tap is recorded, so the list shows "you tried 2× (last called 3:10 pm)".
- **Log reply** records what the guest said, picked as Coming / Not coming with party size and dietary needs, or in their own words. It goes through the same rules as an emailed reply.
- **Remind now** sends the next system reminder early, by email or (if set up) by **WhatsApp**. Either way it is one of the guest's two reminders, and it is never sent to anyone who declined or asked to be left alone.
- The VIP escalation email and the final report include the VIP's phone number.
- Guests who asked not to be contacted show no call, WhatsApp or email buttons.

Automatic WhatsApp reminders use the WhatsApp Business Cloud API (Meta) with an approved template that has three variables (first name, event name, reply-by time). Without those keys the WhatsApp buttons still work from the host's own phone. Replies that come in on WhatsApp are logged with **Log reply**.

## The screens

Night theme modelled on consumer event apps such as District: a true-black ground, flat cards one lightness step up, a white pill for the one main action, and the brand orange used only on data (seats taken, the countdown, "now"). Each event is shown as a **ticket**, with a date stub for when replies close. The typeface is Manrope. On phones the sidebar becomes a bottom tab bar, guest rows become two-line items, and the countdown comes first.

| Screen | The question it answers | What's on it |
|---|---|---|
| **Today** | What needs me right now? | The open event's ticket (switch events at the top), the **seat board** (one square per seat: guests, plus-ones, seats silent VIPs could need, and wanted seats that won't fit), a countdown with the reminder times, **Do now** (call, remind or log, one tap each), replies so far with the latest ones, then the guest list, follow-ups, emails and activity log. With nothing open, Today opens straight onto the upload. |
| **New event** | Is this list ready to send? | Four steps. **Upload:** a rejected file shows every problem by sheet and row, and **Download my file with the mistakes marked** returns the host's own workbook with bad cells in red and a "Problems found" sheet. **Check:** what was read, suspicious emails with suggested fixes, seat pressure, VIPs without phones, and the guest list with per-guest allowances. **Practice run:** runs by itself. **Send:** a plain list of exactly what will happen. |
| **Events** | What's coming and what's done? | Tickets for open events, drafts and closed events. Sample events are labelled. |
| **Event, closed** | What do I hand the caterer? | Final seats, the headcount and dietary totals, VIPs who never answered (call or email), and guests who didn't get a seat (with **Offer a place**). |
| **Caterer sheet** | What does the caterer need? | A printable page: headcount, guests and plus-ones, dietary totals, and seated guests with their needs. **Print / Save PDF**, **Copy**, **Email it** and **WhatsApp it** open the host's own apps. The desk never contacts the caterer; the brief forbids it. |
| **Follow-ups** | Whom do I chase? | Calls to make (big numbers), reason chips, and Call, WhatsApp, Email, Remind or Log reply on each row. |
| **Settings** | Is it set up right? | Email provider and keys (shown as set or not set, never their values), a test email, reply reading, the seat rules, WhatsApp, **sample events** (load and remove, test mode only), the **test lab** (drop up to 200 .xlsx files and see pass or fail per file), and health. |

### Suspicious email addresses

Accepted at upload but flagged on the guest row, with a fix where one is likely:
- **won't arrive:** placeholder domains (example.com, test.com, *.test and similar) and typos (gmial.com, gmail.con, hotmial.com, outlook.co, near-misses of popular domains, misplaced dots);
- **may not reach the person:** throwaway inboxes (mailinator and similar) and shared inboxes (info@, admin@ and similar).

In live mode, sending needs an extra tick while any address "won't arrive". A host email that won't arrive is flagged too, because the final report would be lost.

### Guest states

`INVITED` → `ATTENDING` | `DECLINED` | `CLARIFICATION_PENDING` → (`ATTENDING` | `DECLINED` | `UNCLEAR`). At the deadline `INVITED` → `NO_REPLY`, `CLARIFICATION_PENDING` → `UNCLEAR`, and `ATTENDING` → `CONFIRMED` or `WAITLISTED`. Any other transition raises an error (`engine.TRANSITIONS`). Do-not-contact is a flag, not a state: it blocks every future email to that guest.

### The AI's job, and its limits

The interpreter only reads language. It returns a validated schema (`attendance`, `plus_ones`, `plus_ones_stated_clearly`, `dietary[{label, people}]`, `do_not_contact`, `contradictory`, `confidence`, `reason`). `interpret.decide()` then applies fixed rules: anything contradictory, below 0.7 confidence, with an unclear number of plus-ones, or more than 10 plus-ones is **UNCLEAR** and gets the one clarification email. Seats, waitlists and emails are decided by `engine.py`, never by the model. Quoted text from our own email is stripped before reading, and the reply is passed to the model as data, not instructions. If Claude errors or refuses, the keyword rules take over; they are deliberately cautious. `tests/test_interpret.py` is the evaluation set (25 realistic replies).

### Data model (SQLite locally, Postgres on Vercel)

- `events`: one row per uploaded event (`event_code` unique), config from the Event sheet, status, deadline, the final report text.
- `guests`: belongs to an event (`(event_id, guest_code)` and `(event_id, email)` unique). Status, requested party size, seats given at close, allowance, phone, email flag, dietary JSON, do-not-contact, reminder count, clarification flag, first and last reply time, allocation note.
- `messages`: every email in or out. Outbound rows have a unique `idempotency_key` (e.g. `EV-01:G003:REMINDER:2`) so nothing is sent twice. Inbound rows are unique on `Message-ID` so a reply is processed once, and keep the original text plus the parsed result and what the system did.
- `audit_log`: every state change, suppression, escalation and send failure, with the reason.

Waitlist, escalation and report are recorded as guest states, messages and audit rows rather than separate tables.

## Policies (confirmed by the owner, 2026-12-01)

The brief doesn't settle these. Each is implemented as stated, covered by a test, and easy to change in `engine.py`.

| # | Question | What the app does now |
|---|---|---|
| 1 | How many people may a guest bring? | Each invitation carries an **allowance**: `plus_ones_allowed` on the Event sheet (default **1**), a `plus_ones` column per guest, or the "May bring" menu on the guest list. Hard limit 5. The invitation states it. *(Changed by the owner on 2026-12-01; before, any party size was accepted.)* |
| 2 | Party bigger than the seats left, or bigger than allowed | Seats go in tiers. First, VIPs and then everyone else by reply time, each with their **allowed** party, never split; an allowed party that doesn't fit is waitlisted whole, and later smaller parties may still fit. Then, only from the seats left, **extra guests beyond allowances**, VIPs' first. No invited guest loses a seat to someone else's extras. A guest whose extras didn't fit gets a "Your places" email, and the report lists them. |
| 3 | Guest changes their answer | The **latest clear answer before the deadline wins**. Queue position stays at their **first** reply. An unclear follow-up ("thanks!") never overrides a clear answer. |
| 4 | Reply after the window closes | Stored and shown as *Late*; the final report does not change and no email is sent. |
| 5 | Dietary requirements | Normalised labels with a people count. Counts in the report cover **seated** parties only; the per-guest detail is listed below the counts. |
| 6 | Auto-close or host confirmation? | **Automatic at the deadline** (activation time + `rsvp_window_minutes`). The host can also close early. |
| 7 | When are seats allocated? | **Once, at the deadline**, so a late-replying VIP still outranks earlier non-VIPs. Before that the dashboard shows a projected headcount and who is over capacity. |
| 8 | Still unclear after clarification | Status `UNCLEAR`, counted as not attending, printed as `G00X \| UNCLEAR \| 0` (a fifth value beside the four in the brief). A clear answer that arrives later, before the deadline, is still accepted. |
| 9 | Two guests share an email address | **Rejected at upload**, because replies are matched by sender address. |
| 10 | `reminder_gap_minutes` ≥ `rsvp_window_minutes` | Rejected, because no reminder could ever be sent. |

Also: the order of replies is the time the system received them, not the sender's `Date:` header, which a sender can set to anything. If the server was down when reminders fell due, it sends one, then waits a full gap before the next, instead of sending both at once.

## Going live (real email)

Live email is off until you choose a provider in `.env` **and** tick a confirmation for each event before invitations go out.

**Option A: an email API key (Resend).**

1. Create an account at resend.com, add your domain and finish its DNS check.
2. Create an API key and set `EMAIL_MODE=resend`, `RESEND_API_KEY`, `MAIL_FROM` (an address on the verified domain) and, optionally, `MAIL_REPLY_TO` (the mailbox guests reply to).
3. Choose how replies come back. Either set `IMAP_HOST`/`IMAP_USER`/`IMAP_PASSWORD` for the reply-to mailbox, or set `INBOUND_TOKEN` and point your provider's inbound route at `https://<your-host>/api/inbound?token=<INBOUND_TOKEN>`.
4. Open Settings, use **Send test email** to your own address, then run one event whose guests are your own addresses.

**Option B: Gmail or Google Workspace (the chosen setup).**

1. Use a dedicated mailbox if you can (e.g. `rsvp@yourdomain.com` on Workspace). Guests reply to it. A personal inbox also works, see below.
2. On that Google account, turn on **2-Step Verification**, then create an **app password** (Google Account › Security › App passwords). On Workspace, an admin may have to allow app passwords for the account.
3. In Gmail › Settings › Forwarding and POP/IMAP, check that **IMAP is enabled**.
4. Copy `.env.example` to `.env` and fill in:

   ```
   EMAIL_MODE=smtp
   SMTP_HOST=smtp.gmail.com
   SMTP_PORT=587
   SMTP_USER=rsvp@yourdomain.com
   SMTP_PASSWORD=<the 16-letter app password>
   SMTP_FROM="Basil & Brass RSVP <rsvp@yourdomain.com>"
   IMAP_HOST=imap.gmail.com
   MESSAGE_ID_DOMAIN=yourdomain.com
   APP_PASSWORD=<a password for the host to open the desk>
   ```

5. Restart the app, open **Settings**, and use **Send test email** to your own address. The provider row should read *Live · Gmail / SMTP mailbox*, every key *Set*, and *Last check* should show no error.
6. Run one small event whose guests are your own addresses (reply from each, try "maybe" and "stop emailing me"), then go live.

Good to know with Gmail:
- Gmail only sends **from the mailbox itself or one of its verified "Send mail as" addresses**; any other `SMTP_FROM` is rewritten by Google.
- Google caps sending at about **500 emails a day** (about 2,000 on Workspace). Fifteen events of 120 guests is roughly 120 invitations plus up to 240 reminders per event, so spread big events over different days or use a Workspace account. Emails refused over the cap show as *Failed* with a **Retry** button.
- The desk **only marks RSVP replies as read**. Anything else in the inbox (not a guest of an event, no `[EVENT-ID]`) stays unread for you.
- If the inbox can't be reached, reminders, waitlist notices, escalations and the final report still go out on time. The error shows under Settings › Last check, and you can log replies by hand meanwhile.

The inbound webhook accepts JSON or a form post (`from`, `subject`, `text`, `message_id`, `in_reply_to`), or a raw RFC 822 message in an `email` field. It runs the same matching and duplicate checks as IMAP. With Resend, the provider sets its own `Message-ID`, so replies are matched by the `[EVENT-ID]` in the subject rather than by thread.

The IMAP reader uses `BODY.PEEK` and only marks a message read after it has been stored, so a crash can't lose a reply. Replies are matched by `In-Reply-To` thread first, then by the `[EVENT-ID]` in the subject. Either way the sender must be a guest of that event, or the email is ignored and logged.

## Live demo (Vercel + Neon + Gmail)

- **App:** https://basil-brass-rsvp-smoky.vercel.app (**live email**: invitations, reminders and reports really go out, from the host's Gmail)
- **Code:** https://github.com/anirudhaaiyer-dotcom/basil-brass-rsvp
- **Video:** [docs/launch-video.mp4](docs/launch-video.mp4) (20 s)

Open the link, download the template or use your own workbook, upload it, check it, run the practice run and send. Guests get real emails and reply in their own words; the desk reads the replies, chases, seats, and emails the host the final headcount when the window closes. Use your own addresses for guests and host. **Close now** ends the window early. Settings has sample events and the test lab (drop many .xlsx files at once, nothing is sent).

How it runs there:
- **Email:** the Gmail API, signed in with Google (OAuth, `app/gmail.py`); no password is stored, only the refresh token from the host's own consent. Only `GMAIL_ACCOUNT` can connect. The reader only opens unread mail whose subject carries an open event's ID, so the host's other mail is never read or stored.
- **Database:** Postgres on Neon when `DATABASE_URL` is set (`app/db.py` translates the few SQLite-only bits and reconnects when Neon drops an idle connection); SQLite everywhere else, including the tests.
- **Scheduler:** Vercel has no long-running process, so the work a background thread does locally (read replies, send due reminders, close at the deadline) runs on incoming API requests at most every `TICK_SECONDS`, and at `GET /api/cron/tick` (protected by `CRON_SECRET`). A free pinger (cron-job.org) calls `/api/health` every minute so reminders and the close happen with nobody on the page. Each round of sending stops after 25 s so a big list never outruns Vercel's request limit; the rest goes next round.
- **Settings on Vercel:** `DATABASE_URL`, `EMAIL_MODE=gmail`, `GOOGLE_CLIENT_ID`, `GOOGLE_CLIENT_SECRET`, `GMAIL_ACCOUNT`, `GMAIL_REDIRECT_URI`, `CRON_SECRET`. No `APP_PASSWORD`, so reviewers can open it.
- **Verified live (2026-12-01):** a two-guest event: both invited, both reminded after the gap, one reply read ("Attending, party of 1"), the other marked `NO_REPLY`, and `[EV-TEST] Final headcount` delivered to the host.

Gmail setup for your own copy: Google Cloud project › enable the Gmail API › Google Auth Platform (Internal for a Workspace domain) › OAuth client "Web application" with redirect URI `<app>/api/gmail/callback` › set the variables above › Settings › **Connect Gmail**.

Run the test suite against Postgres too (uses a throwaway schema `t_basil`): `PG_URL_FILE=<file holding the URL> .venv/bin/python -m pytest -p tests.pg_plugin`.

## Deploy (your own server)

`Dockerfile` builds a single container; mount a volume at `/data` for the SQLite file.

```bash
docker build -t basil-brass .
docker run -d -p 8000:8000 -v basil-data:/data --env-file .env basil-brass
```

Put it behind HTTPS (any reverse proxy, or a platform such as Render, Railway or Fly.io with a persistent volume), and always set `APP_PASSWORD`. Run **one** instance: the scheduler lives in the web process. Back up by copying `basil.db` (e.g. `sqlite3 basil.db ".backup 'backup.db'"`) on a schedule. `GET /api/health` reports the last scheduler tick and the last error, for uptime monitoring.

## Keys and accounts

Everything the brief needs runs on **free** accounts. Paid options are supported but never required.

| What | Cost | Needed for | Without it |
|---|---|---|---|
| Gmail / Workspace **app password** (`SMTP_*`, `IMAP_*`) | Free | Sending invitations, reminders and the report; reading replies | Test mode: everything simulated |
| `APP_PASSWORD` (you choose it) | Free | Anyone else opening the desk | Only safe on your own computer |
| Built-in reply reader | Free, offline | Reading replies | Always on |
| `GEMINI_API_KEY` from aistudio.google.com | Free tier | A second opinion on replies the built-in reader can't settle | Those guests get the one clarification email |
| Call / WhatsApp / email buttons | Free | The host's personal follow-up | Always on |
| `WHATSAPP_TOKEN` + `WHATSAPP_PHONE_NUMBER_ID` | **Paid** per message (Meta) | Automatic WhatsApp reminders | The free WhatsApp button is used instead |
| `ANTHROPIC_API_KEY` | **Paid** | An alternative reader | Not needed |
| `INBOUND_TOKEN` | Free | Replies pushed by a provider webhook | Not needed with Gmail |

### How well the free reader reads replies

`scripts/eval_replies.py` scores it on 167 realistic replies (formal, casual, Indian English, Hinglish, emoji, email signatures, plus-ones, dietary needs, opt-outs) and on 60 held-out replies written after it was tuned. A *wrong* answer changes a headcount; a *safe* answer is an unclear reading that sends the guest the clarification email.

- On the held-out set before its last fixes: 55 correct, 1 safe, **4 wrong**. Those four gaps were fixed in general form ("one guest", conditions like "if my flight lands", "remove my email", "count me and my partner in").
- Today: **0 wrong** on all 227 replies, enforced by `tests/test_reply_eval.py`.

Expect real guests to find phrasings it hasn't seen. When that happens the safe outcome is a clarification email, and new phrasings can be added to `app/reply_bank.py` with their meaning.

## Known limitations

- Built on SQLite plus an in-process scheduler, not PostgreSQL plus Redis (neither was installed here). That suits one agency running about 15 events a month. Moving to Postgres means swapping `db.py` and the `INSERT OR IGNORE` statements.
- Single host login (HTTP Basic, user `host`). There are no per-user accounts or roles.
- A Claude call holds the app's write lock for its duration (up to about a minute). That is fine at this volume; at higher volume, interpret outside the lock.
- If the process dies between handing an email to SMTP and recording it as sent, that row stays `SENDING` and is not retried. That risks one missing email rather than a duplicate, and it shows in the Email Activity tab.
- Plain-text emails only. Inbound HTML-only emails are read from their text part, if any.
- The Claude path is written against the SDK docs but was **not run against the live API** here (no key configured). The keyword fallback is what the tests exercise. Without a key, third-person notes ("he said yes, bringing his wife") are too ambiguous for the rules, so **Log reply** offers a structured *They answered* form (coming or not, party size, dietary) that needs no interpretation.
- The Resend sender was tested against a stubbed HTTP call, not the live API (no key here).
- The Docker image was not built here (Docker isn't installed on this machine).
