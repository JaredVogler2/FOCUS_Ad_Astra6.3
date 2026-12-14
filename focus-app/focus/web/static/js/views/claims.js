import {badge, button, el, fmtMinutes, label, stateCard, time} from "./common.js?v=1";
import {commandForm, field, predecessor, show, submitControl} from "./reports.js?v=1";
import {detail, panel, table} from "./widgets.js?v=1";

const causes = [
  "LATE_PART", "SAME_TEAM_PREDECESSOR", "CROSS_TEAM_PREDECESSOR", "DURATION_OVERRUN",
  "CAPACITY_SHORTAGE", "SKILL_SHORTAGE", "REWORK_INJECTION", "PLAN_CHURN"
];

function describe(unit) {
  return [
    unit.line && "Line " + unit.line, unit.soi || unit.job || unit.job_id || unit.unit_id,
    unit.phase_kind && label(unit.phase_kind), unit.minutes != null && fmtMinutes(unit.minutes),
    unit.outcome && label(unit.outcome)
  ].filter(Boolean).join(" · ");
}

function newClaim(api, goal, units, manual) {
  const work = field("unit_id", "Affected work", "select", {choices: [
    ["", "Choose a work unit"], ...units.map(unit => [unit.unit_id, describe(unit)])
  ]});
  const cause = field("cause", "Disruption cause", "select", {choices: [
    ["", "Choose a cause"], ...causes.map(id => [id, label(id)])
  ]});
  const notes = field("notes", manual ? "Claim notes" : "Report notes", "textarea", {max: 2000, required: false});
  const pred = predecessor();
  const origin = field("origin_team", "Predecessor team", "text", {max: 64});
  const evidence = field("evidence_ids", "Evidence ID", "text");
  evidence.input.pattern = "(?:DEF-|EVT-|AIV-|DEFECT:)?[0-9a-f]{64}";
  evidence.input.placeholder = "Event or defect ID";
  const guide = el("p", "report-guide subtle");
  function update() {
    const code = cause.input.value;
    const sameTeam = code === "SAME_TEAM_PREDECESSOR";
    const crossTeam = code === "CROSS_TEAM_PREDECESSOR";
    const needsNotes = sameTeam || code === "DURATION_OVERRUN";
    show(pred, sameTeam || crossTeam);
    show(origin, crossTeam);
    show(evidence, Boolean(code) && !needsNotes && !crossTeam);
    notes.input.required = needsNotes;
    notes.input.minLength = needsNotes ? 10 : 0;
    notes.input.setCustomValidity("");
    guide.textContent = needsNotes ? "Explain the disruption in at least 10 characters." :
      "Notes are optional. Record any relevant context.";
    if (!manual && code === "LATE_PART") {
      guide.textContent += " Late, lost or missing parts and time spent searching do not excuse work. A verified correction of an eTRAC hold on the wrong job may qualify.";
    }
    if (!manual && code === "DURATION_OVERRUN") {
      guide.textContent += " A long flow helps Industrial Engineering check the standard. It does not excuse work on its own.";
    }
    if (!manual && code === "REWORK_INJECTION") {
      guide.textContent += " Rework alone does not excuse work. Mechanic damage is ineligible.";
    }
  }
  cause.input.addEventListener("change", update);
  update();
  const {form, grid, actions} = commandForm(api, "disruption-claims", () => {
    const text = notes.input.value.trim();
    if (notes.input.required && text.length < 10) {
      notes.input.setCustomValidity("Explain the disruption in at least 10 characters.");
      notes.input.reportValidity();
      return;
    }
    const body = {
      goal_id: goal.goal_id, unit_ids: [work.input.value], cause: cause.input.value,
      notes: text, evidence_ids: evidence.input.disabled ? [] : [evidence.input.value.trim()]
    };
    if (!origin.input.disabled) body.origin_team = origin.input.value.trim();
    if (!pred.input.disabled) body.predecessor_job_id = pred.input.value.trim();
    return body;
  });
  grid.append(work.wrap, cause.wrap, pred.wrap, origin.wrap, evidence.wrap, notes.wrap, guide);
  actions.append(submitControl(manual ? "Submit claim" : "Submit report"));
  return form;
}

function review(api, goal, claim, area, trigger, units) {
  const heading = el("h3", null, "Review · " + goal.team + " · " + label(claim.cause));
  const items = el("ul");
  for (const id of claim.unit_ids) {
    items.append(el("li", null, units.has(id) ? describe(units.get(id)) : id));
  }
  const notes = field("notes", "Decision notes · at least 10 characters", "textarea", {min: 10, max: 2000});
  const {form, grid, actions} = commandForm(api, "excusal-decisions", decision => {
    if (!decision) return;
    return {
      claim_ids: [claim.claim_id], decision,
      unit_ids: decision === "APPROVED" ? claim.unit_ids : [], expected_version: goal.decision_version,
      notes: notes.input.value.trim(), review_track: claim.cause === "PLAN_CHURN" ? "PLAN_CHURN" : "STANDARD"
    };
  });
  form.prepend(heading, items);
  grid.append(notes.wrap);
  const cancel = button("Cancel", null, () => {
    area.replaceChildren();
    trigger.focus();
  });
  actions.append(submitControl("Approve", "APPROVED"), submitControl("Reject", "REJECTED", false), cancel);
  area.replaceChildren(form);
  notes.input.focus();
}

function history(card, api, groups, grants, units, team, manual) {
  const claims = [];
  const decisions = [];
  const area = el("div", "review-area");
  const reviewer = grants.includes("excusal_decider");
  for (const goal of groups) {
    const replaced = new Set(goal.claims.map(c => c.supersedes));
    const reviewed = manual ? goal.decisions : [];
    const superseded = new Set(reviewed.map(d => d.supersedes));
    const decided = new Set();
    for (const decision of reviewed) {
      const old = superseded.has(decision.decision_id);
      decisions.push({goal, decision, old});
      if (!old && ["APPROVED", "REJECTED"].includes(decision.decision)) {
        for (const id of decision.claim_ids) decided.add(id);
      }
    }
    for (const claim of goal.claims) {
      claims.push({goal, claim, old: replaced.has(claim.claim_id), closed: decided.has(claim.claim_id)});
    }
  }
  if (claims.length) {
    card.append(table("disruption-claims-list", manual ? "Disruption claims" : "Disruption reports", [
      ["team", "Team"], ["cause", "Cause"], ["at", "Reported"], ["state", "Status"],
      ["evidence", "Evidence"], ["action", manual ? "Review status" : "Source"]
    ], claims, ({goal, claim, old, closed}, tr) => {
      tr.dataset.claimId = claim.claim_id;
      const evidence = el("div", "job");
      const ids = [el("code", null, claim.claim_id), ...claim.unit_ids.map(id => el("code", null, id))];
      const count = claim.evidence_count + (claim.evidence_count === 1 ? " reference" : " references");
      evidence.append(el("span", null, count), detail(manual ? "Claim and work IDs" : "Report and work IDs", ids));
      let action = "—";
      if (!manual) {
        action = claim.attribution === "AUTO" ? "Detected automatically" : claim.own_claim ? "Your report" : "Reported manually";
      } else if (goal.of_record === false) action = "Earlier plan";
      else if (closed) action = "Reviewed";
      else if (claim.own_claim) action = "Your claim · independent review required";
      else if (reviewer && claim.own_claim === false && !old && claim.status === "SUBMITTED") {
        if (goal.of_record === true) {
          const trigger = button("Review", null, () => review(api, goal, claim, area, trigger, units));
          action = trigger;
        } else if (!team && goal.team && goal.shift_id) {
          action = el("a", null, "Open " + goal.team);
          action.href = "#performance?" + new URLSearchParams({team: goal.team, shift_id: goal.shift_id});
        }
      }
      return {
        team: goal.team, cause: label(claim.cause), at: time(claim.reported_at),
        state: badge(old ? "SUPERSEDED" : claim.status), evidence, action
      };
    }));
  } else {
    card.append(el("p", "no-data", manual ? "No disruption claims for this shift." : "No disruption reports for this shift."));
  }
  if (manual) card.append(area);
  if (decisions.length) {
    card.append(table("excusal-decisions-list", "Excusal decisions", [
      ["team", "Team"], ["decision", "Excusal decision"], ["track", "Track"],
      ["at", "Decided"], ["units", "Approved units"], ["claims", "Linked claims"]
    ], decisions, ({goal, decision, old}, tr) => {
      tr.dataset.decisionId = decision.decision_id;
      const links = el("div", "job");
      links.append(detail("Claim IDs", decision.claim_ids.map(id => el("code", null, id))));
      return {
        team: goal.team, decision: badge(old ? "SUPERSEDED" : decision.decision),
        track: label(decision.review_track), at: time(decision.decided_at),
        units: decision.unit_ids.length, claims: links
      };
    }));
  }
}

export async function renderClaims(host, params, api, result) {
  const grants = api.context.data.identity.grants;
  const query = new URLSearchParams(params);
  const team = query.get("team");
  const canClaim = grants.some(g => ["team_lead", "manager"].includes(g));
  const expired = result?.data.goals?.some(g => g.team === team && g.details === "DETAILS_EXPIRED");
  if (team && !expired && (canClaim || grants.includes("excusal_decider"))) query.set("include_units", "true");
  const response = await api.get("disruption-claims?" + query);
  // Only the explicit legacy policy exposes reviewer controls.
  const manual = response.data?.automatic_relief === false;
  const {card, top} = manual ?
    panel("Disruption claims and excusal decisions",
      "A claim is evidence. Only an independent decision can excuse work.") :
    panel("Disruption reports", response.data?.automatic_relief === true ?
      "Only verified evidence can excuse missed work automatically. A report alone never changes the score." :
      "A report alone never changes the score.");
  host.append(card);
  if (response.status !== "ready" || response.reasons?.length) {
    card.append(stateCard(response.status, response.reasons));
  }
  if (["empty", "blocked"].includes(response.status)) return;
  const goals = response.data.goals || [];
  if (!goals.length && response.status !== "ready") return;
  const details = new Map(result?.data.goals?.map(g => [g.goal_id, g]) || []);
  const units = new Map();
  for (const g of goals) {
    if (!g.of_record) continue;
    const evidence = new Map(details.get(g.goal_id)?.units?.map(u => [u.unit_id, u]) || []);
    for (const unit of g.units || []) {
      units.set(unit.unit_id, {...unit, outcome: evidence.get(unit.unit_id)?.outcome});
    }
  }
  if (canClaim && !expired) {
    const goal = goals.find(g => g.team === team && g.of_record && g.units?.length);
    if (goal) {
      const slot = el("div");
      const title = manual ? "New claim" : "New report";
      const toggle = button(title, null, () => {
        if (!slot.firstChild) slot.append(newClaim(api, goal, goal.units.map(u => units.get(u.unit_id)), manual));
        slot.hidden = !slot.hidden;
        toggle.setAttribute("aria-expanded", String(!slot.hidden));
        toggle.textContent = slot.hidden ? title : "Close form";
        if (!slot.hidden) slot.querySelector("select").focus();
      });
      slot.hidden = true;
      toggle.setAttribute("aria-expanded", "false");
      top.append(toggle);
      card.append(slot);
    } else if (!team) {
      card.append(el("p", "no-data", manual ? "Choose a team to submit a disruption claim." : "Choose a team to report a disruption."));
    } else {
      card.append(el("p", "no-data", manual ? "No frozen work is available for a new claim." : "No frozen work is available for a new report."));
    }
  }
  history(card, api, goals, grants, units, team, manual);
}
