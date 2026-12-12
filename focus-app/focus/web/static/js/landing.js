import {api, fmtUtcAsSite} from "./core.js?v=1";

const main = document.getElementById("main");
const grid = document.getElementById("readiness");
const state = document.getElementById("context-state");
const asOf = document.getElementById("context-time");
const refresh = document.getElementById("refresh");
const form = document.querySelector(".signin");

// Keep normal link navigation available with JavaScript off or in a new tab.
if (form) {
  const select = form.elements.persona;
  const destination = form.elements.next;
  function requestSignIn() {
    const layout = destination.value.endsWith("/classic") ? "Classic" : "iOS";
    form.querySelector("p").textContent = "Choose a role to open the " + layout + " workspace.";
    select.focus();
  }
  document.querySelectorAll(".layout-chooser a, .hero a").forEach(link => {
    link.addEventListener("click", event => {
      if (event.metaKey || event.ctrlKey || event.shiftKey || event.altKey) return;
      event.preventDefault();
      destination.value = link.pathname;
      requestSignIn();
    });
  });
  if (new URLSearchParams(location.search).has("next")) requestSignIn();
}

function element(tag, text) {
  const node = document.createElement(tag);
  node.textContent = text;
  return node;
}

function metric(key, value, detail = "", id = null) {
  const card = grid.querySelector('[data-metric="' + key + '"]');
  const label = card.querySelector(".metric-value");
  label.textContent = value;
  card.querySelector(".metric-detail").textContent = detail;
  if (id) label.title = id;
  else label.removeAttribute("title");
}

function showMetrics({data, reasons}) {
  const missing = code => reasons.some(reason => reason.code === code);
  const source = data.source;
  const policy = data.policy;
  const unavailable = form && !source && !data.plans ? "Sign in to view" : "Unknown";
  metric("source", source?.run_id ? "Captured" : missing("NO_SOURCE_RUN") ? "No run" : unavailable,
    fmtUtcAsSite(source?.cutoff_utc), source?.run_id);
  for (const purpose of ["EXECUTABLE", "FORECAST"]) {
    const plan = data.plans?.[purpose];
    if (plan?.plan_id) {
      metric(purpose, plan.manifest_ok === true ? "Verified" : "Unverified",
        fmtUtcAsSite(plan.accepted_at), plan.plan_id);
    } else {
      // The public NO_ACCEPTED_PLAN reason describes executable work only.
      const absent = purpose === "EXECUTABLE" && missing("NO_ACCEPTED_PLAN");
      const noHead = data.plans?.[purpose] === null && !missing("REPOSITORY_UNAVAILABLE");
      metric(purpose, absent || noHead ? "No plan" : unavailable);
    }
  }
  metric("policy", policy?.status || unavailable, policy?.hash_prefix, policy?.policy_id);
  const scope = document.getElementById("workspace-scope");
  if (scope) scope.textContent = data.scope?.label || "";
}

function showState(envelope) {
  const {status, reasons, source_run_id, plan_id, purpose, policy_id, evaluation_id, as_of_utc} = envelope;
  state.dataset.state = status;
  state.setAttribute("role", "status");
  state.replaceChildren();
  const time = fmtUtcAsSite(as_of_utc);
  asOf.textContent = time ? "As of " + time : "";
  if (status === "ready") {
    const bindings = element("p", [
      ["Source", source_run_id], ["Plan", plan_id], ["", purpose], ["Policy", policy_id],
      ["Evaluation", evaluation_id], ["As of", time]
    ].filter(([, value]) => value).map(pair => pair.join(" ").trim()).join(" · "));
    if (!bindings.textContent) bindings.textContent = "Sign in to see publication details.";
    bindings.dataset.testid = "bindings";
    state.append(bindings);
    return;
  }
  if (!reasons.length) {
    state.append(element("p", form ? "Sign in to view publication details." : "Publication status is " + status + "."));
  }
  for (const reason of reasons) {
    const row = document.createElement("div");
    row.append(element("code", reason.code),
      element("p", [reason.message, reason.next_action].filter(Boolean).join(" ")));
    state.append(row);
  }
}

async function loadStatus() {
  refresh.disabled = true;
  main.setAttribute("aria-busy", "true");
  grid.setAttribute("aria-busy", "true");
  state.dataset.state = "loading";
  state.replaceChildren(element("p", "Checking publication status…"));
  try {
    const envelope = await api("context");
    showMetrics(envelope);
    showState(envelope);
  } catch (error) {
    for (const card of grid.children) metric(card.dataset.metric, "Unknown");
    asOf.textContent = "";
    state.dataset.state = "error";
    state.setAttribute("role", "alert");
    state.replaceChildren(element("strong", [error.status, error.code].filter(Boolean).join(" · ")),
      element("p", error.message || "Could not load publication status."));
    if (error.requestId) state.append(element("code", "Request ID " + error.requestId));
  } finally {
    grid.setAttribute("aria-busy", "false");
    main.setAttribute("aria-busy", "false");
    refresh.disabled = false;
  }
}

refresh.addEventListener("click", loadStatus);
loadStatus();
