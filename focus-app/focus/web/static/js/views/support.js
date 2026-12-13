// Focused navigation and display helpers for the support workspaces.
import {el, label, TEXT} from "./common.js?v=1";
import {selection} from "./widgets.js?v=1";

export function project(line, job, text) {
  if (line == null) return el("span", null, text || TEXT.unknown);
  const query = new URLSearchParams({line});
  if (job) query.set("job", job);
  const link = el("a", "support-link", text || "Line " + line);
  link.href = "#project?" + query;
  if (job) link.title = job;
  return link;
}

export function linePicker(view, params, api) {
  const choices = api.context.data.choices?.lines || [];
  const current = params.get("line") || "";
  const options = choices.map(line => [String(line), "Line " + line]);
  if (current && !options.some(([id]) => id === current)) options.push([current, "Line " + current]);
  if (current) options.unshift(["", "All lines"]);
  return selection("Aircraft", options, current, value => {
    location.hash = view + (value ? "?" + new URLSearchParams({line: value}) : "");
  }, "All lines");
}

export function pageFilters(params) {
  const query = new URLSearchParams({limit: "50"});
  for (const field of ["line", "cursor"]) if (params.get(field)) query.set(field, params.get(field));
  return query;
}

export function pageLinks(view, query, result) {
  const nav = el("nav", "support-pages");
  nav.setAttribute("aria-label", "Result pages");
  function link(title, cursor) {
    const choice = new URLSearchParams(query);
    choice.delete("limit");
    choice.delete("cursor");
    if (cursor) choice.set("cursor", cursor);
    const node = el("a", "button secondary", title);
    node.href = "#" + view + (choice.size ? "?" + choice : "");
    nav.append(node);
  }
  if (query.has("cursor")) link("First page");
  if (result.next_cursor) link("Next page", result.next_cursor);
  return nav;
}

export function why(codes) {
  const note = el("div", "outcome");
  for (const code of codes || []) {
    const row = el("span", "reason-code", label(code));
    row.dataset.reason = code;
    row.title = code;
    note.append(row);
  }
  return note;
}

export function criticality(row) {
  const node = el("div", "outcome");
  node.append(el("strong", null, label(row.criticality)));
  node.append(el("span", "subtle", "Weight · " + (row.weight ?? TEXT.unknown)));
  return node;
}
