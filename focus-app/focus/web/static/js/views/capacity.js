import {barChart} from "../charts.js?v=1";
import {el, fmtNumber, label, present} from "./common.js?v=1";
import {panel, selection} from "./widgets.js?v=1";
import {filters, grid, minutes, pair, percent, pickers, poolName} from "./planning.js?v=1";
import {budgetInput, canPlan, submission} from "./scenario.js?v=1";

function whatIf(api, result) {
  const box = panel("What if we add one person?", "Run a virtual staffing scenario. The published roster and the issued plan stay unchanged.");
  const source = result.source_run_id;
  const pools = result.data.pools?.filter(p => p.team && (p.date || result.data.date) && p.shift);
  if (!canPlan(api.context) || !source || !pools?.length) {
    const note = canPlan(api.context) ? "Select a date with published staffing." :
      "Creating a scenario needs the scenario planner or manager grant.";
    box.card.append(el("p", "no-data subtle", note));
    return box.card;
  }
  const form = el("form", "plan-form");
  const picker = selection("Team and shift", pools.map((p, i) => [
    String(i), p.team + " · Shift " + p.shift
  ]), "0", () => {});
  const budget = budgetInput();
  const command = submission(api, source, () => {
    const pool = pools[picker.querySelector("select").value];
    return [{type: "virtual_staffing", team: pool.team, shift: pool.shift, date: pool.date || result.data.date, add: 1}];
  }, budget, true);
  command.area.prepend(picker, budget);
  form.addEventListener("submit", e => { e.preventDefault(); command.submit.click(); });
  form.append(command.area, command.status);
  box.card.append(form);
  return box.card;
}

export async function render(host, params, api) {
  const query = filters(params, ["date", "purpose"]);
  const result = await api.get("capacity?" + query);
  if (!present(host, "Capacity", result, pickers("capacity", query, result))) return;
  const {pools, unscheduled_reason_codes: counts} = result.data;
  const staffing = panel("Staffing pools",
    "Activation counts people against the shift cap. Utilization measures duty time against available person-minutes.");
  staffing.card.append(grid("capacity", "Capacity by team and shift", [
    ["job", "Team / shift"], ["activated", "Activated / cap"], ["usage", "Utilization"],
    ["duty", "Duty"], ["available", "Available"], ["ot", "Overtime"], ["unknown", "Unknown attendance"]
  ], pools, (p, tr) => ({
    job: poolName(p, tr), activated: pair(p.activated, p.cap), usage: percent(p.utilization),
    duty: minutes(p.planned_duty_minutes), available: minutes(p.available_minutes),
    ot: minutes(p.ot_minutes), unknown: fmtNumber(p.unknown_attendance)
  }), "No team shifts for this date."));
  const blocks = panel("Weighted bottlenecks", "Reasons weighted by the number of unscheduled jobs across the selected plan.");
  const reasons = Object.entries(counts || {}).sort((a, b) => b[1] - a[1]);
  if (reasons.length) {
    blocks.card.append(barChart({
      title: "Unscheduled jobs by reason", xLabel: "Reason", yLabel: "Jobs",
      labels: reasons.map(([code]) => label(code)),
      series: [{label: "Unscheduled jobs", values: reasons.map(([, n]) => n)}],
      format: n => Number.isInteger(n) ? fmtNumber(n) : String(n),
      summary: "The most frequent recorded reason is " + label(reasons[0][0]) +
        " (" + fmtNumber(reasons[0][1]) + " jobs)."
    }));
  } else blocks.card.append(el("p", "no-data subtle", counts ? "No unscheduled jobs recorded." : "Unscheduled job counts are unknown."));
  host.append(whatIf(api, result), staffing.card, blocks.card);
}
