import {lineChart} from "../charts.js?v=1";
import {
  badge, el, fmtMoneyOrUnknown, fmtNumber, fmtRational, fmtUtcAsSite, label, present, TEXT, time
} from "./common.js?v=1";
import {metrics, panel, table} from "./widgets.js?v=1";
import {
  aircraftLink, comparePlan, empty, factList, gapsPanel, issues, link, optional, projectionScope,
  sectionState, supplement, yesNo
} from "./fleet-widgets.js?v=1";

function aircraftRow(aircraft, tr, economicsVisible) {
  tr.dataset.line = aircraft.line;
  const model = el("div", "aircraft");
  model.append(el("strong", null, aircraft.model ?? TEXT.unknown), el("span", "subtle", aircraft.customer ?? TEXT.unknown));
  const forecast = el("div", "outcome");
  forecast.append(badge(aircraft.finish_state), time(aircraft.finish_utc));
  const amount = el("div", "outcome");
  amount.append(el("strong", null, economicsVisible ? fmtMoneyOrUnknown(aircraft.controllable_cost_cents) : "Withheld"));
  if (aircraft.cost_reason) amount.append(el("span", "subtle", label(aircraft.cost_reason)));
  return {
    line: aircraftLink(aircraft.line), model, jobs: fmtNumber(aircraft.open_jobs), forecast,
    due: time(aircraft.due_utc), late: fmtNumber(aircraft.minutes_late),
    state: badge(aircraft.cost_state), amount, criticality: badge(aircraft.criticality_state)
  };
}

function forecastPanel(result) {
  const forecast = result.data.plans?.FORECAST;
  const {card, top} = panel("Is the objective working?", forecast?.message);
  top.append(link("Objective & Readiness", "objective"));
  if (!sectionState(card, result)) return card;
  if (!forecast) {
    card.append(empty("No matching forecast report."));
    return card;
  }
  card.append(factList([
    [null, "Forecast cost steering", badge(forecast.cost_steering)],
    ["cost_known", "Costs known", fmtNumber(forecast.cost_known)],
    ["unplanned_open_jobs", "Unplanned work", fmtNumber(forecast.unplanned_open_jobs)]
  ]), issues(forecast));
  return card;
}

// The rollup resolves the production day, including overnight shifts. The
// workspace's default plan date can be a different day.
function productionDay(result) {
  const period = result.data?.period;
  if (!["ready", "unknown"].includes(result.status) || result.data?.level !== "business_unit" ||
      period?.kind !== "day" || period.start !== period.end) return null;
  const date = period.start;
  if (typeof date !== "string" || !/^\d{4}-\d{2}-\d{2}$/.test(date)) return null;
  const utc = Date.parse(date + "T00:00:00Z");
  return Number.isFinite(utc) && new Date(utc).toISOString().slice(0, 10) === date ? date : null;
}

function diagnostics(result) {
  const date = productionDay(result);
  const {card, top} = panel("Plan executability", "Business unit · Production day " + (date || TEXT.unknown));
  if (!sectionState(card, result)) return card;
  if (!date) {
    card.append(empty("The production day could not be confirmed. Refresh to check the daily results."));
    return card;
  }
  top.append(link("Performance over time", "rollups", {level: "business_unit", period: "day", date}));
  card.append(el("p", "period-note",
    "Grades compare verified work with frozen shift goals and approved changes. " +
    "Changes in delivery priority do not alter past grades."));
  const info = result.data.diagnostics;
  const d = info?.executability;
  if (!d) {
    card.append(empty("No executability diagnostics reported for this day."));
    return card;
  }
  const flags = info.swap?.flags;
  card.append(factList([
    ["adherence_pooled", "Pooled adherence", d.adherence_pooled?.display],
    ["unexcused_shortfall_share", "Unexcused shortfall share", d.unexcused_shortfall_share?.display],
    ["excused_share", "Excused share", d.excused_share?.display],
    ["plan_quality_alarm", "Plan quality alarm", yesNo(d.plan_quality_alarm)],
    [null, "Swap watch", flags ? flags.join(", ") || "No flags" : TEXT.unknown]
  ]));
  const shares = [
    ["cause", "Excused share by cause", d.excused_share_by_cause],
    ["causing_team", "Excused share by causing team", d.excused_share_by_causing_team]
  ];
  for (const [key, name, map] of shares) {
    card.append(el("h3", "fleet-subhead", name));
    const values = Object.entries(map || {});
    card.append(values.length ? factList(values.map(([k, v]) => [
      "excused_share_by_" + key + "." + k, k, v?.display
    ])) : empty(map ? "No shares reported." : "Breakdown unavailable."));
  }
  return card;
}

function capacityPanel(result) {
  const {card, top} = panel("Capacity summary", result.data.date);
  top.append(link("Capacity", "capacity"));
  if (!sectionState(card, result)) return card;
  const pools = result.data.pools;
  card.append(pools?.length ? table("capacity-summary", "Executable pool capacity", [
    ["team", "Team"], ["shift", "Shift"], ["activated", "Activated"], ["cap", "Cap"],
    ["utilization", "Duty / available"], ["ot", "OT min"], ["unknown", "Unknown attendance"]
  ], pools, r => ({
    team: r.team, shift: r.shift, activated: fmtNumber(r.activated), cap: fmtNumber(r.cap),
    utilization: fmtRational(r.utilization, 3), ot: fmtNumber(r.ot_minutes), unknown: fmtNumber(r.unknown_attendance)
  })) : empty("No pool data returned."));
  return card;
}

function burndown(data) {
  const {card} = panel("Burndown", "Jobs remaining at the end of each production day.");
  const rows = data.burndown;
  const chart = el("div", "fleet-chart");
  if (rows?.length) chart.append(lineChart({
    title: "Remaining work", labels: rows.map(r => r.day),
    series: [{label: "Remaining jobs", values: rows.map(r => r.remaining)}],
    xLabel: "Day", yLabel: "Jobs remaining"
  }));
  else chart.append(el("p", "subtle", "No projected releases returned."));
  card.append(chart, factList([
    ["jobs_without_release", "Jobs without a projected finish", fmtNumber(data.jobs_without_release)]
  ]));
  return card;
}

export async function render(host, params, api) {
  const broad = api.context.data.scope?.all_teams;
  const [result, objective, gaps, capacity, rollup] = await Promise.all([
    api.get("fleet"), optional(api, "objective"), optional(api, "readiness-gaps?limit=10"),
    optional(api, "capacity"), broad ? optional(api, "performance/rollup?level=business_unit&period=day") : null
  ]);
  if (!present(host, "Fleet delivery", result, el("span", "view-kicker", "Management"))) return;
  const {aircraft, totals, cutoff, economics_visible: visible} = result.data;
  if (!aircraft) return;
  host.append(metrics([
    ["aircraft", "Aircraft", fmtNumber(totals?.aircraft), fmtNumber(totals?.jobs) + " jobs in cut", "plane"],
    ["verified_complete", "Verified complete", fmtNumber(totals?.verified_complete), "Jobs", "ok", "positive"],
    ["completion_known", "Known finishes", fmtNumber(totals?.completion_known), fmtNumber(totals?.completion_conditional) + " conditional", "plan"],
    ["completion_unknown", "Unknown finishes", fmtNumber(totals?.completion_unknown), "No confirmed forecast", "hold", "caution"]
  ]));
  const purpose = result.data.outcome_purpose || result.purpose;
  const {card, top} = panel("Fleet", [
    purpose && label(purpose) + " outcomes", cutoff && "Data cut " + fmtUtcAsSite(cutoff)
  ].filter(Boolean).join(" · "));
  top.append(visible ? link("Economics · USD", "economics") : el("span", "subtle", "Economics withheld"));
  if (aircraft.length) card.append(projectionScope(visible));
  card.append(aircraft.length ? table("fleet", "Delivery forecast by aircraft line", [
    ["line", "Line"], ["model", "Model / Customer"], ["jobs", "Open jobs"], ["forecast", "Finish"],
    ["due", "Due"], ["late", "Late min"], ["state", "Cost state"], ["amount", "Controllable cost"],
    ["criticality", "Criticality"]
  ], aircraft, (row, tr) => aircraftRow(row, tr, visible)) : empty("No aircraft returned."));
  host.append(card);
  const pair = el("div", "fleet-pair");
  pair.append(supplement(comparePlan(objective, result.plan_id), forecastPanel));
  if (rollup) pair.append(supplement(rollup, diagnostics));
  host.append(pair, burndown(result.data), supplement(gaps, r => gapsPanel(r, {compact: true})),
    supplement(comparePlan(capacity, result.plan_id), capacityPanel));
}
