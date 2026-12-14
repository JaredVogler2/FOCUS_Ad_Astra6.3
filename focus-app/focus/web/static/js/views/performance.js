// Shift evaluations are immutable evidence. The browser presents the stored
// status, score, components, diagnostics and eligibility facts without grading.
import {
  TEXT, badge, el, failure, fmtMinutes, fmtNumber, fmtRational, label, present, stateCard, time
} from "./common.js?v=1";
import {detail, metrics, panel, promiseCoverage, table} from "./widgets.js?v=1";
import {renderClaims} from "./claims.js?v=1";

const title = "Shift Performance";
const neutral = "no score — neutral (no plan or all excused)";
const percent = new Intl.NumberFormat("en-US", {style: "percent", maximumFractionDigits: 2});
const fields = [
  ["b0", "Frozen goal B0"], ["b", "Planned B"], ["e", "Excused E"], ["d", "Expected D"],
  ["cp", "Done on plan Cp"], ["u", "Off-plan U"], ["uc", "Credited extra Uc"], ["o", "Sequence charge O"],
  ["attainment_a", "Attainment A"], ["adherence_h", "Adherence H"], ["base", "Base"], ["final", "Final"]
];

function filters(params, context) {
  const {scope, choices} = context;
  const [activeSite, activeDate, activeShift] = context.shift?.current_shift_id?.split(":") || [];
  const site = context.site || choices.site || activeSite;
  const selected = params.get("shift_id")?.split(":");
  const date = selected?.[1] || params.get("date") || choices.default_date || activeDate;
  const shift = selected?.[2]?.slice(1) || params.get("shift") ||
    choices.default_shift || activeShift?.slice(1);
  const team = params.get("team") || params.get("node") || (scope.all_teams ? null :
    choices.default_team || choices.teams?.[0] || scope.teams?.[0]);
  const query = new URLSearchParams();
  if (selected) query.set("shift_id", params.get("shift_id"));
  else if (site && date && shift) query.set("shift_id", site + ":" + date + ":S" + shift);
  if (team) query.set("team", team);
  return {team, date, shift, query};
}

function picker(context, current) {
  const {scope, choices} = context;
  const controls = el("form", "pickers");
  function input(name, control) {
    const row = el("label", "filter");
    control.setAttribute("aria-label", name);
    row.append(el("span", null, name), control);
    controls.append(row);
    return control;
  }
  const team = input("Scope", el("select"));
  if (scope.all_teams) team.add(new Option("Factory", ""));
  for (const id of new Set([...(choices.teams || []), ...(scope.teams || [])])) {
    team.add(new Option("Team · " + id, id));
  }
  team.value = current.team || "";
  team.disabled = team.length < 2;
  const date = input("Production date", el("input"));
  date.type = "date";
  date.required = true;
  date.value = current.date || "";
  const shift = input("Shift", el("select"));
  for (const n of [1, 2, 3]) shift.add(new Option("Shift " + n, n));
  shift.value = current.shift || "";
  shift.required = true;
  function navigate(event) {
    event.preventDefault();
    if (!controls.reportValidity()) return;
    const next = new URLSearchParams({date: date.value, shift: shift.value});
    if (team.value) next.set("team", team.value);
    location.hash = "performance?" + next;
  }
  controls.addEventListener("change", navigate);
  controls.addEventListener("submit", navigate);
  return controls;
}

function periodLink(current) {
  const params = new URLSearchParams({level: current.team ? "team" : "business_unit", period: "week"});
  if (current.team) params.set("node", current.team);
  if (current.date) params.set("date", current.date);
  const node = el("a", "button secondary", "Compare periods");
  node.href = "#rollups?" + params;
  return node;
}

// Exact fractions for the formula and tables, decimal display only in headlines.
function exact(amount) {
  if (amount == null) return TEXT.unknown;
  if (typeof amount !== "object") return String(amount);
  if (amount.exact != null) return String(amount.exact);
  if (amount.num == null || !amount.den) return TEXT.unknown;
  return amount.den === 1 ? String(amount.num) : amount.num + "/" + amount.den;
}

function number(amount, places = 2) {
  if (amount == null) return TEXT.unknown;
  if (typeof amount !== "object") return String(amount);
  return amount.display ?? fmtRational(amount, places);
}

function share(amount) {
  const value = number(amount, 4);
  return value !== TEXT.unknown && Number.isFinite(Number(value)) ? percent.format(value) : TEXT.unknown;
}

function minutes(amount) {
  const value = exact(amount);
  return value === TEXT.unknown ? value : value + " min";
}

function scoreText(summary) {
  if (summary.status === "neutral") return neutral;
  if (summary.status === "unknown" || summary.score == null) {
    const reason = summary.reasons?.find(item => item.startsWith("SHIFTS_NOT_SCORED: ")) ||
      summary.reasons?.[0];
    const explanation = reason?.startsWith("SHIFTS_NOT_SCORED: ") ?
      reason.slice("SHIFTS_NOT_SCORED: ".length) + " shifts unscored" :
      reason === "OOS_CLASSIFICATION_UNKNOWN" ? "incomplete sequence evidence" :
        reason ? label(reason) : "insufficient evidence";
    return "no score — unknown (" + explanation + ")";
  }
  return label(summary.status) + " score · " + summary.score;
}

function pooled(result, current, broad) {
  const summary = result.data.pooled;
  const c = summary.components || {};
  const factory = broad && !result.data.team;
  const description = [current.date, current.shift && "Shift " + current.shift, result.data.team].filter(Boolean);
  const {card, top} = panel(factory ? "Factory (pooled)" : "Your scope (pooled)", description.join(" · "));
  const value = el("strong", "shift-score");
  const resultText = el("span", null, scoreText(summary));
  resultText.dataset.metric = "pooled-score";
  value.append(resultText);
  value.dataset.testid = "period-result";
  if (summary.grade) value.append(el("span", "status-badge", "Grade " + summary.grade));
  top.append(value, periodLink(current));
  const totals = metrics([
    ["b0", "Frozen goal", fmtMinutes(c.b0), "At publication", "target"],
    ["planned", "Planned", fmtMinutes(c.b), "Includes additions", "plan"],
    ["done", "Done on plan", fmtMinutes(c.cp), "Verified person-minutes", "ok"],
    ["excused", "Excused", fmtMinutes(c.e), "Removed from expected work", "shield"]
  ]);
  totals.classList.remove("surface");
  card.append(totals, promiseCoverage(result.data.diagnostics?.promises, result.data.policy));
  return card;
}

function diagnosticsList(rows) {
  const list = el("dl", "diagnostic-values");
  for (const [key, name, value, output] of rows) {
    const row = el("div");
    const text = el("dd", null, output(value));
    text.title = exact(value);
    text.dataset.metric = key;
    row.append(el("dt", null, name), text);
    list.append(row);
  }
  return list;
}

function workName(unit) {
  const item = el("div", "job");
  const title = el("strong", null, unit.soi || unit.job || unit.unit_id || TEXT.unknown);
  if (unit.job) title.title = unit.job;
  item.append(title);
  const detail = [unit.line != null ? "Line " + unit.line : null, unit.phase_kind && label(unit.phase_kind)]
    .filter(Boolean);
  if (detail.length) item.append(el("span", "subtle", detail.join(" · ")));
  if (unit.description) item.append(el("span", "subtle", unit.description));
  return item;
}

function reasonList(reasons) {
  if (!reasons?.length) return "—";
  const list = el("div", "outcome");
  for (const code of reasons) {
    const text = el("span", null, label(code));
    text.title = code;
    text.dataset.reason = code;
    list.append(text);
  }
  return list;
}

function silentUnits(goals) {
  const silent = [];
  let unavailable = false;
  for (const goal of goals) {
    if (!goal.units) unavailable = true;
    for (const item of goal.units || []) {
      const missed = item.silent_miss ?? (item.outcome === "missed" && item.causes?.includes("NO_REASON_ON_RECORD"));
      if (missed) silent.push({team: goal.team, item});
    }
  }
  const list = detail("Missed without a reason · " + (unavailable ? "incomplete" : fmtNumber(silent.length)), []);
  list.className = "shift-disclosure";
  if (unavailable) list.append(el("p", "no-data", "Some unit details are unavailable."));
  if (silent.length) {
    list.append(table("silent-units", "Missed units with no recorded reason", [
      ["team", "Team"], ["job", "Work"], ["minutes", "Minutes"], ["tier", "Tier"]
    ], silent, ({team, item}) => ({
      team, job: workName(item), minutes: minutes(item.minutes), tier: item.tier ?? TEXT.unknown
    })));
  } else if (!unavailable) list.append(el("p", "no-data", "No unexplained misses were recorded."));
  return list;
}

function diagnostics(data) {
  const group = el("div", "shift-diagnostics");
  const {swap, executability: plan} = data.diagnostics || {};
  const watch = panel("Swap watch", "Diagnostic · Overlap between silent misses and credited extra work");
  const execution = panel("Plan executability", "Diagnostic · Where the plan lost time");
  watch.card.dataset.testid = "swap-watch";
  execution.card.dataset.testid = "plan-executability";
  if (swap) {
    watch.card.append(diagnosticsList([
      ["possible_swap", "Possible swap", swap.possible_swap, minutes],
      ["swap_share_of_unplanned", "Share of credited extra (Uc)", swap.swap_share_of_unplanned, share],
      ["swap_share_of_expected", "Share of expected work", swap.swap_share_of_expected, share],
      ["possible_swap_MUST", "Possible swap on MUST work", swap.possible_swap_MUST, minutes]
    ]));
    const flags = el("div", "shift-flags");
    for (const flag of swap.flags || []) flags.append(el("span", "status-badge caution", flag));
    for (const [team, names] of Object.entries(swap.flags_by_team || {})) {
      if (names.length) flags.append(el("span", null, team + " · " + names.join(", ")));
    }
    if (flags.hasChildNodes()) watch.card.append(flags);
  } else watch.card.append(el("p", "no-data", "Swap evidence is incomplete."));
  watch.card.append(silentUnits(data.goals));
  if (plan) {
    execution.card.append(diagnosticsList([
      ["adherence_pooled", "Adherence", plan.adherence_pooled, share],
      ["unexcused_shortfall_share", "Unexcused shortfall", plan.unexcused_shortfall_share, share],
      ["excused_share", "Excused share", plan.excused_share, share],
      ["done_before_shift", "Done before shift", plan.done_before_shift, minutes]
    ]));
    const losses = [];
    for (const by of ["cause", "causing_team"]) {
      const shares = plan["excused_share_by_" + by] || {};
      for (const [reason, amount] of Object.entries(plan["loss_by_" + by] || {})) {
        losses.push({by, reason, amount, part: shares[reason]});
      }
    }
    const detailRows = losses.length ? table("excused-loss", "Excused loss by cause and team", [
      ["group", "Group"], ["value", "Source"], ["loss", "Lost time"], ["share", "Share"]
    ], losses, row => ({
      group: label(row.by), value: row.by === "cause" ? label(row.reason) : row.reason,
      loss: minutes(row.amount), share: share(row.part)
    })) : el("p", "no-data", "No attributed losses to show.");
    const more = detail("Excused time by cause and team", [detailRows]);
    more.className = "shift-disclosure";
    execution.card.append(more);
  } else execution.card.append(el("p", "no-data", "Plan evidence is incomplete."));
  group.append(watch.card, execution.card);
  return group;
}

function components(summary) {
  const values = summary.components || {};
  const rows = fields.map(([key, name]) => ({key, name, value: values[key] ?? summary[key]}));
  return table("score-components", "Exact values in this evaluation", [
    ["name", "Component"], ["exact", "Exact value"], ["unit", "Measure"]
  ], rows, row => {
    const value = el("span", null, exact(row.value));
    value.dataset.metric = row.key;
    const unit = ["base", "final"].includes(row.key) ? "Points" :
      ["attainment_a", "adherence_h"].includes(row.key) ? "Share" : "Standard person-minutes";
    return {name: row.name, exact: value, unit};
  });
}

function explanation(goal, policy) {
  const c = goal.components;
  const block = el("div", "shift-formula");
  if (goal.status === "unknown" || goal.status === "neutral") {
    block.append(el("p", null, scoreText(goal)));
  } else {
    const weights = goal.policy || policy || {};
    const outputWeight = weights.attainment_weight == null ? "wA" : exact(weights.attainment_weight);
    const planWeight = weights.adherence_weight == null ? "wH" : exact(weights.adherence_weight);
    const a = exact(goal.attainment_a ?? c.attainment_a);
    const h = exact(goal.adherence_h ?? c.adherence_h);
    const cp = exact(c.cp);
    const d = exact(c.d);
    const basis = weights.charge_basis === "B" ? "B" : "D";
    const divisor = basis === "B" ? exact(c.b) : d;
    const steps = [
      ["Expected work", "D = B − E", exact(c.b) + " − " + exact(c.e) + " = " + d + " min"],
      ["Attainment", "A = min(1, (Cp + Uc) / D)", "min(1, (" + cp + " + " + exact(c.uc) + ") / " + d + ") = " + a],
      ["Adherence", "H = min(1, Cp / D)", "min(1, " + cp + " / " + d + ") = " + h],
      ["Base", "100 × (wA × A + wH × H)", "100 × (" + outputWeight + " × " + a + " + " + planWeight + " × " + h + ") = " + exact(c.base)],
      ["After sequence charge", "Bound base − 100 × O / " + basis + " to 0–100",
        exact(c.base) + " − 100 × " + exact(c.o) + " / " + divisor + ", bounded to " + exact(c.final)]
    ];
    for (const [name, formula, values] of steps) {
      const row = el("div");
      row.append(el("strong", null, name), el("span", null, formula), el("code", null, values));
      block.append(row);
    }
    block.append(el("p", null, "D-27 rounds once to one decimal place, half up. The stored result is " +
      goal.score + (goal.grade ? " · Grade " + goal.grade : "") + "."));
  }
  const disclosure = detail("How the canonical score is formed", [block, components(goal)]);
  disclosure.className = "shift-disclosure";
  return disclosure;
}

function units(goal) {
  return table("goal-units", "Frozen work and approved additions", [
    ["job", "Work"], ["origin", "Origin"], ["tier", "Frozen tier"], ["minutes", "Minutes"],
    ["outcome", "Outcome"], ["causes", "Recorded causes"], ["verified", "Verified at"]
  ], goal.units, (item, tr) => {
    tr.dataset.unitId = item.unit_id;
    if (item.job) tr.dataset.jobId = item.job;
    const tier = el("div", "outcome");
    tier.append(el("strong", null, item.tier ?? TEXT.unknown));
    const gating = item.tier_reason?.startsWith("GATES:");
    const why = el("span", "subtle", gating ? "Gates successor work" : label(item.tier_reason));
    if (item.tier_reason) why.title = item.tier_reason;
    tier.append(why);
    if (gating) {
      const phases = item.tier_reason.slice("GATES:".length).split(",").map(id => el("code", null, id));
      tier.append(detail("Phase IDs", phases));
    }
    const outcome = badge(item.outcome);
    if (item.outcome === "done") outcome.classList.add("good");
    if (item.outcome === "missed") outcome.classList.add("caution");
    return {
      job: workName(item), origin: label(item.origin), tier, minutes: minutes(item.minutes),
      outcome, causes: reasonList(item.causes),
      verified: item.verified_at ? time(item.verified_at) : "—"
    };
  });
}

function phase(work) {
  return workName({
    soi: work?.job?.native_id, line: work?.job?.line, phase_kind: work?.kind
  });
}

function output(goal, policy) {
  const rows = goal.offplan;
  if (!rows?.length) return el("p", "no-data", rows ? "No off-plan output recorded." : "Off-plan details unavailable.");
  const weight = (goal.policy || policy)?.attainment_weight;
  const credited = weight == null ? "Credited" : "Credited at " + share(weight);
  return table("offplan", "Verified work outside the plan", [
    ["job", "Work"], ["minutes", "Minutes"], ["credited", "Credit"], ["cause", "Reasons"], ["at", "Effective at"]
  ], rows, item => ({
    job: phase(item.phase), minutes: minutes(item.standard_person_minutes),
    credited: item.no_plan ? "No plan" : item.credited === true ? credited :
      item.credited === false ? "Not credited · Out of sequence by choice" : TEXT.unknown,
    cause: reasonList(item.reasons), at: time(item.effective_at)
  }));
}

function violations(goal) {
  const rows = goal.oos;
  if (!rows?.length) return el("p", "no-data", rows ? "No sequence events recorded." : "Sequence evidence unavailable.");
  return table("sequence", "Out-of-sequence work", [
    ["job", "Work"], ["classification", "Classification"], ["minutes", "Affected time"],
    ["charge", "Treatment"], ["at", "Effective at"]
  ], rows, item => ({
    job: phase(item.work), classification: label(item.classification), minutes: minutes(item.affected_spm),
    charge: item.charged_once === true ? "Charged once" :
      item.charged_once === false ? "Evidence only" : TEXT.unknown,
    at: time(item.effective_at)
  }));
}

function goalPanel(goal, policy) {
  const c = goal.components || {};
  const {card, top} = panel(goal.team + " · Shift goal", "Unit outcomes and approved changes in standard person-minutes");
  card.dataset.goalId = goal.goal_id;
  card.dataset.testid = "shift-goal";
  const score = el("span", "shift-score", scoreText(goal));
  score.dataset.metric = "score";
  top.append(score);
  const stats = metrics([
    ["grade", "Grade", goal.grade ?? "—", label(goal.status), "award"],
    ["base-score", "Base", number(c.base), "Before sequence charge", "forecast"],
    ["attainment", "Attainment A", share(goal.attainment_a ?? c.attainment_a), "Includes credited extra", "target"],
    ["adherence", "Adherence H", share(goal.adherence_h ?? c.adherence_h), "Done on plan", "plan"]
  ]);
  stats.classList.remove("surface");
  card.append(stats, explanation(goal, policy));
  if (goal.details || !goal.units) {
    const code = goal.details || "DETAILS_UNAVAILABLE";
    const expired = code === "DETAILS_EXPIRED";
    card.append(stateCard("unknown", [{
      code, message: expired ? "Job-level evidence expired after 90 days." : "This evaluation has no unit details.",
      next_action: "View the retained job summaries in Compare periods."
    }]));
    return card;
  }
  card.append(goal.units.length ? units(goal) : el("p", "no-data", "No planned units in this evaluation."));
  const evidence = detail("Off-plan output and sequence evidence", [
    el("h3", null, "Off-plan output"), output(goal, policy),
    el("h3", null, "Out-of-sequence work"), violations(goal)
  ]);
  evidence.className = "shift-disclosure";
  card.append(evidence);
  return card;
}

export async function render(host, params, api) {
  const context = api.context.data;
  const current = filters(params, context);
  const selection = picker(context, current);
  let result;
  try {
    result = await api.get("performance?" + current.query);
  } catch (error) {
    if (api.signal.aborted) return;
    if (error.status !== 404 || error.code !== "NOT_FOUND") {
      host.append(el("h1", null, title), selection, failure(error));
      return;
    }
    present(host, title, {
      status: "empty", reasons: [{
        code: "NO_EVALUATION", message: "There is no evaluation for this shift.",
        next_action: "Check another shift or review the claims below."
      }]
    }, selection);
  }
  if (result) {
    const visible = present(host, title, result, selection);
    if (result.status === "blocked") return;
    const data = result.data;
    if (visible && data.pooled && data.goals?.length) {
      host.append(pooled(result, current, context.scope.all_teams), diagnostics(data));
      for (const goal of data.goals) host.append(goalPanel(goal, data.policy));
    }
  }
  if (api.signal.aborted) return;
  const claims = el("div", "shift-claims");
  claims.dataset.testid = "claims";
  host.append(claims);
  try {
    await renderClaims(claims, current.query, api, result || null);
  } catch (error) {
    if (!api.signal.aborted) claims.replaceChildren(failure(error));
  }
}
