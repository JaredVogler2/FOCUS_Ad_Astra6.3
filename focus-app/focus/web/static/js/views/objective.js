import {badge, el, fmtNumber, label, present, stateCard, time} from "./common.js?v=1";
import {panel, table} from "./widgets.js?v=1";
import {
  comparePlan, criticalityPanel, empty, factList, gapsPanel, issues, link, optional, projectionScope,
  sectionState, supplement, yesNo
} from "./fleet-widgets.js?v=1";

function breakdown(card, values, title, prefix) {
  const entries = Object.entries(values || {}).sort((a, b) => b[1] - a[1]);
  card.append(el("h3", "fleet-subhead", title));
  if (!entries.length) {
    card.append(empty(values ? "No reasons reported." : "Reason counts unavailable."));
    return;
  }
  const list = el("dl", "fleet-breakdown");
  for (const [reason, count] of entries) {
    const row = el("div");
    const dd = el("dd", null, fmtNumber(count));
    dd.dataset.metric = prefix + "." + reason;
    row.append(el("dt", null, reason), dd);
    list.append(row);
  }
  card.append(list);
}

function planCard(plan, purpose) {
  const {card, top} = panel(label(purpose), plan?.message);
  card.dataset.purpose = purpose;
  if (!plan) {
    card.append(stateCard("unknown", [{message: "No objective report for this plan."}]));
    return card;
  }
  const steering = badge(plan.cost_steering);
  steering.dataset.steering = plan.cost_steering;
  top.append(steering);
  const fields = [
    ["aircraft", "Aircraft"], ["cost_known", "Costs known"], ["rate_known", "Rates known"],
    ["due_date_known", "Due dates known"], ["finish_known", "Known finishes"],
    ["finish_conditional", "Conditional"], ["finish_unknown", "Unknown finishes"],
    ["unplanned_open_jobs", "Unplanned open jobs"]
  ];
  const prefix = "plans." + purpose + ".";
  card.append(factList(fields.map(([key, name]) => [prefix + key, name, fmtNumber(plan[key])])), issues(plan));
  breakdown(card, plan.cost_unknown_by_reason, "Unknown costs", prefix + "cost_unknown_by_reason");
  breakdown(card, plan.unplanned_open_jobs_by_reason, "Why work is unplanned", prefix + "unplanned_open_jobs_by_reason");
  return card;
}

function history(result, window) {
  const {card} = panel("Pre-shift window history", window?.note);
  if (window) {
    card.append(factList([
      ["window.budget_minutes", "Budget (min)", fmtNumber(window.budget_minutes)],
      ["window.minutes_used", "Minutes used", window.minutes_used],
      [null, "Within budget", yesNo(window.within_budget)], [null, "After shift start", yesNo(window.late)]
    ]));
  }
  if (!sectionState(card, result)) return card;
  const runs = result.data.runs;
  card.append(runs?.length ? table("window-history", "Pre-shift run timing", [
    ["shift", "Target shift"], ["cut", "Data cut"], ["minutes", "Minutes used"],
    ["budget", "Within budget"], ["late", "After shift start"], ["status", "Run"]
  ], runs, r => ({
    shift: r.target_shift, cut: time(r.cutoff_utc), minutes: r.window_minutes_used,
    budget: yesNo(r.within_budget), late: yesNo(r.accepted_after_shift_start), status: badge(r.status)
  })) : empty("No run history available."));
  return card;
}

export async function render(host, params, api) {
  const code = params.get("code");
  const path = code ? "readiness-gaps?" + new URLSearchParams({code}) : "readiness-gaps";
  const ctx = api.context.data;
  const runsAllowed = ctx.identity.grants.some(g => ["manager", "source_worker", "signer", "IE"].includes(g));
  const [response, criticality, gaps, pipeline] = await Promise.all([
    api.get("objective"), optional(api, "criticality"), optional(api, path),
    runsAllowed ? optional(api, "pipeline-runs") : null
  ]);
  const show = present(host, "Objective & Readiness", response, link("Fleet delivery", "management"));
  const {plans, window} = response.data;
  const readiness = supplement(gaps, r => gapsPanel(r, {code}));
  if (code) host.append(readiness);
  if (show && plans) {
    if (plans.EXECUTABLE || plans.FORECAST) host.append(projectionScope(ctx.capabilities?.economics));
    const group = el("div", "fleet-pair");
    group.append(planCard(plans.EXECUTABLE, "EXECUTABLE"), planCard(plans.FORECAST, "FORECAST"));
    host.append(group);
  }
  if (!code) host.append(readiness);
  if (show) host.append(supplement(comparePlan(criticality, plans?.FORECAST?.plan_id),
    r => criticalityPanel(r, ctx.capabilities?.economics)));
  if (pipeline) host.append(supplement(pipeline, r => history(r, window)));
}
