import {badge, button, el, failure, fmtMoneyOrUnknown, fmtNumber, label, pollRun, present, stateCard, TEXT, time} from "./common.js?v=1";
import {metrics, panel} from "./widgets.js?v=1";
import {grid, minutes} from "./planning.js?v=1";

const types = {
  virtual_staffing: "Virtual staffing", eta_forecast: "Parts arrival forecast",
  duration_statistic: "Duration statistic", daily_cost: "Daily cost", calendar_day: "Calendar day",
  travel_minutes: "Travel time", task_priority: "Task priority"
};
const fields = {
  team: "Team", date: "Date", shift: "Shift", add: "People to add", release_id: "Release ID",
  forecast_at: "Forecast at (ISO date and time with offset)", statistic: "Statistic", line: "Aircraft line",
  daily_rate_cents: "Daily rate (cents)", status: "Calendar status", changed_aircraft_minutes: "Travel minutes",
  job_id: "Job ID", rank: "Rank"
};
const pending = status => ["queued", "running"].includes(status);

export function canPlan(context) {
  return context.data.identity.grants?.some(g => g === "scenario_planner" || g === "manager");
}

export function budgetInput() {
  const box = el("label", "filter");
  const input = el("input");
  input.type = "number";
  input.value = "30";
  input.min = "1";
  input.max = "600";
  input.name = "budget_seconds";
  input.required = true;
  box.append(el("span", null, "Run budget (1–600 seconds)"), input);
  return box;
}

function anchor(key, id, title) {
  const link = el("a", "scenario-link", title);
  link.href = "#scenario?" + new URLSearchParams({[key]: id});
  return link;
}

export function submission(api, source, changes, budget, quick = false) {
  const area = el("div", "planning-actions");
  const status = el("div", "command-state");
  status.setAttribute("aria-live", "polite");
  let previous;
  const submit = button(quick ? "+1 virtual person" : "Run scenario", "branches", async () => {
    const form = submit.closest("form");
    if (!form.reportValidity() || submit.disabled) return;
    const body = {
      source_run_id: source, budget_seconds: Number(budget.querySelector("input").value),
      changes: changes()
    };
    const fingerprint = JSON.stringify(body);
    if (previous?.fingerprint !== fingerprint) previous = {fingerprint, key: crypto.randomUUID()};
    submit.disabled = true;
    status.textContent = "Submitting scenario…";
    try {
      const result = await api.post("scenarios", {...body, idempotency_key: previous.key});
      if (api.signal.aborted) return;
      const run = result.data;
      if (!run.run_id) {
        status.replaceChildren(stateCard(result.status, result.reasons));
        return;
      }
      const link = anchor("run_id", run.run_id, "Track scenario run");
      status.replaceChildren(link);
      location.hash = link.hash;
    } catch (error) {
      if (!api.signal.aborted) status.replaceChildren(failure(error));
    } finally {
      submit.disabled = false;
    }
  }, "button primary");
  area.append(submit);
  return {area, status, submit};
}

function selector(name, entries) {
  const select = el("select");
  select.name = name;
  for (const [value, title] of entries) select.add(new Option(title, value));
  return select;
}

function editor(name, schema, choices) {
  const wrap = el("label", "filter");
  const input = schema.enum ? selector(name, schema.enum.map(opt => [opt, opt])) : el("input");
  const number = schema.type === "integer";
  if (!schema.enum) {
    input.type = number ? "number" : schema.format === "date" ? "date" : "text";
    if (number) {
      input.min = schema.minimum;
      input.max = schema.maximum;
      input.value = schema.minimum;
    }
    if (name === "team") input.value = choices.default_team || choices.teams?.[0] || "";
    if (name === "date") input.value = choices.default_date || "";
    if (name === "shift") input.value = choices.default_shift || input.value;
    if (name === "line") input.value = choices.lines?.[0] || input.value;
    if (name === "forecast_at") input.placeholder = "YYYY-MM-DDThh:mm:ssZ";
    // HTML compiles patterns with the unicodeSets flag and requires escaped hyphens.
    if (schema.pattern) input.pattern = schema.pattern.replaceAll("-]", "\\-]");
  }
  input.name = name;
  input.required = true;
  const range = number ? " (" + schema.minimum + "–" + schema.maximum + ")" : "";
  wrap.append(el("span", null, fields[name] + range), input);
  return wrap;
}

function builder(api, schemas) {
  const box = panel("New scenario", "Test up to 20 changes together against the same data cut. The issued plan stays frozen.");
  const source = api.context.data.source?.run_id;
  const supported = Object.entries(types).filter(([name]) => schemas?.[name]);
  if (!canPlan(api.context) || !source || !supported.length) {
    const note = !canPlan(api.context) ? "Creating a scenario needs the scenario planner or manager grant." :
      !source ? "A completed source run is required." : "The change specifications are unavailable.";
    box.card.append(el("p", "no-data subtle", note));
    return box.card;
  }
  const form = el("form", "plan-form");
  const entries = el("div", "plan-entries");
  const add = button("Add change", null, () => appendChange(true));
  const budget = budgetInput();
  function renumber() {
    add.disabled = entries.children.length >= 20;
    Array.from(entries.children).forEach((field, i) => {
      field.querySelector("legend").textContent = "Change " + (i + 1);
      const remove = field.querySelector("button");
      remove.hidden = entries.children.length === 1;
      remove.setAttribute("aria-label", "Remove change " + (i + 1));
    });
  }
  function appendChange(focus) {
    const field = el("fieldset", "plan-fields");
    const type = selector("type", supported);
    const wrap = el("label", "filter");
    wrap.append(el("span", null, "Change type"), type);
    const parts = el("div", "plan-parts");
    const refresh = () => parts.replaceChildren(...Object.entries(schemas[type.value]).map(
      ([name, spec]) => editor(name, spec, api.context.data.choices || {})
    ));
    type.addEventListener("change", refresh);
    refresh();
    field.append(el("legend"), wrap, parts, button("Remove", "close", () => {
      field.remove();
      renumber();
      add.focus();
    }, "text-button"));
    entries.append(field);
    renumber();
    if (focus) type.focus();
  }
  appendChange(false);
  function changes() {
    return Array.from(entries.children, entry => Object.fromEntries(
      Array.from(entry.querySelectorAll("input,select"), input => [
        input.name, input.type === "number" ? Number(input.value) : input.value
      ])
    ));
  }
  const command = submission(api, source, changes, budget);
  command.area.prepend(add, budget);
  form.addEventListener("submit", event => { event.preventDefault(); command.submit.click(); });
  form.append(entries, command.area, command.status);
  box.card.append(form);
  return box.card;
}

function detailText(value) {
  if (value == null) return TEXT.unknown;
  if (Array.isArray(value)) return value.length ? value.map(detailText).join(" · ") : "None";
  if (typeof value !== "object") return String(value);
  return Object.entries(value).map(([key, v]) => label(key) + " " + detailText(v)).join(" · ");
}

function valid(value) {
  return value == null ? TEXT.unknown : value ? "Yes" : "No";
}

function scenarioChange(change) {
  const {type, ...values} = change;
  const parts = Object.entries(values).map(([field, value]) => (fields[field] || label(field)) + " " + detailText(value));
  return [types[type] || label(type), ...parts].join(" · ");
}

function validationReceipts(checks) {
  const node = el("dd");
  if (!checks || Array.isArray(checks)) {
    node.textContent = detailText(checks);
    return node;
  }
  for (const [name, check] of Object.entries(checks)) {
    if (!check) {
      node.append(el("p", null, label(name) + " · " + TEXT.unknown));
      continue;
    }
    const receipt = el("details");
    receipt.append(el("summary", null, [label(name), fmtNumber(check.violations) + " violations",
      fmtNumber(check.required_skips) + " required skips"].join(" · ")),
      el("code", "subtle", check.validation_id || TEXT.unknown));
    node.append(receipt);
  }
  return node;
}

function comparison(host, result, money) {
  if (result.status !== "ready" || result.reasons?.length) host.append(stateCard(result.status, result.reasons));
  if (["empty", "blocked"].includes(result.status)) return;
  const data = result.data;
  const changes = data.changes;
  host.append(metrics([
    ["status", "Status", label(data.status), null, "branches"],
    ["changes", money ? "Changes" : "Visible changes", fmtNumber(changes?.length), null, "rows"],
    ["baseline_valid", "Baseline valid", valid(data.baseline_valid), null, "shield"],
    ["scenario_valid", "Scenario valid", valid(data.scenario_valid), null, "shield"]
  ]));
  const summary = panel("Scenario result", "SCENARIO ONLY — NOT A PLAN");
  const comparison = data.comparison;
  const details = el("dl", "plan-summary");
  const list = el("dd");
  if (changes?.length) {
    const group = changes.length > 2 ? el("details") : list;
    if (group !== list) {
      group.append(el("summary", null, changes.map(change => types[change.type] || label(change.type)).join(" · ")));
      list.append(group);
    }
    for (const change of changes) group.append(el("div", null, scenarioChange(change)));
  } else {
    list.textContent = money ? detailText(changes) : "No visible changes";
  }
  details.append(el("dt", null, money ? "Changes" : "Visible changes"), list);
  const notes = data.notes?.filter(note => note !== "SCENARIO_ONLY");
  if (notes?.length) details.append(el("dt", null, "Notes"), el("dd", null, detailText(notes)));
  for (const [key, value] of [
    ["Travel (min)", comparison?.travel], ["Overtime (min)", comparison?.ot],
    ["Commitments", comparison?.commitments]
  ]) details.append(el("dt", null, key), el("dd", null, detailText(value)));
  details.append(el("dt", null, "Validation receipts"), validationReceipts(comparison?.check_receipts));
  function cost(row, key) {
    if (!money) return "Withheld";
    const exact = key + "_cost_exact";
    const value = exact in row ? row[exact] : row[key + "_cost"];
    const amount = fmtMoneyOrUnknown(value);
    const reasons = row[key + "_cost_reasons"];
    if (value == null && reasons?.length) {
      const cell = el("span", "outcome");
      cell.append(el("span", null, amount), el("span", "subtle", reasons.map(label).join(" · ")));
      return cell;
    }
    return amount;
  }
  if (changes?.some(change => change.type === "daily_cost")) {
    details.append(el("dt", null, "Daily cost"), el("dd", null, "Scenario assumption only. Contract rates are unchanged."));
  }
  if (changes?.some(change => change.type === "virtual_staffing")) {
    details.append(el("dt", null, "Virtual support"), el("dd", null, "Synthetic people used only for this comparison."));
  }
  if (data.status === "TIMED_OUT") {
    details.append(el("dt", null, "Budget reached"), el("dd", null, "Comparison incomplete. No missing result was treated as zero."));
  }
  summary.card.append(details, el("h3", "scenario-caption", "Completion and cost by aircraft"),
    grid("scenario-result", "Completion and cost by aircraft", [
    ["line", "Line"], ["baseline", "Baseline finish"], ["scenario", "Scenario finish"],
    ["delta", "Time change"], ["baseline_cost", "Baseline cost"], ["scenario_cost", "Scenario cost"],
    ["delta_cost", "Cost change"]
  ], comparison?.lines, row => ({
    line: row.line, baseline: time(row.baseline_finish), scenario: time(row.scenario_finish),
    delta: minutes(row.delta_minutes), baseline_cost: cost(row, "baseline"), scenario_cost: cost(row, "scenario"),
    delta_cost: cost(row, "delta")
  }), "No aircraft were reported."));
  host.append(summary.card);
}

function tracker(api, run) {
  const box = panel("Scenario run");
  const status = el("div", "command-state");
  status.setAttribute("aria-live", "polite");
  const id = run.run_id;
  const link = anchor("run_id", id, "Run " + id);
  const action = el("div", "planning-actions");
  const controller = new AbortController();
  const signal = AbortSignal.any([api.signal, controller.signal]);
  async function reload() {
    if (api.signal.aborted) return;
    const {data} = await api.get("runs/" + encodeURIComponent(id));
    const scenario = data.result_receipt?.scenario_id;
    if (data.status === "completed" && scenario) location.hash = anchor("scenario_id", scenario, "").hash;
    else await api.refresh();
  }
  const cancel = button("Cancel run", "close", async () => {
    cancel.disabled = true;
    try {
      const {data} = await api.post("runs/" + encodeURIComponent(id) + "/cancel", {reason: "Cancelled from Scenario"});
      if (api.signal.aborted) return;
      if (pending(data.status)) cancel.textContent = "Cancellation requested";
      else {
        controller.abort();
        await reload();
      }
    } catch (error) {
      if (!api.signal.aborted) action.append(failure(error));
      cancel.disabled = false;
    }
  });
  box.top.append(link);
  if (pending(run.status)) action.append(cancel);
  if (run.status === "completed" && run.result_receipt?.scenario_id) {
    action.append(anchor("scenario_id", run.result_receipt.scenario_id, "View scenario result"));
  }
  box.card.append(status, action);
  if (pending(run.status)) {
    const get = async (path, timeout) => {
      const receipt = await api.get(path, timeout);
      signal.throwIfAborted();
      if (!pending(receipt.data.status)) cancel.hidden = true;
      return receipt;
    };
    void pollRun({...api, signal, get, refresh: reload}, run, status).catch(error => {
      if (!signal.aborted) status.replaceChildren(failure(error));
    });
  } else status.textContent = [label(run.status), run.error].filter(Boolean).join(" · ");
  return box.card;
}

export async function render(host, params, api) {
  const result = await api.get("scenarios");
  present(host, "Scenario", result, el("span", "plan-virtual", "SCENARIO ONLY — NOT A PLAN"));
  if (result.status === "blocked") return;
  const id = params.get("scenario_id");
  const run = params.get("run_id");
  if ((run && !/^WRK-[0-9a-f]{64}$/.test(run)) || (id && !/^SCN-[0-9a-f]{64}$/.test(id))) {
    host.append(el("p", "no-data subtle", "Invalid scenario link. Choose a stored scenario below."));
  } else if (run) {
    const receipt = await api.get("runs/" + encodeURIComponent(run));
    if (receipt.data.kind === "scenario") host.append(tracker(api, receipt.data));
  } else if (id) comparison(host, await api.get("scenarios/" + encodeURIComponent(id)), canPlan(api.context));
  const existing = panel("Stored scenarios", "Open a result to compare completion times, costs and commitments.");
  existing.card.append(grid("scenarios", "Previously submitted scenarios", [
    ["job", "Scenario"], ["created", "Created"], ["status", "Status"], ["changes", "Changes"],
    ["baseline", "Baseline valid"], ["scenario", "Scenario valid"]
  ], result.data.scenarios, row => ({
    job: anchor("scenario_id", row.scenario_id, row.scenario_id),
    created: time(row.created_at), status: badge(row.status), changes: detailText(row.changes_summary),
    baseline: valid(row.baseline_valid), scenario: valid(row.scenario_valid)
  }), "No stored scenarios in your scope."));
  host.append(builder(api, result.data.inputs), existing.card);
}
