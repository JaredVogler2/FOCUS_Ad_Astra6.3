import {badge, el, present, time} from "./common.js?v=1";
import {metrics} from "./widgets.js?v=1";
import {records, reference, scoreText} from "./records.js?v=1";

export async function render(host, params, api) {
  const cursor = params.get("cursor");
  const result = await api.get("history" + (cursor ? "?" + new URLSearchParams({cursor}) : ""));
  const controls = el("div", "pickers");
  if (cursor) {
    const start = el("a", "text-button", "First page");
    start.href = "#history";
    controls.append(start);
  }
  if (!present(host, "History", result, controls) || !result.data?.plans) return;
  const d = result.data;
  host.append(metrics([
    ["plans", "Accepted plans", d.plans.length, "This page", "plan"],
    ["revisions", "Evaluations", d.revisions?.length, "This page", "rows"],
    ["corrections", "Corrections", d.corrections, "All authorized shifts", "forecast"],
    ["changes", "Delivery changes", d.delivery_changes?.length, "This page", "plane"]
  ]));
  records(host, "accepted-plans", "Accepted plans", "Expand an identifier to see the full publication reference.", d.plans,
    [["purpose", "Purpose"], ["head", "Head version"], ["accepted", "Accepted"], ["id", "Plan"]],
    r => ({purpose: badge(r.purpose), head: r.head_version, accepted: time(r.accepted_at, false, true), id: reference(r.plan_id)}));
  records(host, "revisions", "Evaluation revisions", "Earlier values remain visible after a correction.", d.revisions,
    [["team", "Team"], ["shift", "Shift"], ["revision", "Revision"], ["score", "Score"],
      ["status", "Status"], ["at", "Known at"], ["id", "Evaluation"], ["prior", "Supersedes"]],
    r => ({team: r.team, shift: r.shift_id, revision: r.revision, score: scoreText(r),
      status: badge(r.current ? "current" : "superseded"), at: time(r.knowledge_time_utc, false, true),
      id: reference(r.evaluation_id), prior: r.supersedes ? reference(r.supersedes) : "—"}));
  const top = records(host, "delivery-changes", "Delivery changes", "Confirmed changes to the committed date.", d.delivery_changes,
    [["line", "Aircraft line"], ["decision", "Decision"], ["at", "Observed"], ["id", "Plan"]],
    r => ({line: r.line, decision: badge(r.decision), at: time(r.observed_at, false, true), id: reference(r.plan_id)}));
  const commits = el("a", "text-button", "View commitments");
  commits.href = "#commitments";
  top.append(commits);
  if (result.next_cursor) {
    const next = el("a", "button secondary", "Next page");
    next.href = "#history?" + new URLSearchParams({cursor: result.next_cursor});
    host.append(next);
  }
}
