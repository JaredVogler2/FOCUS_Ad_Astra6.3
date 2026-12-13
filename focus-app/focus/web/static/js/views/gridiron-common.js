import {bindings, el, failure, label, stateCard} from "./common.js?v=1";
import {selection} from "./widgets.js?v=1";

export function link(view, text, params = {}) {
  const a = el("a", "gr-link", text);
  const query = new URLSearchParams();
  for (const [key, value] of Object.entries(params)) {
    if (value != null) query.set(key, value);
  }
  a.href = "#gridiron-" + view.replace(/^gridiron-/, "") + (query.size ? "?" + query : "");
  return a;
}

export function governanceLine(ctx) {
  return el("footer", "gr-governance", ["Gridiron", "game only", ctx?.policy_status || "unknown",
    ctx?.league_mode || "unknown", "not an employment evaluation"].join(" · "));
}

// No FOCUS results are accepted here. Check every response, including secondary reads.
export async function gridiron(host, api, title, populate) {
  host.classList.add("gridiron");
  const heading = el("header", "gr-head");
  const nav = el("nav", "gr-row");
  nav.setAttribute("aria-label", "Gridiron");
  for (const [view, name] of [
    ["league", "League"], ["schedule", "Schedule"], ["standings", "Standings"], ["about", "About"]
  ]) {
    const anchor = link(view, name);
    if (host.dataset.view === "gridiron-" + view) anchor.setAttribute("aria-current", "page");
    nav.append(anchor);
  }
  const body = el("div", "gr-body");
  heading.append(el("h1", null, title), nav);
  host.append(heading, body);
  let context;
  async function get(path) {
    const result = await api.get("gridiron/" + path);
    const data = result.data;
    if (data?.authority !== "GAME_ONLY" || data.official_employment_grade !== false ||
        !data.policy_status || !data.league_mode || (context && (
          context.policy_id !== result.policy_id || context.data.league_mode !== data.league_mode ||
          context.data.policy_status !== data.policy_status))) {
      throw new TypeError("Inconsistent league policy");
    }
    return result;
  }
  try {
    context = await get("context");
    if (showState(body, context)) await populate(body, context.data, get);
    if (context.policy_id || context.as_of_utc) host.append(bindings(context));
  } catch (error) {
    if (api.signal?.aborted) return;
    host.dataset.state = "error";
    body.replaceChildren(failure(error));
  }
  host.append(governanceLine(context?.data));
}

export function showState(body, result) {
  const host = body.closest(".gridiron");
  if (host && (!host.dataset.state || host.dataset.state === "ready")) host.dataset.state = result.status;
  if (result.status !== "ready" || result.reasons?.length) {
    const card = stateCard(result.status, result.reasons || []);
    for (const row of card.querySelectorAll(".reason[data-reason]")) {
      if (!row.querySelector("code")) row.append(el("code", null, row.dataset.reason));
    }
    body.append(card);
  }
  return result.status === "ready";
}

export function weekPicker(params, ctx, weekNumber) {
  const options = ctx.weeks.map(week => [week.number, "Week " + week.number + " · " + week.iso_week]);
  const picker = selection("Week", options, weekNumber ?? ctx.week?.number, value => {
    const next = new URLSearchParams(params);
    next.delete("revision");
    next.set("week", value);
    location.hash = location.hash.split("?")[0] + "?" + next;
  });
  picker.classList.add("gr-picker");
  return picker;
}

export function fmtRating(value) {
  const span = el("span", "gr-number", value ?? "—");
  if (value == null) span.setAttribute("aria-label", "unknown");
  return span;
}

const pct = new Intl.NumberFormat("en-US", {style: "percent", maximumFractionDigits: 3});
export function percent(fraction) {
  return fmtRating(fraction == null ? null : pct.format(fraction));
}

export function signed(value) {
  if (value == null) return fmtRating(null);
  const raw = String(value);
  if (/^[-+]?0(?:\.0+)?$/.test(raw)) return fmtRating(raw);
  const negative = raw.startsWith("-");
  const result = fmtRating((negative ? "−" : "+") + raw.replace(/^[-+]/, ""));
  result.classList.add(negative ? "gr-negative" : "gr-positive");
  return result;
}

export function statusBadge(status) {
  if (status == null) return fmtRating(null);
  const badge = el("span", "gr-chip");
  badge.dataset.status = status;
  const symbol = {READY: "✓", FROZEN: "✓", NEUTRAL: "↔", UNKNOWN: "?", BLOCKED: "!",
    UNAVAILABLE: "×", FINAL: "✓", REVISED: "↻", RATING_UNKNOWN: "!"}[status] || "•";
  const icon = el("span", null, symbol);
  icon.setAttribute("aria-hidden", "true");
  badge.append(icon, label(status));
  return badge;
}

export function revisedChip(previousRevision, href) {
  const node = el("a", "gr-revised", "revised from revision " + previousRevision);
  node.href = href;
  return node;
}

export function teamChip(team, weekNumber) {
  if (!team) return fmtRating(null);
  const chip = link("team", null, {franchise: team.id, week: weekNumber});
  chip.classList.add("gr-team");
  const swatch = el("span", "gr-swatch", team.short_name);
  swatch.setAttribute("aria-hidden", "true");
  const hex = /^#[0-9a-f]{6}$/i;
  if (hex.test(team.color) && hex.test(team.ink)) {
    swatch.style.backgroundColor = team.color;
    swatch.style.color = team.ink;
  }
  chip.append(swatch, el("span", null, team.name));
  return chip;
}

export function franchise(ctx, id) {
  return ctx.franchises.find(item => item.id === id);
}

export function notPlayedCard(fixture, ctx, weekNumber) {
  const box = el("div", "gr-withheld");
  box.dataset.reason = "RATING_UNKNOWN";
  for (const item of fixture.withheld || []) {
    const name = franchise(ctx, item.franchise_id)?.name || item.franchise_id;
    box.append(el("strong", null, "Not played — ratings withheld for " + name +
      " (" + (item.reasons?.join(", ") || "RATING_UNKNOWN") + ")"));
    if (item.next_action) box.append(el("p", "gr-note", item.next_action));
  }
  if (!box.childElementCount) box.append(el("strong", null, "Not played — ratings withheld"));
  return box;
}

export function ratingDial(summary) {
  const group = el("section", "gr-ratings");
  const stats = el("dl");
  for (const [key, title] of [
    ["overall", "week team rating"], ["offense", "Offense rating"], ["defense", "Defense rating"]
  ]) {
    const item = el("div");
    const value = el("dd");
    value.append(fmtRating(summary[key]));
    item.append(el("dt", null, title), value);
    stats.append(item);
  }
  group.append(statusBadge(summary.status), stats);
  if (summary.status === "NEUTRAL") {
    group.append(el("p", "gr-note", "No planned work this week — ratings carried forward"));
  }
  return group;
}

export function attributeBar(attribute) {
  const card = el("article", "gr-attribute");
  card.dataset.attribute = attribute.code;
  const title = el("div", "gr-row");
  title.append(el("h3", null, attribute.name), statusBadge(attribute.status));
  const values = el("p", "gr-row");
  values.append("Prior ", fmtRating(attribute.prior), " → Attribute rating ",
    fmtRating(attribute.rating), " · Change ", signed(attribute.delta));
  const info = el("p", "gr-note");
  info.append("Weight ", percent(attribute.weight));
  if (attribute.reason) info.append(" · " + attribute.reason);
  card.append(title);
  if (attribute.rating != null) {
    const bar = el("meter");
    bar.setAttribute("aria-label", attribute.name + " attribute rating");
    bar.max = 100;
    bar.value = attribute.rating;
    card.append(bar);
  }
  card.append(values, info);
  return card;
}

export function provenanceFooter(items) {
  const footer = el("footer", "gr-provenance");
  const list = el("dl");
  for (const [key, value] of items) {
    const field = el("div");
    const detail = el("dd");
    detail.append(value instanceof Node ? value : fmtRating(value));
    field.append(el("dt", null, key), detail);
    list.append(field);
  }
  footer.append(el("h3", null, "Provenance"), list);
  return footer;
}

// Keep the exact order of the league's published rows. No local sort controls.
export function receiptTable(id, caption, columns, rows, renderRow) {
  const wrap = el("div", "work-table");
  const scroll = el("div", "table-panel");
  scroll.tabIndex = 0;
  scroll.setAttribute("role", "region");
  scroll.setAttribute("aria-label", caption);
  const table = el("table");
  table.dataset.testid = id;
  table.createCaption().textContent = caption;
  table.caption.className = "sr-only";
  const head = table.createTHead().insertRow();
  for (const [key, title] of columns) {
    const th = el("th", null, title);
    th.scope = "col";
    th.dataset.field = key;
    head.append(th);
  }
  const tbody = table.createTBody();
  for (const row of rows) {
    const tr = tbody.insertRow();
    const cells = renderRow(row, tr);
    for (const [key, title] of columns) {
      const td = tr.insertCell();
      td.dataset.field = key;
      td.dataset.label = title;
      const value = cells[key];
      td.append(value instanceof Node ? value : (value ?? fmtRating(null)));
    }
  }
  scroll.append(table);
  wrap.append(scroll);
  return wrap;
}
