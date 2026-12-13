// Presentation only. All decisions, readiness, scores and costs come from the API.
import {ApiError, fmtUtcAsSite} from "../core.js?v=1";
export {fmtUtcAsSite};

const root = document.querySelector('meta[name="focus-base"]').content;
export const siteZone = document.querySelector('meta[name="focus-site-tz"]').content;
const integer = new Intl.NumberFormat("en-US");
const wallClock = new Intl.DateTimeFormat("en-US", {
  timeZone: siteZone, hour: "2-digit", minute: "2-digit", hourCycle: "h23", timeZoneName: "short"
});
const datedClock = new Intl.DateTimeFormat("en-US", {
  timeZone: siteZone, month: "short", day: "numeric", year: "numeric",
  hour: "numeric", minute: "2-digit", timeZoneName: "short"
});

export const TEXT = {
  unknown: "unknown",
  empty: "None — the source certified an empty result.",
  demo: "DEMONSTRATION: invented fixture data and demo personas, not real people or live feeds.",
  noScript: "The scheduling workspace needs JavaScript; the JSON API at /api/v1 stays available.",
  proposal: "This plan was accepted after the shift started; it is a proposal for this shift. The shift is judged against the previous plan.",
  signin: "Sign in to see your scoped views.",
  building: "Built in stage 27",
  pending: "Queued — not a result yet",
  stale: "Check the latest evidence before dispatch."
};
export const REASON_TEXT = {
  DISPATCH_NOT_CHECKED: "Some assignments have not been checked yet.",
  NO_ADDITION_ASSESSMENT: "Emergency additions have not been assessed.",
  NO_ACCEPTED_PLAN: "No accepted plan covers this shift yet. The pre-shift run publishes the next plan before the shift starts.",
  READ_MODEL_NOT_VERIFIED: "The display data could not be matched to the accepted plan.",
  DISPATCH_CHECK_STALE: "Recheck before dispatch.",
  ECONOMICS_RESTRICTED: "Withheld for your grants.",
  DETAILS_EXPIRED: "Job-level evidence is kept for 90 days.",
  TWIN_NOT_BUILT: "The twin has not been built for this shift.",
  AGGREGATES_ONLY: "Your account shows group results only.",
  NO_TEAM_SCOPE: "Your access covers aggregates only. Ask an administrator for a team scope.",
  SHIFT_NOT_STARTED: "The shift has not started yet.",
  SHIFT_ENDED: "The shift has ended.",
  PREDECESSOR_INCOMPLETE: "Waiting for predecessor",
  PART_NOT_RECEIVED: "Waiting for parts",
  SHORTAGE_REOPENED: "Shortage reopened",
  QA_HOLD_OPEN: "Quality hold open",
  IP_HOLD_UNKNOWN_LOCATION: "Inspection hold location unknown",
  CERT_EXPIRES_DURING_WORK: "Certification expires during work",
  CERT_NOT_HELD: "Certification missing",
  CERT_REVOKED: "Certification revoked",
  CREW_INCOMPLETE: "Incomplete crew",
  CREW_SIZE_CHANGED: "Crew size changed",
  ATTENDANCE_UNKNOWN: "Attendance unknown",
  ATTENDANCE_WITHDRAWN: "Crew member unavailable",
  PERSON_OVERLAP: "Conflicting assignment",
  SOURCE_STALE: "Source data out of date",
  SOURCE_CLOCK_UNKNOWN: "Source time unconfirmed",
  SOURCE_CLOCK_MISMATCH: "Source times disagree",
  CAPTURE_SKEW: "Inputs captured too far apart",
  ASSIGNMENT_ELAPSED: "Scheduled window elapsed",
  CALENDAR_NOT_WORKING: "Outside working hours",
  INSUFFICIENT_REMAINING_TIME: "Too little time remaining",
  SHIFT_WINDOW_CLOSED: "Shift window closed",
  CS_WINDOW_CLOSED: "Station window closed",
  ACTIVATION_CAP: "Team activation limit reached"
};

export function el(tag, className, text) {
  const node = document.createElement(tag);
  if (className) node.className = className;
  if (text != null) node.textContent = text;
  return node;
}

export function icon(name) {
  const ns = "http://www.w3.org/2000/svg";
  const glyph = document.createElementNS(ns, "svg");
  glyph.setAttribute("class", "icon");
  glyph.setAttribute("aria-hidden", "true");
  glyph.setAttribute("width", "18");
  glyph.setAttribute("height", "18");
  const part = document.createElementNS(ns, "use");
  part.setAttribute("href", root + "/static/icons.svg?v=1#" + name);
  glyph.append(part);
  return glyph;
}

export function button(label, glyph, action, className = "button secondary") {
  const node = el("button", className, label);
  node.type = "button";
  if (glyph) node.prepend(icon(glyph));
  node.addEventListener("click", action);
  return node;
}

function whole(value) {
  if (typeof value === "bigint") return value;
  if (Number.isSafeInteger(value)) return BigInt(value);
  if (typeof value === "string" && /^-?\d{1,128}$/.test(value)) return BigInt(value);
  throw new TypeError("Expected an exact integer");
}

export function fmtNumber(value) {
  try { return integer.format(whole(value)); }
  catch { return TEXT.unknown; }
}

// Round only the presentation. Avoid double rounding and binary floating point.
function decimalText(n, d, digits, group = false) {
  if (d <= 0n || !Number.isInteger(digits) || digits < 0 || digits > 20) return TEXT.unknown;
  const scale = 10n ** BigInt(digits);
  const scaled = (n < 0n ? -n : n) * scale;
  let rounded = scaled / d;
  const twice = (scaled % d) * 2n;
  if (twice > d || (twice === d && rounded % 2n)) rounded++;
  const sign = n < 0n && rounded ? "-" : "";
  const fraction = digits ? "." + String(rounded % scale).padStart(digits, "0") : "";
  return sign + (group ? integer.format(rounded / scale) : String(rounded / scale)) + fraction;
}

export function fmtRational(value, digits = 1) {
  try {
    return decimalText(whole(value.num), whole(value.den), digits);
  } catch { return TEXT.unknown; }
}

export function fmtMinutes(value) {
  const amount = value && typeof value === "object" ?
    fmtRational(value, 2).replace(/\.?0+$/, "") : fmtNumber(value);
  return amount === TEXT.unknown ? amount : amount + " min";
}

export function fmtMoneyOrUnknown(cents) {
  try {
    let numerator, denominator;
    if (typeof cents === "object") {
      numerator = whole(cents.num);
      denominator = whole(cents.den);
    } else if (typeof cents === "string" && /^-?\d+\.\d+$/.test(cents)) {
      const [integerPart, fraction] = cents.split(".");
      numerator = whole(integerPart + fraction);
      denominator = 10n ** BigInt(fraction.length);
    } else {
      numerator = whole(cents);
      denominator = 1n;
    }
    const result = decimalText(numerator, denominator * 100n, 2, true);
    if (result === TEXT.unknown) return result;
    return result.startsWith("-") ? "-$" + result.slice(1) : "$" + result;
  } catch { return TEXT.unknown; }
}

export function time(value, compact = false, includeYear = false) {
  if (!value || !fmtUtcAsSite(value)) return el("span", "subtle", TEXT.unknown);
  const civil = datedClock.format(new Date(value));
  const node = el("time", null, compact ? wallClock.format(new Date(value)) : includeYear ? civil : fmtUtcAsSite(value));
  node.dateTime = value;
  node.title = civil;
  return node;
}

export function label(value) {
  if (value == null || value === "") return TEXT.unknown;
  return String(value).toLowerCase().replaceAll("_", " ").replace(/^./, first => first.toUpperCase());
}

export function fmtStatus(value) {
  const good = ["ON_TIME", "KNOWN", "DISPATCHABLE", "COMPLETED", "VERIFIED", "SUCCESS"];
  const caution = ["WAITING", "BLOCKED", "PAST_DUE", "LATE", "STALE", "CONDITIONAL"];
  const state = String(value).toUpperCase();
  const tone = good.includes(state) ? "good" : caution.includes(state) ? "caution" : "plain";
  return {text: label(value), className: "status-badge " + tone};
}

export function badge(value) {
  const {text, className} = fmtStatus(value);
  return el("span", className, text);
}

export function bindings(result) {
  const node = el("div", "bindings");
  node.dataset.testid = "bindings";
  if (result.plan_id) node.dataset.planId = result.plan_id;
  const values = [
    ["Source", result.source_run_id], ["Plan", result.plan_id], ["", result.purpose],
    ["Forecast", result.data?.forecast_plan_id],
    ["Policy", result.policy_id], ["Evaluation", result.evaluation_id],
    ["As of", fmtUtcAsSite(result.as_of_utc)]
  ];
  for (const [name, value] of values) {
    if (!value) continue;
    const text = [name, value].join(" ").trim();
    const item = el("span", null, text);
    if (String(value).length > 32) {
      item.className = "identifier";
      item.title = text;
    }
    node.append(item);
  }
  return node;
}

export function dispatchEvidence(check) {
  const dispatch = el("div", "dispatch");
  const verdict = check?.dispatchable === true ? "DISPATCHABLE" :
    check?.dispatchable === false ? "WAITING" : null;
  dispatch.append(badge(verdict || (check?.checked_at ? "UNCONFIRMED" : "UNCHECKED")));
  for (const reason of check?.reasons || []) {
    const code = reason.code || reason;
    const wording = Object.hasOwn(REASON_TEXT, code) ? REASON_TEXT[code] : code;
    const note = el("span", "reason-code", wording);
    note.title = code;
    note.dataset.reason = code;
    dispatch.append(note);
  }
  if (check?.checked_at) {
    dispatch.append(el("span", "subtle", "Checked " + fmtUtcAsSite(check.checked_at)));
  }
  return dispatch;
}

export function stateCard(state, reasons = []) {
  const node = el("section", "view-state");
  node.dataset.state = state;
  node.setAttribute("role", state === "error" ? "alert" : "status");
  const heading = {
    loading: "Loading workspace…", empty: "No matching records", unknown: "Incomplete evidence",
    stale: "Earlier evidence", blocked: "Unavailable", error: "Unable to load this view"
  }[state];
  if (heading) node.append(el("strong", null, heading));
  if (state === "loading") node.append(el("div", "skeleton"));
  const actions = new Set();
  for (const reason of reasons) {
    const code = typeof reason === "string" ? reason : reason.code;
    const text = reason.message || (Object.hasOwn(REASON_TEXT, code) && REASON_TEXT[code]);
    const row = el("div", "reason");
    if (code) {
      row.dataset.reason = code;
      row.title = code;
      if (!text || state === "error" || state === "stale" && code === "CURSOR_STALE") {
        row.append(el("code", null, code));
      }
    }
    if (text) row.append(el("span", null, text));
    if (reason.next_action) actions.add(reason.next_action);
    node.append(row);
  }
  for (const action of actions) node.append(el("span", "next-action", action));
  return node;
}

export function failure(error) {
  const known = error instanceof ApiError;
  const card = stateCard("error", [{
    code: known ? [error.status, error.code].filter(Boolean).join(" · ") : "DISPLAY_ERROR",
    message: known ? error.message : "The response could not be displayed. Reload this view."
  }]);
  if (known && error.requestId) card.append(el("code", null, "Request ID " + error.requestId));
  return card;
}

export function present(host, title, result, controls) {
  host.dataset.state = result.status;
  const head = el("div", "view-head");
  const copy = el("div", "view-title");
  copy.append(el("h1", null, title), bindings(result));
  head.append(copy);
  if (controls) head.append(controls);
  host.append(head);
  if (result.status !== "ready" || result.reasons?.length) {
    host.append(stateCard(result.status, result.reasons));
  }
  return result.status !== "blocked" && result.status !== "empty";
}

// A command acknowledgement is never a domain result. Stop polling if the
// operator leaves this view. A completed run prompts a fresh authorized GET.
export async function pollRun(api, run, target) {
  const stopAt = performance.now() + 120_000;
  const runId = run.run_id;
  const status = el("p");
  target.replaceChildren(status);
  while (["queued", "running"].includes(run.status)) {
    api.signal.throwIfAborted();
    status.textContent = [run.status === "queued" ? TEXT.pending : "In progress", runId].join(" · ");
    if (performance.now() + 800 >= stopAt) {
      status.textContent = "Still pending. Check again later. Run " + runId;
      return;
    }
    await new Promise(resolve => setTimeout(resolve, 800));
    api.signal.throwIfAborted();
    const remaining = Math.max(0, Math.floor(stopAt - performance.now()));
    const timeout = AbortSignal.timeout(remaining);
    try {
      run = (await api.get("runs/" + encodeURIComponent(runId), timeout)).data;
    } catch (error) {
      if (!timeout.aborted || api.signal.aborted) throw error;
      status.textContent = "Still pending. Check again later. Run " + runId;
      return;
    }
  }
  status.textContent = [label(run.status), run.error, runId].filter(Boolean).join(" · ");
  if (run.status === "completed" && !api.signal.aborted) await api.refresh();
}
