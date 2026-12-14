import {badge, el, fmtRational, label, present, time} from "./common.js?v=1";
import {metrics, selection} from "./widgets.js?v=1";
import {records} from "./records.js?v=1";

function frozen(unit) {
  return {job: unit.soi, line: unit.line, phase: label(unit.phase_kind),
    tier: badge(unit.tier), minutes: fmtRational(unit.minutes)};
}
const columns = [["job", "Job"], ["line", "Line"], ["phase", "Phase"], ["tier", "Frozen tier"], ["minutes", "Minutes"]];

export async function render(host, params, api) {
  const {choices, scope} = api.context.data;
  const query = new URLSearchParams();
  const team = params.get("team") || choices.default_team || choices.teams?.[0] || scope.teams?.[0];
  const day = params.get("date") || choices.default_date;
  const shift = params.get("shift") || choices.default_shift;
  const controls = el("div", "pickers");
  function pick(key, title, selected, values) {
    if (selected) query.set(key, selected);
    controls.append(selection(title, values.map(v => [v, key === "shift" ? "Shift " + v : v]), selected,
      value => { query.set(key, value); location.hash = "turnover?" + query; }));
  }
  pick("team", "Team", team, choices.teams || []);
  pick("date", "Date", day, [...new Set([day, ...choices.obligation_dates || []].filter(Boolean))]);
  pick("shift", "Shift", shift, [1, 2, 3]);
  const result = team ? await api.get("turnover?" + query) :
    {...api.context, status: "blocked", reasons: [{code: "NO_TEAM_SCOPE"}]};
  if (!present(host, "Turnover", result, controls) || !result.data?.shift_id) return;
  const d = result.data;
  const manual = d.automatic_relief === false;
  const reports = manual ? d.pending_claims : d.disruption_reports;
  host.append(metrics([
    ["open", "Open units", d.open_units?.length, d.shift_id, "rows"],
    ["next", "Next actions", d.next_shift_actions?.length, d.next_shift_id, "arrow"],
    ["claims", manual ? "Awaiting review" : "Disruption reports", reports?.length, d.team, "book"],
    ["quality", "QA holds", d.open_quality_holds?.length, "Open at handoff", "shield"]
  ]));
  const top = records(host, "open-units", "Open frozen units", d.shift_id, d.open_work, columns, frozen);
  const link = el("a", "text-button", "Shift performance");
  link.href = "#performance?" + query;
  top.append(link);
  records(host, "next-actions", "Next-shift actions", d.next_shift_id, d.next_shift_actions,
    [["job", "Job"], ["line", "Line"], ["phase", "Phase"], ["start", "Start"], ["end", "Finish"], ["crew", "Crew"]],
    a => ({job: a.soi, line: a.line, phase: label(a.phase_kind), start: time(a.start), end: time(a.end), crew: a.crew_count}));
  const jobs = new Map(d.open_work?.map(u => [u.unit_id, u.soi]));
  records(host, manual ? "pending-claims" : "disruption-reports", manual ? "Claims awaiting review" : "Disruption reports",
    "A report alone does not change a score.", reports,
    [["cause", "Cause"], ["units", "Affected work"], ["at", "Reported"], ["evidence", "Evidence items"]],
    r => ({cause: label(r.cause), units: r.unit_ids?.map(id => jobs.get(id) || id).join(", "),
      at: time(r.reported_at), evidence: r.evidence_count}));
  records(host, "qa-holds", "Open QA holds", d.shift_id, d.open_quality_holds, columns, frozen);
  records(host, "carry-in", "Carry-in next shift", d.next_shift_id, d.carry_in_next_shift,
    [["seq", "Duty"], ["start", "Start"], ["end", "Finish"]],
    r => ({seq: r.DutySeq, start: time(r.StartUtc), end: time(r.EndUtc)}));
}
