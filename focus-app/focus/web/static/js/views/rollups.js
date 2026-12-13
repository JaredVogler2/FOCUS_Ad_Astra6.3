// A single request pair for the selected scope and inclusive production dates.
// Both responses must refer to the same evaluation revision before display.
import {
  TEXT, badge, button, el, failure, fmtMinutes, fmtNumber, fmtRational,
  label, present, stateCard
} from "./common.js?v=1";
import {metrics, panel, table} from "./widgets.js?v=1";

const periods = [
  ["shift", "Shift"], ["day", "Day"], ["week", "Week"], ["rolling30", "Last 30 days"],
  ["month", "Month"], ["quarter", "Quarter"], ["year", "Year"], ["custom", "Custom dates"]
];
const breakdowns = ["none", "shift", "day", "week", "month", "quarter"];
const outcomes = ["all", "done", "missed", "excused", "open", "unplanned", "out_of_sequence", "no_plan"];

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
  if (shift) result.set("shift", shift);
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

function resultCard(data) {
  const summary = data.official;
  const c = summary.components;
  const partial = data.partial;
  const title = summary.status === "neutral" ? "No score — neutral (no plan or all excused)" :
    summary.status === "unknown" ? "No score — unknown" :
      label(summary.status) + " score · " + summary.score;
  const {card, top} = panel(title,
    [days(data.period), fmtNumber(data.team_shifts) + (data.team_shifts === 1 ? " team-shift" : " team-shifts"),
     fmtNumber(data.unscored) + " unscored"].join(" · "));
  top.dataset.testid = "period-result";
  if (summary.grade) top.append(el("span", "status-badge", "Grade " + summary.grade));
  if (partial) {
    const note = el("div", "partial-result");
    note.dataset.testid = "partial";
    note.append(el("strong", null, "Partial score · " + (partial.score ?? TEXT.unknown)),
      el("span", null, fmtNumber(partial.scored) + " scored team-shifts · " + fmtNumber(partial.missing) +
        " missing. Excluded from the full result."));
    card.append(note);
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
  card.append(items);
  return card;
}

function jobRows(report, selection, by, outcome) {
  const {jobs, totals} = report;
  const {card, top} = panel("Jobs behind the result",
    "Standard person-minutes · " + fmtNumber(jobs.length) + " of " + fmtNumber(totals.groups) +
    " matching job and aircraft combinations");
  const pick = el("select");
  pick.setAttribute("aria-label", "Job outcome");
  for (const value of outcomes) pick.add(new Option(value === "all" ? "All outcomes" : label(value), value));
  pick.value = outcome;
  pick.addEventListener("change", () => {
    const next = new URLSearchParams(selection);
    next.set("by", by);
    next.set("outcome", pick.value);
    location.hash = "rollups?" + next;
  });
  top.append(pick);
  if (!jobs.length) {
    card.append(el("p", "no-data", "No job records match this selection."));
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
  const form = data => periodForm(context, selection, data, by, outcome);
  let summary, report;
  try {
    [summary, report] = await Promise.all([
      api.get("performance/rollup?" + summaryParams),
      api.get("performance/jobs?" + jobsParams)
    ]);
  } catch (error) {
    if (api.signal.aborted) return;
    host.append(el("h1", null, title), form({}), failure(error));
    return;
  }
  if (summary.status === "blocked" || report.status === "blocked") {
    present(host, title, summary.status === "blocked" ? summary : report);
    return;
  }
  const missing = [summary, report].find(read => read.status === "empty" ||
    (read.status !== "ready" && !read.data.revision_stamp));
  if (missing) {
    present(host, title, missing);
    host.insertBefore(form({}), host.children[1] || null);
    return;
  }
  const data = summary.data;
  if (!data.revision_stamp || data.revision_stamp !== report.data.revision_stamp ||
      data.team_shifts !== report.data.team_shifts || report.policy_id !== summary.policy_id) {
    host.dataset.state = "stale";
    host.append(el("h1", null, title), form({}), stateCard("stale", [{
      code: "CURSOR_STALE", message: "The performance records changed while this view was loading.",
      next_action: "Refresh to read the same revision for the result and the job list."
    }]), button("Refresh", "refresh", api.refresh));
    return;
  }
  host.dataset.revisionStamp = data.revision_stamp;
  const visible = present(host, title, summary, badge(data.level));
  host.insertBefore(form(data), host.children[1] || null);
  if (!visible || !data.official) return;
  if (report.status !== "ready" || report.reasons?.length) {
    host.append(stateCard(report.status, report.reasons));
  }
  if (data.team_shifts === 0) {
    host.append(stateCard("empty", [{message: "No evaluated team-shifts for " + days(data.period) + "."}]));
    return;
  }
  const totals = report.data.totals;
  const components = data.official.components;
  host.append(metrics([
    ["planned", "Planned", fmtMinutes(components.b), "Includes approved additions", "plan"],
    ["done", "Verified on plan", fmtMinutes(components.cp), "Credited person-minutes", "ok", "positive"],
    ["excused", "Excused", fmtMinutes(components.e), "Reviewed relief", "shield"],
    ["missed", outcome === "all" ? "Missed" : "Missed in selection", fmtMinutes(totals.missed),
      outcome === "all" ? "Excludes excused work" : "Filtered jobs only", "hold", "caution"]
  ]));
  host.append(resultCard(data));
  if (data.level === "business_unit" && data.children?.length) {
    const owners = panel("Superintendents", "Based on ownership at the time of each shift");
    owners.card.append(compareRows(data.children, "performance-groups", "Superintendent", row =>
      link(selection, by, outcome, row)));
    host.append(owners.card);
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
    host.append(card);
  }
  if (data.series?.length) {
    const split = panel("Breakdown", label(by) + " · Production dates");
    split.card.append(compareRows(data.series, "performance-series", "Period", row =>
      [days(row.period), row.shift && "Shift " + row.shift].filter(Boolean).join(" · ")));
    host.append(split.card);
  }
  host.append(jobRows(report.data, selection, by, outcome));
}
