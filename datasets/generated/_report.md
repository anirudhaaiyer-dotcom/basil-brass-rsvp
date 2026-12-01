# Dataset check: datasets/generated

120 files in 2.2s. **120 passed, 0 failed.**

| File | Expected | Outcome | OK | Detail |
|---|---|---|---|---|
| invalid-091-missing-guests-sheet.xlsx | invalid | rejected | yes | Missing sheet "Guests". |
| invalid-092-missing-event-sheet.xlsx | invalid | rejected | yes | Missing sheet "Event". |
| invalid-093-empty-guest-list.xlsx | invalid | rejected | yes | Guests sheet has no guests. |
| invalid-094-guest-without-email.xlsx | invalid | rejected | yes | Guests sheet row 4: email is empty. |
| invalid-095-guest-without-id.xlsx | invalid | rejected | yes | Guests sheet row 4: guest_id is empty. |
| invalid-096-guest-without-name.xlsx | invalid | rejected | yes | Guests sheet row 4: name is empty. |
| invalid-097-host-email-missing.xlsx | invalid | rejected | yes | Event sheet row 2: host_email is empty. |
| invalid-098-host-email-malformed.xlsx | invalid | rejected | yes | Event sheet row 2: host_email "host.example.com" is not a valid email address. |
| invalid-099-guest-email-malformed.xlsx | invalid | rejected | yes | Guests sheet row 4: email "bad@" is not a valid email address. |
| invalid-100-duplicate-guest-id.xlsx | invalid | rejected | yes | Guests sheet row 8: duplicate guest_id "G001" (also on row 2). |
| invalid-101-duplicate-email.xlsx | invalid | rejected | yes | Guests sheet row 8: email "ishita.shaikh.1@example.com" is already used on row 2; each guest needs their own address so replies can be matched. |
| invalid-102-capacity-zero.xlsx | invalid | rejected | yes | Event sheet row 2: venue_capacity must be a whole number above 0 (got "0"). |
| invalid-103-capacity-text.xlsx | invalid | rejected | yes | Event sheet row 2: venue_capacity must be a whole number above 0 (got "lots"). |
| invalid-104-capacity-missing.xlsx | invalid | rejected | yes | Event sheet row 2: venue_capacity must be a whole number above 0 (got ""). |
| invalid-105-capacity-negative.xlsx | invalid | rejected | yes | Event sheet row 2: venue_capacity must be a whole number above 0 (got "-5"). |
| invalid-106-gap-not-shorter-than-window.xlsx | invalid | rejected | yes | Event sheet row 2: reminder_gap_minutes (45) must be shorter than rsvp_window_minutes (45), otherwise no reminder could ever be sent. |
| invalid-107-gap-missing.xlsx | invalid | rejected | yes | Event sheet row 2: reminder_gap_minutes must be a whole number above 0 (got ""). |
| invalid-108-window-missing.xlsx | invalid | rejected | yes | Event sheet row 2: rsvp_window_minutes must be a whole number above 0 (got ""). |
| invalid-109-window-fraction.xlsx | invalid | rejected | yes | Event sheet row 2: rsvp_window_minutes must be a whole number above 0 (got "44.5"). |
| invalid-110-event-id-missing.xlsx | invalid | rejected | yes | Event sheet row 2: event_id is empty. |
| invalid-111-event-id-bad-characters.xlsx | invalid | rejected | yes | Event sheet row 2: event_id "[EV]/1" may only use letters, digits, "-" and "_". |
| invalid-112-event-name-missing.xlsx | invalid | rejected | yes | Event sheet row 2: event_name is empty. |
| invalid-113-two-event-rows.xlsx | invalid | rejected | yes | Event sheet must have exactly one event row; found 2. |
| invalid-114-vip-value-unknown.xlsx | invalid | rejected | yes | Guests sheet row 4: vip must be Yes or No (got "perhaps"). |
| invalid-115-email-column-missing.xlsx | invalid | rejected | yes | Guests sheet is missing column(s): email. |
| invalid-116-event-columns-missing.xlsx | invalid | rejected | yes | Event sheet is missing column(s): event_id, event_name, venue_capacity, host_email, reminder_gap_minutes, rsvp_window_minutes. |
| invalid-117-many-problems-at-once.xlsx | invalid | rejected | yes | Event sheet row 2: event_id is empty. / Event sheet row 2: event_name is empty. / Event sheet row 2: venue_capacity must be a whole number above 0 (got "0"). … |
| invalid-118-corrupted-file.xlsx | invalid | rejected | yes | The file could not be opened as an Excel .xlsx workbook (BadZipFile). Please upload the Basil & Brass template saved as .xlsx. |
| invalid-119-old-xls-format.xlsx | invalid | rejected | yes | This is an old Excel 97-2003 (.xls) file. Open it in Excel or Google Sheets and save it as .xlsx, then upload again. |
| invalid-120-empty-file.xlsx | invalid | rejected | yes | The file could not be opened as an Excel .xlsx workbook (BadZipFile). Please upload the Basil & Brass template saved as .xlsx. |
| valid-001-1guests-style0.xlsx | valid | rehearsed | yes | 1 guests, 1/1 seats, 0 waitlisted, 0 VIP escalations, 23 checks passed, 1 suspicious emails flagged |
| valid-002-3guests-style1.xlsx | valid | rehearsed | yes | 3 guests, 2/2 seats, 1 waitlisted, 0 VIP escalations, 23 checks passed, 3 suspicious emails flagged |
| valid-003-8guests-style2.xlsx | valid | rehearsed | yes | 8 guests, 3/3 seats, 4 waitlisted, 0 VIP escalations, 23 checks passed, 8 suspicious emails flagged |
| valid-004-15guests-style3.xlsx | valid | rehearsed | yes | 15 guests, 13/22 seats, 0 waitlisted, 0 VIP escalations, 23 checks passed, 15 suspicious emails flagged |
| valid-005-25guests-style4.xlsx | valid | rehearsed | yes | 25 guests, 21/62 seats, 0 waitlisted, 0 VIP escalations, 23 checks passed, 25 suspicious emails flagged |
| valid-006-40guests-style5.xlsx | valid | rehearsed | yes | 40 guests, 16/16 seats, 5 waitlisted, 0 VIP escalations, 23 checks passed, 40 suspicious emails flagged |
| valid-007-60guests-style6.xlsx | valid | rehearsed | yes | 60 guests, 50/60 seats, 0 waitlisted, 0 VIP escalations, 23 checks passed, 60 suspicious emails flagged |
| valid-008-80guests-style7.xlsx | valid | rehearsed | yes | 80 guests, 60/200 seats, 0 waitlisted, 1 VIP escalations, 23 checks passed, 80 suspicious emails flagged |
| valid-009-100guests-style0.xlsx | valid | rehearsed | yes | 100 guests, 70/70 seats, 2 waitlisted, 6 VIP escalations, 23 checks passed, 100 suspicious emails flagged |
| valid-010-120guests-style1.xlsx | valid | rehearsed | yes | 120 guests, 48/48 seats, 24 waitlisted, 0 VIP escalations, 23 checks passed, 120 suspicious emails flagged |
| valid-011-150guests-style2.xlsx | valid | rehearsed | yes | 150 guests, 60/60 seats, 32 waitlisted, 5 VIP escalations, 23 checks passed, 150 suspicious emails flagged |
| valid-012-1guests-style3.xlsx | valid | rehearsed | yes | 1 guests, 1/2 seats, 0 waitlisted, 0 VIP escalations, 23 checks passed, 1 suspicious emails flagged |
| valid-013-3guests-style4.xlsx | valid | rehearsed | yes | 3 guests, 3/3 seats, 0 waitlisted, 0 VIP escalations, 23 checks passed, 3 suspicious emails flagged |
| valid-014-8guests-style5.xlsx | valid | rehearsed | yes | 8 guests, 4/5 seats, 0 waitlisted, 0 VIP escalations, 23 checks passed, 8 suspicious emails flagged |
| valid-015-15guests-style6.xlsx | valid | rehearsed | yes | 15 guests, 11/15 seats, 0 waitlisted, 0 VIP escalations, 23 checks passed, 15 suspicious emails flagged |
| valid-016-25guests-style7.xlsx | valid | rehearsed | yes | 25 guests, 10/10 seats, 4 waitlisted, 0 VIP escalations, 23 checks passed, 25 suspicious emails flagged |
| valid-017-40guests-style0.xlsx | valid | rehearsed | yes | 40 guests, 36/60 seats, 0 waitlisted, 0 VIP escalations, 23 checks passed, 40 suspicious emails flagged |
| valid-018-60guests-style1.xlsx | valid | rehearsed | yes | 60 guests, 42/42 seats, 0 waitlisted, 4 VIP escalations, 23 checks passed, 60 suspicious emails flagged |
| valid-019-80guests-style2.xlsx | valid | rehearsed | yes | 80 guests, 66/120 seats, 0 waitlisted, 1 VIP escalations, 23 checks passed, 80 suspicious emails flagged |
| valid-020-100guests-style3.xlsx | valid | rehearsed | yes | 100 guests, 67/100 seats, 0 waitlisted, 7 VIP escalations, 23 checks passed, 100 suspicious emails flagged |
| valid-021-120guests-style4.xlsx | valid | rehearsed | yes | 120 guests, 85/120 seats, 0 waitlisted, 6 VIP escalations, 23 checks passed, 120 suspicious emails flagged |
| valid-022-150guests-style5.xlsx | valid | rehearsed | yes | 150 guests, 136/225 seats, 0 waitlisted, 6 VIP escalations, 23 checks passed, 150 suspicious emails flagged |
| valid-023-1guests-style6.xlsx | valid | rehearsed | yes | 1 guests, 1/1 seats, 0 waitlisted, 0 VIP escalations, 23 checks passed, 1 suspicious emails flagged |
| valid-024-3guests-style7.xlsx | valid | rehearsed | yes | 3 guests, 1/1 seats, 1 waitlisted, 0 VIP escalations, 23 checks passed, 3 suspicious emails flagged |
| valid-025-8guests-style0.xlsx | valid | rehearsed | yes | 8 guests, 7/12 seats, 0 waitlisted, 0 VIP escalations, 23 checks passed, 8 suspicious emails flagged |
| valid-026-15guests-style1.xlsx | valid | rehearsed | yes | 15 guests, 6/6 seats, 3 waitlisted, 0 VIP escalations, 23 checks passed, 15 suspicious emails flagged |
| valid-027-25guests-style2.xlsx | valid | rehearsed | yes | 25 guests, 10/10 seats, 7 waitlisted, 1 VIP escalations, 23 checks passed, 25 suspicious emails flagged |
| valid-028-40guests-style3.xlsx | valid | rehearsed | yes | 40 guests, 29/100 seats, 0 waitlisted, 2 VIP escalations, 23 checks passed, 40 suspicious emails flagged |
| valid-029-60guests-style4.xlsx | valid | rehearsed | yes | 60 guests, 42/42 seats, 0 waitlisted, 3 VIP escalations, 23 checks passed, 60 suspicious emails flagged |
| valid-030-80guests-style5.xlsx | valid | rehearsed | yes | 80 guests, 32/32 seats, 13 waitlisted, 2 VIP escalations, 23 checks passed, 80 suspicious emails flagged |
| valid-031-100guests-style6.xlsx | valid | rehearsed | yes | 100 guests, 40/40 seats, 18 waitlisted, 0 VIP escalations, 23 checks passed, 100 suspicious emails flagged |
| valid-032-120guests-style7.xlsx | valid | rehearsed | yes | 120 guests, 106/300 seats, 0 waitlisted, 1 VIP escalations, 23 checks passed, 120 suspicious emails flagged |
| valid-033-150guests-style0.xlsx | valid | rehearsed | yes | 150 guests, 60/60 seats, 32 waitlisted, 11 VIP escalations, 23 checks passed, 150 suspicious emails flagged |
| valid-034-1guests-style1.xlsx | valid | rehearsed | yes | 1 guests, 1/1 seats, 0 waitlisted, 0 VIP escalations, 23 checks passed, 1 suspicious emails flagged |
| valid-035-3guests-style2.xlsx | valid | rehearsed | yes | 3 guests, 3/4 seats, 1 waitlisted, 0 VIP escalations, 23 checks passed, 3 suspicious emails flagged |
| valid-036-8guests-style3.xlsx | valid | rehearsed | yes | 8 guests, 4/8 seats, 0 waitlisted, 0 VIP escalations, 23 checks passed, 8 suspicious emails flagged |
| valid-037-15guests-style4.xlsx | valid | rehearsed | yes | 15 guests, 6/6 seats, 6 waitlisted, 0 VIP escalations, 23 checks passed, 15 suspicious emails flagged |
| valid-038-25guests-style5.xlsx | valid | rehearsed | yes | 25 guests, 25/25 seats, 0 waitlisted, 2 VIP escalations, 23 checks passed, 25 suspicious emails flagged |
| valid-039-40guests-style6.xlsx | valid | rehearsed | yes | 40 guests, 35/100 seats, 0 waitlisted, 0 VIP escalations, 23 checks passed, 40 suspicious emails flagged |
| valid-040-60guests-style7.xlsx | valid | rehearsed | yes | 60 guests, 24/24 seats, 7 waitlisted, 1 VIP escalations, 23 checks passed, 60 suspicious emails flagged |
| valid-041-80guests-style0.xlsx | valid | rehearsed | yes | 80 guests, 54/80 seats, 0 waitlisted, 3 VIP escalations, 23 checks passed, 80 suspicious emails flagged |
| valid-042-100guests-style1.xlsx | valid | rehearsed | yes | 100 guests, 40/40 seats, 28 waitlisted, 4 VIP escalations, 23 checks passed, 100 suspicious emails flagged |
| valid-043-120guests-style2.xlsx | valid | rehearsed | yes | 120 guests, 87/120 seats, 0 waitlisted, 0 VIP escalations, 23 checks passed, 120 suspicious emails flagged |
| valid-044-150guests-style3.xlsx | valid | rehearsed | yes | 150 guests, 128/375 seats, 0 waitlisted, 5 VIP escalations, 23 checks passed, 150 suspicious emails flagged |
| valid-045-1guests-style4.xlsx | valid | rehearsed | yes | 1 guests, 1/1 seats, 0 waitlisted, 0 VIP escalations, 23 checks passed, 1 suspicious emails flagged |
| valid-046-3guests-style5.xlsx | valid | rehearsed | yes | 3 guests, 2/4 seats, 0 waitlisted, 0 VIP escalations, 23 checks passed, 3 suspicious emails flagged |
| valid-047-8guests-style6.xlsx | valid | rehearsed | yes | 8 guests, 3/3 seats, 5 waitlisted, 1 VIP escalations, 23 checks passed, 8 suspicious emails flagged |
| valid-048-15guests-style7.xlsx | valid | rehearsed | yes | 15 guests, 15/37 seats, 0 waitlisted, 1 VIP escalations, 23 checks passed, 15 suspicious emails flagged |
| valid-049-25guests-style0.xlsx | valid | rehearsed | yes | 25 guests, 17/17 seats, 1 waitlisted, 1 VIP escalations, 23 checks passed, 25 suspicious emails flagged |
| valid-050-40guests-style1.xlsx | valid | rehearsed | yes | 40 guests, 25/40 seats, 0 waitlisted, 0 VIP escalations, 23 checks passed, 40 suspicious emails flagged |
| valid-051-60guests-style2.xlsx | valid | rehearsed | yes | 60 guests, 42/42 seats, 0 waitlisted, 1 VIP escalations, 23 checks passed, 60 suspicious emails flagged |
| valid-052-80guests-style3.xlsx | valid | rehearsed | yes | 80 guests, 32/32 seats, 18 waitlisted, 4 VIP escalations, 23 checks passed, 80 suspicious emails flagged |
| valid-053-100guests-style4.xlsx | valid | rehearsed | yes | 100 guests, 40/40 seats, 19 waitlisted, 0 VIP escalations, 23 checks passed, 100 suspicious emails flagged |
| valid-054-120guests-style5.xlsx | valid | rehearsed | yes | 120 guests, 84/84 seats, 3 waitlisted, 7 VIP escalations, 23 checks passed, 120 suspicious emails flagged |
| valid-055-150guests-style6.xlsx | valid | rehearsed | yes | 150 guests, 113/225 seats, 0 waitlisted, 1 VIP escalations, 23 checks passed, 150 suspicious emails flagged |
| valid-056-1guests-style7.xlsx | valid | rehearsed | yes | 1 guests, 1/1 seats, 0 waitlisted, 0 VIP escalations, 23 checks passed, 1 suspicious emails flagged |
| valid-057-3guests-style0.xlsx | valid | rehearsed | yes | 3 guests, 3/3 seats, 0 waitlisted, 0 VIP escalations, 23 checks passed, 3 suspicious emails flagged |
| valid-058-8guests-style1.xlsx | valid | rehearsed | yes | 8 guests, 14/20 seats, 0 waitlisted, 0 VIP escalations, 23 checks passed, 8 suspicious emails flagged |
| valid-059-15guests-style2.xlsx | valid | rehearsed | yes | 15 guests, 15/22 seats, 0 waitlisted, 1 VIP escalations, 23 checks passed, 15 suspicious emails flagged |
| valid-060-25guests-style3.xlsx | valid | rehearsed | yes | 25 guests, 17/62 seats, 0 waitlisted, 3 VIP escalations, 23 checks passed, 25 suspicious emails flagged |
| valid-061-40guests-style4.xlsx | valid | rehearsed | yes | 40 guests, 24/100 seats, 0 waitlisted, 1 VIP escalations, 23 checks passed, 40 suspicious emails flagged |
| valid-062-60guests-style5.xlsx | valid | rehearsed | yes | 60 guests, 50/150 seats, 0 waitlisted, 0 VIP escalations, 23 checks passed, 60 suspicious emails flagged |
| valid-063-80guests-style6.xlsx | valid | rehearsed | yes | 80 guests, 59/80 seats, 0 waitlisted, 0 VIP escalations, 23 checks passed, 80 suspicious emails flagged |
| valid-064-100guests-style7.xlsx | valid | rehearsed | yes | 100 guests, 79/100 seats, 0 waitlisted, 1 VIP escalations, 23 checks passed, 100 suspicious emails flagged |
| valid-065-120guests-style0.xlsx | valid | rehearsed | yes | 120 guests, 84/84 seats, 0 waitlisted, 3 VIP escalations, 23 checks passed, 120 suspicious emails flagged |
| valid-066-150guests-style1.xlsx | valid | rehearsed | yes | 150 guests, 105/375 seats, 0 waitlisted, 0 VIP escalations, 23 checks passed, 150 suspicious emails flagged |
| valid-067-1guests-style2.xlsx | valid | rehearsed | yes | 1 guests, 1/2 seats, 0 waitlisted, 0 VIP escalations, 23 checks passed, 1 suspicious emails flagged |
| valid-068-3guests-style3.xlsx | valid | rehearsed | yes | 3 guests, 3/3 seats, 0 waitlisted, 1 VIP escalations, 23 checks passed, 3 suspicious emails flagged |
| valid-069-8guests-style4.xlsx | valid | rehearsed | yes | 8 guests, 14/20 seats, 0 waitlisted, 0 VIP escalations, 23 checks passed, 8 suspicious emails flagged |
| valid-070-15guests-style5.xlsx | valid | rehearsed | yes | 15 guests, 12/15 seats, 0 waitlisted, 0 VIP escalations, 23 checks passed, 15 suspicious emails flagged |
| valid-071-25guests-style6.xlsx | valid | rehearsed | yes | 25 guests, 20/25 seats, 0 waitlisted, 0 VIP escalations, 23 checks passed, 25 suspicious emails flagged |
| valid-072-40guests-style7.xlsx | valid | rehearsed | yes | 40 guests, 16/16 seats, 9 waitlisted, 0 VIP escalations, 23 checks passed, 40 suspicious emails flagged |
| valid-073-60guests-style0.xlsx | valid | rehearsed | yes | 60 guests, 50/90 seats, 0 waitlisted, 3 VIP escalations, 23 checks passed, 60 suspicious emails flagged |
| valid-074-80guests-style1.xlsx | valid | rehearsed | yes | 80 guests, 57/200 seats, 0 waitlisted, 0 VIP escalations, 23 checks passed, 80 suspicious emails flagged |
| valid-075-100guests-style2.xlsx | valid | rehearsed | yes | 100 guests, 70/70 seats, 0 waitlisted, 4 VIP escalations, 23 checks passed, 100 suspicious emails flagged |
| valid-076-120guests-style3.xlsx | valid | rehearsed | yes | 120 guests, 79/300 seats, 0 waitlisted, 2 VIP escalations, 23 checks passed, 120 suspicious emails flagged |
| valid-077-150guests-style4.xlsx | valid | rehearsed | yes | 150 guests, 105/105 seats, 11 waitlisted, 9 VIP escalations, 23 checks passed, 150 suspicious emails flagged |
| valid-078-1guests-style5.xlsx | valid | rehearsed | yes | 1 guests, 1/2 seats, 0 waitlisted, 0 VIP escalations, 23 checks passed, 1 suspicious emails flagged |
| valid-079-3guests-style6.xlsx | valid | rehearsed | yes | 3 guests, 3/3 seats, 0 waitlisted, 0 VIP escalations, 23 checks passed, 3 suspicious emails flagged |
| valid-080-8guests-style7.xlsx | valid | rehearsed | yes | 8 guests, 5/5 seats, 1 waitlisted, 1 VIP escalations, 23 checks passed, 8 suspicious emails flagged |
| valid-081-15guests-style0.xlsx | valid | rehearsed | yes | 15 guests, 13/15 seats, 0 waitlisted, 0 VIP escalations, 23 checks passed, 15 suspicious emails flagged |
| valid-082-25guests-style1.xlsx | valid | rehearsed | yes | 25 guests, 27/37 seats, 0 waitlisted, 0 VIP escalations, 23 checks passed, 25 suspicious emails flagged |
| valid-083-40guests-style2.xlsx | valid | rehearsed | yes | 40 guests, 36/60 seats, 0 waitlisted, 0 VIP escalations, 23 checks passed, 40 suspicious emails flagged |
| valid-084-60guests-style3.xlsx | valid | rehearsed | yes | 60 guests, 44/150 seats, 0 waitlisted, 2 VIP escalations, 23 checks passed, 60 suspicious emails flagged |
| valid-085-80guests-style4.xlsx | valid | rehearsed | yes | 80 guests, 55/56 seats, 0 waitlisted, 0 VIP escalations, 23 checks passed, 80 suspicious emails flagged |
| valid-086-100guests-style5.xlsx | valid | rehearsed | yes | 100 guests, 40/40 seats, 8 waitlisted, 8 VIP escalations, 23 checks passed, 100 suspicious emails flagged |
| valid-087-120guests-style6.xlsx | valid | rehearsed | yes | 120 guests, 106/180 seats, 0 waitlisted, 6 VIP escalations, 23 checks passed, 120 suspicious emails flagged |
| valid-088-150guests-style7.xlsx | valid | rehearsed | yes | 150 guests, 120/375 seats, 0 waitlisted, 5 VIP escalations, 23 checks passed, 150 suspicious emails flagged |
| valid-089-1guests-style0.xlsx | valid | rehearsed | yes | 1 guests, 1/1 seats, 0 waitlisted, 0 VIP escalations, 23 checks passed, 1 suspicious emails flagged |
| valid-090-3guests-style1.xlsx | valid | rehearsed | yes | 3 guests, 4/7 seats, 0 waitlisted, 0 VIP escalations, 23 checks passed, 3 suspicious emails flagged |
