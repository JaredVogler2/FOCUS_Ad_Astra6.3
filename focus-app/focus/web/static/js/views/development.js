import {el, fmtNumber, fmtRational, label, present, time} from "./common.js?v=1";
import {panel} from "./widgets.js?v=1";
import {grid} from "./planning.js?v=1";

function points(n) {
  return n && typeof n === "object" ? fmtRational(n, 1) : fmtNumber(n);
}

export async function render(host, params, api) {
  const result = await api.get("development");
  if (!present(host, "Development", result)) return;
  const {skill_gaps: gaps, proposals, progression} = result.data;
  const skills = panel("Skill gaps and training candidates",
    "Compare assigned slots with distinct qualified people. One person can fill several slots across a day. Check expiring credentials before planning training.");
  skills.card.append(grid("skill-gaps", "Certificate requirements and renewals", [
    ["cert", "Certificate"], ["demanded", "Demanded slots"], ["alternative", "Alternative slots"],
    ["qualified", "Qualified people"], ["expiring", "Expiring within 30 days"]
  ], gaps, g => ({
    cert: g.cert, demanded: fmtNumber(g.demanded_slots), qualified: fmtNumber(g.qualified_people),
    alternative: fmtNumber(g.alternative_slots), expiring: fmtNumber(g.expiring_30d)
  }), "No skill demand is recorded for this planning day."));
  const review = panel("IE proposals", "Industrial engineering reviews preserve the issued plan and frozen goals.");
  review.card.append(grid("development-proposals", "Industrial engineering proposals", [
    ["job", "Job"], ["kind", "Proposal"], ["revision", "Standard revision"], ["requested", "Requested"]
  ], proposals, p => ({
    job: p.soi || p.job_id, kind: label(p.kind || p.proposal_kind), revision: p.standard_revision,
    requested: time(p.requested_at)
  }), "No proposals in your scope."));
  const team = panel("Team progression", "XP is never certification.");
  team.top.append(el("span", "status-badge plain", "Recognition only"));
  team.card.append(grid("team-progression", "Team progression and next threshold", [
    ["team", "Team"], ["xp", "XP"], ["level", "Level"], ["next", "Next threshold (XP)"]
  ], progression?.teams, p => ({
    team: p.team, xp: points(p.xp), level: fmtNumber(p.level), next: points(p.next_threshold)
  }), "No progression events in your scope."));
  host.append(skills.card, review.card, team.card);
}
