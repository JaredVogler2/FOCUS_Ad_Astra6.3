import {badge, el, fmtMinutes, fmtNumber, label, present, TEXT, time} from "./common.js?v=1";
import {detail, metrics, panel, selection, table} from "./widgets.js?v=1";
import {criticality, project, why} from "./support.js?v=1";

function inspection(hold, tr) {
  tr.dataset.job = hold.job;
  const job = el("div", "job");
  job.append(project(hold.line, hold.job, hold.soi || hold.calls?.[0]?.soi || "Line " + hold.line),
    el("span", "subtle", "Line " + hold.line + " · " + (hold.inspector_pool || TEXT.unknown)),
    detail("Job identifier", [el("code", null, hold.job)]));
  const work = el("div", "outcome");
  const kinds = {IP_QA: "In-process QA", FINAL_QA: "Final QA", OTHER_BUYOFF: "Other buyoff"};
  work.append(el("strong", null, kinds[hold.phase_kind] || label(hold.phase_kind)),
    el("span", null, fmtMinutes(hold.minutes)));
  if (hold.buyoff) work.append(el("span", "subtle", label(hold.buyoff)));
  if (hold.phase_kind === "IP_QA") {
    work.append(el("span", hold.location_known ? "subtle" : "reason-code",
      hold.location_known ? "After " + fmtMinutes(hold.after_work_minutes) + " of work" : "IP_HOLD_UNKNOWN_LOCATION"));
  }
  const schedule = el("div", "dispatch");
  schedule.append(badge(hold.scheduled == null ? null : hold.scheduled ? "SCHEDULED" : "BLOCKED"),
    why(hold.blocked_reasons));
  const windows = el("div", "outcome");
  for (const call of hold.calls || []) {
    const row = el("div", "support-call");
    row.dataset.assignmentId = call.assignment_id;
    row.append(badge(call.state), el("strong", null, call.shift_id),
      time(call.start), time(call.end, true), why(call.reasons));
    if (call.rank != null) row.append(el("span", null, "Rank " + fmtNumber(call.rank)));
    if (call.checked_at) row.append(el("span", "subtle", "Checked"), time(call.checked_at));
    windows.append(row);
  }
  if (!windows.childElementCount) windows.append(el("span", "subtle",
    hold.scheduled === false ? "No planned call" : "Schedule unavailable"));
  return {job, work, schedule, windows, context: criticality(hold)};
}

function competition(data) {
  const board = panel("Inspector competition",
    "Whole-shift qualifications and activation limits come from the published roster. Partial qualifications are separate.");
  if (data.competition?.length) board.card.append(table("inspector-competition", "Inspector capacity by shift", [
    ["shift", "Shift"], ["demand", "Demand"], ["qualified", "Qualified inspectors"],
    ["partial", "Part of shift"], ["cap", "Activation limit"]
  ], data.competition, r => {
    const qualified = el("div", "outcome");
    qualified.append(el("strong", null, fmtNumber(r.qualified_inspectors)), why(r.reasons));
    return {shift: r.shift, demand: fmtMinutes(r.demand), qualified,
      partial: fmtNumber(r.part_window_inspectors), cap: fmtNumber(r.qualified_activation_limit)};
  }));
  else board.card.append(el("p", "no-data", "No inspector competition details available."));
  return board.card;
}

export async function render(host, params, api) {
  const result = await api.get("quality");
  const data = result.data;
  const selected = params.get("shift") || "";
  const options = (data?.competition || []).map(row => [row.shift, row.shift]);
  if (selected) options.unshift(["", "All shifts"]);
  const picker = selection("Call board shift", options, selected, value => {
    location.hash = "quality" + (value ? "?" + new URLSearchParams({shift: value}) : "");
  }, "All shifts");
  if (!present(host, "Quality", result, picker) || !data?.holds) return;
  const counts = data.counts || {};
  host.append(metrics([
    ["total", "Inspection holds", fmtNumber(counts.total), "All shifts", "shield"],
    ["scheduled", "Scheduled", fmtNumber(counts.scheduled), "All shifts", "plan"],
    ["blocked", "Blocked", fmtNumber(counts.blocked), "Unscheduled holds", "hold", "caution"],
    ["unknown", "Unconfirmed", fmtNumber(counts.unknown), "Restricted schedules", "rows"]
  ]));
  const {card} = panel("Inspection call board",
    "Projected calls depend on mechanic handoff. Check dispatch status before starting. An inspection can span several windows.");
  const holds = selected ? data.holds.filter(h => h.calls?.some(c => c.shift_id === selected))
    .map(h => ({...h, calls: h.calls.filter(c => c.shift_id === selected)})) : data.holds;
  if (holds.length) card.append(table("inspection-holds", "Inspection holds and dispatch evidence", [
    ["job", "Job / pool"], ["work", "Inspection"], ["schedule", "Schedule"],
    ["windows", "Calls · site time"], ["context", "Criticality"]
  ], holds, inspection));
  else card.append(el("p", "no-data", "No inspection calls for this selection."));
  host.append(card, competition(data));
}
