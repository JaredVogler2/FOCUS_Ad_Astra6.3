import {badge, button, el, failure, label, pollRun, stateCard, TEXT} from "./common.js?v=1";
import {detail, table} from "./widgets.js?v=1";

export function amendment(api, result, proposal) {
  const {team, shift_id, goal} = result.data;
  const form = el("form", "shift-amendment");
  const field = el("label", "filter");
  const reason = el("textarea");
  reason.name = "reason";
  reason.maxLength = 2000;
  reason.required = true;
  reason.rows = 3;
  reason.addEventListener("input", () => reason.setCustomValidity(""));
  field.append(el("span", null, "Reason for emergency work"), reason);
  const submit = el("button", "button primary", "Submit amendment");
  submit.type = "submit";
  const status = el("div", "amendment-status");
  status.setAttribute("role", "status");
  form.append(field, submit, status);
  let previous;
  form.addEventListener("submit", async event => {
    event.preventDefault();
    if (submit.disabled) return;
    const text = reason.value.trim();
    if (!text) {
      reason.setCustomValidity("Enter a reason.");
      reason.reportValidity();
      return;
    }
    if (previous?.text !== text) previous = {text, key: crypto.randomUUID()};
    submit.disabled = true;
    status.textContent = "Submitting amendment…";
    try {
      const reply = await api.post("amendments", {
        plan_id: result.plan_id, expected_version: goal.versions.amendments,
        change: {kind: "ADD_EMERGENCY_WORK", team, shift_id, phase_id: proposal.phase},
        reason: text, idempotency_key: previous.key
      });
      await pollRun(api, reply.data, status);
    } catch (error) {
      if (!api.signal.aborted) {
        status.replaceChildren(failure(error));
        if (error.code === "STALE_VERSION") status.append(button("Reload shift", "refresh", api.refresh));
      }
    } finally {
      submit.disabled = false;
    }
  });
  const control = detail("Propose", [form]);
  control.className = "shift-proposal";
  return control;
}

function explanationDetails(target, response, result) {
  if (response.status !== "ready") {
    target.append(stateCard(response.status, response.reasons));
    return;
  }
  if (response.plan_id !== result.plan_id) {
    target.append(stateCard("stale", [{message: "The explanation belongs to a different plan."}]));
    return;
  }
  const {items, audit, provider, outcome} = response.data;
  if (response.reasons?.length) target.append(stateCard(response.status, response.reasons));
  if (!items?.length) {
    target.append(el("p", null, "No explanation items available for this run."));
    return;
  }
  const records = new Map(result.data.actions.map(item => [item.assignment_id, item]));
  if (response.data.team !== result.data.team || response.data.shift_id !== result.data.shift_id ||
      items.some(item => !records.has(item.candidate_id))) {
    target.append(stateCard("stale", [{message: "Select the team and shift for this explanation."}]));
    return;
  }
  const banner = el("div", "explanation-heading");
  banner.append(el("h3", null, "Why this order?"), badge(outcome),
    el("span", "subtle", "Provider · " + (provider ?? TEXT.unknown)));
  target.append(banner);
  if (outcome === "FALLBACK") target.append(el("p", null, "The provider result was unavailable or could not be validated. Showing the original assignment facts."));
  target.append(table("explanation-items", "Why this order", [
    ["rank", "Rank"], ["job", "Work"], ["summary", "Explanation"], ["uncertainty", "Uncertainty"], ["claims", "Evidence"]
  ], items, item => {
    const record = records.get(item.candidate_id);
    const claims = el("div", "outcome");
    for (const claim of item.claims || []) {
      const text = [label(claim.metric_key), claim.value ?? TEXT.unknown, claim.unit].filter(value => value != null).join(" · ");
      claims.append(el("span", null, text), el("code", null, claim.evidence_id || TEXT.unknown));
    }
    const summary = el("div", "outcome", item.summary);
    if (item.reason_codes?.length) summary.append(el("span", "subtle", item.reason_codes.map(label).join(" · ")));
    const rank = item.claims?.find(claim => claim.metric_key === "rank")?.value;
    return {
      rank, job: record.soi || record.job, summary, uncertainty: label(item.uncertainty),
      claims: claims.hasChildNodes() ? detail("Evidence (" + item.claims.length + ")", [claims]) : TEXT.unknown
    };
  }));
  const hashes = Object.entries(audit || {}).filter(([key]) => key.endsWith("_sha")).map(([name, value]) =>
    el("code", null, label(name) + " · " + (value || TEXT.unknown)));
  if (hashes.length) target.append(detail("Audit hashes", hashes));
}

function runLink(run, result) {
  const {team, date, shift} = result.data;
  const link = el("a", "result-link", "Track explanation run");
  link.href = "#team-lead?" + new URLSearchParams({team, date, shift, run_id: run.run_id});
  return link;
}

async function follow(api, result, run, target) {
  if (run.kind !== "explanation") {
    target.append(stateCard("blocked", [{message: "This run is not a work explanation."}]));
    return;
  }
  const status = el("div");
  target.replaceChildren(runLink(run, result), status);
  await pollRun({...api, refresh: async () => {
    const check = await api.get("runs/" + encodeURIComponent(run.run_id));
    const id = check.data.result_receipt?.explanation_id;
    if (!id) {
      target.append(el("p", null, "This run has no explanation receipt."));
      return;
    }
    const response = await api.get("explanations/" + encodeURIComponent(id));
    if (!api.signal.aborted) {
      status.remove();
      explanationDetails(target, response, result);
    }
  }}, run, status);
}

export function explain(api, result, target, runId) {
  const ids = result.data.actions.slice(0, 5).map(item => item.assignment_id);
  let key;
  const control = button("Why this order?", null, async () => {
    if (control.disabled) return;
    control.disabled = true;
    target.textContent = "Requesting explanation…";
    key ??= crypto.randomUUID();
    try {
      const response = await api.post("explanations", {
        plan_id: result.plan_id, candidate_ids: ids, locale: "en-US", idempotency_key: key
      });
      await follow(api, result, response.data, target);
    } catch (error) {
      if (!api.signal.aborted) target.replaceChildren(failure(error));
    } finally {
      control.disabled = false;
    }
  });
  control.title = "Explain the first " + ids.length + " assignments";
  if (runId) {
    control.disabled = true;
    api.get("runs/" + encodeURIComponent(runId))
      .then(read => follow(api, result, read.data, target))
      .catch(error => { if (!api.signal.aborted) target.replaceChildren(failure(error)); })
      .finally(() => { control.disabled = false; });
  }
  return control;
}
