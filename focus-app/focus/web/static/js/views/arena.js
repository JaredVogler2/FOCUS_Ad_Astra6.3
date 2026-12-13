import {badge, el, fmtRational, label, present, stateCard, time} from "./common.js?v=1";
import {records, scoreText} from "./records.js?v=1";
import {detail, selection} from "./widgets.js?v=1";

export async function render(host, params, api) {
  const period = params.get("period") || "week";
  const filter = selection("Standings", [["day", "Day"], ["week", "Week"], ["month", "Month"],
    ["quarter", "Quarter"]], period, p => { location.hash = "arena?period=" + p; });
  const result = await api.get("arena?" + new URLSearchParams({period}));
  if (!present(host, "Arena & Recognition", result, filter) || !result.data?.standings) return;
  const [progression, recognition] = await Promise.all([api.get("progression"), api.get("recognition")]);
  records(host, "standings", "Team standings", "Pooled scores for this " + period + " · XP is never certification.",
    result.data.standings, [["team", "Team"], ["shifts", "Team shifts"], ["score", "Score"], ["status", "Evidence"]],
    r => ({team: r.team, shifts: r.team_shifts, score: scoreText(r), status: badge(r.status)}));
  if (progression.status !== "ready") host.append(stateCard(progression.status, progression.reasons));
  const teams = progression.data?.teams;
  if (teams) {
    records(host, "progression", "Progression", "Recognition only. Check authorization before assigning work.", teams,
      [["team", "Team"], ["level", "Level"], ["xp", "XP"], ["next", "Next threshold"]],
      r => ({team: r.team, level: r.level, xp: fmtRational(r.xp), next: r.next_threshold}));
    const awards = teams.flatMap(t => (t.badges || []).map(b => ({...b, team: t.team})));
    records(host, "badges", "Badges", "Expand each award to trace the earning events.", awards,
      [["team", "Team"], ["badge", "Badge"], ["period", "Period"], ["issued", "Awarded"], ["events", "Earning events"]],
      r => ({team: r.team, badge: badge(r.badge), period: r.period, issued: time(r.awarded_at),
        events: detail("View events", (r.earning_event_ids || []).map(id => el("code", "ref-value", id)))}));
  }
  const columns = [["team", "Team"], ["event", "Event"], ["date", "Created"], ["value", "Value"], ["rev", "Revision"]];
  const event = r => ({team: r.team, event: label(r.type), date: time(r.created_at, false, true),
    value: fmtRational(r.value, 2), rev: r.revision});
  records(host, "recent-events", "Recent events", "Current ISO week", result.data.recent_events, columns, event);
  if (recognition.status !== "ready") host.append(stateCard(recognition.status, recognition.reasons));
  if (recognition.data?.events) records(host, "all-events", "Recognition history", "All available events",
    recognition.data.events, columns, event);
}
