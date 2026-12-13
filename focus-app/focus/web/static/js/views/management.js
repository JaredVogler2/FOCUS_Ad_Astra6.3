import {badge, el, fmtMoneyOrUnknown, fmtNumber, fmtUtcAsSite, label, present, time} from "./common.js?v=1";
import {metrics, panel, table} from "./widgets.js?v=1";

function aircraftRow(aircraft, tr, economicsVisible) {
  tr.dataset.line = aircraft.line;
  const model = el("div", "aircraft");
  model.append(el("strong", null, aircraft.model ?? "unknown"), el("span", "subtle", aircraft.customer ?? "unknown"));
  const forecast = el("div", "outcome");
  forecast.append(badge(aircraft.finish_state));
  if (aircraft.finish_utc) forecast.append(time(aircraft.finish_utc));
  const amount = el("div", "outcome");
  if (economicsVisible) {
    amount.append(el("strong", null, fmtMoneyOrUnknown(aircraft.controllable_cost_cents)));
    const detail = aircraft.cost_reason || aircraft.cost_state;
    if (detail && detail !== "UNKNOWN") amount.append(el("span", "subtle", label(detail)));
  } else amount.textContent = "Withheld";
  return {
    line: aircraft.line, model, jobs: fmtNumber(aircraft.open_jobs), forecast,
    due: time(aircraft.due_utc), late: fmtNumber(aircraft.minutes_late),
    amount, criticality: badge(aircraft.criticality_state)
  };
}

export async function render(host, params, api) {
  const result = await api.get("fleet");
  if (!present(host, "Fleet delivery", result, el("span", "view-kicker", "Management"))) return;
  const {aircraft, totals, cutoff, economics_visible: visible} = result.data;
  if (!aircraft) return;
  host.append(metrics([
    ["aircraft", "Aircraft", fmtNumber(totals?.aircraft), "In the current cut", "plane"],
    ["verified_complete", "Verified complete", fmtNumber(totals?.verified_complete), "Of " + fmtNumber(totals?.jobs) + " jobs", "ok", "positive"],
    ["completion_known", "Known finishes", fmtNumber(totals?.completion_known), fmtNumber(totals?.completion_conditional) + " conditional", "plan"],
    ["completion_unknown", "Unknown finishes", fmtNumber(totals?.completion_unknown), "No confirmed forecast", "hold", "caution"]
  ]));
  const purpose = result.data.outcome_purpose || result.purpose;
  const {card, top} = panel("Fleet", [
    purpose && label(purpose) + " outcomes", cutoff && "Data cut " + fmtUtcAsSite(cutoff)
  ].filter(Boolean).join(" · "));
  top.append(el("span", "subtle", visible ? "Controllable cost · USD" : "Economics withheld"));
  card.append(table("fleet", "Delivery forecast by aircraft line", [
    ["line", "Line"], ["model", "Model / Customer"], ["jobs", "Open jobs"],
    ["forecast", "Finish"], ["due", "Due"], ["late", "Late min"], ["amount", "Cost"],
    ["criticality", "Criticality"]
  ], aircraft, (row, tr) => aircraftRow(row, tr, visible)));
  host.append(card);
}
