// Show the authorized period result as soon as it arrives. A job page can
// join it only after both reads agree on policy, revision and coverage.
import {
  TEXT, badge, button, el, failure, fmtMinutes, fmtNumber, fmtRational,
  label, present, stateCard
} from "./common.js?v=1";
import {detail, metrics, panel, promiseCoverage, table} from "./widgets.js?v=1";

const periods = [
  ["shift", "Shift"], ["day", "Day"], ["week", "Week"], ["rolling30", "Last 30 days"],
  ["month", "Month"], ["quarter", "Quarter"], ["year", "Year"], ["custom", "Custom dates"]
];
const breakdowns = ["none", "shift", "day", "week", "month", "quarter"];
const outcomes = ["all", "done", "missed", "unexplained_must", "excused", "open", "unplanned", "out_of_sequence", "no_plan"];
const jobPageSize = 50;
const maxJobPage = 1000000;

function filters(params, context, singleShift) {
  const {scope, choices} = context.data;
  const team = choices.default_team || choices.teams?.[0] || scope.teams?.[0];
  const level = params.get("level") || (scope.all_teams && (!singleShift || !team) ? "business_unit" : "team");
  const period = params.get("period") || (singleShift ? "shift" : "week");
  const result = new URLSearchParams({level, period});
  const node = params.get("node") || (level === "team" ? team : null);
  const date = params.get("date") || choices.default_date;
  const activeShift = context.data.shift?.current_shift_id?.match(/:S([123])$/)?.[1];
  const shift = params.get("shift") || (period === "shift" ? choices.default_shift || activeShift : null);
  if (node) result.set("node", node);
  if (shift) result.set("shift", String(shift).replace(/^S([123])$/, "$1"));
  if (period !== "custom" && date) result.set("date", date);
  if (period === "custom") {
    for (const key of ["from", "to"]) {
      if (params.has(key)) result.set(key, params.get(key));
    }
  }
  return result;
}

function field(form, name, control) {
  const group = el("label", "filter");
  control.setAttribute("aria-label", name);
  group.append(el("span", null, name), control);
  form.append(group);
  return group;
}

function periodForm(context, selection, data, by, outcome) {
  const {scope, choices} = context.data;
  const form = el("form", "range-filters surface");
  const owner = el("select");
  const add = (level, key, title) => {
    const value = JSON.stringify([level, key]);
    owner.add(new Option(title, value));
    const node = selection.get("node") || "";
    if (level === selection.get("level") && node === key) owner.value = value;
  };
  if (scope.all_teams) add("business_unit", "", "Business unit");
  const groups = new Set();
  const teams = new Set([...(choices.teams || []), ...(scope.teams || [])]);
  for (const row of data.children || []) {
    if (row.level === "superintendent") groups.add(row.node);
    if (row.level === "team") teams.add(row.node);
  }
  for (const item of data.choices || []) {
    if (data.level === "superintendent") groups.add(item);
    if (data.level === "team") teams.add(item);
  }
  if (data.level === "team" && data.node) teams.add(data.node);
  if (data.level === "superintendent" && data.node) groups.add(data.node);
  for (const item of groups) add("superintendent", item, "Superintendent · " + (item === "UNASSIGNED" ? "Unassigned" : item));
  for (const item of teams) add("team", item, "Team · " + item);
  owner.title = owner.selectedOptions[0]?.textContent ?? "";
  owner.addEventListener("change", () => { owner.title = owner.selectedOptions[0].textContent; });
  field(form, "Scope", owner);
  const span = el("select");
  for (const [key, name] of periods) span.add(new Option(name, key));
  span.value = selection.get("period");
  field(form, "Period", span);
  const dates = {};
  const fieldDates = {};
  for (const key of ["date", "from", "to"]) {
    const input = el("input");
    input.type = "date";
    const fallback = key === "to" ? data.period?.end : data.period?.start;
    input.value = selection.get(key) || fallback || choices.default_date || "";
    dates[key] = input;
    fieldDates[key] = field(form, label(key), input);
  }
  const shift = el("select");
  shift.add(new Option("All shifts", ""));
  for (const n of [1, 2, 3]) shift.add(new Option("Shift " + n, n));
  shift.value = selection.get("shift") || "";
  field(form, "Shift", shift);
  const split = el("select");
  for (const item of breakdowns) split.add(new Option(label(item), item));
  split.value = by;
  field(form, "Breakdown", split);
  const submit = el("button", "button primary", "Apply");
  submit.type = "submit";
  form.append(submit);
  function sync() {
    const custom = span.value === "custom";
    for (const [key, node] of Object.entries(dates)) {
      const hidden = key === "date" ? custom : !custom;
      fieldDates[key].hidden = hidden;
      node.required = !hidden;
      node.disabled = hidden;
    }
    dates.to.min = dates.from.value;
    shift.required = span.value === "shift";
    if (shift.required && !shift.value && choices.default_shift) shift.value = choices.default_shift;
  }
  span.addEventListener("change", () => {
    if (shift.required && span.value !== "shift") shift.value = "";
    sync();
  });
  dates.from.addEventListener("change", sync);
  sync();
  form.addEventListener("submit", event => {
    event.preventDefault();
    if (!owner.value) return;
    const [level, node] = JSON.parse(owner.value);
    const params = new URLSearchParams({level, period: span.value, by: split.value, outcome});
    if (node) params.set("node", node);
    if (shift.value) params.set("shift", shift.value);
    for (const [key, input] of Object.entries(dates)) {
      if (!input.disabled) params.set(key, input.value);
    }
    location.hash = "rollups?" + params;
  });
  return form;
}

function days(period) {
  return period.start === period.end ? period.start : period.start + " – " + period.end;
}

function link(selection, by, outcome, row) {
  const params = new URLSearchParams(selection);
  params.set("by", by);
  params.set("outcome", outcome);
  params.set("level", row.level);
  params.set("node", row.node);
  const result = el("a", "result-link", row.node === "UNASSIGNED" ? "Unassigned" : row.node);
  result.href = "#rollups?" + params;
  return result;
}

function scoreBar(score) {
  const amount = el("span", "score-cell", score ?? "—");
  if (score != null) {
    const meter = el("meter");
    meter.min = 0;
    meter.max = 100;
    meter.value = Number(score);
    meter.setAttribute("aria-label", "Score");
    amount.append(meter);
  }
  return amount;
}

function compareRows(rows, name, category, renderName) {
  return table(name, category + " results", [
    ["label", category], ["count", "Team-shifts"], ["planned", "Planned"],
    ["done", "Done"], ["excused", "Excused"], ["score", "Score"], ["status", "Status"]
  ], rows, row => {
    const data = row.official;
    const components = data.components;
    return {
      label: renderName(row), count: fmtNumber(row.team_shifts), planned: fmtMinutes(components.b),
      done: fmtMinutes(components.cp), excused: fmtMinutes(components.e), score: scoreBar(data.score), status: badge(data.status)
    };
  });
}

function disclosure(title, children) {
  const node = detail(title, children);
  node.className = "shift-disclosure";
  return node;
}

function attribution(data) {
  const facts = data.diagnostics?.executability;
  const contents = [el("p", "period-note",
    "Both tables describe the same excused minutes. Count each minute once. See individual jobs below for other recorded causes.")];
  const lists = el("div", "shift-diagnostics");
  for (const [field, heading] of [["cause", "By cause"], ["causing_team", "By originating team"]]) {
    const values = facts?.["loss_by_" + field];
    const rows = Object.entries(values || {});
    const box = el("div");
    box.append(el("h3", null, heading));
    if (rows.length) {
      box.append(table("excused-" + field, "Excused minutes " + heading.toLowerCase(), [
        ["source", field === "cause" ? "Cause" : "Team"], ["amount", "Excused"]
      ], rows, ([name, value]) => ({
        source: field === "cause" || ["OUT_OF_SCOPE", "UNATTRIBUTED"].includes(name) ? label(name) : name,
        amount: value?.exact != null ? value.exact + " min" : TEXT.unknown
      })));
    } else {
      box.append(el("p", "no-data", values ? "No excused minutes recorded." : "Attribution unavailable."));
    }
    lists.append(box);
  }
  contents.push(lists, el("p", "period-note", "Team ownership follows the start of each shift, including overnight shifts."));
  if (data.attribution_notes?.length) {
    contents.push(table("shift-ownership", "Shift ownership notes", [
      ["team", "Team"], ["owner", "Superintendent"], ["note", "Ownership note"], ["count", "Team-shifts"]
    ], data.attribution_notes, item => ({
      team: item.team, owner: item.superintendent === "UNASSIGNED" ? "Unassigned" : item.superintendent,
      note: item.note === "NO_SUPERINTENDENT" ? "No superintendent recorded" : item.note, count: fmtNumber(item.team_shifts)
    })));
  }
  return disclosure("Excused minutes and shift ownership", contents);
}

// The API sums only within-team, within-shift overlaps. Never infer a
// substitution from period totals or from the currently filtered jobs.
function priorityReview(swap, selection, by, outcome) {
  const missed = swap?.missed_no_reason_MUST?.exact;
  const extra = swap?.possible_swap_MUST?.exact;
  const positive = value => typeof value === "string" && /^[1-9]\d*(?:\/[1-9]\d*)?$/.test(value);
  if (!positive(missed)) return null;
  const review = el("div", "period-priority");
  review.dataset.testid = "priority-review";
  review.append(el("strong", null, "MUST work without a recorded reason · " + missed + " standard min"));
  if (positive(extra)) {
    review.append(el("p", null, "Credited extra work and unexplained MUST misses overlap by up to " + extra +
      " min within individual team-shifts. Check for blockers before attributing a cause."));
  }
  if (outcome !== "unexplained_must") {
    const params = new URLSearchParams(selection);
    params.set("by", by);
    params.set("outcome", "unexplained_must");
    const link = el("a", "result-link", "Review unexplained MUST misses");
    link.href = "#rollups?" + params;
    review.append(link);
  } else {
    review.append(el("p", null, "Matching jobs below include the full history for the selected dates."));
  }
  return review;
}

function resultCard(data, selection, ready, by, outcome) {
  const summary = data.official;
  const c = summary.components || {};
  const partial = data.partial;
  // One authorized period result. Neither a filtered job page nor a subset
  // of graded shifts can stand in for the pooled result.
  const graded = ready && data.unscored === 0 && !partial && summary.score != null &&
    ["official", "demonstration"].includes(summary.status);
  const card = el("section", "surface work-card period-card");
  const top = el("div", "period-overview");
  top.dataset.testid = "period-result";
  const identity = el("div", "period-scope");
  const scope = [label(data.level), data.node === "UNASSIGNED" ? "Unassigned" : data.node].filter(Boolean);
  const shift = selection.get("shift");
  identity.append(el("h2", null, scope.join(" · ")),
    el("p", null, days(data.period) + " · " + (shift ? "Shift " + shift : "All shifts")),
    el("p", null, fmtNumber(data.team_shifts) + (data.team_shifts === 1 ? " team-shift" : " team-shifts") +
      " · " + fmtNumber(data.unscored) + " unscored"));
  const result = el("div", "period-verdict");
  if (graded) {
    result.append(el("span", null, label(summary.status) + " score · "),
      el("strong", "period-value", summary.score));
    if (summary.grade) result.append(el("span", "period-grade", "Grade " + summary.grade));
  } else {
    const title = summary.status === "neutral" ? "No score — neutral (no plan or all excused)" :
      ["open", "pending"].includes(summary.status) ? "No score — pending" : "No score — unknown";
    result.append(el("strong", null, title));
    if (summary.status === "neutral" && summary.reasons?.length) {
      identity.append(el("p", null, summary.reasons.map(label).join(" · ")));
    }
  }
  top.append(identity, result);
  const note = el("p", "period-note",
    "FOCUS pools work across evaluated team-shifts. Open shifts stay pending. Job filters only change the records below.");
  const totals = metrics([
    ["planned", "Planned", fmtMinutes(c.b), "Includes approved additions", "plan"],
    ["excused", "Excused", fmtMinutes(c.e), "Removed from the goal", "shield"],
    ["expected", "Expected", fmtMinutes(c.d), "After relief", "target"],
    ["done", "Verified on plan", fmtMinutes(c.cp), "Credited person-minutes", "ok", "positive"]
  ]);
  totals.classList.remove("surface");
  card.append(top, note);
  const review = graded && priorityReview(data.diagnostics?.swap, selection, by, outcome);
  if (review) card.append(review);
  card.append(totals, promiseCoverage(data.diagnostics?.promises, graded ? data.policy : null));
  if (partial) {
    const subset = el("div", "partial-result");
    subset.dataset.testid = "partial";
    subset.append(el("strong", null, "Partial score · " + (partial.score ?? TEXT.unknown)),
      el("span", null, fmtNumber(partial.scored) + " team-shifts included · " + fmtNumber(partial.missing) +
        " unscored. This subset cannot supply the full grade."));
    card.append(disclosure("Review the partial result", [subset]));
  }
  const items = el("dl", "components");
  const fields = [
    ["b0", "Frozen goal B0"], ["b", "Planned B"], ["e", "Excused E"], ["d", "Expected D"],
    ["cp", "Done on plan Cp"], ["u", "Off-plan U"], ["uc", "Credited extra Uc"], ["o", "Sequence charge O"],
    ["attainment_a", "Attainment A"], ["adherence_h", "Adherence H"],
    ["base", "Base"], ["final", "Final"]
  ];
  for (const [key, name] of fields) {
    const pair = el("div");
    const value = c[key];
    const number = ["base", "final", "adherence_h", "attainment_a"].includes(key) ?
      fmtRational(value, ["base", "final"].includes(key) ? 2 : 4) : fmtMinutes(value);
    const amount = el("dd", null, number);
    amount.dataset.metric = key;
    if (value && typeof value === "object") amount.title = value.num + "/" + value.den;
    pair.append(el("dt", null, name), amount);
    items.append(pair);
  }
  const trace = el("p", "period-note", "Each shift keeps its frozen goals and approved changes. FOCUS applies one formula to the combined minutes. Credited extra work can raise output, but only planned work raises adherence. Priority tiers and delivery costs do not multiply these minutes. Values are rounded for display.");
  if (data.policy?.charge_basis === "B") {
    trace.append(" Verified blockers reduce expected work. The sequence deduction uses planned minutes before relief so an excuse cannot raise the deduction.");
  }
  card.append(disclosure("Grading inputs and calculation", [trace, items]), attribution(data));
  return card;
}

function jobNavigation(selection, by, outcome, page, groups, outside) {
  const nav = el("nav", "period-job-pages");
  nav.setAttribute("aria-label", "Job pages");
  function add(title, target) {
    const params = new URLSearchParams(selection);
    params.set("by", by);
    params.set("outcome", outcome);
    if (target > 1) params.set("job_page", target);
    const anchor = el("a", "result-link", title);
    anchor.href = "#rollups?" + params;
    nav.append(anchor);
  }
  if (outside) {
    nav.append(el("span", null, "This job page is outside the available results."));
    add("First jobs", 1);
    return nav;
  }
  const pages = groups == null ? null : Math.ceil(groups / jobPageSize);
  if (page > 1) add("Previous jobs", page - 1);
  nav.append(el("strong", null, "Page " + fmtNumber(page) + " of " + fmtNumber(pages)));
  if (pages != null && page < pages && page < maxJobPage) add("Next jobs", page + 1);
  nav.append(el("span", "subtle", "Sorting applies to this page only."));
  return nav;
}

function jobRows(report, selection, by, outcome, page) {
  const {jobs, totals} = report;
  // With incomplete coverage the observed count can page the available
  // records, but must never replace unknown minutes or supply a full grade.
  const groups = totals.groups ?? totals.observed?.groups;
  const offset = ((page ?? 1) - 1) * jobPageSize;
  const outside = page == null || (page > 1 && (!jobs.length || (groups != null && offset >= groups)));
  const paged = groups > jobPageSize || page > 1 || outside;
  const count = paged && jobs.length && !outside ?
    fmtNumber(offset + 1) + "–" + fmtNumber(offset + jobs.length) : fmtNumber(jobs.length);
  const qualifier = paged && totals.groups == null ? " observed" : "";
  const {card, top} = panel("Jobs behind the result",
    outside ? "Standard person-minutes" :
      "Standard person-minutes · " + count + " of " + fmtNumber(paged ? groups : totals.groups) +
      qualifier + " matching job and aircraft combinations");
  const pick = el("select");
  pick.setAttribute("aria-label", "Job outcome");
  for (const value of outcomes) {
    const text = value === "unexplained_must" ? "Unexplained MUST misses" : label(value);
    pick.add(new Option(value === "all" ? "All outcomes" : text, value));
  }
  pick.value = outcome;
  pick.addEventListener("change", () => {
    const next = new URLSearchParams(selection);
    next.set("by", by);
    next.set("outcome", pick.value);
    location.hash = "rollups?" + next;
  });
  top.append(pick);
  const scope = outcome === "all" ? "All jobs" : "Matching jobs only";
  const observed = el("p", "period-note", scope + " · Missed ");
  const missed = el("strong", null, fmtMinutes(totals.missed));
  missed.dataset.metric = "missed";
  const open = el("strong", null, fmtMinutes(totals.open));
  open.dataset.metric = "open";
  observed.append(missed, " · Open ", open, " · Missed minutes exclude excused work. A job can have several causes.");
  card.append(observed);
  if (paged) card.append(jobNavigation(selection, by, outcome, page, groups, outside));
  if (outside) return card;
  if (!jobs.length) {
    card.append(el("p", "no-data", totals.groups == null ?
      "Job coverage is incomplete." : "No job records match this selection."));
    return card;
  }
  card.append(table("performance-jobs", "Job outcomes in standard person-minutes", [
    ["job", "Job"], ["line", "Line"], ["planned", "Planned"], ["done", "Done"],
    ["missed", "Missed"], ["excused", "Excused"], ["open", "Open"],
    ["extra", "Unplanned"], ["noPlan", "No plan"], ["oos", "Out of sequence"], ["causes", "Recorded causes"]
  ], jobs, item => {
    const job = el("div", "job");
    job.append(el("strong", null, item.soi));
    if (item.description) job.append(el("span", "subtle", item.description));
    const causes = el("div", "outcome");
    for (const [code, count] of Object.entries(item.causes || {})) {
      const reason = el("span", null, label(code) + " × " + count);
      reason.dataset.reason = code;
      reason.title = code;
      causes.append(reason);
    }
    return {
      job, line: item.line, planned: fmtMinutes(item.planned_minutes), done: fmtMinutes(item.done),
      missed: fmtMinutes(item.missed), excused: fmtMinutes(item.excused), open: fmtMinutes(item.open),
      extra: fmtMinutes(item.unplanned), noPlan: fmtMinutes(item.no_plan), oos: fmtMinutes(item.out_of_sequence),
      causes: causes.hasChildNodes() ? causes : "—"
    };
  }));
  return card;
}

function stale(api) {
  const card = stateCard("stale", [{
    code: "CURSOR_STALE", message: "The performance records changed while this view was loading.",
    next_action: "Refresh to read the same revision for the result and the job list."
  }]);
  card.append(button("Refresh", "refresh", api.refresh));
  return card;
}

function loadJobs(host, api, summary, path, selection, by, outcome, page, first) {
  const pending = panel("Jobs behind the result", "Loading job outcomes for this period…").card;
  pending.setAttribute("role", "status");
  host.append(pending);

  function changed() {
    // Invalidate the grade too when the server reports a revision change.
    // Keep the filters so the user can refresh or choose a different period.
    host.dataset.state = host.dataset.jobState = "stale";
    delete host.dataset.revisionStamp;
    host.replaceChildren(host.querySelector(".view-head"), host.querySelector("form"), stale(api));
  }

  async function request(initial) {
    host.dataset.jobState = "loading";
    try {
      const response = initial ? await initial : {report: await api.get(path)};
      if (response.error) throw response.error;
      const report = response.report;
      if (api.signal.aborted) return;
      if (report.status === "blocked") {
        host.dataset.state = host.dataset.jobState = "blocked";
        delete host.dataset.revisionStamp;
        host.replaceChildren(host.querySelector("h1"), stateCard("blocked", report.reasons));
        return;
      }
      if (report.status === "empty" || (report.status === "unknown" && !report.data.revision_stamp)) {
        host.dataset.jobState = report.status;
        pending.replaceWith(stateCard(report.status, report.reasons));
        return;
      }
      if (report.status === "stale" || summary.data.revision_stamp !== report.data.revision_stamp ||
          summary.data.team_shifts !== report.data.team_shifts || summary.policy_id !== report.policy_id ||
          (summary.status === "ready" && report.data.totals?.missing_evaluations)) {
        changed();
        return;
      }
      const jobs = jobRows(report.data, selection, by, outcome, page);
      if (report.status !== "ready" || report.reasons?.length) {
        pending.before(stateCard(report.status, report.reasons));
      }
      pending.replaceWith(jobs);
      host.dataset.jobState = report.status;
    } catch (error) {
      if (api.signal.aborted) return;
      if (error.code === "CURSOR_STALE") {
        changed();
        return;
      }
      host.dataset.jobState = "error";
      const card = failure(error);
      if ([401, 403].includes(error.status)) {
        host.dataset.state = "error";
        delete host.dataset.revisionStamp;
        host.replaceChildren(host.querySelector("h1"), card);
        return;
      }
      card.prepend(el("h2", null, "Job outcomes unavailable"));
      card.append(button("Retry jobs", "refresh", () => {
        card.replaceWith(pending);
        void request();
      }));
      pending.replaceWith(card);
    }
  }
  void request(first);
}

export async function render(host, params, api) {
  const context = api.context;
  const singleShift = host.dataset.view === "performance";
  const title = singleShift ? "Shift Performance" : "Performance over time";
  const selection = filters(params, context, singleShift);
  const by = params.get("by") || (singleShift ? "shift" : "day");
  const outcome = params.get("outcome") || "all";
  const summaryParams = new URLSearchParams(selection);
  summaryParams.set("by", by);
  const jobsParams = new URLSearchParams(selection);
  jobsParams.set("group", "job_aircraft");
  jobsParams.set("outcome", outcome);
  // Keep page state out of the rollup and every scope or filter change.
  // A malformed bookmark offers a link to the first page.
  const requested = params.get("job_page") ?? "1";
  const page = /^[1-9]\d{0,6}$/.test(requested) && Number(requested) <= maxJobPage ? Number(requested) : null;
  if (page > 1) jobsParams.set("job_page", page);
  const form = data => periodForm(context, selection, data, by, outcome);
  const path = "performance/jobs?" + jobsParams;
  const details = new AbortController();
  let summary, first;
  try {
    // Start both scoped reads together. Hold details until the summary passes
    // access and revision checks. A fast failure must be handled even if
    // the summary arrives later or the user has already changed views.
    const grade = api.get("performance/rollup?" + summaryParams);
    first = api.get(path, details.signal).then(report => ({report}), error => ({error}));
    summary = await grade;
  } catch (error) {
    if (api.signal.aborted) return;
    details.abort();
    host.append(el("h1", null, title), form({}), failure(error));
    return;
  }
  if (api.signal.aborted) return;
  if (summary.status === "blocked") {
    details.abort();
    present(host, title, summary);
    return;
  }
  if (summary.status === "empty" || (summary.status !== "ready" && !summary.data.revision_stamp)) {
    details.abort();
    present(host, title, summary);
    host.insertBefore(form({}), host.children[1] || null);
    return;
  }
  const data = summary.data;
  if (!data.revision_stamp || !data.official) {
    details.abort();
    host.dataset.state = "stale";
    host.append(el("h1", null, title), form({}), stale(api));
    return;
  }
  host.dataset.revisionStamp = data.revision_stamp;
  const visible = present(host, title, summary, badge(data.level));
  host.insertBefore(form(data), host.children[1] || null);
  if (!visible) return details.abort();
  if (data.team_shifts === 0) {
    details.abort();
    host.append(stateCard("empty", [{message: "No evaluated team-shifts for " + days(data.period) +
      ". Shifts still open for credit remain pending."}]));
    return;
  }
  host.append(resultCard(data, selection, summary.status === "ready", by, outcome));
  const comparisons = [];
  if (data.level === "business_unit" && data.children?.length) {
    const owners = panel("Superintendents", "Based on ownership at the time of each shift");
    owners.card.append(compareRows(data.children, "performance-groups", "Superintendent", row =>
      link(selection, by, outcome, row)));
    comparisons.push(owners.card);
  }
  if (data.spread) {
    const spread = data.spread;
    const grades = Object.entries(spread.grades).map(([grade, n]) => grade + " × " + n);
    const {card} = panel("Team comparison", [
      fmtNumber(spread.at_or_above_target) + " at or above target",
      "Low " + (spread.lowest ?? TEXT.unknown), "High " + (spread.highest ?? TEXT.unknown),
      "Range " + (spread.range ?? TEXT.unknown), ...grades
    ].join(" · "));
    if (spread.teams.length) {
      card.append(table("performance-teams", "Team results", [
        ["name", "Team"], ["planned", "Planned"], ["done", "Done"], ["excused", "Excused"],
        ["score", "Score"], ["status", "Status"]
      ], spread.teams, team => ({
        name: link(selection, by, outcome, {level: "team", node: team.team}),
        planned: fmtMinutes(team.components.b), done: fmtMinutes(team.components.cp),
        excused: fmtMinutes(team.components.e), score: scoreBar(team.score), status: badge(team.status)
      })));
    }
    comparisons.push(card);
  }
  if (data.series?.length) {
    const split = panel("Breakdown", label(by) + " · Production dates");
    split.card.append(compareRows(data.series, "performance-series", "Period", row =>
      [days(row.period), row.shift && "Shift " + row.shift].filter(Boolean).join(" · ")));
    comparisons.push(split.card);
  }
  if (comparisons.length) {
    const group = disclosure(data.spread ? "Compare teams and periods" : "Compare periods", comparisons);
    group.classList.add("surface", "period-comparisons");
    host.append(group);
  }
  loadJobs(host, api, summary, path, selection, by, outcome, page, first);
}
