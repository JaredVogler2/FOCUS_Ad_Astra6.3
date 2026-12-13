// Shared presentation for the planning views. Only the API supplies measurements.
import {el, fmtMinutes, fmtNumber, fmtRational, TEXT} from "./common.js?v=1";
import {selection, table} from "./widgets.js?v=1";

export function filters(params, keys) {
  const query = new URLSearchParams();
  for (const key of keys) if (params.get(key)) query.set(key, params.get(key));
  return query;
}

export function pickers(view, query, result) {
  const controls = el("div", "pickers");
  function change(key, value) {
    const next = filters(query, ["date", "shift", "purpose", "line"]);
    if (value) next.set(key, value);
    else next.delete(key);
    location.hash = view + (next.size ? "?" + next : "");
  }
  const day = el("label", "filter");
  const input = el("input");
  input.type = "date";
  input.value = query.get("date") || result.data.date || "";
  input.setAttribute("aria-label", "Production date");
  input.addEventListener("change", () => change("date", input.value));
  day.append(el("span", null, "Date"), input);
  controls.append(day);
  if (view === "staffing") {
    controls.append(selection("Shift", [
      ["any", "All shifts"], ["1", "Shift 1"], ["2", "Shift 2"], ["3", "Shift 3"]
    ], query.get("shift") || "any", n => change("shift", n === "any" ? "" : n)));
  } else {
    controls.append(selection("Plan", [["EXECUTABLE", "Executable"], ["FORECAST", "Forecast"]],
      query.get("purpose") || result.purpose || "EXECUTABLE", p => change("purpose", p)));
  }
  if (view === "budget") {
    const lines = new Set((result.data.lines || []).map(String));
    if (query.get("line")) lines.add(query.get("line"));
    controls.append(selection("Job line", [["any", "All lines"], ...Array.from(lines, n => [n, n])],
      query.get("line") || "any", n => change("line", n === "any" ? "" : n)));
  }
  return controls;
}

export function grid(id, caption, columns, rows, fill, empty) {
  if (!Array.isArray(rows)) return el("p", "no-data subtle", "The data is unavailable.");
  if (!rows.length) return el("p", "no-data subtle", empty);
  return table(id, caption, columns, rows, fill);
}

export function pair(count, cap) {
  return fmtNumber(count) + " / " + fmtNumber(cap);
}

export function percent(ratio) {
  // Scale an exact fraction for display. Never infer utilization from headcounts.
  if (ratio == null) return TEXT.unknown;
  if (typeof ratio === "object" && ratio.num != null && ratio.den != null) {
    const str = fmtRational({num: String(ratio.num) + "00", den: ratio.den}, 1);
    return str === TEXT.unknown ? str : str + "%";
  }
  if (!/^\d+(\.\d+)?$/.test(String(ratio))) return TEXT.unknown;
  const [n, d = ""] = String(ratio).split(".");
  return percent({num: n + d, den: "1" + "0".repeat(d.length)});
}

export function minutes(value) {
  if (typeof value === "number" && !Number.isInteger(value)) value = String(value);
  if (typeof value === "string" && /^-?\d+\.\d+$/.test(value)) {
    const [n, d] = value.split(".");
    return fmtMinutes({num: n + d, den: "1" + "0".repeat(d.length)});
  }
  return fmtMinutes(value);
}

export function poolName(pool, tr) {
  if (pool.date) tr.dataset.date = pool.date;
  const name = el("div", "job");
  name.append(el("strong", null, pool.team ?? TEXT.unknown),
    el("span", "subtle", "Shift " + fmtNumber(pool.shift)));
  return name;
}
