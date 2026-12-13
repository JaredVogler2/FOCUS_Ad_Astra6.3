import {stackedBars} from "../charts.js?v=1";
import {el, fmtNumber, present} from "./common.js?v=1";
import {panel} from "./widgets.js?v=1";
import {filters, grid, minutes, pickers, poolName} from "./planning.js?v=1";

function dutyBreakdown(rows) {
  return stackedBars({
    title: "Planned duty by team and shift",
    xLabel: "Team / shift", yLabel: "Person-minutes",
    summary: "The stack separates regular duty, regular travel and wait, and all overtime.",
    labels: rows.map(p => p.team + " · S" + p.shift),
    series: [
      {label: "Other regular duty", values: rows.map(p => p.regular_non_nva_minutes ?? null)},
      {label: "Regular travel + wait", values: rows.map(p => p.regular_nva_minutes ?? null)},
      {label: "Overtime", values: rows.map(p => p.ot_minutes ?? null)}
    ],
    format: minutes
  });
}

function pageLink(query, title, cursor) {
  const page = filters(query, ["date", "line", "purpose", "limit"]);
  if (cursor) page.set("cursor", cursor);
  const link = el("a", "button secondary", title);
  link.href = "#budget?" + page;
  return link;
}

export async function render(host, params, api) {
  const query = filters(params, ["date", "purpose", "line", "cursor", "limit"]);
  const result = await api.get("budget?" + query);
  if (!present(host, "Schedule budget", result, pickers("budget", query, result))) return;
  const {team_shifts: pools, jobs} = result.data;
  const team = panel("Team shifts", "Person-minutes across all visible lines. Travel and wait include overtime. Capacity reflects the activation cap.");
  if (pools?.length && pools.some(p => p.regular_non_nva_minutes != null)) {
    team.card.append(dutyBreakdown(pools));
  }
  team.card.append(grid("team-budget", "Person-minute budget by team and shift", [
    ["job", "Team / shift"], ["standard", "Standard effort"], ["duty", "Planned duty"],
    ["nva", "Travel + wait (NVA)"], ["ot", "Total OT"], ["peak", "Peak OT per person"], ["capacity", "Capacity"]
  ], pools, (p, tr) => ({
    job: poolName(p, tr), standard: minutes(p.standard_person_minutes), duty: minutes(p.planned_duty_minutes),
    nva: minutes(p.nva_minutes), ot: minutes(p.ot_minutes), peak: minutes(p.max_person_ot_minutes),
    capacity: minutes(p.capacity_minutes)
  }), "No team shifts for this date."));
  const work = panel("Jobs", "Elapsed work minutes on the selected day. Use Job line to limit this table to one aircraft.");
  work.card.append(grid("job-budget", "Flow budget and crew demand by job", [
    ["line", "Line"], ["job", "Job"], ["team", "Team"], ["budget", "Flow budget"],
    ["elapsed", "Planned elapsed"], ["demand", "Crew demand"], ["crew", "Planned crew"]
  ], jobs, j => ({
    line: j.line, job: j.soi || j.job, team: j.team, budget: minutes(j.flow_budget_minutes),
    elapsed: minutes(j.planned_elapsed), demand: fmtNumber(j.crew_demand), crew: fmtNumber(j.crew)
  }), "No jobs for this aircraft."));
  if (query.has("cursor") || result.next_cursor) {
    const nav = el("nav", "planning-actions");
    nav.setAttribute("aria-label", "Budget pages");
    if (query.has("cursor")) nav.append(pageLink(query, "First page"));
    if (result.next_cursor) nav.append(pageLink(query, "Next jobs", result.next_cursor));
    work.card.append(nav);
  }
  host.append(team.card, work.card);
}
