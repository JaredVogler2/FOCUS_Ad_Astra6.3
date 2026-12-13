import {badge, el, fmtNumber, present, time} from "./common.js?v=1";
import {panel, table} from "./widgets.js?v=1";
import {aircraftLink, counts, empty, identifier, link} from "./fleet-widgets.js?v=1";

function ledger(row) {
  if (!row.changes?.length) return row.changes ? "No changes" : "unknown";
  const details = el("details", "fleet-ledger");
  details.append(el("summary", null, "Changes for line " + row.line));
  details.addEventListener("toggle", () => {
    if (!details.open || details.childElementCount > 1) return;
    if (row.changes_truncated) {
      details.append(el("p", "subtle", "Showing recent decisions only."), link("Confirmed changes", "history"));
    }
    details.append(table("changes-" + row.line, "Change ledger for line " + row.line, [
      ["observed_at", "Observed"], ["decision", "Decision"], ["projection", "Projection"],
      ["delta", "Δ days"], ["from", "From version"], ["plan", "Plan"]
    ], row.changes, c => ({
      observed_at: time(c.observed_at), decision: badge(c.decision), projection: c.raw_projection,
      delta: fmtNumber(c.delta_days), from: fmtNumber(c.from_version), plan: identifier(c.plan_id)
    })));
  });
  return details;
}

export async function render(host, params, api) {
  const result = await api.get("commitments");
  if (!present(host, "Commitments", result, link("Fleet delivery", "management"))) return;
  const {delivery, tasks, task_outcomes: outcomes} = result.data;
  if (!delivery && !tasks) return;
  const first = panel("Delivery commitments", "Compare the committed date with the latest projection. Expand a ledger for the decision history.");
  first.card.append(delivery?.length ? table("delivery", "Delivery commitment by aircraft", [
    ["line", "Line"], ["decision", "Last decision"], ["current", "Current"], ["original", "Original"],
    ["projection", "Raw projection"], ["pending", "Pending"], ["confirmations", "Confirmations"],
    ["risk", "Risk"], ["alert", "Safety alert"], ["ledger", "Change ledger"]
  ], delivery, r => ({
    line: aircraftLink(r.line), decision: badge(r.last_decision), original: r.original_date,
    current: r.current_date, projection: r.raw_projection, pending: r.pending_date ?? "—",
    confirmations: fmtNumber(r.confirmation_count), risk: r.risk ?? "—", alert: r.safety_alert ?? "—",
    ledger: ledger(r)
  })) : empty("No delivery commitments recorded for this plan."));
  const second = panel("Task commitments", "Three-day defense checks the exact slot and crew first, then another crew in the same slot, then a minimal move.");
  if (Object.keys(outcomes || {}).length) second.card.append(counts(outcomes, "task_outcomes"));
  second.card.append(tasks?.length ? table("task-commitments", "Three-day commitment defense", [
    ["line", "Line"], ["job", "Job"], ["day", "Day offset"], ["outcome", "Outcome"],
    ["first", "Attempt 1"], ["second", "Attempt 2"], ["reason", "Reason"], ["plan", "Plan"]
  ], tasks, r => ({
    line: aircraftLink(r.line), job: identifier(r.job), day: fmtNumber(r.day_offset),
    outcome: badge(r.outcome), first: r.attempt1, second: r.attempt2,
    reason: r.reason, plan: identifier(r.plan_id)
  })) : empty("No task commitments recorded for this plan."));
  host.append(first.card, second.card);
}
