import {
  REASON_TEXT, TEXT, badge, button, dispatchEvidence, el, failure, fmtMinutes, fmtNumber, fmtUtcAsSite, label,
  pollRun, present, siteZone, stateCard, time
} from "./common.js?v=1";
import {detail, metrics, panel, selection, table} from "./widgets.js?v=1";
import {amendment, explain} from "./team-commands.js?v=1";

function pickers(data, filter, choices) {
  const controls = el("div", "pickers");
  const team = data.team || filter.get("team");
  const date = data.date || filter.get("date");
  const shift = data.shift || filter.get("shift");
  const teams = new Set(choices.teams);
  if (team) teams.add(team);
  function change(key, value) {
    const params = new URLSearchParams();
    for (const [name, selected] of Object.entries({team, date, shift, [key]: value})) {
      if (selected) params.set(name, selected);
    }
    location.hash = "team-lead?" + params;
  }
  const dateLabel = el("label", "filter");
  const datePicker = el("input");
  datePicker.type = "date";
  datePicker.value = date || "";
  datePicker.setAttribute("aria-label", "Production date");
  datePicker.addEventListener("change", () => change("date", datePicker.value));
  dateLabel.append(el("span", null, "Date"), datePicker);
  controls.append(
    selection("Team", [...teams].map(t => [t, t]), team, t => change("team", t), "Choose team"),
    dateLabel,
    selection("Shift", [1, 2, 3].map(n => [n, "Shift " + n]), shift, n => change("shift", n), "Current")
  );
  return controls;
}

function crew(action, scope, identity, date) {
  const container = el("div", "crew");
  for (const person of action.crew || []) {
    if (!person.person_id) continue;
    const linked = person.display_name && !person.synthetic && (scope.person === person.display_name ||
      (scope.all_teams && !identity.grants.includes("mechanic")));
    const name = el(linked ? "a" : "span", "crew-person", person.display_name || person.person_id);
    if (linked) {
      const params = new URLSearchParams({person: person.display_name});
      if (date) params.set("date", date);
      name.href = "#myday?" + params;
    }
    name.dataset.personId = person.person_id;
    name.title = person.person_id;
    const row = el("div", "crew-row");
    row.append(name);
    if (person.role) row.append(el("span", "subtle", label(person.role)));
    container.append(row);
  }
  if (action.crew_count > container.childElementCount) {
    container.append(el("span", "subtle", "Total crew · " + fmtNumber(action.crew_count)));
  }
  if (!container.hasChildNodes()) container.textContent = TEXT.unknown;
  return container;
}

function actionRow(action, tr, scope, identity, date) {
  tr.dataset.assignmentId = action.assignment_id;
  tr.dataset.jobId = action.job;
  tr.dataset.line = action.line;
  const job = el("div", "job");
  const summary = el("strong", null, action.soi || action.job);
  summary.title = action.job;
  job.append(summary);
  if (action.description) job.append(el("span", "job-desc", action.description));
  job.append(el("span", "subtle", label(action.phase_kind)));
  const identifiers = [el("code", null, action.job), el("code", null, action.assignment_id)];
  job.append(detail("Identifiers", identifiers));
  const slot = el("div", "slot");
  slot.append(time(action.start, true), time(action.end, true));
  const check = dispatchEvidence(action);
  const context = el("div", "outcome");
  context.append(badge(action.criticality), el("span", "subtle", "Commitment · " + label(action.commitment_outcome)));
  return {rank: action.rank ?? "—", job, line: action.line, time: slot, crew: crew(action, scope, identity, date), dispatch: check, context};
}

function recheck(api, planId, actions, target) {
  const ids = actions.map(row => row.assignment_id);
  // The endpoint accepts at most 50 ids. Ask only for the explicitly indicated group.
  const request = button(ids.length > 50 ? "Recheck first 50" : "Recheck now", "refresh", async () => {
    request.disabled = true;
    try {
      const result = await api.post("dispatch-checks", {
        plan_id: planId, assignment_ids: ids.slice(0, 50), idempotency_key: crypto.randomUUID()
      });
      await pollRun(api, result.data, target);
    } catch (error) {
      if (!api.signal.aborted) target.replaceChildren(failure(error));
    } finally {
      request.disabled = false;
    }
  }, "button primary");
  return request;
}

export async function render(host, params, api) {
  const {choices, scope, identity} = api.context.data;
  const filter = new URLSearchParams();
  const team = params.get("team") || choices.default_team || choices.teams?.[0] || scope.teams?.[0];
  if (team) filter.set("team", team);
  for (const key of ["date", "shift"]) {
    if (params.has(key)) filter.set(key, params.get(key));
  }
  let result;
  if (!team && scope.all_teams) {
    const reasons = api.context.reasons.length ? api.context.reasons :
      [{code: "NO_TEAM_SCOPE", next_action: "Check the published shift plan."}];
    result = {...api.context, status: "blocked", reasons, data: {}};
  } else {
    result = await api.get("team-lead?" + filter);
  }
  const data = result.data;
  const visible = present(host, "Team Lead", result, pickers(data, filter, choices));
  if (!visible || !data.actions) return;
  const {actions, counts, goal} = data;
  host.append(metrics([
    ["actions", "Actions", fmtNumber(counts?.actions),
      [data.team, data.shift && "Shift " + data.shift].filter(Boolean).join(" · "), "rows"],
    ["dispatchable", "Dispatchable now", fmtNumber(counts?.dispatchable),
      data.assessed_at ? "As of " + fmtUtcAsSite(data.assessed_at) : "Assessment unavailable", "ok", "positive"],
    ["blocked", "Blocked", fmtNumber(counts?.blocked),
      counts?.unchecked != null ? fmtNumber(counts.unchecked) + " unchecked" : "Latest dispatch checks", "hold", "caution"],
    ["b0", "Frozen goal", fmtMinutes(goal?.b0), "B0 · Person-minutes", "target"]
  ]));
  const {card, top} = panel("Ranked actions", "Site time · " + siteZone.replaceAll("_", " "));
  const status = el("div", "command-state");
  status.setAttribute("role", "status");
  card.append(status);
  const canChange = result.plan_id && identity.grants.some(role => ["team_lead", "manager"].includes(role));
  if (actions.length) {
    if (result.plan_id) {
      const explanation = el("div", "shift-explanation");
      explanation.setAttribute("role", "status");
      card.append(explanation);
      top.append(explain(api, result, explanation, params.get("run_id")));
    }
    if (canChange) top.append(recheck(api, result.plan_id, actions, status));
    card.append(table("ranked-actions", "Ranked actions for this shift", [
      ["rank", "Rank"], ["line", "Line"], ["job", "Job & phase"], ["time", "Start / End"],
      ["crew", "Crew"], ["dispatch", "Dispatch"], ["context", "Criticality"]
    ], actions, (row, tr) => actionRow(row, tr, scope, identity, data.date)));
  } else {
    card.append(el("p", "no-data", "No assignments returned for this shift."));
  }
  host.append(card);
  if (data.proposal_reasons?.length || data.proposals?.length) {
    const proposals = panel("Emergency additions", "Proposals are separate from the frozen goal.");
    if (data.proposal_reasons?.length) proposals.card.append(stateCard("blocked", data.proposal_reasons));
    if (data.proposals?.length && !data.proposal_reasons?.length) {
      const allowed = canChange && Number.isInteger(goal?.versions?.amendments) &&
        (!goal.plan_id || goal.plan_id === result.plan_id) && data.shift_id;
      const offer = allowed && data.proposals.some(item => item.feasible === true);
      proposals.card.append(table("proposals", "Assessed emergency additions", [
        ["job", "Job / Phase"], ["state", "Assessment"], ["at", "Checked"], ["reasons", "Reason"],
        ...(offer ? [["action", "Action"]] : [])
      ], data.proposals, item => {
        const job = detail(item.soi || item.job.slice(0, 14) + "…", [
          el("code", null, item.job), el("code", null, item.phase)
        ]);
        job.className = "job proposal-key";
        return {
          job, state: badge(item.feasible === true ? "FEASIBLE" :
            item.feasible === false ? "BLOCKED" : null),
          at: time(item.assessed_at),
          action: offer && item.feasible === true ? amendment(api, result, item) : "—",
          reasons: item.reasons?.map(code => Object.hasOwn(REASON_TEXT, code) ?
            REASON_TEXT[code] : code).join(" · ") || "—"
        };
      }));
    }
    host.append(proposals.card);
  }
}
