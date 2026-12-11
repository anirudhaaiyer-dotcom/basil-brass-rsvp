"use strict";
// Basil & Brass RSVP desk. Plain JS, no build step. Every figure comes from the API; nothing is invented here.

const $ = (s, el = document) => el.querySelector(s);
const $$ = (s, el = document) => [...el.querySelectorAll(s)];
const main = $("#main");
let CONFIG = { email_live: false, provider: "mock", whatsapp: "none" };
let refreshTimer = null;
let lastFile = null;                       // the rejected upload, kept so it can be sent back marked up
const ui = { tab: "guests", q: "", gfilter: "all", ffilter: "all", kind: "", live: null };

// ---------------------------------------------------------------- helpers
const esc = (v) => String(v ?? "").replace(/[&<>"']/g, (c) => ({ "&": "&amp;", "<": "&lt;", ">": "&gt;", '"': "&quot;", "'": "&#39;" }[c]));
const IST = { timeZone: "Asia/Kolkata" };
const fmtTime = (iso) => iso ? new Intl.DateTimeFormat("en-IN", { hour: "numeric", minute: "2-digit", ...IST }).format(new Date(iso)) : "—";
const fmtDay = (iso) => iso ? new Intl.DateTimeFormat("en-IN", { day: "numeric", month: "short", hour: "numeric", minute: "2-digit", ...IST }).format(new Date(iso)) : "—";
const dayNum = (iso) => new Intl.DateTimeFormat("en-IN", { day: "2-digit", ...IST }).format(new Date(iso));
const monName = (iso) => new Intl.DateTimeFormat("en-IN", { month: "short", weekday: "short", ...IST }).format(new Date(iso));
const nf = new Intl.NumberFormat("en-IN");
const n = (v) => nf.format(v ?? 0);
const plural = (k, one, many) => `${n(k)} ${k === 1 ? one : (many || one + "s")}`;
function until(iso) {
  const m = Math.round((new Date(iso) - Date.now()) / 60000);
  if (m <= 0) return "now";
  if (m < 60) return `${m} min`;
  const h = Math.floor(m / 60), r = m % 60;
  return r ? `${h} h ${r} min` : `${h} h`;
}
function ago(iso) {
  const m = Math.round((Date.now() - new Date(iso)) / 60000);
  if (m < 1) return "just now";
  if (m < 60) return `${m} min ago`;
  const h = Math.floor(m / 60);
  return h < 24 ? `${h} h ago` : fmtDay(iso);
}
const initials = (name) => (name || "?").split(/\s+/).filter(Boolean).slice(0, 2).map((w) => w[0].toUpperCase()).join("");
const hue = (s) => { let h = 0; for (const c of String(s)) h = (h * 31 + c.charCodeAt(0)) % 360; return [25, 95, 160, 205, 265, 330][h % 6]; };
const av = (name, key) => `<span class="av" style="--h:${hue(key || name)}" aria-hidden="true">${esc(initials(name))}</span>`;
const firstLine = (t) => String(t || "").split(/\n\s*\n|\nOn .+wrote:/)[0].replace(/\s+/g, " ").trim();
const fmtPhone = (p) => (p && p.startsWith("+91") && p.length === 13 ? `+91 ${p.slice(3, 8)} ${p.slice(8)}` : p || "");

const ICONS = {
  today: '<circle cx="12" cy="12" r="8.5"/><path d="M12 7.5V12l3 2"/>',
  plus: '<path d="M12 5v14M5 12h14"/>',
  ticket: '<path d="M4 7a2 2 0 0 1 2-2h12a2 2 0 0 1 2 2v2a2 2 0 0 0 0 4v2a2 2 0 0 1-2 2H6a2 2 0 0 1-2-2v-2a2 2 0 0 0 0-4z"/><path d="M14 5v14" stroke-dasharray="2 2"/>',
  flag: '<path d="M5 21V4M5 4h11l-2 4 2 4H5"/>',
  cog: '<circle cx="12" cy="12" r="3"/><path d="M12 2.5v3M12 18.5v3M4.2 4.2l2.1 2.1M17.7 17.7l2.1 2.1M2.5 12h3M18.5 12h3M4.2 19.8l2.1-2.1M17.7 6.3l2.1-2.1"/>',
  send: '<path d="M21 3 10 14M21 3l-7 18-4-7-7-4z"/>',
  phone: '<path d="M5 4h4l2 5-2.5 1.5a11 11 0 0 0 5 5L15 13l5 2v4a2 2 0 0 1-2 2A16 16 0 0 1 3 6a2 2 0 0 1 2-2"/>',
  mail: '<rect x="3" y="5" width="18" height="14" rx="3"/><path d="m4 7 8 6 8-6"/>',
  wa: '<path d="M4 20l1.3-3.9A8 8 0 1 1 8 19.2z"/><path d="M9 9.5c0 3 2.5 5.5 5.5 5.5l1-1.5-2-1-1 1a4 4 0 0 1-2-2l1-1-1-2z"/>',
  chev: '<path d="m9 6 6 6-6 6"/>', back: '<path d="m15 6-6 6 6 6"/>',
  check: '<path d="m5 12 5 5 9-10"/>', alert: '<path d="M12 8v5M12 16.5v.5"/><circle cx="12" cy="12" r="9"/>',
  up: '<path d="M12 16V4M6 10l6-6 6 6M4 20h16"/>', down: '<path d="M12 4v12M6 10l6 6 6-6M4 20h16"/>',
  search: '<circle cx="11" cy="11" r="7"/><path d="m20 20-3.5-3.5"/>',
  retry: '<path d="M4 12a8 8 0 0 1 14-5.3L20 9M20 4v5h-5M20 12a8 8 0 0 1-14 5.3L4 15M4 20v-5h5"/>',
  print: '<path d="M7 9V3h10v6M7 17H5a2 2 0 0 1-2-2v-4a2 2 0 0 1 2-2h14a2 2 0 0 1 2 2v4a2 2 0 0 1-2 2h-2"/><path d="M7 14h10v7H7z"/>',
  copy: '<rect x="9" y="9" width="11" height="11" rx="2"/><path d="M5 15V5a2 2 0 0 1 2-2h10"/>',
  play: '<path d="M7 5v14l12-7z"/>', lab: '<path d="M9 3h6M10 3v6l-5 9a2 2 0 0 0 1.8 3h10.4a2 2 0 0 0 1.8-3l-5-9V3"/>',
};
const ic = (k, label) => `<svg class="i" viewBox="0 0 24 24"${label ? ` role="img" aria-label="${esc(label)}"` : ' aria-hidden="true"'}>${ICONS[k]}</svg>`;

async function api(path, opts = {}) {
  const res = await fetch(path, { credentials: "same-origin", ...opts });
  const ct = res.headers.get("content-type") || "";
  const data = ct.includes("json") ? await res.json() : ct.includes("text") ? await res.text() : await res.blob();
  if (!res.ok) {
    const d = data && data.detail !== undefined ? data.detail : data;
    const err = new Error(typeof d === "string" ? d : (d && d.errors ? d.errors.join(" ") : `Something went wrong (${res.status}). Try again.`));
    err.detail = d; err.status = res.status;
    throw err;
  }
  return data;
}
const post = (path, body) => api(path, { method: "POST", headers: { "Content-Type": "application/json" }, body: JSON.stringify(body || {}) });
function toast(text) {
  const t = $("#toast");
  t.textContent = text;
  t.classList.add("show");
  clearTimeout(toast.h);
  toast.h = setTimeout(() => t.classList.remove("show"), 4200);
}
function download(blob, name) {
  const a = document.createElement("a");
  a.href = URL.createObjectURL(blob); a.download = name; document.body.append(a); a.click();
  setTimeout(() => { URL.revokeObjectURL(a.href); a.remove(); }, 500);
}

const STATUS = {
  INVITED: ["Waiting", ""], ATTENDING: ["Coming", "pos"], CONFIRMED: ["Seated", "pos"], DECLINED: ["Not coming", ""],
  CLARIFICATION_PENDING: ["Asked to confirm", "warn"], UNCLEAR: ["Didn't confirm", ""], NO_REPLY: ["No reply", "bad"], WAITLISTED: ["Waitlisted", "bad"],
  DRAFT: ["Draft, not sent", "info"], ACTIVE: ["Collecting replies", "live"], CLOSED: ["Closed", ""],
  SIMULATED: ["Simulated", "info"], SENT: ["Sent", "pos"], PENDING: ["Queued", ""], SENDING: ["Sending", "warn"], FAILED: ["Failed", "bad"],
  RECEIVED: ["Received", ""], PROCESSED: ["Read", "pos"], IGNORED: ["Ignored", ""], LATE: ["Late", "warn"],
};
const pill = (s) => { const [t, c] = STATUS[s] || [s, ""]; return `<span class="pill ${c}">${esc(t)}</span>`; };
const KIND = { INVITE: "Invitation", REMINDER: "Reminder", CLARIFY: "Asked to confirm", WAITLIST: "Waitlist notice", PARTIAL: "Your places",
  ESCALATION: "VIP alert to host", FINAL_REPORT: "Final report", VALIDATION_ERROR: "File rejected", REPLY: "Guest reply",
  LOGGED: "Logged by you", TEST: "Test email", WHATSAPP: "WhatsApp reminder", CONFIRM: "RSVP confirmation",
  NOTED: "Noted as not coming", LATE: "Replies closed note", LATE_REPLY: "Late reply to host" };
const FLAG_KIND = { placeholder: "won't arrive", typo: "probably a typo", disposable: "throwaway inbox", shared: "shared inbox" };
const groups = (by) => { const g = (k) => by[k] || 0;
  return { coming: g("ATTENDING") + g("CONFIRMED"), ask: g("CLARIFICATION_PENDING"), wait: g("INVITED"), out: g("DECLINED") + g("UNCLEAR") + g("NO_REPLY"), wl: g("WAITLISTED") }; };

// ---------------------------------------------------------------- shell
const NAV = [["today", "#/", "today", "Today"], ["new", "#/new", "plus", "New event"], ["events", "#/events", "ticket", "Events"],
  ["fu", "#/followups", "flag", "Follow-ups"], ["settings", "#/settings", "cog", "Settings"]];
let badge = 0;
function shell(which, crumb, right = "") {
  const link = (bottom) => NAV.map(([k, href, icon, label]) => `<a href="${href}" ${k === which ? 'aria-current="page"' : ""}>${ic(icon)}<span>${label}</span>${
    k === "fu" && badge ? `<span class="count" aria-label="${badge} need you">${badge}</span>` : ""}</a>`).join("");
  $("#nav").innerHTML = link(false);
  $("#bnav").innerHTML = link(true);
  $("#top").innerHTML = `<div class="crumb">${crumb}</div><div class="right">${right}</div>`;
  $("#ptop").innerHTML = `<a href="#/" aria-label="Today" style="display:flex">${$(".mark").outerHTML}</a><b>${(NAV.find(([k]) => k === which) || NAV[0])[3]}</b>
    <div class="right"><span class="pill ${CONFIG.email_live ? "pos" : "warn"}">${CONFIG.email_live ? "Live" : "Test"}</span></div>`;
}
async function loadBadge() {
  try { const f = await api("/api/followups"); badge = f.items.filter((x) => x.reason !== "waiting").length; return f; } catch (e) { return null; }
}

// ---------------------------------------------------------------- the ticket
function ticket(e, { hero = false, href = true } = {}) {
  const when = e.status === "DRAFT" ? null : (e.status === "CLOSED" ? e.finalized_at : e.deadline_at);
  const s = e.summary || {};
  const gr = s.by_status ? groups(s.by_status) : null;
  const inv = s.invited || e.guests || 0;
  const stub = when ? `<div><div class="day">${dayNum(when)}</div><div class="mon">${esc(monName(when))}</div></div>
      <div class="time">${e.status === "CLOSED" ? "closed" : "replies close"}<br>${fmtTime(when)}</div>`
    : `<div><div class="day">—</div><div class="mon">Not sent</div></div><div class="time">draft</div>`;
  const body = `<div class="tbody">
      <div style="display:flex;gap:8px;align-items:center;flex-wrap:wrap">${pill(e.status)}<span class="pill">${esc(e.event_code)}</span>${e.is_demo ? '<span class="pill info">Sample</span>' : ""}
        ${e.status === "ACTIVE" ? `<span class="meta">closes in <b style="color:#fff">${until(e.deadline_at)}</b></span>` : ""}</div>
      ${hero ? `<h1 class="tname">${esc(e.name)}</h1>` : `<div class="tname">${esc(e.name)}</div>`}
      ${gr ? `<div class="bar" role="img" aria-label="${gr.coming} coming, ${gr.ask} asked to confirm, ${gr.wait} waiting, ${gr.out} not coming">
          ${[["c-seat", gr.coming], ["c-ask", gr.ask], ["c-wait", gr.wait], ["c-out", gr.out], ["c-over", gr.wl]].filter(([, v]) => v)
            .map(([c, v]) => `<i class="${c}" style="width:${(v / Math.max(inv, 1)) * 100}%"></i>`).join("")}</div>
        <div class="tline"><span><b>${n(s.headcount)}</b> of ${n(e.venue_capacity)} seats</span><span><b>${n(gr.coming)}</b> coming</span>
          <span><b>${n(gr.wait + gr.ask)}</b> to hear from</span>${s.waitlist ? `<span style="color:var(--bad)">${plural(s.waitlist, "party", "parties")} won't fit</span>` : ""}</div>`
        : `<div class="tline"><span><b>${n(inv)}</b> guests</span><span><b>${n(e.venue_capacity)}</b> seats</span><span>uploaded ${fmtDay(e.created_at)}</span></div>`}
    </div>`;
  const tag = href ? "a" : "div";
  return `<${tag} class="ticket${hero ? " hero" : ""}" ${href ? `href="#/events/${e.id}"` : ""}><div class="stub">${stub}</div>${body}</${tag}>`;
}

// ---------------------------------------------------------------- Today
async function viewToday() {
  const [d] = await Promise.all([api("/api/overview"), loadBadge()]);
  if (d.active.length) {
    const pick = d.active.find((e) => e.id === ui.live) || d.active[0];
    ui.live = pick.id;
    return viewEvent(pick.id, { today: true, open: d.active });
  }
  document.title = "Today · Basil & Brass";
  shell("today", "<b>Today</b>");
  main.innerHTML = `<div class="head"><div><h1>Plan the next event</h1>
      <p>No replies are being collected right now. Upload a guest list and the desk invites everyone, chases replies and sends you the final headcount.</p></div></div>
    ${uploadBlock()}
    ${d.drafts.length ? `<h2 class="mt" style="margin-top:32px">Drafts waiting to be sent</h2><div class="tickets mt">${d.drafts.map((x) => ticket({ ...x, status: "DRAFT" })).join("")}</div>` : ""}
    ${d.closed.length ? `<h2 style="margin-top:32px">Recently closed</h2><div class="tickets mt">${d.closed.slice(0, 4).map((x) => ticket(x)).join("")}</div>` : ""}`;
  bindUpload();
}

// ---------------------------------------------------------------- New event: step 1, upload
function stepper(at) {
  const steps = ["Upload the guest list", "Check it", "Practice run", "Send invitations"];
  return `<ol class="stepper" aria-label="New event steps">${steps.map((s, i) =>
    `<li class="${i < at ? "done" : i === at ? "on" : ""}" ${i === at ? 'aria-current="step"' : ""}><span class="dot">${i < at ? ic("check") : i + 1}</span><span class="lbl">${s}</span></li>`).join("")}</ol>`;
}
function uploadBlock() {
  return `${stepper(0)}
    <div class="g6">
      <form id="up" class="s4 stack" style="gap:12px">
        <label class="drop" id="drop" for="file"><input id="file" name="file" type="file" accept=".xlsx,application/vnd.openxmlformats-officedocument.spreadsheetml.sheet">
          <span class="ic">${ic("up")}</span><span class="t">Drop the guest list here</span><span class="muted">or tap to choose the .xlsx file</span><span id="fname" class="small"></span></label>
        <div class="actions"><button class="btn btn-primary btn-lg" id="upbtn" type="submit" disabled>Check the file</button>
          <a class="btn btn-ghost" href="/api/template.xlsx">${ic("down")} Get the template</a></div>
        <div id="result" aria-live="polite"></div>
      </form>
      <section class="card s2"><h2>What gets checked</h2><ul class="checklist" style="margin-top:14px">
        ${["A Guests sheet and an Event sheet", "Every guest has an ID, a name and an email", "No repeated IDs or shared email addresses",
          "Email addresses that look wrong: placeholder domains, typos like gmial.com", "Seats, host email and a reply deadline that make sense",
          "Optional: phone numbers, so you can call VIPs in one tap", "Optional: how many guests each person may bring (default 1)"].map((t) => `<li>${ic("check")}<span>${t}</span></li>`).join("")}
      </ul><p class="meta" style="margin-top:14px">Nothing is sent to anyone until you press Send.</p></section>
    </div>`;
}
function bindUpload() {
  const input = $("#file"), drop = $("#drop"), btn = $("#upbtn");
  const pick = () => { $("#fname").textContent = input.files[0] ? input.files[0].name : ""; btn.disabled = !input.files[0]; };
  input.addEventListener("change", pick);
  ["dragover", "dragenter"].forEach((e) => drop.addEventListener(e, (ev) => { ev.preventDefault(); drop.classList.add("over"); }));
  ["dragleave", "drop"].forEach((e) => drop.addEventListener(e, () => drop.classList.remove("over")));
  drop.addEventListener("drop", (ev) => { ev.preventDefault(); if (ev.dataTransfer.files.length) { input.files = ev.dataTransfer.files; pick(); } });
  $("#up").addEventListener("submit", async (ev) => {
    ev.preventDefault();
    btn.disabled = true; btn.textContent = "Checking…";
    const file = input.files[0];
    const fd = new FormData(); fd.append("file", file);
    try {
      const r = await api("/api/uploads", { method: "POST", body: fd });
      ui.tab = "guests";
      location.hash = `#/events/${r.id}`;
    } catch (e) {
      lastFile = file;
      const d = e.detail || {};
      const iss = d.issues || (d.errors || [e.message]).map((m) => ({ message: m }));
      $("#result").innerHTML = `<div class="alert bad" tabindex="-1" id="uperr"><b>This file needs fixing first. Nothing was sent to anyone.</b>
        <div class="table-wrap" style="margin:12px 0 0"><table style="min-width:0"><thead><tr><th>Sheet</th><th>Row</th><th>What to fix</th></tr></thead><tbody>
        ${iss.map((i) => `<tr><td>${esc(i.sheet ? i.sheet[0].toUpperCase() + i.sheet.slice(1) : "File")}</td><td>${i.row || "—"}</td><td>${esc(i.message)}</td></tr>`).join("")}</tbody></table></div>
        <div class="actions" style="margin-top:14px">${d.can_mark_up ? `<button class="btn btn-primary" type="button" id="markup">${ic("down")} Download my file with the mistakes marked</button>` : ""}
          <span class="small muted">${d.host_notified ? `The host (${esc(d.host_email)}) was emailed this list${CONFIG.email_live ? "" : " (simulated)"}.` : ""}</span></div></div>`;
      $("#uperr").focus();
      $("#markup")?.addEventListener("click", async () => {
        const fd2 = new FormData(); fd2.append("file", lastFile);
        try { download(await api("/api/uploads/marked-up", { method: "POST", body: fd2 }), lastFile.name.replace(/\.xlsx?$/i, "") + "-to-fix.xlsx"); }
        catch (err) { toast(err.message); }
      });
      btn.disabled = false; btn.textContent = "Check the file";
    }
  });
}
function viewNew() {
  document.title = "New event · Basil & Brass";
  shell("new", "<b>New event</b>");
  main.innerHTML = `<div class="head"><div><h1>New event</h1><p>Four steps: upload, check, a practice run, then send. You can stop at any step.</p></div></div>${uploadBlock()}`;
  bindUpload();
}

// ---------------------------------------------------------------- one event: draft, live or closed
async function viewEvent(id, opts = {}) {
  const [d, msgs, fu] = await Promise.all([api(`/api/events/${id}`), api(`/api/events/${id}/messages`), loadBadge()]);
  const ev = d.event;
  document.title = `${ev.event_code} · ${ev.name}`;
  const open = opts.open || (await api("/api/overview").catch(() => ({ active: [] }))).active;
  const switcher = open.length > 1 && ev.status === "ACTIVE"
    ? `<div class="switcher"><label class="sr" for="evsw">Open event</label><select class="select" id="evsw">${open.map((e) =>
        `<option value="${e.id}" ${e.id === ev.id ? "selected" : ""}>${esc(e.event_code)} · ${esc(e.name)}</option>`).join("")}</select></div>` : "";
  shell(opts.today ? "today" : "events", `${opts.today ? "<a href=\"#/\">Today</a> /" : "<a href=\"#/events\">Events</a> /"} <b>${esc(ev.name)}</b>`, switcher);
  $("#evsw")?.addEventListener("change", (e) => { ui.live = +e.target.value; location.hash = opts.today ? "#/" : `#/events/${e.target.value}`; if (opts.today) route(); });
  const myFu = (fu ? fu.items : []).filter((f) => f.event_id === ev.id);
  if (ev.status === "DRAFT") return draftView(d);
  if (ev.status === "ACTIVE") return liveView(d, msgs, myFu);
  return closedView(d, msgs, myFu);
}

function eventHero(d, actions) {
  const ev = d.event;
  const card = { ...ev, summary: d.summary };
  return `${ticket(card, { hero: true, href: false })}<div class="actions" style="margin-top:12px">${actions}</div>`;
}

// ---- draft: check, practice run, send
function draftView(d) {
  const ev = d.event, g = d.guests, s = d.summary;
  const closeAt = new Date(Date.now() + ev.rsvp_window_minutes * 60000).toISOString();
  const r1 = new Date(Date.now() + ev.reminder_gap_minutes * 60000).toISOString(), r2 = new Date(Date.now() + 2 * ev.reminder_gap_minutes * 60000).toISOString();
  const reminders = [r1, r2].filter((t) => new Date(t) < new Date(closeAt));
  const flagged = g.filter((x) => x.email_flag), bad = flagged.filter((x) => ["placeholder", "typo"].includes(x.email_flag.kind));
  const vips = g.filter((x) => x.vip), vipNoPhone = vips.filter((x) => !x.phone), exceptions = g.filter((x) => x.allowance !== null && x.allowance !== undefined);
  const capWarn = g.length > ev.venue_capacity;
  main.innerHTML = `<div class="head"><div><h1>${esc(ev.name)}</h1><p>Uploaded from ${esc(ev.source_filename || "your file")}. Nothing has been sent.</p></div>
      <div class="actions"><button class="btn btn-danger" id="discard">Discard draft</button></div></div>
    ${stepper(1)}
    <div class="g6">
      <section class="card s3" aria-labelledby="chk-h"><h2 id="chk-h">What the desk read from your file</h2>
        <dl class="kv" style="margin-top:14px">
          <dt>Guests</dt><dd>${n(g.length)}</dd><dt>VIPs</dt><dd>${n(vips.length)}</dd><dt>Seats at the venue</dt><dd>${n(ev.venue_capacity)}</dd>
          <dt>Each guest may bring</dt><dd>${ev.plus_ones_allowed === 0 ? "nobody" : plural(ev.plus_ones_allowed, "guest")}${exceptions.length ? `, ${plural(exceptions.length, "exception")}` : ""}</dd>
          <dt>Reminders, if no reply</dt><dd>${reminders.length ? reminders.map(fmtTime).join(" and ") : "none fit"}</dd>
          <dt>Replies close</dt><dd>${fmtTime(closeAt)} <span class="meta">if you send now</span></dd>
          <dt>Final report goes to</dt><dd>${esc(ev.host_email)}</dd>
        </dl></section>
      <section class="card s3" aria-labelledby="iss-h"><h2 id="iss-h">${bad.length || d.host_email_flag || capWarn || vipNoPhone.length ? "Worth a look before sending" : "Everything looks right"}</h2>
        <ul class="checklist" style="margin-top:14px">
          ${bad.length ? `<li class="bad">${ic("alert")}<span><b>${plural(bad.length, "email")} won't arrive.</b> ${esc(summarizeFlags(bad))} Fix them in the file and upload it again; emails to them will bounce.</span></li>` : `<li>${ic("check")}<span>All guest emails look deliverable</span></li>`}
          ${flagged.length > bad.length ? `<li>${ic("alert")}<span>${plural(flagged.length - bad.length, "email")} may not reach the person (shared or throwaway inboxes).</span></li>` : ""}
          ${d.host_email_flag ? `<li class="bad">${ic("alert")}<span>The host email ${esc(ev.host_email)} ${esc(d.host_email_flag.message)}: the final report wouldn't arrive.</span></li>` : ""}
          ${capWarn ? `<li>${ic("alert")}<span>${n(g.length)} guests for ${n(ev.venue_capacity)} seats: expect a waitlist. VIPs are seated first.</span></li>` : `<li>${ic("check")}<span>Enough seats for every guest${ev.plus_ones_allowed ? " and some of their plus-ones" : ""}</span></li>`}
          ${vipNoPhone.length ? `<li>${ic("alert")}<span>${plural(vipNoPhone.length, "VIP")} without a phone number: you'll only be able to email them.</span></li>` : vips.length ? `<li>${ic("check")}<span>Every VIP has a phone number for a quick call</span></li>` : ""}
        </ul></section>
      <section class="card s6" aria-labelledby="pr-h"><div class="card-head"><div><h2 id="pr-h">Practice run</h2><p class="sub">The whole event played on a private copy with made-up replies. Nothing is sent.</p></div>
        <button class="btn btn-sm" id="rerun">${ic("play")} Run again</button></div><div id="rehearsal"><p class="meta">Running…</p></div></section>
      <section class="card s6" aria-labelledby="send-h" style="background:#fff;color:#000"><h2 id="send-h">Ready to send?</h2>
        <ul class="checklist" style="margin-top:12px;color:#333">
          <li>${ic("check")}<span><b>${n(g.length)} guests</b> each get one invitation now, titled “[${esc(ev.event_code)}] Invitation to ${esc(ev.name)}”.</span></li>
          <li>${ic("check")}<span>Anyone who hasn't replied gets at most 2 reminders${reminders.length ? `, at ${reminders.map(fmtTime).join(" and ")}` : ""}. Nobody who says no or asks to be left alone is emailed again.</span></li>
          <li>${ic("check")}<span>Replies close at <b>${fmtTime(closeAt)}</b>. Then seats are given (VIPs first, then by reply time) and your final report goes to ${esc(ev.host_email)}.</span></li>
          <li>${ic("check")}<span>The caterer is never contacted by the desk. You'll get a caterer sheet to forward yourself.</span></li>
        </ul>
        <div style="display:grid;gap:10px;margin-top:16px">
          ${CONFIG.email_live ? `<label class="check" style="color:#000"><input type="checkbox" id="confirmlive"> <span>These are <b>real emails</b> to real guests from ${esc(CONFIG.from_addr)}.</span></label>` : `<p class="small" style="color:#555">Test mode: emails are simulated and kept here. Nothing leaves this computer.</p>`}
          ${CONFIG.email_live && bad.length ? `<label class="check" style="color:#000"><input type="checkbox" id="ackflags"> <span>Send anyway, even though ${plural(bad.length, "address")} look${bad.length === 1 ? "s" : ""} wrong.</span></label>` : ""}
        </div>
        <div class="actions" style="margin-top:16px"><button class="btn btn-lg" style="background:#000;color:#fff" id="activate">${ic("send")} Send ${plural(g.length, "invitation")}</button></div>
      </section>
    </div>
    <div class="tabs" role="tablist" aria-label="Draft"><button role="tab" aria-selected="true" id="tab-guests">Guest list (${n(g.length)})</button></div>
    <section id="panel" role="tabpanel" aria-labelledby="tab-guests"></section>`;
  renderGuests($("#panel"), d);
  const runRehearsal = async () => {
    $("#rehearsal").innerHTML = `<p class="meta">Running…</p>`;
    try {
      const r = await post(`/api/events/${ev.id}/rehearse`);
      const sm = r.summary;
      $("#rehearsal").innerHTML = `<div class="alert ${r.ok ? "ok" : "bad"}"><b>${r.ok ? `Every rule held (${r.checks.length} checks).` : "The practice run found a problem."}</b>
        <p class="small muted" style="margin-top:6px">With made-up replies from all ${n(sm.guests)} guests: ${n(sm.seated_seats)} of ${n(sm.capacity)} seats taken, ${n(sm.waitlisted)} waitlisted, ${n(sm.declined)} not coming, ${n(sm.no_reply)} silent, ${plural(sm.vip_escalations, "VIP call")} for you.</p>
        <details class="help" style="margin-top:10px"><summary>See every check</summary><ul class="checklist" style="margin-top:10px">${r.checks.map((c) =>
          `<li class="${c.ok ? "" : "bad"}">${ic(c.ok ? "check" : "alert")}<span>${esc(c.name)}${c.ok ? "" : `: ${esc(c.detail)}`}</span></li>`).join("")}</ul></details></div>`;
    } catch (err) { $("#rehearsal").innerHTML = `<p class="meta">${esc(err.message)}</p>`; }
  };
  runRehearsal();
  $("#rerun").addEventListener("click", runRehearsal);
  $("#discard").addEventListener("click", async () => {
    if (!confirm("Discard this draft? Nothing has been sent.")) return;
    await api(`/api/events/${ev.id}`, { method: "DELETE" }); location.hash = "#/events";
  });
  $("#activate").addEventListener("click", async (e) => {
    const live = $("#confirmlive"), ack = $("#ackflags");
    if (live && !live.checked) { toast("Tick the box to confirm real emails."); live.focus(); return; }
    if (ack && !ack.checked) { toast("Fix the addresses, or tick the box to send anyway."); ack.focus(); return; }
    e.currentTarget.disabled = true;
    try { await post(`/api/events/${ev.id}/activate`, { confirm_live: !!live?.checked, acknowledge_flags: !!ack?.checked || !CONFIG.email_live });
      toast(`Invitations ${CONFIG.email_live ? "sent" : "sent (simulated)"}. Replies close at ${fmtTime(closeAt)}.`); ui.live = ev.id; location.hash = "#/"; }
    catch (err) { toast(err.message); e.currentTarget.disabled = false; }
  });
}
function summarizeFlags(list) {
  const fixes = list.filter((x) => x.email_flag.suggestion).slice(0, 2).map((x) => `${x.email} → ${x.email_flag.suggestion}`);
  const ph = list.filter((x) => x.email_flag.kind === "placeholder").length;
  return [ph ? `${plural(ph, "address", "addresses")} use${ph === 1 ? "s" : ""} a sample-only domain that never delivers.` : "",
    fixes.length ? `Typos such as ${fixes.join(", ")}.` : ""].filter(Boolean).join(" ");
}

// ---- live: seats, countdown, who to chase
function liveView(d, msgs, myFu) {
  const ev = d.event, s = d.summary, g = d.guests, gr = groups(s.by_status);
  const nudgeable = g.filter((x) => x.can_nudge).map((x) => x.id);
  const t0 = +new Date(ev.activated_at), t1 = +new Date(ev.deadline_at);
  const stops = [{ at: ev.activated_at, label: "Invitations sent" }, ...(d.slots?.reminders || []).map((r, i) => ({ at: r, label: `Reminder ${i + 1}` })),
    { at: ev.deadline_at, label: "Replies close" }];
  const now = Date.now(), nextIdx = stops.findIndex((x) => +new Date(x.at) > now);
  const doNow = myFu.filter((f) => f.reason !== "waiting");
  const replied = s.invited - gr.wait;
  const latest = msgs.filter((m) => m.direction === "IN" && m.guest_id).slice(0, 3);
  main.innerHTML = eventHero(d, `<a class="btn" href="#/events/${ev.id}/caterer">${ic("print")} Caterer sheet</a>
      ${nudgeable.length ? `<button class="btn" id="nudge-all">${ic("send")} Remind ${n(nudgeable.length)} now</button>` : ""}
      <button class="btn btn-ghost" id="closenow">Close replies now</button>`) + `
    <div class="g6 mt">
      <section class="card s4" aria-labelledby="seat-h"><div class="card-head"><div><h2 id="seat-h">Seats</h2><p class="sub">If replies closed now: VIPs first, then by reply time. Each guest's allowed party stays together.</p></div></div>
        ${seatBoard(g, ev, s, true)}</section>
      <section class="card s2 first-sm" aria-labelledby="cd-h"><h2 id="cd-h" class="sr">Countdown</h2>
        <div class="meta">Replies close in</div><div class="count" style="margin-top:6px">${until(ev.deadline_at).replace(/(\d+) (min|h)/g, "$1<small>$2</small>")}</div>
        <ol class="when-line">${stops.map((x, i) => `<li class="${+new Date(x.at) <= now ? "done" : i === nextIdx ? "now" : ""}"><i></i><span>${x.label}</span><b>${fmtTime(x.at)}</b></li>`).join("")}</ol>
        <p class="meta" style="margin-top:14px">${s.next_reminder ? `Next reminder goes to ${plural(s.next_reminder.count, "guest")}.` : "No more automatic reminders."}</p>
        <dl class="kv" style="margin-top:16px;padding-top:14px;border-top:1px solid #1c1c1c">
          <dt>VIPs who answered</dt><dd>${n(s.vip_replied)} of ${n(s.vip_total)}</dd>
          <dt>Seats asked for</dt><dd>${n(s.requested_seats)}</dd></dl></section>
      <section class="card s3" aria-labelledby="do-h"><div class="card-head"><div><h2 id="do-h">Do now</h2><p class="sub">${doNow.length ? "People worth a personal call or message" : "Nothing needs you. Reminders are going out on their own."}</p></div>
        <a class="btn btn-sm btn-ghost" href="#/followups">All follow-ups</a></div>
        ${doNow.length ? `<ul class="list">${doNow.slice(0, 6).map(doItem).join("")}</ul>` : `<p class="empty">All quiet.</p>`}</section>
      <section class="card s3" aria-labelledby="rep-h"><div class="card-head"><div><h2 id="rep-h">Replies so far</h2><p class="sub">${n(replied)} of ${n(s.invited)} have answered</p></div>
        <div style="font-size:20px;font-weight:600">${s.invited ? Math.round((replied / s.invited) * 100) : 0}%</div></div>
        <div class="bar" style="height:14px" role="img" aria-label="${gr.coming} coming, ${gr.ask} asked to confirm, ${gr.wait} waiting, ${gr.out} not coming">
          ${[["c-seat", gr.coming], ["c-ask", gr.ask], ["c-wait", gr.wait], ["c-out", gr.out]].filter(([, v]) => v).map(([c, v]) => `<i class="${c}" style="width:${(v / Math.max(s.invited, 1)) * 100}%"></i>`).join("")}</div>
        <dl class="kv" style="margin-top:16px"><dt><span class="sw c-seat"></span> Coming</dt><dd>${n(gr.coming)}</dd><dt><span class="sw c-ask"></span> Asked to confirm</dt><dd>${n(gr.ask)}</dd>
          <dt><span class="sw c-wait"></span> Waiting for a reply</dt><dd>${n(gr.wait)}</dd><dt><span class="sw c-out"></span> Not coming</dt><dd>${n(gr.out)}</dd></dl>
        ${latest.length ? `<h3 style="margin:18px 0 4px">Latest replies</h3><ul class="list">${latest.map((m) => `<li>${av(m.guest_name || "?", m.guest_code)}<div class="who" style="min-width:0"><b>${esc(m.guest_name || m.from_addr)}</b>
          <span class="sub">“${esc(firstLine(m.body).slice(0, 80))}” · ${esc(ago(m.created_at))}</span></div><span></span></li>`).join("")}</ul>` : ""}</section>
    </div>
    ${d.failed_emails ? `<div class="alert bad mt"><b>${plural(d.failed_emails, "email")} failed to send.</b> <button class="btn btn-sm" id="retry" style="margin-left:10px">${ic("retry")} Retry now</button></div>` : ""}
    ${eventTabs(d, msgs, myFu, [["guests", `Guests (${n(g.length)})`], ["follow", `Follow-ups (${n(myFu.length)})`], ["activity", `Emails (${n(msgs.length)})`], ["audit", "Activity log"]])}`;
  bindQueue(main);
  bindEventActions(ev, nudgeable);
}
function doItem(f) {
  const act = f.phone && !f.do_not_contact
    ? `<a class="callnum" href="tel:${esc(f.phone)}" data-contact="${f.event_id}:${f.guest_id}:call" data-who="${esc(f.name)}">${ic("phone")}<span class="hide-sm">${esc(fmtPhone(f.phone))}</span><span class="sr">Call ${esc(f.name)}</span></a>`
    : f.event_status === "CLOSED" ? `<a class="btn btn-sm" href="${mailto(f)}">${ic("mail")} Email</a>`
    : f.can_nudge ? `<button class="btn btn-sm" data-nudge="${f.event_id}:${f.guest_id}">${ic("send")} Remind</button>`
    : `<button class="btn btn-sm" data-log="${f.event_id}:${f.guest_id}" data-name="${esc(f.name)}" data-code="${esc(f.guest_code)}" data-allow="${f.allowance}">Log reply</button>`;
  return `<li>${av(f.name, f.guest_code + f.event_code)}<div class="who" style="min-width:0"><b>${esc(f.name)}</b>${f.vip ? '<span class="vip">VIP</span>' : ""}
    <span class="sub">${esc(f.label)}${f.contact ? ` · tried ${f.contact.count}×` : ""}</span></div>${act}</li>`;
}

// ---- closed: what to hand the caterer, who to call
function closedView(d, msgs, myFu) {
  const ev = d.event, s = d.summary, g = d.guests;
  const seated = g.filter((x) => x.status === "CONFIRMED");
  const diet = dietTotals(seated);
  const silentVips = g.filter((x) => x.vip && x.status === "NO_REPLY");
  const wl = g.filter((x) => x.status === "WAITLISTED"), trimmed = seated.filter((x) => x.seated_size < x.party_size);
  main.innerHTML = eventHero(d, `<a class="btn btn-primary" href="#/events/${ev.id}/caterer">${ic("print")} Caterer sheet</a>
      <a class="btn" href="/api/events/${ev.id}/report.txt" download>${ic("down")} Report</a>`) + `
    <div class="g6 mt">
      <section class="card s4" aria-labelledby="seat-h"><div class="card-head"><div><h2 id="seat-h">Final seats</h2><p class="sub">Given when replies closed at ${fmtTime(ev.finalized_at)}.</p></div></div>
        ${seatBoard(g, ev, s, false)}</section>
      <section class="card s2" aria-labelledby="hc-h"><h2 id="hc-h">Headcount for the caterer</h2>
        <div class="big hue" style="margin-top:12px">${n(s.headcount)}<small>people</small></div>
        <p class="meta" style="margin-top:6px">${plural(seated.length, "guest")} + ${plural(s.headcount - seated.length, "plus-one")}</p>
        <dl class="kv" style="margin-top:16px">${Object.keys(diet).length ? Object.entries(diet).sort().map(([k, v]) => `<dt>${esc(k)}</dt><dd>${n(v.count)}</dd>`).join("") : "<dt>Dietary needs</dt><dd>none stated</dd>"}</dl></section>
      <section class="card s3" aria-labelledby="vip-h"><div class="card-head"><div><h2 id="vip-h">VIPs who never answered</h2><p class="sub">Not counted. Whether to hold a seat is your call.</p></div></div>
        ${silentVips.length ? `<ul class="list">${silentVips.map((x) => doItem({ ...x, event_id: ev.id, guest_id: x.id, event_code: ev.event_code, event_name: ev.name, event_status: "CLOSED", label: "No reply by the deadline", can_nudge: false, allowance: x.allowance_now })).join("")}</ul>` : `<p class="empty">Every VIP answered.</p>`}</section>
      <section class="card s3" aria-labelledby="wl-h"><div class="card-head"><div><h2 id="wl-h">Didn't get a seat</h2><p class="sub">Told by email. If someone drops out, offer the place.</p></div></div>
        ${wl.length || trimmed.length ? `<ul class="list">${[...wl.map((x) => [x, `Party of ${x.party_size}, waitlisted`]), ...trimmed.map((x) => [x, `${x.party_size - x.seated_size} extra guest(s) not seated`])].map(([x, why]) =>
          `<li>${av(x.name, x.guest_code)}<div class="who" style="min-width:0"><b>${esc(x.name)}</b>${x.vip ? '<span class="vip">VIP</span>' : ""}<span class="sub">${esc(why)}</span></div>
           <a class="btn btn-sm" href="${offerMail(ev, x)}">${ic("mail")} Offer a place</a></li>`).join("")}</ul>` : `<p class="empty">Everyone who wanted a seat got one.</p>`}</section>
    </div>
    ${eventTabs(d, msgs, myFu, [["report", "Final report"], ["guests", `Guests (${n(g.length)})`], ["activity", `Emails (${n(msgs.length)})`], ["audit", "Activity log"]])}`;
  bindQueue(main);
}
function offerMail(ev, x) {
  const body = `Dear ${x.name.split(" ")[0]},\n\nGood news: a place has opened up at ${ev.name}. Would you still like to join us? Please reply to confirm.\n\nWarm regards`;
  return `mailto:${encodeURIComponent(x.email)}?subject=${encodeURIComponent(`[${ev.event_code}] A place for you at ${ev.name}`)}&body=${encodeURIComponent(body)}`;
}
function dietTotals(seated) {
  const out = {};
  seated.forEach((x) => x.dietary.forEach((t) => { const k = t.label; out[k] = out[k] || { count: 0, who: [] };
    out[k].count += Math.min(t.people || 1, x.seated_size || x.seats || 1); out[k].who.push(x.name); }));
  return out;
}

// ---- the seat board: doors against capacity
function seatBoard(guests, ev, s, live) {
  const cap = ev.venue_capacity;
  const want = guests.filter((g) => ["ATTENDING", "CONFIRMED", "WAITLISTED"].includes(g.status))
    .sort((a, b) => (b.vip - a.vip) || String(a.first_reply_at || "9").localeCompare(String(b.first_reply_at || "9")) || a.guest_code.localeCompare(b.guest_code));
  const cells = [];
  let used = 0, guestsSeated = 0;
  want.forEach((g) => { const seats = live ? g.seats : (g.status === "CONFIRMED" ? g.seated_size : 0);
    if (seats > 0) guestsSeated++;
    for (let i = 0; i < seats; i++) { cells.push(`<i class="${i ? "p" : "g"}" title="${esc(g.name)}${g.vip ? " (VIP)" : ""}${i ? ", plus-one" : ""}"></i>`); used++; } });
  const hold = live ? Math.min(s.vip_hold || 0, Math.max(cap - used, 0)) : 0;
  for (let i = 0; i < hold; i++) cells.push(`<i class="hold" title="Could be needed by a VIP who hasn't answered"></i>`);
  for (let i = used + hold; i < cap; i++) cells.push(`<i title="Empty seat"></i>`);
  const notFit = want.reduce((a, g) => a + Math.max(g.party_size - (live ? g.seats : (g.status === "CONFIRMED" ? g.seated_size : 0)), 0), 0);
  for (let i = 0; i < Math.min(notFit, 60); i++) cells.push(`<i class="over" title="Wanted a seat, doesn't fit"></i>`);
  return `<div class="seatnum"><span class="big"><span class="hue">${n(used)}</span><small>of ${n(cap)} seats ${live ? "held" : "taken"}</small></span></div>
    <div class="seats" role="img" aria-label="${used} of ${cap} seats taken${hold ? `, ${hold} possibly needed by silent VIPs` : ""}${notFit ? `, ${notFit} more wanted but don't fit` : ""}">${cells.join("")}</div>
    <div class="legend"><span><i class="sw c-seat"></i>Guest ${n(guestsSeated)}</span><span><i class="sw c-plus"></i>Plus-one ${n(used - guestsSeated)}</span>
      ${hold ? `<span><i class="sw hold"></i>Silent VIPs could need ${n(hold)}</span>` : ""}<span><i class="sw sw-empty"></i>Empty ${n(Math.max(cap - used - hold, 0))}</span>
      ${notFit ? `<span><i class="sw ring"></i>Wanted, won't fit ${n(notFit)}</span>` : ""}</div>
    <dl class="kv" style="margin-top:16px;padding-top:14px;border-top:1px solid #1c1c1c">
      <dt>Each guest may bring</dt><dd>${ev.plus_ones_allowed === 0 ? "nobody" : plural(ev.plus_ones_allowed, "guest")}</dd>
      <dt>Extra guests asked for beyond that</dt><dd>${n(s.extras_unseated || 0)} not seated</dd>
      <dt>Seats left</dt><dd>${n(Math.max(cap - used, 0))}</dd></dl>`;
}

// ---- tabs shared by live and closed
function eventTabs(d, msgs, myFu, tabs) {
  if (!tabs.some(([k]) => k === ui.tab)) ui.tab = tabs[0][0];
  setTimeout(() => {
    const panel = $("#panel");
    if (!panel) return;
    ({ guests: () => renderGuests(panel, d), follow: () => renderFollowList(panel, myFu, false), activity: () => renderActivity(panel, msgs),
      report: () => renderReport(panel, d), audit: () => renderAudit(panel, d) })[ui.tab]();
    $$("[data-tab]").forEach((b) => b.addEventListener("click", () => { ui.tab = b.dataset.tab; route(); }));
  });
  return `<div class="tabs" role="tablist" aria-label="Event sections">${tabs.map(([k, t]) => `<button role="tab" id="tab-${k}" aria-controls="panel" aria-selected="${ui.tab === k}" data-tab="${k}">${esc(t)}</button>`).join("")}</div>
    <section id="panel" role="tabpanel" aria-labelledby="tab-${ui.tab}"></section>`;
}
function bindEventActions(ev, nudgeable) {
  $("#closenow")?.addEventListener("click", async () => {
    if (!confirm("Close replies now? Seats are given out, the waitlist is told, silent VIPs are flagged and the final report goes to the host. This can't be undone.")) return;
    try { await post(`/api/events/${ev.id}/close`); ui.tab = "report"; toast("Replies closed. The final report went to the host."); location.hash = `#/events/${ev.id}`; route(); } catch (err) { toast(err.message); }
  });
  $("#nudge-all")?.addEventListener("click", async () => {
    if (!confirm(`Send the next reminder now to ${plural(nudgeable.length, "guest")} who haven't replied? It counts toward their two reminders.`)) return;
    try { const r = await post(`/api/events/${ev.id}/nudge`, { guest_ids: nudgeable }); toast(`${plural(r.sent.length, "reminder")} sent${CONFIG.email_live ? "" : " (simulated)"}.`); } catch (err) { toast(err.message); }
    route();
  });
  $("#retry")?.addEventListener("click", async () => { try { const r = await post(`/api/events/${ev.id}/retry-failed`); toast(`Retrying ${plural(r.retried, "email")}.`); } catch (err) { toast(err.message); } route(); });
}

// ---- guest table
const GFILTERS = [["all", "Everyone", () => true], ["wait", "Waiting", (g) => g.status === "INVITED"], ["coming", "Coming", (g) => ["ATTENDING", "CONFIRMED"].includes(g.status)],
  ["ask", "Asked to confirm", (g) => g.status === "CLARIFICATION_PENDING"], ["out", "Not coming", (g) => ["DECLINED", "UNCLEAR", "NO_REPLY"].includes(g.status)],
  ["over", "No seat", (g) => g.projected_waitlist || g.status === "WAITLISTED"], ["flag", "Email looks wrong", (g) => !!g.email_flag]];
function renderGuests(panel, d) {
  const ev = d.event, active = ev.status === "ACTIVE", editable = ev.status !== "CLOSED";
  panel.innerHTML = `<div class="tbar">
      <div class="seg" role="group" aria-label="Show">${GFILTERS.map(([k, label, f]) => { const c = d.guests.filter(f).length;
        return c || k === "all" ? `<button type="button" data-g="${k}" aria-pressed="${ui.gfilter === k}">${label} ${n(c)}</button>` : ""; }).join("")}</div>
      <div class="search">${ic("search")}<label class="sr" for="q">Search guests</label><input type="search" id="q" placeholder="Search name, ID or email…" value="${esc(ui.q)}" autocomplete="off" spellcheck="false"></div></div>
    <div class="table-wrap"><table><thead><tr><th>Guest</th><th>Reply</th><th class="r">Seats</th><th>May bring</th><th>Dietary</th><th>Next step</th><th><span class="sr">Actions</span></th></tr></thead>
    <tbody id="rows"></tbody></table></div>`;
  const draw = () => {
    const f = (GFILTERS.find((x) => x[0] === ui.gfilter) || GFILTERS[0])[2], q = ui.q.trim().toLowerCase();
    const list = d.guests.filter(f).filter((g) => !q || [g.guest_code, g.name, g.email, g.phone].join(" ").toLowerCase().includes(q));
    $("#rows").innerHTML = list.map((g) => {
      const seats = ev.status === "CLOSED" ? g.seated_size : g.seats;
      const seatTxt = g.party_size ? (seats < g.party_size ? `${seats} of ${g.party_size}` : String(seats)) : "—";
      const next = g.do_not_contact ? "Asked not to be contacted" : g.next_reminder_at ? `Reminder ${g.reminders_sent + 1} at ${fmtTime(g.next_reminder_at)}`
        : g.status === "INVITED" && active ? "Both reminders sent: call them" : g.status === "CLARIFICATION_PENDING" ? "Waiting for their answer"
        : g.projected_waitlist ? "No seat if replies closed now" : g.status === "DRAFT" ? "" : (g.allocation_note || "—");
      const diet = g.dietary.map((x) => esc(x.label) + (x.people > 1 ? ` ×${x.people}` : "")).join(", ");
      const flag = g.email_flag && !ev.is_demo ? `<span class="flag ${["placeholder", "typo"].includes(g.email_flag.kind) ? "bad" : ""}">${ic("alert")} ${esc(FLAG_KIND[g.email_flag.kind])}${g.email_flag.suggestion ? `: did you mean ${esc(g.email_flag.suggestion)}?` : ""}</span>` : "";
      const allowSel = editable ? `<label class="sr" for="al-${g.id}">Guests ${esc(g.name)} may bring</label><select class="select allow" id="al-${g.id}" data-allowsel="${g.id}">${[0, 1, 2, 3, 4, 5].map((v) =>
        `<option value="${v}" ${v === g.allowance_now ? "selected" : ""}>${v === 0 ? "Just them" : `+${v}`}</option>`).join("")}</select>` : (g.allowance_now ? `+${g.allowance_now}` : "Just them");
      return `<tr>
        <td><div class="gname">${av(g.name, g.guest_code + ev.event_code)}<div style="min-width:0"><b>${esc(g.name)}</b>${g.vip ? '<span class="vip">VIP</span>' : ""}
          <span class="sub">${esc(g.guest_code)} · ${g.phone ? esc(fmtPhone(g.phone)) + " · " : ""}${esc(g.email)}</span>${flag}</div></div></td>
        <td class="hide-sm">${ev.status === "DRAFT" ? '<span class="pill">Not invited yet</span>' : pill(g.status)}</td>
        <td class="r hide-sm">${seatTxt}</td>
        <td class="hide-sm">${allowSel}</td>
        <td class="hide-sm">${diet || '<span class="meta">—</span>'}</td>
        <td class="hide-sm meta">${esc(next)}</td>
        <td class="phone-sum">${ev.status === "DRAFT" ? "" : (STATUS[g.status] || [g.status])[0]}${g.party_size ? ` · ${seatTxt} seat${seatTxt === "1" ? "" : "s"}` : ""}${diet ? ` · ${diet}` : ""}${next && next !== "—" ? ` · ${esc(next)}` : ""}</td>
        <td class="r"><div class="actions" style="justify-content:flex-end;flex-wrap:nowrap">
          ${g.phone && !g.do_not_contact && ev.status !== "DRAFT" ? `<a class="btn btn-sm btn-ghost icon-btn" href="tel:${esc(g.phone)}" data-contact="${ev.id}:${g.id}:call" data-who="${esc(g.name)}" aria-label="Call ${esc(g.name)}">${ic("phone")}</a>` : ""}
          ${active && !g.do_not_contact ? `<button class="btn btn-sm" data-log="${ev.id}:${g.id}" data-name="${esc(g.name)}" data-code="${esc(g.guest_code)}" data-allow="${g.allowance_now}">Log reply</button>` : ""}</div></td>
      </tr>`; }).join("") || `<tr><td colspan="7"><div class="empty"><b>No guests match</b>Try another filter or search.</div></td></tr>`;
    bindQueue(panel);
    $$("[data-allowsel]", panel).forEach((sel) => sel.addEventListener("change", async () => {
      try { await post(`/api/events/${ev.id}/guests/${sel.dataset.allowsel}/allowance`, { plus_ones: +sel.value }); toast("Saved. Seats will follow the new allowance."); route(); }
      catch (err) { toast(err.message); }
    }));
  };
  $$("[data-g]", panel).forEach((b) => b.addEventListener("click", () => { ui.gfilter = b.dataset.g; $$("[data-g]", panel).forEach((x) => x.setAttribute("aria-pressed", x === b)); draw(); }));
  $("#q", panel).addEventListener("input", (e) => { ui.q = e.target.value; draw(); });
  draw();
}

function renderActivity(panel, msgs) {
  const kinds = [...new Set(msgs.map((m) => m.kind))];
  panel.innerHTML = `<div class="tbar"><p class="meta">${CONFIG.email_live ? `Sent through ${esc(CONFIG.provider)} from ${esc(CONFIG.from_addr)}.` : "Test mode: outgoing emails are marked Simulated. They were not delivered."}</p>
      <label class="small">Show <select class="select" id="kind"><option value="">All emails</option>${kinds.map((k) => `<option value="${k}" ${ui.kind === k ? "selected" : ""}>${esc(KIND[k] || k)}</option>`).join("")}</select></label></div><div id="msgs"></div>`;
  const draw = () => {
    const list = msgs.filter((m) => !ui.kind || m.kind === ui.kind);
    $("#msgs").innerHTML = list.map((m) => `<details class="msg"><summary>
        <span class="when meta">${fmtDay(m.sent_at || m.created_at)}</span><span class="kind small"><b>${m.direction === "IN" ? "In · " : "Out · "}</b>${esc(KIND[m.kind] || m.kind)}</span>
        <span class="subj">${esc(m.subject)} <span class="meta">${esc(m.direction === "IN" ? (m.guest_name || m.from_addr) : m.to_addr)}</span></span>${pill(m.status)}</summary>
        <div class="body">${m.outcome ? `<p><b>What happened:</b> ${esc(m.outcome)}</p>` : ""}${m.last_error ? `<p class="small" style="color:var(--bad)">Attempt ${m.attempts}: ${esc(m.last_error)}</p>` : ""}
          <pre>${esc(m.kind === "WHATSAPP" ? (JSON.parse(m.body).text || m.body) : m.body)}</pre>
          ${m.parsed ? `<p class="meta" style="margin-top:10px">Read by ${esc(m.parsed.interpreter)} · ${esc(m.parsed.reason || "")}</p>` : ""}</div></details>`).join("") || `<div class="card empty"><b>No emails yet</b>They appear here as soon as invitations go out.</div>`;
  };
  $("#kind").addEventListener("change", (e) => { ui.kind = e.target.value; draw(); });
  draw();
}
function renderReport(panel, d) {
  const ev = d.event;
  panel.innerHTML = ev.final_report ? `<div class="card"><div class="card-head"><div><h2>[${esc(ev.event_code)}] Final headcount</h2><p class="sub">Exactly as emailed to ${esc(ev.host_email)}.</p></div>
      <div class="actions"><a class="btn btn-sm" href="#/events/${ev.id}/caterer">${ic("print")} Caterer sheet</a><a class="btn btn-sm" href="/api/events/${ev.id}/report.txt" download>${ic("down")} .txt</a></div></div><pre>${esc(ev.final_report)}</pre></div>`
    : `<div class="card empty"><b>Not ready yet</b>The report is built when replies close${ev.deadline_at ? ` at ${fmtDay(ev.deadline_at)}` : ""}, then emailed to the host once.</div>`;
}
function renderAudit(panel, d) {
  panel.innerHTML = `<div class="table-wrap"><table><thead><tr><th>When</th><th>Guest</th><th>What</th><th>Why</th></tr></thead><tbody>
    ${d.audit.map((a) => `<tr><td class="nowrap meta">${fmtDay(a.at)}</td><td>${esc(a.guest_code || "—")}</td><td><b>${esc(a.action.replace(/_/g, " "))}</b></td><td>${esc(a.detail)}</td></tr>`).join("")}
    </tbody></table></div>`;
}

// ---------------------------------------------------------------- caterer sheet
async function viewCaterer(id) {
  const d = await api(`/api/events/${id}`);
  await loadBadge();
  const ev = d.event, closed = ev.status === "CLOSED";
  document.title = `Caterer sheet · ${ev.event_code}`;
  shell("events", `<a href="#/events">Events</a> / <a href="#/events/${ev.id}">${esc(ev.name)}</a> / <b>Caterer sheet</b>`);
  const seated = d.guests.filter((g) => (closed ? g.status === "CONFIRMED" : g.seats > 0)).map((g) => ({ ...g, s: closed ? g.seated_size : g.seats }));
  const head = seated.reduce((a, g) => a + g.s, 0);
  const diet = {};
  seated.forEach((g) => g.dietary.forEach((t) => { diet[t.label] = (diet[t.label] || 0) + Math.min(t.people || 1, g.s); }));
  const when = closed ? ev.finalized_at : ev.deadline_at;
  const text = [`${ev.name} (${ev.event_code})`, closed ? `Final headcount: ${head}` : `Projected headcount (replies still open until ${fmtDay(ev.deadline_at)}): ${head}`,
    `Guests: ${seated.length} · Plus-ones: ${head - seated.length}`, "", "Dietary requirements:", ...(Object.keys(diet).length ? Object.entries(diet).sort().map(([k, v]) => `  ${k}: ${v}`) : ["  None stated"]),
    "", "Seated guests:", ...seated.map((g) => `  ${g.name}: ${g.s} seat${g.s > 1 ? "s" : ""}${g.dietary.length ? ` (${g.dietary.map((x) => x.label).join(", ")})` : ""}`)].join("\n");
  const shortText = text.split("\nSeated guests:")[0];
  main.innerHTML = `<div class="head no-print"><div><h1>Caterer sheet</h1><p>For you to forward. The desk never contacts the caterer itself; these buttons open your own email or WhatsApp.</p></div>
      <div class="actions"><button class="btn btn-primary" id="print">${ic("print")} Print or save PDF</button><button class="btn" id="copy">${ic("copy")} Copy</button>
        <a class="btn" href="mailto:?subject=${encodeURIComponent(`[${ev.event_code}] ${closed ? "Final" : "Projected"} headcount: ${ev.name}`)}&body=${encodeURIComponent(text.length > 1800 ? shortText + "\n\n(Full guest list attached as PDF.)" : text)}">${ic("mail")} Email it</a>
        <a class="btn" href="https://wa.me/?text=${encodeURIComponent(shortText)}" target="_blank" rel="noopener">${ic("wa")} WhatsApp it</a></div></div>
    <article class="paper" aria-labelledby="ph">
      <span class="state ${closed ? "" : "proj"}">${closed ? "Final" : "Projected: replies still open"}</span>
      <h2 id="ph" class="ptitle">${esc(ev.name)}</h2>
      <div class="pmeta"><span>${esc(ev.event_code)}</span><span>${closed ? `Replies closed ${fmtDay(when)}` : `Replies close ${fmtDay(when)}`}</span><span>Venue seats ${n(ev.venue_capacity)}</span><span>Prepared by Basil &amp; Brass Events, Pune</span></div>
      <div class="ptot"><div><b>${n(head)}</b><span>people to cater for</span></div><div><b>${n(seated.length)}</b><span>invited guests</span></div><div><b>${n(head - seated.length)}</b><span>plus-ones</span></div></div>
      <h2>Dietary requirements</h2>
      ${Object.keys(diet).length ? `<table><thead><tr><th>Requirement</th><th class="r">People</th></tr></thead><tbody>${Object.entries(diet).sort().map(([k, v]) => `<tr><td>${esc(k)}</td><td class="r">${n(v)}</td></tr>`).join("")}</tbody></table>` : "<p>None stated.</p>"}
      <h2>Seated guests</h2>
      <table><thead><tr><th>Guest</th><th class="r">Seats</th><th>Dietary</th></tr></thead><tbody>
        ${seated.map((g) => `<tr><td>${esc(g.name)}${g.vip ? " (VIP)" : ""}</td><td class="r">${g.s}</td><td>${esc(g.dietary.map((x) => x.label + (x.people > 1 ? ` ×${x.people}` : "")).join(", ") || "—")}</td></tr>`).join("")}</tbody></table>
      <p class="note">${closed ? "Final numbers from the RSVP desk." : "Projected numbers: they can still change until replies close."} Generated ${fmtDay(new Date().toISOString())}.</p>
    </article>`;
  $("#print").addEventListener("click", () => window.print());
  $("#copy").addEventListener("click", async () => { try { await navigator.clipboard.writeText(text); toast("Copied. Paste it into an email or chat."); } catch (e) { toast("Couldn't copy here. Use Print instead."); } });
}

// ---------------------------------------------------------------- events list
async function viewEvents() {
  const [d] = await Promise.all([api("/api/overview"), loadBadge()]);
  document.title = "Events · Basil & Brass";
  shell("events", "<b>Events</b>", `<a class="btn btn-primary" href="#/new">${ic("plus")} New event</a>`);
  const section = (title, list, empty) => `<h2 style="margin:28px 0 12px">${title}</h2>${list.length ? `<div class="tickets">${list.join("")}</div>` : `<p class="meta">${empty}</p>`}`;
  main.innerHTML = `<div class="head"><div><h1>Events</h1><p>${plural(d.active.length, "event")} collecting replies, ${plural(d.drafts.length, "draft")}, ${plural(d.closed.length, "closed event")}.</p></div></div>
    ${section("Collecting replies", d.active.map((e) => ticket(e)), "Nothing open right now.")}
    ${section("Drafts, not sent", d.drafts.map((x) => ticket({ ...x, status: "DRAFT" })), "No drafts.")}
    ${section("Closed", d.closed.map((e) => ticket(e)), "No closed events yet.")}`;
}

// ---------------------------------------------------------------- follow-ups
const PERSONAL = new Set(["vip_silent", "vip_escalated", "reminders_used", "clarifying", "over_capacity", "extras"]);
function waLink(f) {
  const text = `Hi ${f.name.split(" ")[0]}, this is Basil & Brass about ${f.event_name}. Will you be joining us? Please let me know if you're bringing anyone and any dietary needs. Thank you!`;
  return `https://wa.me/${f.phone.replace(/\D/g, "")}?text=${encodeURIComponent(text)}`;
}
function mailto(f) {
  const body = `Dear ${f.name.split(" ")[0]},\n\nI wanted to check personally whether you'll be joining us for ${f.event_name}.\nCould you let me know if you're coming, whether you'll bring anyone, and any dietary requirements?\n\nWarm regards`;
  return `mailto:${encodeURIComponent(f.email)}?subject=${encodeURIComponent(`[${f.event_code}] ${f.event_name}`)}&body=${encodeURIComponent(body)}`;
}
function contactActions(f) {
  if (f.do_not_contact) return `<span class="meta">Asked not to be contacted</span>`;
  const tag = (ch) => `data-contact="${f.event_id}:${f.guest_id}:${ch}" data-who="${esc(f.name)}"`;
  return (f.phone ? `<a class="btn btn-sm btn-primary" href="tel:${esc(f.phone)}" ${tag("call")}>${ic("phone")} Call<span class="hide-sm">&nbsp;${esc(fmtPhone(f.phone))}</span></a>
      <a class="btn btn-sm" href="${waLink(f)}" target="_blank" rel="noopener" ${tag("whatsapp")}>${ic("wa")} WhatsApp</a>` : "") +
    `<a class="btn btn-sm btn-ghost" href="${mailto(f)}" ${tag("email")}>${ic("mail")} Email</a>`;
}
async function viewFollowups() {
  const f = await loadBadge() || { items: [], counts: {}, labels: {} };
  document.title = "Follow-ups · Basil & Brass";
  shell("fu", "<b>Follow-ups</b>");
  const order = ["send_failed", "vip_silent", "vip_escalated", "reminders_used", "clarifying", "extras", "over_capacity", "waiting"];
  const chips = [["all", "Everyone", f.items.length], ...order.filter((k) => f.counts[k]).map((k) => [k, f.labels[k], f.counts[k]])];
  if (!chips.find((c) => c[0] === ui.ffilter)) ui.ffilter = "all";
  const calls = f.items.filter((x) => x.phone && !x.do_not_contact && ["vip_silent", "vip_escalated", "reminders_used"].includes(x.reason));
  main.innerHTML = `<div class="head"><div><h1>Follow-ups</h1>
      <p>${f.items.length ? `<b>${plural(f.items.length, "guest")}</b> haven't given a clear answer yet. Reminders go out on their own; this is where you step in.` : "Everyone has answered. Nothing to chase."}</p></div></div>
    ${calls.length ? `<section class="card" aria-labelledby="calls-h" style="margin-bottom:16px"><div class="card-head"><div><h2 id="calls-h">Calls to make</h2><p class="sub">VIPs and guests who ignored both reminders. One call usually settles it.</p></div><span class="pill live">${n(calls.length)}</span></div>
      <ul class="list">${calls.slice(0, 8).map((x) => `<li>${av(x.name, x.guest_code + x.event_code)}<div class="who" style="min-width:0"><b>${esc(x.name)}</b>${x.vip ? '<span class="vip">VIP</span>' : ""}
        <span class="sub">${esc(x.event_code)} · ${esc(x.label)}${x.contact ? ` · tried ${x.contact.count}×` : ""}</span></div>
        <div class="actions"><a class="callnum" href="tel:${esc(x.phone)}" data-contact="${x.event_id}:${x.guest_id}:call" data-who="${esc(x.name)}">${ic("phone")} ${esc(fmtPhone(x.phone))}</a>
        <a class="btn btn-sm btn-ghost icon-btn hide-sm" href="${waLink(x)}" target="_blank" rel="noopener" data-contact="${x.event_id}:${x.guest_id}:whatsapp" data-who="${esc(x.name)}" aria-label="WhatsApp ${esc(x.name)}">${ic("wa")}</a></div></li>`).join("")}</ul></section>` : ""}
    <div class="chips" role="group" aria-label="Filter by reason">${chips.map(([k, label, c]) => `<button class="chip" data-f="${k}" aria-pressed="${ui.ffilter === k}"><span>${esc(label)}</span><b>${n(c)}</b></button>`).join("")}</div>
    <div id="fbody"></div>`;
  bindQueue(main);
  $$(".chip").forEach((b) => b.addEventListener("click", () => { ui.ffilter = b.dataset.f; viewFollowups(); }));
  renderFollowList($("#fbody"), f.items.filter((x) => ui.ffilter === "all" || x.reason === ui.ffilter), true);
}
function renderFollowList(el, items, showEvent) {
  const nudgeable = items.filter((x) => x.can_nudge);
  el.innerHTML = (nudgeable.length > 1 ? `<div class="bulk"><span><b>${plural(nudgeable.length, "guest")}</b> can get their next reminder now instead of waiting.</span>
      <button class="btn btn-sm btn-primary" id="bulk-nudge">${ic("send")} Send ${plural(nudgeable.length, "reminder")}</button></div>` : "") +
    (items.length ? `<div class="frows">${items.map((f) => {
      const personal = PERSONAL.has(f.reason) || f.reason === "send_failed";
      const detail = f.reason === "send_failed" ? `<span class="sub" style="color:var(--bad)">${esc(f.error || "Delivery failed")}</span>`
        : f.event_status === "CLOSED" ? `<span class="sub">Not counted. Flagged to you when replies closed.</span>`
        : f.reason === "extras" ? `<span class="sub">Asked for ${f.party_size}, allowed ${1 + f.allowance}. Extras only get seats left over.</span>`
        : `<span class="sub">Reminders ${f.reminders_sent} of 2${f.next_reminder_at ? ` · next ${fmtTime(f.next_reminder_at)}` : ""} · closes ${fmtTime(f.deadline_at)}${f.contact ? ` · you tried ${f.contact.count}×` : ""}</span>`;
      return `<div class="frow">${av(f.name, f.guest_code + f.event_code)}
        <div class="who" style="min-width:0"><b>${esc(f.name)}</b>${f.vip ? '<span class="vip">VIP</span>' : ""}<span class="sub">${showEvent ? `<a href="#/events/${f.event_id}">${esc(f.event_code)}</a> · ` : ""}${f.phone ? esc(fmtPhone(f.phone)) + " · " : ""}${esc(f.email)}</span></div>
        <div class="why"><b>${esc(f.label)}</b>${detail}</div>
        <div class="acts">
          ${f.reason === "send_failed" ? `<button class="btn btn-sm btn-primary" data-retry="${f.event_id}">${ic("retry")} Retry</button>` : ""}
          ${personal ? contactActions(f) : ""}
          ${f.can_nudge && !personal ? `<button class="btn btn-sm btn-primary" data-nudge="${f.event_id}:${f.guest_id}">${ic("send")} Remind by email</button>` : ""}
          ${f.can_nudge && !personal && f.phone && CONFIG.whatsapp !== "none" ? `<button class="btn btn-sm" data-nudge-wa="${f.event_id}:${f.guest_id}">${ic("wa")} Remind on WhatsApp</button>` : ""}
          ${f.event_status === "ACTIVE" && !f.do_not_contact ? `<button class="btn btn-sm" data-log="${f.event_id}:${f.guest_id}" data-name="${esc(f.name)}" data-code="${esc(f.guest_code)}" data-allow="${f.allowance}">Log reply</button>` : ""}
        </div></div>`;
    }).join("")}</div>` : `<div class="card empty"><b>Nobody here</b>Everyone in this group has answered.</div>`);
  bindQueue(el);
  $$("[data-retry]", el).forEach((b) => b.addEventListener("click", async () => {
    b.disabled = true;
    try { const r = await post(`/api/events/${b.dataset.retry}/retry-failed`); toast(`Retrying ${plural(r.retried, "email")}.`); } catch (e) { toast(e.message); }
    route();
  }));
  $("#bulk-nudge", el)?.addEventListener("click", async (e) => {
    if (!confirm(`Send the next reminder now to ${plural(nudgeable.length, "guest")}? It counts toward their two reminders.`)) return;
    e.currentTarget.disabled = true;
    const byEvent = {};
    nudgeable.forEach((f) => (byEvent[f.event_id] = byEvent[f.event_id] || []).push(f.guest_id));
    let sent = 0;
    try { for (const [eid, ids] of Object.entries(byEvent)) sent += (await post(`/api/events/${eid}/nudge`, { guest_ids: ids })).sent.length; toast(`${plural(sent, "reminder")} sent${CONFIG.email_live ? "" : " (simulated)"}.`); }
    catch (err) { toast(err.message); }
    route();
  });
}
function bindQueue(root) {
  $$("[data-contact]", root).forEach((a) => a.addEventListener("click", () => {
    const [eid, gid, channel] = a.dataset.contact.split(":");
    fetch(`/api/events/${eid}/contact`, { method: "POST", keepalive: true, credentials: "same-origin",
      headers: { "Content-Type": "application/json" }, body: JSON.stringify({ guest_id: +gid, channel }) }).catch(() => {});
    toast(`${channel === "call" ? "Calling" : channel === "whatsapp" ? "Opening WhatsApp for" : "Opening an email to"} ${a.dataset.who}. Use Log reply when they answer.`);
  }));
  $$("[data-nudge]", root).forEach((b) => b.addEventListener("click", async () => {
    const [eid, gid] = b.dataset.nudge.split(":").map(Number);
    b.disabled = true;
    try { const r = await post(`/api/events/${eid}/nudge`, { guest_ids: [gid] }); toast(r.sent.length ? `Reminder ${CONFIG.email_live ? "sent" : "sent (simulated)"}.` : "No reminder sent: they've had both or replied."); }
    catch (e) { toast(e.message); }
    route();
  }));
  $$("[data-nudge-wa]", root).forEach((b) => b.addEventListener("click", async () => {
    const [eid, gid] = b.dataset.nudgeWa.split(":").map(Number);
    b.disabled = true;
    try { const r = await post(`/api/events/${eid}/nudge`, { guest_ids: [gid], channel: "whatsapp" }); toast(r.sent.length ? `WhatsApp reminder ${CONFIG.whatsapp === "cloud" ? "sent" : "sent (simulated)"}.` : "Not sent: they've had both reminders or replied."); }
    catch (e) { toast(e.message); }
    route();
  }));
  $$("[data-log]", root).forEach((b) => b.addEventListener("click", () => {
    const [eid, gid] = b.dataset.log.split(":").map(Number);
    openLog({ eventId: eid, guestId: gid, name: b.dataset.name, code: b.dataset.code, allow: +(b.dataset.allow ?? 1) });
  }));
}

// ---------------------------------------------------------------- settings
async function viewSettings() {
  const [s] = await Promise.all([api("/api/settings"), loadBadge()]);
  document.title = "Settings · Basil & Brass";
  shell("settings", "<b>Settings</b>");
  const ok = (b, yes = "Set", no = "Not set") => `<span class="pill ${b ? "pos" : ""}">${b ? yes : no}</span>`;
  const k = s.email.keys;
  const keyRow = (label, name) => `<div class="srow"><span>${label} <span class="code">${name}</span></span>${ok(k[name])}</div>`;
  const prov = { mock: "Test mode (simulated)", resend: "Resend API", smtp: "Gmail / mailbox", gmail: "Gmail (signed in with Google)" }[s.email.provider] || s.email.provider;
  main.innerHTML = `<div class="head"><div><h1>Settings</h1><p>Keys and passwords live in the server's <span class="code">.env</span> file, never in the browser. This page shows what's set and lets you test it.</p></div></div>
    <div class="set"><div class="lbl"><h2>Sending email</h2><p>Invitations, reminders and the final report go out through this.</p></div><div class="panel">
      <div class="srow"><span>Provider</span><span>${s.email.live ? '<span class="pill pos">Live</span>' : '<span class="pill warn">Test mode</span>'} <b>${esc(prov)}</b></span></div>
      <div class="srow"><span>Sends from</span><b>${esc(s.email.from)}</b></div>
      ${s.gmail.on ? `<div class="srow"><span>Gmail account${s.gmail.allowed ? ` <span class="meta" translate="no" style="overflow-wrap:anywhere">(only ${esc(s.gmail.allowed)} can connect)</span>` : ""}</span><span>${s.gmail.connected ? `<span class="pill pos">Connected</span> <b translate="no" style="overflow-wrap:anywhere">${esc(s.gmail.account)}</b>` : '<span class="pill warn">Not connected</span>'} <a class="btn${s.gmail.connected ? "" : " btn-primary"}" href="/api/gmail/connect">${s.gmail.connected ? "Reconnect Gmail" : "Connect Gmail"}</a></span></div>` : s.email.provider === "resend" ? keyRow("Email API key", "RESEND_API_KEY") + keyRow("Sender", "MAIL_FROM") : keyRow("Mail server", "SMTP_HOST") + keyRow("Mailbox", "SMTP_USER") + keyRow("App password", "SMTP_PASSWORD") + keyRow("Sender", "SMTP_FROM")}
      <form class="srow" id="test-form"><label class="field" style="flex:1;min-width:220px">Send a test email to <input class="input" type="email" id="test-to" name="email" autocomplete="email" required placeholder="you@yourcompany.com"></label>
        <button class="btn btn-primary" style="align-self:flex-end">${ic("send")} Send test</button></form>
      ${s.email.provider === "resend" ? "" : `<details class="help"><summary>Set up Gmail or Google Workspace (free)</summary><ol>
        <li>Use a dedicated mailbox if you can, e.g. <span class="code">rsvp@yourdomain.com</span>. Guests reply to it.</li>
        <li>Turn on 2-Step Verification on that Google account, then create an app password (Google Account › Security › App passwords).</li>
        <li>In Gmail settings › Forwarding and POP/IMAP, check IMAP is on.</li>
        <li>Put <span class="code">EMAIL_MODE=smtp</span>, <span class="code">SMTP_HOST=smtp.gmail.com</span>, <span class="code">SMTP_USER</span>, <span class="code">SMTP_PASSWORD</span>, <span class="code">SMTP_FROM</span>, <span class="code">IMAP_HOST=imap.gmail.com</span> in <span class="code">.env</span> and restart.</li></ol></details>`}
    </div></div>
    <div class="set"><div class="lbl"><h2>Receiving replies</h2><p>Guests reply to the invitation; the desk reads the inbox every few seconds.</p></div><div class="panel">
      <div class="srow"><span>Read an inbox (IMAP)</span>${ok(s.inbox.imap, `On · ${esc(s.inbox.imap_host || "")}`, "Off")}</div>
      <div class="srow"><span>Inbound webhook</span>${ok(s.inbox.webhook, "On", "Off")}</div>
      <p class="meta">You can always log a reply you got by phone from Follow-ups.</p></div></div>
    <div class="set"><div class="lbl"><h2>Reading replies</h2><p>Turns “yes, with my wife, she's vegetarian” into an answer, a party size and dietary needs.</p></div><div class="panel">
      <div class="srow"><span>Built-in reader</span><span class="pill pos">Free · always on</span></div>
      <div class="srow"><span>Second opinion <span class="code">GEMINI_API_KEY</span></span>${ok(s.interpreter.gemini_key, "Set · free tier", "Not set (optional)")}</div>
      <p class="meta">English, Indian English and common Hinglish. No wrong calls on 227 test replies. A reply it can't settle gets one “please confirm” email, never a guess. Seats are always decided by fixed rules.</p></div></div>
    <div class="set"><div class="lbl"><h2>Seats and plus-ones</h2><p>How the desk keeps one guest's party from crowding out another.</p></div><div class="panel">
      <div class="srow"><span>Default plus-ones per guest</span><b>1, unless the Event sheet says otherwise (<span class="code">plus_ones_allowed</span>)</b></div>
      <div class="srow"><span>Per guest exceptions</span><b>A <span class="code">plus_ones</span> column, or the “May bring” menu on the guest list</b></div>
      <div class="srow"><span>Most anyone may bring</span><b>5</b></div>
      <p class="meta">Seats go to VIPs first, then by reply time, each with their allowed party. Extra guests beyond the allowance only get seats left after every invited guest, and are told if they don't fit.</p></div></div>
    <div class="set"><div class="lbl"><h2>WhatsApp</h2><p>Call and WhatsApp buttons are free and open your own phone. Automatic WhatsApp reminders are optional and charged per message by Meta.</p></div><div class="panel">
      <div class="srow"><span>Call and WhatsApp buttons</span><span class="pill pos">Free · on</span></div>
      <div class="srow"><span>Automatic WhatsApp reminders</span>${s.whatsapp.mode === "cloud" ? '<span class="pill pos">Live</span>' : s.whatsapp.mode === "simulated" ? '<span class="pill warn">Test mode</span>' : '<span class="pill">Off</span>'}</div></div></div>
    <div class="set"><div class="lbl"><h2>Sample events and test lab</h2><p>Try the desk with made-up events, or check many guest lists at once.</p></div><div class="panel">
      <div class="srow"><span>Sample events (test mode only)</span><span class="actions"><button class="btn btn-sm" id="demo-load" ${s.email.live ? "disabled" : ""}>Load samples</button><button class="btn btn-sm btn-ghost" id="demo-clear">Remove samples</button></span></div>
      <div class="srow"><span>Test lab: run many .xlsx files through every rule</span><a class="btn btn-sm" href="#/testlab">${ic("lab")} Open test lab</a></div></div></div>
    <div class="set"><div class="lbl"><h2>Access and health</h2><p>Who can open the desk, and whether the background worker is running.</p></div><div class="panel">
      <div class="srow"><span>Host password <span class="code">APP_PASSWORD</span></span>${ok(s.access.password_set, "Set", "Not set: this computer only")}</div>
      <div class="srow"><span>Checks for replies and reminders</span><b>every ${s.scheduler.tick_seconds} s</b></div>
      <div class="srow"><span>Last check</span><span>${s.scheduler.last_tick ? ago(s.scheduler.last_tick) : "—"} ${s.scheduler.last_error ? `<span class="pill bad">${esc(s.scheduler.last_error)}</span>` : ""}</span></div></div></div>`;
  $("#test-form").addEventListener("submit", async (e) => {
    e.preventDefault();
    try { const r = await post("/api/settings/test-email", { to: $("#test-to").value });
      toast(r.status === "SENT" ? "Test email sent. Check the inbox." : r.status === "SIMULATED" ? "Test mode: simulated, not delivered." : `Not sent: ${r.error || r.status}`); }
    catch (err) { toast(err.message); }
  });
  $("#demo-load").addEventListener("click", async (e) => { e.currentTarget.disabled = true; try { await post("/api/demo/load"); toast("Sample events loaded."); location.hash = "#/"; } catch (err) { toast(err.message); } });
  $("#demo-clear").addEventListener("click", async () => { if (!confirm("Remove all sample events? Your own events are not touched.")) return;
    try { const r = await post("/api/demo/clear"); toast(`${plural(r.removed, "sample event")} removed.`); route(); } catch (err) { toast(err.message); } });
}

// ---------------------------------------------------------------- test lab
function viewTestlab() {
  document.title = "Test lab · Basil & Brass";
  shell("settings", `<a href="#/settings">Settings</a> / <b>Test lab</b>`);
  main.innerHTML = `<div class="head"><div><h1>Test lab</h1><p>Drop many guest lists at once. Each is checked, then played through the whole event with made-up replies against every rule. Nothing is saved or sent.
      Name files <span class="code">valid-…</span> or <span class="code">invalid-…</span> to say what should happen.</p></div></div>
    <label class="drop" id="lab" for="labfiles" style="min-height:200px"><input id="labfiles" type="file" multiple accept=".xlsx">
      <span class="ic">${ic("lab")}</span><span class="t">Drop up to 200 .xlsx files</span><span class="muted">or tap to choose</span></label>
    <div id="labres" class="mt" aria-live="polite"></div>`;
  const input = $("#labfiles"), drop = $("#lab");
  const run = async (files) => {
    if (!files.length) return;
    $("#labres").innerHTML = `<p class="meta">Checking ${plural(files.length, "file")}…</p>`;
    const fd = new FormData(); [...files].forEach((f) => fd.append("files", f));
    try {
      const r = await api("/api/testlab", { method: "POST", body: fd });
      $("#labres").innerHTML = `<div class="alert ${r.passed === r.total ? "ok" : "bad"}"><b>${n(r.passed)} of ${n(r.total)} passed.</b></div>
        <div class="table-wrap mt"><table><thead><tr><th>File</th><th>Expected</th><th>What happened</th><th>Result</th><th>Detail</th></tr></thead><tbody>
        ${r.results.map((x) => `<tr><td>${esc(x.file)}</td><td>${esc(x.expected || "—")}</td><td>${esc(x.outcome)}</td><td>${x.ok ? '<span class="pill pos">Pass</span>' : '<span class="pill bad">Fail</span>'}</td><td class="meta">${esc(x.detail)}</td></tr>`).join("")}</tbody></table></div>`;
    } catch (err) { $("#labres").innerHTML = `<div class="alert bad"><b>${esc(err.message)}</b></div>`; }
  };
  input.addEventListener("change", () => run(input.files));
  ["dragover", "dragenter"].forEach((e) => drop.addEventListener(e, (ev) => { ev.preventDefault(); drop.classList.add("over"); }));
  ["dragleave", "drop"].forEach((e) => drop.addEventListener(e, () => drop.classList.remove("over")));
  drop.addEventListener("drop", (ev) => { ev.preventDefault(); run(ev.dataTransfer.files); });
}

// ---------------------------------------------------------------- log-a-reply dialog
const dlg = { eventId: null, guestId: null, mode: "answer", decision: "ATTENDING", party: 1, allow: 1, more: false };
function openLog({ eventId, guestId, name, code, allow }) {
  Object.assign(dlg, { eventId, guestId, mode: "answer", decision: "ATTENDING", party: 1, allow: Number.isFinite(allow) ? allow : 1, more: false });
  $("#dlg-av").outerHTML = `<span class="av" id="dlg-av" style="--h:${hue(name)}" aria-hidden="true">${esc(initials(name))}</span>`;
  $("#dlg-who").textContent = `${name} · ${code}`;
  const modes = [["answer", "They answered"], ["text", "Their words"]].concat(CONFIG.email_live ? [] : [["email", "Test email"]]);
  $("#dlg-mode").innerHTML = modes.map(([k, t]) => `<button type="button" data-m="${k}" aria-pressed="${k === dlg.mode}">${t}</button>`).join("");
  $("#dlg-text").value = ""; $("#dlg-diet").value = ""; $("#p-more").checked = false;
  syncDlg();
  $("#dlg").showModal();
}
function syncDlg() {
  const m = dlg.mode, max = dlg.more ? 11 : 1 + dlg.allow;
  dlg.party = Math.min(Math.max(dlg.party, 1), max);
  $$("#dlg-mode button").forEach((b) => b.setAttribute("aria-pressed", b.dataset.m === m));
  $$("#dlg-decision button").forEach((b) => b.setAttribute("aria-pressed", b.dataset.d === dlg.decision));
  $("#m-answer").hidden = m !== "answer";
  $("#party-row").hidden = $("#diet-row").hidden = dlg.decision !== "ATTENDING";
  $("#m-text").hidden = m === "answer";
  $("#m-source").hidden = m === "email";
  $("#p-out").textContent = dlg.party;
  $("#p-minus").disabled = dlg.party <= 1;
  $("#p-plus").disabled = dlg.party >= max;
  $("#allow-note").textContent = dlg.allow === 0 ? "Invited alone" : `Allowed: the guest + ${dlg.allow}` + (dlg.more ? ". Extras wait for leftover seats." : "");
  $("#dlg-title").textContent = m === "email" ? "Simulate an email reply" : "Log a reply";
  $("#dlg-note").textContent = m === "answer" ? "Saved exactly as you set it. Seats are given when replies close."
    : m === "text" ? "Read the same way as an emailed reply. If it isn't clear, the guest gets one “please confirm” email."
    : "Test mode only: runs the text through the full email pipeline.";
}
$("#dlg-mode").addEventListener("click", (e) => { const b = e.target.closest("[data-m]"); if (b) { dlg.mode = b.dataset.m; syncDlg(); } });
$("#dlg-decision").addEventListener("click", (e) => { const b = e.target.closest("[data-d]"); if (b) { dlg.decision = b.dataset.d; syncDlg(); } });
$("#p-minus").addEventListener("click", () => { dlg.party--; syncDlg(); });
$("#p-plus").addEventListener("click", () => { dlg.party++; syncDlg(); });
$("#p-more").addEventListener("change", (e) => { dlg.more = e.target.checked; syncDlg(); });
$("#dlg-cancel").addEventListener("click", () => $("#dlg").close());
$("#dlg-form").addEventListener("submit", async (e) => {
  e.preventDefault();
  const text = $("#dlg-text").value.trim();
  if (dlg.mode !== "answer" && !text) { toast("Write what they said first."); $("#dlg-text").focus(); return; }
  const b = $("#dlg-send"); b.disabled = true; b.textContent = "Saving…";
  try {
    const src = $("#dlg-source").value;
    const r = dlg.mode === "email" ? await post(`/api/events/${dlg.eventId}/simulate-reply`, { guest_id: dlg.guestId, body: text })
      : dlg.mode === "text" ? await post(`/api/events/${dlg.eventId}/log-reply`, { guest_id: dlg.guestId, body: text, source: src })
      : await post(`/api/events/${dlg.eventId}/log-reply`, { guest_id: dlg.guestId, decision: dlg.decision, party_size: dlg.party, dietary: $("#dlg-diet").value, source: src });
    $("#dlg").close();
    toast(r.outcome);
    route();
  } catch (err) { toast(err.message); }
  b.disabled = false; b.textContent = "Save reply";
});

// ---------------------------------------------------------------- router
async function route() {
  clearTimeout(refreshTimer);
  const h = location.hash || "#/";
  try {
    let m;
    if (h === "#/new") viewNew();
    else if (h === "#/followups") await viewFollowups();
    else if (h === "#/events") await viewEvents();
    else if (h.startsWith("#/settings")) {
      await viewSettings();
      const g = new URLSearchParams(h.split("?")[1] || "").get("gmail");
      if (g) toast({ connected: "Gmail connected.", denied: "Gmail was not connected: access was declined.",
        failed: "Gmail could not be connected (wrong account, or Google refused). Try again.", "bad-state": "That sign-in link expired. Click Connect Gmail again." }[g] || "");
    }
    else if (h === "#/testlab") viewTestlab();
    else if ((m = h.match(/^#\/events\/(\d+)\/caterer$/))) await viewCaterer(+m[1]);
    else if ((m = h.match(/^#\/events\/(\d+)$/))) await viewEvent(+m[1]);
    else await viewToday();
  } catch (e) {
    main.innerHTML = `<div class="alert bad"><b>Couldn't load this page.</b><p class="small" style="margin-top:6px">${esc(e.message)}</p><p style="margin-top:8px"><a href="#/">Back to Today</a></p></div>`;
  }
  if (h === "#/" || h === "" || h === "#/followups" || /^#\/events\/\d+$/.test(h)) schedule(h);
}
function schedule(h) {
  refreshTimer = setTimeout(() => {
    const typing = document.activeElement && /INPUT|TEXTAREA|SELECT/.test(document.activeElement.tagName);
    if ((location.hash || "#/") !== (h || "#/")) return;
    if ($("#dlg").open || typing || document.visibilityState !== "visible") return schedule(h);
    const y = scrollY;
    route().then(() => scrollTo(0, y));
  }, 20000);
}
window.addEventListener("hashchange", () => { ui.tab = "guests"; ui.q = ""; ui.gfilter = "all"; ui.kind = ""; scrollTo(0, 0); route().then(() => main.focus({ preventScroll: true })); });

(async () => {
  try {
    CONFIG = await api("/api/config");
    const m = $("#mode");
    m.classList.toggle("live", CONFIG.email_live);
    m.innerHTML = `<span class="dot" aria-hidden="true"></span>${CONFIG.email_live ? `Live email · ${esc(CONFIG.provider)}` : "Test mode: nothing is sent"}`;
  } catch (e) { /* route() shows the error */ }
  route();
})();
