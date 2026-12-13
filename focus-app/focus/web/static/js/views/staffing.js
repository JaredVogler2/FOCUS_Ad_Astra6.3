import {el, fmtNumber, present, stateCard} from "./common.js?v=1";
import {metrics, panel} from "./widgets.js?v=1";
import {filters, grid, pair, percent, pickers, poolName} from "./planning.js?v=1";

function virtual(count) {
  const cell = el("div", "outcome", fmtNumber(count));
  if (count > 0) cell.append(el("span", "plan-virtual", "VIRTUAL — FORECAST ONLY"));
  return cell;
}

export async function render(host, params, api) {
  const query = filters(params, ["date", "shift"]);
  const date = filters(query, ["date"]);
  const [result, capacity] = await Promise.all([
    api.get("workforce?" + query), api.get("capacity?" + date)
  ]);
  if (!present(host, "Staffing", result, pickers("staffing", query, result))) return;
  if (capacity.status !== "ready" || capacity.reasons?.length) {
    host.append(stateCard(capacity.status, capacity.reasons));
  }
  const {pools, totals} = result.data;
  if (!Array.isArray(pools)) return;
  if (totals && pools.length) host.append(metrics([
    ["n_executable", "Executable N / cap", pair(totals.n_executable, totals.cap_executable), "Roster memberships", "crew"],
    ["n_forecast", "Forecast N / cap", pair(totals.n_forecast, totals.cap_forecast),
      fmtNumber(totals.virtual_count) + " virtual · forecast only", "forecast"],
    ["unknown_attendance", "Unknown attendance", fmtNumber(totals.unknown_attendance), "Availability unresolved", "hold"],
    ["activated", "Activated / cap", pair(totals.activated, totals.cap_executable), "Executable duties", "clock"]
  ]));
  const matched = capacity.status !== "blocked" && capacity.plan_id === result.plan_id;
  const usage = new Map((matched ? capacity.data.pools || [] : []).map(p => [p.team + ":" + p.shift, p]));
  const roster = panel("Team rosters",
    "N counts admitted people in each shift. The cap limits how many can be activated. Totals count each shift separately.");
  roster.card.append(grid("staffing", "Roster and activation by team and shift", [
    ["job", "Team / shift"], ["date", "Date"], ["n_executable", "Executable N / cap"],
    ["n_forecast", "Forecast N / cap"], ["virtual", "Virtual"], ["present", "Present"],
    ["absent", "Absent"], ["leave", "Leave"], ["unknown", "Unknown"],
    ["activated", "Activated / cap"], ["utilization", "Duty utilization"]
  ], pools, (p, tr) => ({
    job: poolName(p, tr), date: p.date, n_executable: pair(p.n_executable, p.cap_executable),
    n_forecast: pair(p.n_forecast, p.cap_forecast), virtual: virtual(p.virtual_count),
    present: fmtNumber(p.present), absent: fmtNumber(p.absent), leave: fmtNumber(p.leave),
    unknown: fmtNumber(p.unknown_attendance), activated: pair(p.activated, p.cap_executable),
    utilization: percent(usage.get(p.team + ":" + p.shift)?.utilization)
  }), "No staffing pools for this selection."));
  const skills = panel("Skills required", "Each slot represents one crew position. Alternatives can satisfy the same requirement. Qualification covers the full shift.");
  const demand = pools.flatMap(pool => (pool.skill_demand || []).map(skill => ({pool, ...skill})));
  skills.card.append(grid("staffing-skills", "Crew slots and qualification by certificate", [
    ["job", "Team / shift"], ["cert", "Certificate"], ["demanded", "Slots"], ["alternative", "Alternative slots"], ["qualified", "Qualified people"]
  ], demand, (s, tr) => ({job: poolName(s.pool, tr), cert: s.cert, demanded: fmtNumber(s.demanded),
    alternative: fmtNumber(s.alternative_slots), qualified: fmtNumber(s.qualified)}),
    "No certificate demand is recorded for the selected shifts."));
  host.append(roster.card, skills.card);
}
