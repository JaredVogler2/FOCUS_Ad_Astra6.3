import {badge, el, fmtMoneyOrUnknown, fmtNumber, label, present, TEXT, time} from "./common.js?v=1";
import {detail, metrics, panel, table} from "./widgets.js?v=1";
import {criticality, linePicker, pageFilters, pageLinks, project, why} from "./support.js?v=1";

function impact(row) {
  const summary = el("div", "job");
  summary.append(el("strong", null, fmtNumber(row.blocked_count) + " blocked"),
    el("span", "subtle", fmtNumber(row.blocked_descendants) + " blocked downstream"));
  const list = [];
  for (const affected of row.affected || []) {
    const entry = el("div", "outcome support-gate");
    entry.append(project(row.line, affected.job, affected.soi),
      el("span", "subtle", [affected.direct_gate ? "Direct gate" : "Downstream",
        affected.team, label(affected.disposition)].filter(Boolean).join(" · ")));
    if (affected.reason) entry.append(why([affected.reason]));
    list.push(entry);
  }
  if (row.details_truncated) list.push(project(row.line, null, "Open full aircraft"));
  if (list.length) summary.append(detail("Affected jobs · " + fmtNumber(row.affected_count), list));
  else if (row.affected_count == null) summary.append(el("span", "subtle", "Job impact unknown"));
  return summary;
}

function shortage(row, tr, withheld) {
  tr.dataset.record = row.record_id;
  const item = el("div", "job");
  item.append(el("strong", null, row.item || TEXT.unknown),
    el("span", "subtle", "Record " + (row.record_id ?? TEXT.unknown)),
    project(row.line, null, "Line " + row.line));
  if (row.source_reason) item.append(why([row.source_reason]));
  const dependency = el("div", "job");
  for (const [prefix, id, soi] of [["Used on", row.used_on, row.used_on_soi], ["Root", row.root_job, row.root_soi]]) {
    dependency.append(el("span", "subtle", prefix),
      id ? project(row.line, id, soi || id) : el("span", null, TEXT.unknown));
  }
  const receipt = el("div", "dispatch");
  receipt.append(badge(row.receipt_status));
  const ecd = el("span", null, "ECD · " + (row.ecd || TEXT.unknown));
  if (row.ecd) ecd.dataset.date = row.ecd;
  receipt.append(ecd);
  if (row.ecd_passed) receipt.append(el("strong", "reason-code", "ECD passed — no receipt"));
  const floor = el("div", "outcome");
  floor.append(time(row.forecast_floor_utc, false, true), badge(row.release_status));
  const outcome = criticality(row);
  outcome.append(el("span", "subtle", "Aircraft due"), time(row.due_utc),
    el("strong", null, withheld ? "Withheld" : fmtMoneyOrUnknown(row.aircraft_controllable_cents)),
    el("span", "subtle", "Aircraft cost · " + label(row.cost_state)));
  return {item, receipt, impact: impact(row), flow: dependency, floor, outcome};
}

export async function render(host, params, api) {
  const filters = pageFilters(params);
  const result = await api.get("shortages?" + filters);
  if (!present(host, "Supply Chain", result, linePicker("supply", params, api))) return;
  const data = result.data;
  if (!data?.shortages) return;
  const withheld = result.reasons?.some(r => r.code === "ECONOMICS_RESTRICTED") ||
    !api.context.data.identity.grants.some(g => ["manager", "scenario_planner"].includes(g));
  const status = Object.entries(data.by_status || {}).map(([key, value]) =>
    [key, label(key), fmtNumber(value), "Source status", "box"]);
  host.append(metrics([["total", "Shortages", fmtNumber(data.total), "Selected aircraft", "rows"], ...status]));
  const {card} = panel("Part priorities",
    "Open items first, ordered by aircraft criticality and due date. Aircraft cost is the controllable exposure for the whole line. Savings from a part are unknown.");
  if (data.scope_limited) card.append(el("p", "no-data", "Job links and counts cover your team scope."));
  if (data.shortages.length) card.append(table("shortages", "Part shortages in published priority order", [
    ["item", "Part / aircraft"], ["receipt", "Receipt / ECD"], ["impact", "Flow impact"],
    ["flow", "Job links"], ["floor", "Forecast floor / release"], ["outcome", "Criticality / cost"]
  ], data.shortages, (row, tr) => shortage(row, tr, withheld)));
  else card.append(el("p", "no-data", "No shortage records on this page."));
  card.append(pageLinks("supply", filters, result));
  host.append(card);
}
