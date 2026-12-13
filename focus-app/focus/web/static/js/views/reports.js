import {el, failure, fmtUtcAsSite, label, pollRun, siteZone} from "./common.js?v=1";
import {panel} from "./widgets.js?v=1";

export function field(name, title, kind, {required = true, max, min, choices = []} = {}) {
  const wrap = el("label", "report-field");
  const input = el(kind === "select" || kind === "textarea" ? kind : "input");
  if (input.tagName === "INPUT") input.type = kind;
  input.name = name;
  input.setAttribute("aria-label", title);
  input.required = required;
  if (max) input.maxLength = max;
  if (min) input.minLength = min;
  if (kind === "select") {
    for (const [value, text] of choices) input.add(new Option(text, value));
  } else {
    input.addEventListener("input", () => {
      const short = input.required && input.value.trim().length < (min || 1);
      input.setCustomValidity(short ? "Enter at least " + (min || 1) + " characters." : "");
    });
  }
  wrap.append(el("span", null, title), input);
  return {wrap, input};
}

export function show(control, visible) {
  control.input.disabled = control.wrap.hidden = !visible;
}

export function submitControl(title, decision, primary = true) {
  const submit = el("button", primary ? "button primary" : "button secondary", title);
  submit.type = "submit";
  submit.value = decision || "";
  return submit;
}

// Preserve the key for retries of an identical request. Acknowledgements are never
// displayed as domain results. Refresh from the API after the worker finishes.
export function commandForm(api, endpoint, collect) {
  const form = el("form", "report-form");
  form.dataset.testid = endpoint;
  const grid = el("div", "report-grid");
  const actions = el("div", "report-actions");
  const feedback = el("div", "report-feedback");
  feedback.setAttribute("role", "status");
  form.append(grid, actions, feedback);
  let prior, key;
  form.addEventListener("submit", async event => {
    event.preventDefault();
    if (form.getAttribute("aria-busy") === "true") return;
    const payload = collect(event.submitter?.value);
    if (!payload) return;
    const encoded = JSON.stringify(payload);
    if (prior !== encoded) key = crypto.randomUUID();
    prior = encoded;
    const buttons = [...form.querySelectorAll("button[type=submit]")];
    buttons.forEach(b => { b.disabled = true; });
    form.setAttribute("aria-busy", "true");
    feedback.replaceChildren(el("p", null, "Sending…"));
    try {
      const accepted = await api.post(endpoint, {...payload, idempotency_key: key});
      await pollRun(api, accepted.data, feedback);
    } catch (error) {
      if (!api.signal.aborted) feedback.replaceChildren(failure(error));
    } finally {
      form.setAttribute("aria-busy", "false");
      buttons.forEach(b => { b.disabled = false; });
    }
  });
  return {form, grid, actions};
}

export function predecessor() {
  const control = field("predecessor_job_id", "Predecessor job ID on this aircraft", "text");
  control.input.pattern = "JOB-[0-9a-f]{64}";
  control.input.placeholder = "JOB-…";
  control.input.title = "Enter the full job ID of the unfinished predecessor.";
  return control;
}

const wallClock = new Intl.DateTimeFormat("en-US", {
  timeZone: siteZone, hourCycle: "h23", year: "numeric", month: "2-digit", day: "2-digit",
  hour: "2-digit", minute: "2-digit"
});

function siteMinute(instant) {
  const p = Object.fromEntries(wallClock.formatToParts(instant).map(t => [t.type, t.value]));
  return p.year + "-" + p.month + "-" + p.day + "T" + p.hour + ":" + p.minute;
}

// datetime-local uses the browser's wall clock by default. Resolve the entered
// civil minute in the plant's zone, including both instances of a repeated hour.
function observedAt(now) {
  const stamp = field("observed_at", "Time at site · " + siteZone.replaceAll("_", " "), "datetime-local");
  stamp.input.value = siteMinute(new Date(now));
  const fold = field("occurrence", "Which occurrence?", "select");
  const resolve = () => {
    const local = stamp.input.value;
    const ms = Date.parse(local + "Z");
    fold.input.replaceChildren();
    const instants = new Set();
    if (Number.isFinite(ms)) {
      for (const sample of [ms - 86400000, ms, ms + 86400000]) {
        const candidate = ms + sample - Date.parse(siteMinute(sample) + "Z");
        if (siteMinute(candidate) === local) instants.add(candidate);
      }
    }
    for (const instant of [...instants].sort((a, b) => a - b)) {
      const iso = new Date(instant).toISOString();
      fold.input.add(new Option(fmtUtcAsSite(iso), iso));
      if (instant <= Date.parse(now)) fold.input.value = iso;
    }
    show(fold, instants.size > 1);
    stamp.input.setCustomValidity(instants.size ? "" : "Choose a valid local time at this site.");
  };
  stamp.input.addEventListener("input", resolve);
  resolve();
  return {stamp, fold};
}

const reasons = [
  ["COMPLETED", "Completed"],
  ["PREDECESSOR", "Waiting for a predecessor · IE"],
  ["MISSING_TOOL", "Missing tool · LSCC"],
  ["MISSING_KIT", "Missing kit · LSCC and Supply Chain"],
  ["MISSING_PART", "Missing part · LSCC and Supply Chain"],
  ["LATE_PART", "Late part · LSCC and Supply Chain"],
  ["QA", "Waiting for Quality Assurance"],
  ["LIAISON", "Waiting for Liaison Engineering"]
];

export function renderReports(host, api, result) {
  const {card} = panel("Report a completion", "A report is recorded as a claim. It never earns credit.");
  host.append(card);
  const work = result.data.duties?.filter(d => d.kind === "WORK" && d.job && d.assignment) || [];
  const now = api.context.data.shift?.now || result.as_of_utc;
  if (!work.length || !Number.isFinite(Date.parse(now))) {
    card.append(el("p", "no-data", work.length ?
      "Site time is unavailable. Refresh before reporting." : "No work assignments to report for this day."));
    return;
  }
  const duty = field("assignment", "Job and phase", "select", {choices: work.map((d, i) => [
    String(i), ["Line " + d.line, d.soi || d.job, label(d.phase_kind), fmtUtcAsSite(d.start)].join(" · ")
  ])});
  const current = work.findIndex(d => d.duty_id === result.data.current_duty_id);
  if (current >= 0) duty.input.selectedIndex = current;
  const kind = field("kind", "Completion or blocker", "select", {choices: reasons});
  const {stamp, fold} = observedAt(now);
  const notes = field("notes", "Notes · up to 400 characters", "textarea", {max: 400});
  const reference = field("item_ref", "Part, kit or tool number", "text", {max: 160});
  const pred = predecessor();
  const options = el("datalist");
  options.id = "myday-predecessors";
  pred.input.setAttribute("list", options.id);
  const refreshDuty = () => {
    const active = work[duty.input.selectedIndex];
    pred.input.value = "";
    pred.input.setCustomValidity("");
    options.replaceChildren();
    for (const source of active.predecessors || []) {
      if (source.job_id) options.append(new Option(source.soi || source.job_id, source.job_id));
    }
  };
  const refreshKind = () => {
    show(pred, kind.input.value === "PREDECESSOR");
    show(reference, ["MISSING_TOOL", "MISSING_KIT", "MISSING_PART", "LATE_PART"].includes(kind.input.value));
  };
  duty.input.addEventListener("change", refreshDuty);
  kind.input.addEventListener("change", refreshKind);
  refreshDuty();
  refreshKind();
  const {form, grid, actions} = commandForm(api, "reported-observations", () => {
    const selected = work[duty.input.selectedIndex];
    const body = {
      job_id: selected.job, effective_at: fold.input.value, notes: notes.input.value.trim(),
      kind: kind.input.value === "COMPLETED" ? "COMPLETED" : "BLOCKED"
    };
    if (selected.phase_id) body.phase_id = selected.phase_id;
    if (body.kind === "BLOCKED") body.reason = kind.input.value;
    if (!pred.input.disabled) body.predecessor_job_id = pred.input.value.trim();
    if (!reference.input.disabled) body.item_ref = reference.input.value.trim();
    return body;
  });
  grid.append(duty.wrap, kind.wrap, stamp.wrap, fold.wrap, pred.wrap, options, reference.wrap, notes.wrap);
  actions.append(submitControl("Send report"));
  card.append(form);
}
