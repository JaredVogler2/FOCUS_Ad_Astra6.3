import {
  badge, button, el, failure, fmtMinutes, fmtNumber, label, pollRun, present, stateCard, TEXT, time
} from "./common.js?v=1";
import {detail, panel, table} from "./widgets.js?v=1";
import {linePicker, pageFilters, pageLinks, project, why} from "./support.js?v=1";

function jobLabel(row) {
  const box = el("div", "job");
  box.append(project(row.line, row.job, row.soi || row.job),
    el("span", "subtle", ["Line " + row.line, row.team].filter(Boolean).join(" · ")));
  return box;
}

export function proposal(api) {
  const {card, top} = panel("Propose an IE review", "Only the review request is recorded. Issued goals stay frozen.");
  card.hidden = true;
  const form = el("form", "ie-form");
  form.dataset.testid = "ie-proposal";
  const target = el("div", "job");
  top.append(target);
  const field = (name, title, tag, limit) => {
    const wrapper = el("label", "filter");
    const control = el(tag);
    control.required = true;
    control.name = name;
    if (limit) control.maxLength = limit;
    if (tag === "textarea") control.rows = 3;
    control.addEventListener("input", () => control.setCustomValidity(""));
    wrapper.append(el("span", null, title), control);
    form.append(wrapper);
    return control;
  };
  const revision = field("standard_revision", "Standard revision", "input", 64);
  const kind = field("proposal_kind", "Proposal kind", "select");
  for (const value of ["DURATION", "CREW_DEMAND", "CERT_REQUIREMENT", "PRECEDENCE", "DATA_DEFECT"]) {
    kind.add(new Option(label(value), value));
  }
  field("proposed_correction", "Proposed correction", "textarea", 2000);
  field("reason", "Reason", "textarea", 2000);
  let previous, job, item, pending = false, payload, key;
  const submit = el("button", "button primary", "Submit review");
  submit.type = "submit";
  const cancel = button("Cancel", null, () => {
    card.hidden = true;
    previous?.focus();
  });
  const status = el("div", "command-state");
  status.setAttribute("role", "status");
  const actions = el("div", "pickers");
  actions.append(submit, cancel);
  form.append(actions);
  card.append(form, status);
  form.addEventListener("submit", async event => {
    event.preventDefault();
    if (pending || !job) return;
    const fields = Object.fromEntries(new FormData(form));
    for (const [name, value] of Object.entries(fields)) {
      if (!value.trim()) {
        const input = form.elements.namedItem(name);
        input.setCustomValidity("Enter a value.");
        input.reportValidity();
        return;
      }
    }
    const body = {job_id: job, ...fields};
    const next = JSON.stringify(body);
    // Keep the key on a retry if the original acknowledgement was lost.
    if (payload !== next) key = crypto.randomUUID();
    payload = next;
    submit.disabled = cancel.disabled = pending = true;
    try {
      const receipt = await api.post("ie-reviews", {...body, idempotency_key: key});
      await pollRun(api, receipt.data, status);
    } catch (error) {
      if (!api.signal.aborted) status.replaceChildren(failure(error));
    } finally {
      submit.disabled = cancel.disabled = pending = false;
    }
  });
  function open(row, source) {
    if (!pending) {
      const nextItem = row.event_id || (row.evaluation_id ? row.evaluation_id + "/" + row.phase : null);
      if (job !== row.job || item !== nextItem) {
        form.reset();
        for (const input of form.elements) input.setCustomValidity("");
        revision.value = row.revision || "";
        if (row.proposal_kind) kind.value = row.proposal_kind;
        status.replaceChildren();
      }
      job = row.job;
      item = nextItem;
      previous = source;
      target.replaceChildren(jobLabel(row));
      card.hidden = false;
    }
    if (!card.isConnected) return;
    card.scrollIntoView({block: "center"});
    if (!pending) revision.focus({preventScroll: true});
  }
  return {card, open};
}

export function reviewAction(row, editor) {
  if (!editor) return "View only";
  return button("Propose review", null, event => editor.open(row, event.currentTarget), "button secondary ie-action");
}

function standards(host, data, editor) {
  const jobs = new Map((data.durations || []).map(r => [r.job, r]));
  const review = panel("Review queue", "Exceptions in this page of standards. Opening the form does not submit a review.");
  if (data.review_queue?.length) review.card.append(table("review-queue", "Standards requiring review", [
    ["job", "Job or team"], ["reason", "Reason"], ["source", "Source evidence"], ["action", "Action"]
  ], data.review_queue, item => {
    const row = jobs.get(item.job) || item;
    const evidence = el("div", "job");
    if (item.provenance) evidence.append(detail("Source record", [el("code", null, item.provenance)]));
    else evidence.textContent = TEXT.unknown;
    if (item.kind === "TEAM_AUTHORITY") {
      const team = el("div", "job");
      team.append(el("strong", null, item.team || TEXT.unknown),
        el("span", null, label(item.basis) + " · " + fmtNumber(item.count) + " people"));
      return {job: team, reason: why(item.reasons), source: evidence, action: "Check roster authority"};
    }
    return {job: jobLabel(row), reason: why(item.reasons), source: evidence, action: reviewAction(row, editor)};
  }));
  else review.card.append(el("p", "no-data", "No standards flagged on this page."));
  host.append(review.card);

  const durations = panel("Duration standards", "Admitted observations and crew demand by job.");
  if (jobs.size) durations.card.append(table("duration-standards", "Duration standards", [
    ["job", "Job"], ["basis", "Basis"], ["elapsed", "Elapsed"], ["crew", "Crew demand"],
    ["statistic", "Statistic"], ["n", "Sample size"], ["window", "Sample window"], ["action", "Action"]
  ], data.durations, row => {
    const window = el("div", "outcome");
    if (row.sample_start_utc || row.sample_end_utc) window.append(time(row.sample_start_utc), time(row.sample_end_utc));
    else window.textContent = "—";
    return {job: jobLabel(row), basis: label(row.basis), elapsed: fmtMinutes(row.elapsed),
      crew: fmtNumber(row.crew_demand), statistic: row.statistic ?? "—", n: fmtNumber(row.n),
      window, action: reviewAction(row, editor)};
  }));
  else durations.card.append(el("p", "no-data", "No jobs match this selection."));
  host.append(durations.card);
  const requirements = panel("Certificate requirements", "Each group requires one of its listed certificates.");
  if (data.requirements?.length) requirements.card.append(table("requirements", "Certificate census", [
    ["job", "Job"], ["state", "Census state"], ["groups", "Certificate groups"]
  ], data.requirements, r => ({
    job: jobLabel(jobs.get(r.job) || r), state: badge(r.census_state),
    groups: r.groups?.length ? r.groups.map(g => (g.options || []).join(" or ")).join(" + ") :
      r.census_state === "AFFIRMATIVELY_NONE" ? "None required" : TEXT.unknown
  })));
  else requirements.card.append(el("p", "no-data", "No certificate evidence available."));
  host.append(requirements.card);
  const authority = panel("Team authority", "Review ties and department fallbacks before relying on an inferred team.");
  if (data.inference?.length) authority.card.append(table("team-authority", "Team authority and inference", [
    ["team", "Team"], ["authority", "Effective basis"], ["basis", "Inference basis"], ["tie", "Tie"], ["people", "People"], ["review", "Review reason"]
  ], data.inference, r => ({team: r.team || TEXT.unknown, authority: label(r.effective_basis), basis: label(r.basis), tie: r.tie == null ? TEXT.unknown : r.tie ? "Yes" : "No",
    people: fmtNumber(r.count), review: r.review ? label(r.review) : "—"})));
  else authority.card.append(el("p", "no-data", "No team authority evidence available."));
  host.append(authority.card);
}

function repeatPanel(report, editor, params) {
  const {card} = panel("Repeat-miss jobs",
    "Repeated misses or duration-overrun claims across at least three team-shifts in 14 days. Reviews require a proposal.");
  if (report.error) card.append(failure(report.error));
  else {
    const data = report.data?.diagnostics?.executability;
    const candidates = data?.repeat_miss_jobs;
    if (data?.repeat_miss_start && data?.repeat_miss_end) {
      card.append(el("p", "subtle", [report.data.node, data.repeat_miss_start + " to " + data.repeat_miss_end,
        data.repeat_miss_count == null ? null : fmtNumber(data.repeat_miss_count) + " candidates"].filter(Boolean).join(" · ")));
    }
    if (report.reasons?.length) card.append(stateCard(report.status, report.reasons));
    if (candidates?.length) card.append(table("repeat-misses", "Repeat misses for review", [
      ["soi", "Shop order"], ["action", "Action"]
    ], candidates, soi => {
      const choose = button(editor ? "Propose review" : "View standards", null, () => {
        location.hash = "ie?" + new URLSearchParams({soi, action: editor ? "propose" : "inspect"});
      }, "button secondary ie-action");
      return {soi, action: choose};
    }));
    else card.append(el("p", "no-data", candidates ? "No repeat misses on this page." : "Repeat-miss evidence unavailable."));
    if (data?.repeat_miss_page > 1 || data?.repeat_miss_pages > 1) {
      const nav = el("nav", "support-pages");
      nav.setAttribute("aria-label", "Repeat misses");
      function link(title, page) {
        const query = new URLSearchParams(params);
        query.set("repeat_miss_page", page);
        const node = el("a", "button secondary", title);
        node.href = "#ie?" + query;
        nav.append(node);
      }
      if (data.repeat_miss_page > 1) link("First candidates", 1);
      if (data.repeat_miss_page < data.repeat_miss_pages) link("Next candidates", data.repeat_miss_page + 1);
      card.append(nav);
    }
  }
  return card;
}

function submitted(report, jobs) {
  const {card} = panel("Submitted reviews", "Review requests recorded by the worker.");
  if (report.error) card.append(failure(report.error));
  else if (report.data?.reviews?.length) card.append(table("ie-reviews", "Recorded IE reviews", [
    ["job", "Job"], ["kind", "Proposal kind"], ["revision", "Standard revision"],
    ["date", "Requested"], ["issued", "Affects issued goals"]
  ], report.data.reviews, row => {
    const found = jobs.find(item => item.job === row.job_id);
    return {job: found ? jobLabel(found) : el("div", "job", row.job_id),
      kind: label(row.kind), revision: row.standard_revision, date: time(row.requested_at),
      issued: row.affects_issued_goals === false ? "No" : row.affects_issued_goals === true ? "Yes" : TEXT.unknown};
  }));
  else if (report.reasons?.length) card.append(stateCard(report.status, report.reasons));
  else card.append(el("p", "no-data", "No submitted reviews."));
  return card;
}

export async function render(host, params, api) {
  const query = pageFilters(params);
  if (params.get("soi")) query.set("soi", params.get("soi"));
  const report = await api.get("standards?" + query);
  if (!present(host, "Industrial Engineering", report, linePicker("ie", params, api)) || !report.data?.durations) return;
  const {scope, identity} = api.context.data;
  const editor = identity.grants.includes("IE") ? proposal(api) : null;
  const canRead = ["IE", "team_lead", "manager"].some(g => identity.grants.includes(g));
  const read = path => api.get(path).catch(error => ({error}));
  const group = scope.all_teams ? "level=business_unit" : "level=team&node=" + encodeURIComponent(scope.teams[0]);
  const page = encodeURIComponent(params.get("repeat_miss_page") || "1");
  const [reviews, repeats] = await Promise.all([
    canRead ? read("ie-reviews") : null, read("performance/rollup?period=rolling30&repeat_miss_page=" + page + "&" + group)
  ]);
  if (query.has("soi")) {
    const matches = report.data.durations;
    const filter = panel("Shop order " + query.get("soi"),
      matches.length ? "Confirm the aircraft and revision before submitting." : "No matching jobs in the current plan.");
    const clear = el("a", "button secondary", "All standards");
    clear.href = "#ie";
    filter.top.append(clear);
    host.append(filter.card);
    // A repeated SOI can span many lines. Resolve it against the scoped
    // standards before opening the form. Ambiguous matches require selection.
    if (editor && params.get("action") === "propose" && matches.length === 1 && !report.next_cursor) {
      editor.open(matches[0], clear);
    }
  }
  if (editor) host.append(editor.card);
  host.append(repeatPanel(repeats, editor, params));
  standards(host, report.data, editor);
  host.append(pageLinks("ie", query, report));
  if (reviews) host.append(submitted(reviews, report.data.durations));
}
