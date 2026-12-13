// The chart and its accessible alternative share a bounded slice of the same values.
// Only supplied data are plotted. Missing observations break lines and stay unknown.
import {button, el, fmtUtcAsSite, siteZone, TEXT} from "./views/common.js?v=1";

export const palette = [
  "#1764df", "#d9480f", "#2b8a3e", "#ae3ec9", "#e8590c", "#1098ad",
  "#5c940d", "#c2255c", "#3b5bdb", "#b35c00", "#0b7285", "#862e9c"
];
const LIMIT = 600;
const number = new Intl.NumberFormat("en-US", {maximumFractionDigits: 3});
const SVG = "http://www.w3.org/2000/svg";
let sequence = 0;

function svg(name, attrs, text) {
  const node = document.createElementNS(SVG, name);
  for (const [key, value] of Object.entries(attrs)) node.setAttribute(key, value);
  if (text != null) node.textContent = text;
  return node;
}

function text(x, y, value, anchor = "middle", extra = {}) {
  return svg("text", {x, y, "text-anchor": anchor, ...extra}, value);
}

function named(node, name) {
  node.setAttribute("aria-label", name);
  if (node.localName !== "text") node.append(svg("title", {}, name));
  return node;
}

function region(label) {
  const box = el("div", "chart-scroll");
  box.setAttribute("role", "region");
  box.setAttribute("aria-label", label);
  box.tabIndex = 0;
  return box;
}

function plot(figure, title, summary, width, height) {
  const id = "plot-" + ++sequence;
  const box = region(title);
  const chart = svg("svg", {
    width, height, viewBox: [0, 0, width, height].join(" "),
    role: "img", "aria-labelledby": id, "aria-describedby": id + "-desc"
  });
  chart.append(svg("title", {id}, title), svg("desc", {id: id + "-desc"}, summary));
  box.append(chart);
  figure.append(box);
  return chart;
}

function alternative(title, headers, rows) {
  const details = el("details", "chart-values");
  const wrapper = region(title + " values");
  const grid = el("table");
  const caption = grid.createCaption();
  caption.className = "sr-only";
  caption.textContent = title;
  const top = grid.createTHead().insertRow();
  for (const name of headers) {
    const th = el("th", null, name);
    th.scope = "col";
    top.append(th);
  }
  const body = grid.createTBody();
  for (const row of rows) {
    const tr = body.insertRow();
    for (const cell of row) tr.insertCell().textContent = cell ?? TEXT.unknown;
  }
  wrapper.append(grid);
  details.append(el("summary", null, "Values (" + rows.length + ")"), wrapper);
  return details;
}

function paged(kind, title, total, pageSize, build) {
  const figure = el("figure", "focus-chart");
  figure.dataset.chart = kind;
  const caption = el("figcaption");
  const body = el("div", "chart-content");
  caption.append(el("strong", null, title));
  figure.append(caption, body);
  if (!total) {
    body.append(el("p", "subtle", "No values available."));
    return figure;
  }
  let offset = 0;
  const range = el("span", "subtle");
  range.setAttribute("aria-live", "polite");
  const prev = button("Previous", null, () => show(offset - pageSize), "text-button");
  const next = button("Next", null, () => show(offset + pageSize), "text-button");
  if (total > pageSize) {
    const pages = el("div", "chart-pages");
    pages.append(prev, range, next);
    caption.append(pages);
  }
  function show(start) {
    offset = start;
    const end = Math.min(total, start + pageSize);
    range.textContent = (start + 1) + "–" + end + " of " + total;
    prev.disabled = start === 0;
    next.disabled = end === total;
    body.replaceChildren();
    build(body, start, end);
  }
  show(0);
  return figure;
}

function color(i) {
  return palette[i % palette.length];
}

function marker(i, x, y, fill) {
  switch (i % 4) {
    case 0: return svg("circle", {cx: x, cy: y, r: 4, fill});
    case 1: return svg("rect", {x: x - 4, y: y - 4, width: 8, height: 8, fill});
    case 2: return svg("path", {d: "M" + x + " " + (y - 5) + "l5 5 -5 5 -5 -5Z", fill});
    default: return svg("path", {d: "M" + x + " " + (y - 6) + "l5 10h-10Z", fill});
  }
}

function key(legend, swatch, name) {
  const entry = el("li");
  const icon = svg("svg", {width: 18, height: 16, "aria-hidden": true});
  icon.append(swatch);
  entry.append(icon, el("span", null, name));
  legend.append(entry);
}

function numeric(value) {
  if (value == null || value === "" || !Number.isFinite(Number(value))) return null;
  return Number(value);
}

function compact(value, n = 16) {
  const label = String(value ?? TEXT.unknown);
  return label.length > n ? label.slice(0, n - 1) + "…" : label;
}

// labels are X categories, series are {label, values[]}. Format only after scaling.
function seriesChart(kind, {
  title, labels = [], series = [], xLabel = "Category", yLabel = "Value", summary, format = number.format, includeZero = true
}) {
  const heat = kind === "heatmap";
  const stack = kind === "stackedBars";
  const line = kind === "lineChart";
  const stride = Math.max(1, series.length);
  const columns = Math.max(1, Math.floor(LIMIT / stride));
  const count = Math.ceil(labels.length / columns);
  const pages = count * Math.ceil(series.length / LIMIT);
  return paged(kind, title, pages, 1, (body, page) => {
    const from = page % count * columns;
    const group = Math.floor(page / count) * LIMIT;
    const visible = labels.slice(from, from + columns);
    const datasets = series.slice(group, group + LIMIT);
    const rows = [];
    const data = visible.map((label, k) => datasets.map(({label: name, values}) => {
      const v = numeric(values[from + k]);
      rows.push([label, name, v == null ? TEXT.unknown : format(v)]);
      return v;
    }));
    const known = data.flat().filter(v => v != null);
    const desc = summary || (known.length ?
      yLabel + " ranges from " + format(Math.min(...known)) + " to " + format(Math.max(...known)) +
        " across " + visible.length + " categories on this page." :
      "No known values for this selection.");
    body.append(el("p", "subtle chart-description", desc));
    const legend = el("ul", "chart-key");
    if (!heat) {
      datasets.forEach((s, i) => key(legend, marker(i, 9, 8, color(i)), s.label));
      body.append(legend);
    }
    const left = heat || !includeZero ? 158 : 100;
    const top = 18;
    const height = heat ? 38 * datasets.length : 190;
    const bottom = height + top;
    const step = Math.max(510 / visible.length,
      heat ? 102 : line ? 12 : stack ? 42 : Math.max(48, 16 * datasets.length));
    const right = left + step * visible.length;
    const chart = plot(body, title, desc, right + 24, bottom + 65);
    const x = i => left + (i + .5) * step;
    const extremes = data.flatMap(values => stack ?
      [values.reduce((s, v) => s + Math.max(v, 0), 0),
        values.reduce((s, v) => s + Math.min(v, 0), 0)] : values.filter(v => v != null));
    const dataOnly = line && !includeZero && extremes.length;
    let low = dataOnly ? Math.min(...extremes) : Math.min(0, ...extremes);
    let high = dataOnly ? Math.max(...extremes) : Math.max(0, ...extremes);
    if (low === high) {
      const padding = Math.abs(low) > 1e11 ? hour / 2 : 1;
      if (dataOnly) low -= padding;
      high += padding;
    }
    const y = value => bottom - height * ((value - low) / (high - low));
    chart.append(text((right + left) / 2, bottom + 49, xLabel, "middle", {class: "chart-axis"}),
      text(0, 0, yLabel, "middle", {transform: "translate(15 " + (top + height / 2) + ") rotate(-90)", class: "chart-axis"}));
    if (!heat) {
      for (let i = 0; i <= 4; i++) {
        const value = low + (high - low) * i / 4;
        chart.append(svg("line", {x1: left, x2: right, y1: y(value), y2: y(value), class: "chart-grid"}),
          named(text(left - 8, y(value) + 4, compact(format(value), includeZero ? 10 : 19), "end"), format(value)));
      }
      const baseline = dataOnly ? bottom : y(0);
      chart.append(svg("line", {x1: left, x2: right, y1: baseline, y2: baseline, class: "chart-baseline"}));
    }
    const every = Math.max(1, Math.ceil(105 / step));
    const points = new Map();
    data.forEach((values, k) => {
      if (k % every === 0) chart.append(named(text(x(k), bottom + 20, compact(visible[k], 14)), visible[k]));
      let positive = 0, negative = 0;
      values.forEach((value, i) => {
        const fill = color(i);
        const [category, name, amount] = rows[k * datasets.length + i];
        const description = [category, name, amount].join(" · ");
        if (heat) {
          const center = top + 38 * i + 19;
          if (!k) chart.append(named(text(left - 9, center + 4, compact(name), "end"), name));
          const intensity = value == null ? 0 : Math.max(.08, Math.abs(value) / Math.max(high, -low));
          chart.append(svg("rect", {x: x(k) - step / 2 + 1, y: center - 18, width: step - 2,
            height: 36, rx: 4, fill: color(0), "fill-opacity": intensity * .28}),
            named(text(x(k), center + 4, compact(amount, 13), "middle", {class: "chart-cell"}), description));
        } else if (value == null) {
          points.delete(i);
        } else if (line) {
          const next = {x: x(k), y: y(value)};
          const previous = points.get(i);
          if (previous) chart.append(svg("line", {x1: previous.x, y1: previous.y, x2: next.x, y2: next.y,
            stroke: fill, "stroke-width": 2, "stroke-dasharray": ["none", "7 3", "2 3"][Math.floor(i / 4) % 3]}));
          chart.append(named(marker(i, next.x, next.y, fill), description));
          points.set(i, next);
        } else {
          const base = stack ? (value < 0 ? negative : positive) : 0;
          const w = Math.min(52, step * .76 / (stack ? 1 : datasets.length));
          const center = x(k) + (stack ? 0 : (i - (datasets.length - 1) / 2) * w);
          const rect = svg("rect", {x: center - w / 2 + .5, y: y(base + Math.max(value, 0)),
            width: w - 1, height: Math.abs(y(base + value) - y(base)), fill, rx: stack ? 0 : 3});
          chart.append(named(rect, description));
          if (value < 0) negative += value;
          else positive += value;
        }
      });
    });
    body.append(alternative(title, [xLabel, "Series", yLabel], rows));
  });
}

export const barChart = options => seriesChart("barChart", options);
export const lineChart = options => seriesChart("lineChart", options);
export const stackedBars = options => seriesChart("stackedBars", options);
export const heatmap = options => seriesChart("heatmap", options);

const duties = {
  WORK: ["Work", "var(--primary)"], TRAVEL: ["Travel", "#7c8aa5"],
  WAIT: ["Wait", "var(--warning)"], INSPECTION: ["Inspection", "var(--success)"],
  TOOL: ["Tool", "#5b6476"], OTHER: ["Other", "#5b6476"], CARRY_IN: ["Carry-in", "var(--muted)"]
};
const clock = new Intl.DateTimeFormat("en-US", {
  timeZone: siteZone, hour: "2-digit", minute: "2-digit", hourCycle: "h23"
});
const dayTick = new Intl.DateTimeFormat("en-US", {timeZone: siteZone, month: "short", day: "numeric"});
const hour = 3_600_000;
function dutyCode(row) {
  if (row.kind === "WORK" && /QA|INSPECT/.test(row.phase_kind)) return "INSPECTION";
  return Object.hasOwn(duties, row.kind) ? row.kind : "OTHER";
}

function dutyName(row, name) {
  const job = row.soi || row.job;
  return [
    row.kind, clock.format(Date.parse(row.start)) + "–" + clock.format(Date.parse(row.end)),
    row.line != null && "line " + row.line, job && "job " + job, row.phase_kind,
    row.ot > 0 && "overtime " + row.ot + " min", row.conditional && "conditional", name
  ].filter(Boolean).join(" ");
}

function hatch(chart, id) {
  const pattern = svg("pattern", {id, width: 7, height: 7, patternUnits: "userSpaceOnUse"});
  pattern.append(svg("path", {d: "M-1 1L1 -1M0 7L7 0M6 8L8 6", stroke: "white", "stroke-width": 2}));
  const defs = svg("defs", {});
  defs.append(pattern);
  chart.append(defs);
}

function legendFor(people, pattern) {
  const legend = el("ul", "chart-key");
  for (const [code, [label, fill]] of Object.entries(duties)) {
    const swatch = svg("g", {});
    const attrs = {x: 1, y: 2, width: 16, height: 12, rx: 2};
    swatch.append(svg("rect", {...attrs, fill}));
    if (code === "CARRY_IN") swatch.append(svg("rect", {...attrs, fill: pattern}));
    key(legend, swatch, label);
  }
  if (people.some(p => p.rows.some(r => r.conditional))) {
    key(legend, svg("rect", {x: 1, y: 2, width: 16, height: 12, fill: pattern, stroke: "var(--muted)"}), "Conditional");
  }
  key(legend, svg("path", {d: "M1 12h16", stroke: "var(--error)", "stroke-width": 3}), "Overtime");
  key(legend, svg("path", {d: "M9 1v15", stroke: "var(--muted)", "stroke-dasharray": "4 2", "stroke-width": 2}), "Shift start");
  key(legend, svg("rect", {x: 2, y: 1, width: 14, height: 14, fill: "#e2e9f2", stroke: "var(--muted)"}), "Protected");
  return legend;
}

function drawDuties(chart, records, names, pattern, x, top, rowHeight) {
  for (const {name, key, row} of records) {
    const code = dutyCode(row);
    const left = x(Date.parse(row.start));
    const width = Math.max(1, x(Date.parse(row.end)) - left);
    const y = top + names.get(key).index * rowHeight + 8;
    const attrs = {x: left, y, width: Math.max(1, width - .75), height: rowHeight - 16, rx: 3};
    const bar = named(svg("g", {
      "data-kind": row.kind, "data-person-id": key, role: "img", class: "gantt-bar",
      "data-start": row.start, "data-end": row.end
    }), dutyName(row, name));
    bar.append(svg("rect", {...attrs, fill: duties[code][1]}));
    if (row.conditional || code === "CARRY_IN") {
      bar.append(svg("rect", {...attrs, fill: pattern, class: "gantt-hatch"}));
    }
    if (row.ot > 0) {
      const edge = y + attrs.height - 3;
      bar.append(svg("path", {d: "M" + left + " " + edge + "h" + attrs.width, stroke: "white", "stroke-width": 5}),
        svg("path", {d: "M" + left + " " + edge + "h" + attrs.width,
          stroke: "var(--error)", "stroke-width": 3, class: "gantt-ot"}));
    }
    // A symbol survives narrow windows and differentiates equal-colour categories.
    const mark = code === "INSPECTION" ? "QA" : duties[code][0][0];
    if (width >= 23 && code !== "CARRY_IN" && !row.conditional) {
      const anchor = left + attrs.width / 2;
      bar.append(svg("rect", {x: anchor - 9, y: y + 2, width: 18, height: 16, fill: "white", rx: 3}),
        text(anchor, y + 14, mark, "middle", {class: "duty-symbol"}));
    }
    chart.append(bar);
  }
}

export function gantt({title = "Worker Gantt", people = [], shifts = [], xLabel, yLabel = "Person", summary}) {
  const records = [];
  let missing = 0;
  for (const person of people) {
    const name = person.display_name || person.person_id;
    for (const row of person.rows || []) {
      if (Date.parse(row.end) > Date.parse(row.start)) records.push({name, key: person.person_id, row});
      else missing++;
    }
  }
  const validShifts = shifts.filter(s => Date.parse(s.end) > Date.parse(s.start));
  const result = paged("gantt", title, records.length, LIMIT, (body, start, end) => {
    const visible = records.slice(start, end);
    const names = new Map();
    const times = [];
    for (const {name, key, row} of visible) {
      if (!names.has(key)) names.set(key, {name, index: names.size});
      times.push(Date.parse(row.start), Date.parse(row.end));
    }
    for (const shift of validShifts) times.push(Date.parse(shift.start), Date.parse(shift.end));
    const min = Math.min(...times);
    const max = Math.max(...times);
    const span = max - min;
    const multiDay = span > 2 * 24 * hour;
    const tick = multiDay ? Math.ceil(span / (14 * 24 * hour)) * 24 * hour : 3 * hour;
    const left = 148, top = 44, rowHeight = 42;
    const width = Math.max(680, span / tick * 89);
    const height = names.size * rowHeight;
    const x = t => left + (t - min) * width / span;
    const summaryText = summary || visible.length + " scheduled intervals across " + names.size +
      " rows, from " + fmtUtcAsSite(new Date(min).toISOString()) + " to " + fmtUtcAsSite(new Date(max).toISOString()) + ".";
    const header = el("div", "gantt-heading");
    const graphic = el("div", "gantt-graphic");
    const patternId = "hatch-" + ++sequence;
    const pattern = "url(#" + patternId + ")";
    const chart = plot(graphic, title, summaryText, left + width + 39, top + height + 44);
    chart.setAttribute("role", "group");
    hatch(chart, patternId);
    chart.append(text(10, 26, yLabel, "start", {class: "chart-axis"}),
      text(left + width / 2, top + height + 29, xLabel || "Site time · " + siteZone, "middle", {class: "chart-axis"}));
    for (const [key, {index, name}] of names) {
      const y = top + index * rowHeight;
      chart.append(named(text(10, y + 25, compact(name, 18), "start", {"data-person": key}), name),
        svg("line", {x1: 5, x2: left + width, y1: y, y2: y, class: "chart-grid"}));
    }
    for (let t = min; t <= max; t += tick) {
      chart.append(text(x(t), 26, multiDay ? dayTick.format(t) : clock.format(t), "middle", {class: "gantt-tick"}),
        svg("line", {x1: x(t), x2: x(t), y1: top, y2: top + height, class: "chart-grid"}));
    }
    for (const shift of validShifts) {
      for (const [a, b, kind] of shift.protected || []) {
        if (!(Date.parse(b) > Date.parse(a))) continue;
        chart.append(named(svg("rect", {x: x(Date.parse(a)), y: top,
          width: x(Date.parse(b)) - x(Date.parse(a)), height, class: "gantt-protected"}),
          [kind, fmtUtcAsSite(a), fmtUtcAsSite(b)].join(" · ")));
      }
      const pos = x(Date.parse(shift.start));
      chart.append(named(svg("line", {x1: pos, x2: pos, y1: top, y2: top + height,
        class: "gantt-shift"}), "Shift start " + fmtUtcAsSite(shift.start)));
    }
    drawDuties(chart, visible, names, pattern, x, top, rowHeight);
    const details = alternative(title, [yLabel, "Duty", "Start", "End", "Line", "Job", "Phase", "OT min", "Conditional"],
      visible.map(({name, row}) => [name, row.kind, fmtUtcAsSite(row.start), fmtUtcAsSite(row.end),
        row.line, row.soi || row.job, row.phase_kind, row.ot, row.conditional == null ? null : row.conditional ? "Yes" : "No"]));
    const toggle = button("Show as list", null, () => {
      const list = !graphic.hidden;
      graphic.hidden = list;
      details.open = list;
      toggle.textContent = list ? "Show as chart" : "Show as list";
      toggle.setAttribute("aria-pressed", String(list));
    });
    toggle.setAttribute("aria-pressed", "false");
    header.append(el("p", "subtle", summaryText), toggle);
    body.append(header, legendFor(people, pattern), graphic, details);
  });
  if (missing) result.append(el("p", "subtle", missing + " intervals have unknown or invalid times."));
  return result;
}
