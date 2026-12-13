// Shared presentation for the fleet summary and the objective drill-down.
import {badge, el, failure, fmtNumber, label, stateCard, TEXT} from "./common.js?v=1";
import {panel, table} from "./widgets.js?v=1";

export function link(text, view, filters = {}) {
  const target = el("a", "fleet-link", text);
  const query = new URLSearchParams(filters).toString();
  target.href = "#" + view + (query ? "?" + query : "");
  return target;
}

export function aircraftLink(line) {
  return line == null ? TEXT.unknown : link(line, "project", {line});
}

export function projectionScope(economicsVisible) {
  const effects = economicsVisible ? "finish dates and late delivery costs" : "finish dates";
  const note = el("p", "subtle", "Projections cover only work released by the plan cutoff. " +
    "Later releases or rework can change " + effects + ".");
  note.dataset.testid = "projection-scope";
  return note;
}

export function lines(list) {
  if (!Array.isArray(list)) return TEXT.unknown;
  const wrap = el("span", "fleet-links", list.length ? null : "None");
  for (const line of list) wrap.append(aircraftLink(line));
  return wrap;
}

export function factList(items) {
  const list = el("dl", "fleet-facts");
  for (const [key, title, value] of items) {
    const row = el("div");
    const dd = el("dd");
    if (key) dd.dataset.metric = key;
    if (value instanceof Node) dd.append(value);
    else dd.textContent = value ?? TEXT.unknown;
    row.append(el("dt", null, title), dd);
    list.append(row);
  }
  return list;
}

export function counts(values, prefix) {
  return factList(Object.entries(values || {}).map(([key, value]) => [
    prefix + "." + key, label(key), fmtNumber(value)
  ]));
}

export function empty(message) {
  return el("p", "subtle no-data", message);
}

export function yesNo(value) {
  return value == null ? TEXT.unknown : value ? "Yes" : "No";
}

export function identifier(value) {
  if (!value) return TEXT.unknown;
  const code = el("code", "fleet-id", value);
  code.title = value;
  return code;
}

export function sectionState(card, response) {
  if (response.status !== "ready" || response.reasons?.length) {
    card.append(stateCard(response.status, response.reasons));
  }
  return response.status !== "empty" && response.status !== "blocked";
}

export async function optional(api, path) {
  try { return await api.get(path); }
  catch (err) {
    if (api.signal.aborted) throw err;
    if (err.status === 403) {
      return {status: "blocked", reasons: [{code: err.code, message: err.message}], data: {}};
    }
    return {error: err};
  }
}

export function supplement(response, draw) {
  return response.error ? failure(response.error) : draw(response);
}

export function comparePlan(response, expected) {
  if (!expected || !response?.plan_id || expected === response.plan_id) return response;
  return {status: "stale", data: {}, reasons: [{
    code: "PLAN_CHANGED", message: "The published plan changed during this request.",
    next_action: "Refresh the view for a consistent comparison."
  }]};
}

export function issues(plan) {
  return factList([
    [null, "Without rate", lines(plan.aircraft_without_rate)],
    [null, "Without due date", lines(plan.aircraft_without_due_date)],
    [null, "Without finish", lines(plan.aircraft_without_finish)],
    [null, "Past due at planning", lines(plan.past_due_when_planned)]
  ]);
}

export function gapsPanel(result, {compact = false, code} = {}) {
  const {card, top} = panel("Readiness gaps", code ? "Filtered by " + code : "Source issues and their impact on planning");
  if (code) top.append(link("Clear filter", "objective"));
  if (compact) top.append(link("View all gaps", "objective"));
  if (!sectionState(card, result)) return card;
  const groups = result.data.totals_by_code || [];
  if (!groups.length) {
    card.append(empty("No gaps returned for this selection."));
    return card;
  }
  card.append(table("readiness-gaps", "Readiness gaps by code", [
    ["code", "Code"], ["count", "Count"], ["effect", "Effect"], ["decision_ref", "Decision"]
  ], compact ? groups.slice(0, 10) : groups, (row, tr) => {
    tr.dataset.code = row.code;
    const count = el("strong", null, fmtNumber(row.count));
    count.dataset.metric = "gaps." + row.code;
    return {
      code: link(row.code, "objective", {code: row.code}), count,
      effect: badge(row.effect), decision_ref: row.decision_ref
    };
  }));
  const rows = result.data.gaps;
  if (!compact && rows?.length) {
    card.append(el("h3", "fleet-subhead", "Affected records"), table("gap-records", "Affected records", [
      ["code", "Code"], ["scope", "Scope"], ["dataset", "Dataset"], ["line", "Line"], ["detail", "Evidence"]
    ], rows, r => ({...r, scope: label(r.scope), line: aircraftLink(r.line)})));
  }
  return card;
}

// Criticality is already denominated in dollars, unlike modeled totals in cents.
function daily(value, visible) {
  if (!visible) return "Withheld";
  return value == null ? TEXT.unknown : "$" + String(value);
}

export function criticalityPanel(result, visible) {
  const {card} = panel("Forecast criticality", "Reported only. Weight ranges from 0 to 1 and does not affect performance grades.");
  if (!sectionState(card, result)) return card;
  const d = result.data;
  if (!d.lines) return card;
  card.append(factList([
    ["criticality.aircraft", "Aircraft", fmtNumber(d.aircraft)],
    ["criticality.known", "Known", fmtNumber(d.known)],
    ["criticality.unknown", "Unknown", fmtNumber(d.unknown)],
    ["criticality.highest_cost_per_day_usd", "Highest cost per day", daily(d.highest_cost_per_day_usd, visible)]
  ]));
  if (d.states) card.append(counts(d.states, "criticality.states"));
  card.append(d.lines.length ? table("criticality", "Forecast criticality by aircraft", [
    ["line", "Line"], ["state", "State"], ["cost", "Cost / day (USD)"], ["weight", "Weight"]
  ], d.lines, r => ({
    line: aircraftLink(r.line), state: badge(r.state),
    cost: daily(r.cost_per_day_usd, visible), weight: r.weight
  })) : empty("No aircraft returned."));
  return card;
}
