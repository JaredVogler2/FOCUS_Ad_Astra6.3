import {el, fmtMinutes, fmtRational, label, present, time, TEXT} from "./common.js?v=1";
import {metrics, selection} from "./widgets.js?v=1";
import {records} from "./records.js?v=1";

const layers = ["OBSERVED", "PLANNED", "FORECAST", "UNKNOWN"];
export async function render(host, params, api) {
  const query = new URLSearchParams();
  const controls = el("div", "pickers");
  const choices = api.context.data.choices;
  for (const [key, values] of [["line", choices.lines], ["team", choices.teams],
    ["date", choices.obligation_dates], ["shift", [1, 2, 3]]]) {
    const current = params.get(key);
    if (current) query.set(key, current);
    const select = selection(label(key), [...(current ? [["", "All"]] : []), ...(values || []).map(v => [v, v])],
      current, value => {
        if (value) query.set(key, value); else query.delete(key);
        location.hash = "twin?" + query;
      }, "All");
    controls.append(select);
  }
  const result = await api.get("twin?" + query);
  const d = result.data;
  if (d?.reconciliation?.ok === false || (d?.cells && d.reconciliation?.ok !== true)) {
    present(host, "Digital Twin", {...result, status: "unknown", reasons: result.reasons?.length ? result.reasons :
      [{code: "TWIN_NOT_RECONCILED", message: "Twin counts disagree.", next_action: "Review reconciliation."}]}, controls);
    return;
  }
  if (!present(host, "Digital Twin", result, controls) || !d?.reconciliation?.ok) return;
  const stamp = el("p", "subtle", "Reconciled · ");
  stamp.append(time(d.built_at, false, true));
  host.append(stamp, metrics(layers.map(layer => [layer, label(layer), d.totals?.[layer]?.jobs, "Jobs", "box"])));
  for (const layer of layers) {
    const totals = d.totals?.[layer];
    records(host, "layer-" + layer, layer, "Person time · " + fmtMinutes(totals?.person_minutes) +
      " · Duty time · " + fmtMinutes(totals?.duty_minutes), d.cells?.filter(c => c.layer === layer),
    [["line", "Line"], ["team", "Team"], ["shift", "Shift"], ["jobs", "Jobs"], ["minutes", "Person time"], ["duty", "Duty time"]],
    c => ({line: c.line, team: c.team, shift: c.shift_id, jobs: c.jobs, minutes: fmtMinutes(c.person_minutes), duty: fmtMinutes(c.duty_minutes)}));
  }
  records(host, "reconciliation", "Reconciliation checks", "All layers remain separate.", d.reconciliation.checks,
    [["check", "Check"], ["result", "Result"]], r => ({check: r.code || r.name, result: r.ok == null ? null : r.ok ? "Passed" : "Failed"}));
  records(host, "twin-inventory", "Inventory by line", "Work reported separately by evidence layer.",
    d.inventory_by_line, [["line", "Line"], ["layer", "Layer"], ["jobs", "Jobs"], ["labor", "Person time"]],
    r => ({line: r.line, layer: r.layer, jobs: r.jobs, labor: fmtMinutes(r.person_minutes)}));
  const amount = value => value && typeof value === "object" ? fmtRational(value, 2) : value ?? TEXT.unknown;
  const frozen = d.frozen_recognition;
  records(host, "twin-recognition", "Recognition · FROZEN AT PUBLICATION",
    "Base " + amount(frozen?.total?.base) + " · Bonus " + amount(frozen?.total?.bonus), frozen?.by_cell,
    [["line", "Line"], ["team", "Team"], ["shift", "Shift"], ["base", "Base"], ["bonus", "Bonus"], ["basis", "Date basis"]],
    r => ({line: r.line, team: r.team, shift: r.shift_id, base: amount(r.base), bonus: amount(r.bonus),
      basis: r.bases?.map(label).join(", ")}));
  records(host, "behind-station", "Behind-station value", "Display date · " +
    (d.behind_station?.display_date ?? TEXT.unknown) + " · Frozen awards remain unchanged.", d.behind_station?.rows,
    [["line", "Line"], ["station", "Station"], ["basis", "Date basis"], ["date", "Gate date"],
      ["grace", "Grace days"], ["effective", "Effective gate"], ["age", "Age in days"], ["factor", "Factor"]],
    r => ({line: r.line, station: r.station, basis: label(r.basis), date: r.gate_date, grace: r.grace_days,
      effective: r.effective_gate_date, age: r.age_days, factor: amount(r.factor)}));
}
