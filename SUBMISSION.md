# Basil & Brass RSVP desk: submission

**AI with Mihirr Sose · Term 2 mid-term build · Anirudha Aiyer**

| What | Link |
|---|---|
| Live app (Vercel) | https://basil-brass-rsvp-smoky.vercel.app |
| GitHub repo | https://github.com/anirudhaaiyer-dotcom/basil-brass-rsvp |
| Launch video (20 s) | https://raw.githubusercontent.com/anirudhaaiyer-dotcom/basil-brass-rsvp/main/docs/launch-video.mp4 |

## How to test it
1. Open the live app (no login). **Get the template** or use your own Excel guest list. Put **real email addresses you can read** for the guests and the host.
2. Upload it. A broken file (missing sheet, empty guest list, guest without email, no host email) is rejected with every problem listed by row, the host is emailed what's wrong, and nothing goes to guests.
3. Check it, let the practice run finish, then **Send**. Every guest gets one invitation from the host's Gmail; every subject starts with the event ID, e.g. `[EV-01]`.
4. Reply from the guest inboxes in your own words: "yes, bringing my wife, she's vegetarian", "maybe", "can't make it", "stop emailing me". Unclear replies get one clarifying email; silent guests get reminders after the gap (two at most); declines and opt-outs are never emailed again.
5. When the RSVP window closes (or **Close now**), the host gets `[EV-01] Final headcount` with `G001 | ATTENDING | 2` lines, the total including plus-ones and the dietary counts. A silent VIP triggers `[EV-01] ESCALATION [G004]`. Guests who don't fit are told they're waitlisted. The caterer is never contacted.

## What's inside
- FastAPI + Postgres (Neon) on Vercel; SQLite locally. Gmail API with Google sign-in for real email.
- Reply reader: free rule-based parser (0 wrong on 227 test replies), optional free Gemini second opinion.
- 157 automated tests; 120 generated datasets (90 valid, 30 broken) all pass the 23-rule checker (`scripts/datasets.py`); the app's Test lab runs the same check on any uploaded files.
- Verified live on 2026-12-01: two real guests invited and reminded, a reply read, `NO_REPLY` recorded, final headcount delivered.

Details: `README.md` (policies, screens, setup) and `DEVELOPMENT_LOG.md`.
