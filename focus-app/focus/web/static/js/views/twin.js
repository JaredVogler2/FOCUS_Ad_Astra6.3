import {badge, el, fmtMinutes, fmtNumber, fmtRational, label, present, time, TEXT} from "./common.js?v=1";
import {metrics, panel, selection} from "./widgets.js?v=1";
import {records, reference} from "./records.js?v=1";

const layers = ["OBSERVED", "PLANNED", "FORECAST", "UNKNOWN"];
const descriptions = {
  OBSERVED: "Verified work and evaluation evidence",
  PLANNED: "Accepted executable work",
  FORECAST: "Conditional forecast · Includes virtual support",
  UNKNOWN: "Unresolved work · No completion inferred"
};
const amount = value => value && typeof value === "object" ? fmtRational(value, 2) : value ?? TEXT.unknown;

function controls(params, choices) {
  const query = new URLSearchParams();
  const filters = el("div", "pickers");
  if (params.has("twin_key")) query.set("twin_key", params.get("twin_key"));
  const apply = (key, value) => {
    if (value) query.set(key, value); else query.delete(key);
    location.hash = "twin?" + query;
  };
  for (const [key, values] of [["line", choices.lines], ["team", choices.teams], ["shift", [1, 2, 3]]]) {
    const current = params.get(key);
    const options = new Set((values || []).map(String));
    if (current) {
      query.set(key, current);
      options.add(current);
    }
    const select = selection(label(key), [...(current ? [["", "All"]] : []), ...Array.from(options, v => [v, v])],
      current, value => apply(key, value), "All");
    filters.append(select);
  }
  const day = el("label", "filter");
  const input = el("input");
  input.type = "date";
  input.value = params.get("date") || "";
  if (input.value) query.set("date", input.value);
  input.addEventListener("change", () => apply("date", input.value));
  day.append(el("span", null, "Shift date"), input);
  filters.append(day);
  return {filters, query};
}

function revision(data, query, status) {
  const pinned = query.has("twin_key");
  const {card, top} = panel("Revision and cutoffs", status !== "ready" ?
    "Reconciled measurements from this build only. Current evidence is incomplete." :
    pinned ? "Retained build · Filters stay on this revision." : "Latest reconciled build for this publication");
  const next = new URLSearchParams(query);
  if (pinned) next.delete("twin_key");
  else if (data.twin_key) next.set("twin_key", data.twin_key);
  const open = el("a", "support-link", pinned ? "Return to latest" : "Pin this revision");
  open.href = "#twin?" + next;
  if (data.twin_key) top.append(open);
  const row = el("div", "twin-revision");
  row.append(badge(status === "ready" ? "VERIFIED" : status));
  const built = el("span", null, "Built ");
  built.append(time(data.built_at, false, true));
  const cutoff = el("span", null, "Source cutoff ");
  cutoff.append(time(data.cutoff_utc, false, true));
  row.append(built, cutoff);
  for (const [title,key] of [["Build", "twin_key"], ["Evaluation set", "evaluation_set_sha"], ["Forecast", "forecast_plan_id"]]) {
    if (!data[key]) continue;
    const item = el("span", "twin-id", title + " ");
    item.append(reference(data[key]));
    row.append(item);
  }
  card.append(row);
  return card;
}

function overview(data) {
  const observed = data.totals?.OBSERVED;
  const forecast = data.totals?.FORECAST;
  const frozen = data.frozen_recognition?.total;
  const row = metrics([
    ["earned", "Observed earned", fmtMinutes(observed?.cp), "Cp against goal B · " + fmtMinutes(observed?.b), "ok"],
    ["planned", "Planned standard", fmtMinutes(data.totals?.PLANNED?.person_minutes), "Executable · Person time", "plan"],
    ["forecast", "Forecast standard", fmtMinutes(forecast?.person_minutes),
      "Conditional · Virtual duty " + fmtMinutes(forecast?.virtual_duty_minutes), "forecast"],
    ["frozen", "Frozen recognition", amount(frozen?.base), "Base · Bonus " + amount(frozen?.bonus), "award"],
    ["unknown", "Unknown jobs", fmtNumber(data.totals?.UNKNOWN?.jobs), "Unresolved in this scope", "hold", "caution"]
  ]);
  row.classList.add("twin-metrics");
  return row;
}

function layerCard(host, data, layer) {
  const totals = data.totals?.[layer];
  const title = label(layer);
  const fields = [["line", "Line"], ["team", "Team"], ["shift", "Shift"], ["jobs", "Jobs"], ["minutes", "Person time"]];
  if (layer === "PLANNED" || layer === "FORECAST") {
    fields.push(["duty", "Duty time"], ["ot", "Overtime"]);
    if (layer === "FORECAST") fields.push(["virtual", "Virtual duty"]);
  }
  records(host, "layer-" + layer, title, descriptions[layer] + " · " + fmtNumber(totals?.jobs) +
    " jobs · " + fmtMinutes(totals?.person_minutes), data.cells?.filter(c => c.layer === layer),
    fields, c => ({
      line: c.line, team: c.team, shift: c.shift_id, jobs: c.jobs, minutes: fmtMinutes(c.person_minutes),
      duty: fmtMinutes(c.duty_minutes), ot: fmtMinutes(c.ot_minutes), virtual: fmtMinutes(c.virtual_duty_minutes)
    }));
}

export async function render(host, params, api) {
  const {filters, query} = controls(params, api.context.data.choices);
  const result = await api.get("twin?" + query);
  const d = result.data;
  const checks = d.reconciliation?.checks;
  const failed = checks?.filter(item => item.ok !== true) || [];
  const reconciled = d.reconciliation?.ok === true && checks?.length > 0 && !failed.length;
  if ((d.reconciliation || d.cells || result.status === "ready") && !reconciled) {
    const fallback = failed.length ? failed.map(item => ({code: "TWIN_RECONCILIATION_FAILED",
      message: "Twin reconciliation failed for " + item.code + ".", next_action: "Review the named check."})) :
      [{code: "TWIN_RECONCILIATION_FAILED", message: "Twin checks are incomplete or disagree.", next_action: "Review reconciliation."}];
    present(host, "Digital Twin", {...result, status: "unknown", reasons: result.reasons?.length ? result.reasons : fallback}, filters);
    return;
  }
  if (!present(host, "Digital Twin", result, filters) || !reconciled) return;
  host.append(overview(d), revision(d, query, result.status));
  for (const layer of layers) layerCard(host, d, layer);
  records(host, "twin-attendance", "Unconfirmed attendance",
    "Roster assumptions remain distinct from verified attendance.", d.unknown?.attendance,
    [["team", "Team"], ["shift", "Shift"], ["count", "People"]], row => ({...row, shift: row.shift_id}));
  records(host, "twin-inventory", "Inventory by line", "Work reported separately by evidence layer.",
    d.inventory_by_line, [["line", "Line"], ["layer", "Layer"], ["jobs", "Jobs"], ["labor", "Person time"], ["states", "Census"]],
    r => ({line: r.line, layer: label(r.layer), jobs: r.jobs, labor: fmtMinutes(r.person_minutes),
      states: Object.entries(r.states || {}).map(([key,n]) => label(key) + " " + fmtNumber(n)).join(" · ") || TEXT.unknown}));
  const frozen = d.frozen_recognition;
  records(host, "twin-recognition", "Recognition · FROZEN AT PUBLICATION",
    "Base " + amount(frozen?.total?.base) + " · Bonus " + amount(frozen?.total?.bonus), frozen?.by_cell,
    [["line", "Line"], ["team", "Team"], ["shift", "Shift"], ["base", "Base"], ["bonus", "Bonus"], ["basis", "Date basis"]],
    r => ({line: r.line, team: r.team, shift: r.shift_id, base: amount(r.base), bonus: amount(r.bonus),
      basis: r.bases?.map(label).join(", ")}));
  records(host, "behind-station", "Behind-station value", "Display date · " +
    (d.behind_station?.display_date ?? TEXT.unknown) + " · Display only. Frozen awards remain unchanged.", d.behind_station?.rows,
    [["line", "Line"], ["station", "Station"], ["basis", "Date basis"], ["date", "Gate date"],
      ["grace", "Grace days"], ["effective", "Effective gate"], ["age", "Age in days"], ["factor", "Factor"]],
    r => ({line: r.line, station: r.station, basis: label(r.basis), date: r.gate_date, grace: r.grace_days,
      effective: r.effective_gate_date, age: r.age_days, factor: amount(r.factor)}));
  records(host, "reconciliation", "Reconciliation checks", "All layers remain separate.", d.reconciliation.checks,
    [["check", "Check"], ["result", "Result"]], r => ({check: r.code || r.name, result: r.ok == null ? null : r.ok ? "Passed" : "Failed"}));
}
