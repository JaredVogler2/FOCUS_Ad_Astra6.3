import {badge, el, fmtMoneyOrUnknown, fmtNumber, label, present, time} from "./common.js?v=1";
import {panel, table} from "./widgets.js?v=1";
import {
  aircraftLink, comparePlan, criticalityPanel, empty, factList, lines, link, optional, projectionScope, supplement
} from "./fleet-widgets.js?v=1";

function totals(plan, purpose) {
  const coverage = plan.complete_fleet == null ? "Coverage unknown" :
    plan.complete_fleet ? "Complete fleet" : "Incomplete fleet";
  const {card, top} = panel(label(purpose) + " costs", "Late delivery · USD");
  card.dataset.purpose = purpose;
  top.append(badge(coverage));
  const fields = [
    ["known_total_cents", "Known total"], ["conditional_total_cents", "Conditional total"],
    ["controllable_known_cents", "Controllable known"], ["unavoidable_cents", "Unavoidable"]
  ];
  card.append(factList([
    ...fields.map(([field, name]) => [purpose + "." + field, name, fmtMoneyOrUnknown(plan[field])]),
    [null, "Unknown lines", lines(plan.unknown_lines)]
  ]));
  return card;
}

export async function render(host, params, api) {
  if (!api.context.data.capabilities?.economics) {
    present(host, "Economics", {...api.context, status: "blocked", reasons: [{
      code: "ECONOMICS_RESTRICTED", message: "Economics are withheld for your grants",
      next_action: "Open Management to review aircraft status."
    }]}, link("Fleet delivery", "management"));
    return;
  }
  const [result, criticality] = await Promise.all([api.get("economics"), optional(api, "criticality")]);
  if (!present(host, "Economics", result, link("Objective & Readiness", "objective"))) return;
  const data = result.data;
  if (!data.plans) return;
  const group = el("div", "fleet-pair");
  for (const purpose of ["EXECUTABLE", "FORECAST"]) {
    if (data.plans[purpose]) group.append(totals(data.plans[purpose], purpose));
  }
  if (group.childElementCount) host.append(projectionScope(api.context.data.capabilities.economics), group);
  const {card} = panel("Terms", "The owner’s airline economic proxy per customer airline and minor model. Assumed rates are planning estimates.");
  if (data.terms_note) card.append(empty(data.terms_note));
  card.append(el("h3", "fleet-subhead", label(data.purpose) + " by line · USD"));
  card.append(data.lines?.length ? table("economics", "Late-delivery exposure by aircraft", [
    ["line", "Line"], ["basis", "Authority"], ["rate", "Daily rate"], ["due", "Due"], ["finish", "Finish"],
    ["minutes", "Late min"], ["state", "Cost state"], ["reason", "Reason"],
    ["unavoidable", "Unavoidable"], ["controllable", "Controllable"], ["marginal", "Marginal day"]
  ], data.lines, (r, tr) => {
    tr.dataset.line = r.line;
    return {
      line: aircraftLink(r.line), basis: badge(r.rate_authority), rate: fmtMoneyOrUnknown(r.daily_rate_cents),
      due: time(r.due_utc), finish: time(r.finish_utc), minutes: fmtNumber(r.minutes_late),
      state: badge(r.cost_state), reason: r.reason ?? "—", unavoidable: fmtMoneyOrUnknown(r.unavoidable_cents),
      controllable: fmtMoneyOrUnknown(r.controllable_cents), marginal: fmtMoneyOrUnknown(r.marginal_day_cents)
    };
  }) : empty("No aircraft terms returned."));
  host.append(card, supplement(comparePlan(criticality, data.plans.FORECAST?.plan_id), r => criticalityPanel(r, true)));
}
