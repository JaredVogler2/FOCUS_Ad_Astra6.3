import {button, el, fmtNumber, fmtRational, icon, TEXT} from "./common.js?v=1";

export function metrics(rows) {
  const panel = el("dl", "totals surface");
  for (const [key, label, value, detail, glyph, tone] of rows) {
    const metric = el("div", "total");
    const title = el("dt", null, label);
    title.prepend(icon(glyph));
    const unknown = value == null || value === TEXT.unknown;
    const number = el("dd", unknown ? "unconfirmed" : tone || "", value ?? TEXT.unknown);
    number.dataset.metric = key;
    metric.append(title, number);
    if (detail) metric.append(el("dd", "metric-note", detail));
    panel.append(metric);
  }
  return panel;
}

// This is a count of promises with a recorded labor interval, independent
// of verified progress, subsequent amendments and grading relief.
export function promiseCoverage(record, policy) {
  const row = el("div", "promise-coverage");
  row.dataset.testid = "promise-coverage";
  const headline = el("div", "promise-count");
  const percent = new Intl.NumberFormat("en-US", {style: "percent", maximumFractionDigits: 1});
  if (record?.share?.display != null && record.promised > 0) {
    headline.append(el("strong", null, percent.format(record.share.display)),
      el("span", null, fmtNumber(record.touched) + " of " + fmtNumber(record.promised) + " promised jobs worked"));
  } else {
    headline.append(el("strong", null, record?.promised === 0 ?
      "No original job promises" : "Promised jobs worked · unavailable"));
  }
  const description = el("div");
  if (policy?.attainment_weight && policy?.adherence_weight) {
    description.append(el("strong", null, "Grade by standard minutes · " +
      percent.format(fmtRational(policy.attainment_weight, 4)) + " throughput / " +
      percent.format(fmtRational(policy.adherence_weight, 4)) + " adherence"));
  }
  description.append(el("p", null, "Count each original job once per team-shift with recorded labor on a promised phase. Excused jobs stay in the count. Only verified progress earns minutes."));
  row.append(headline, description);
  return row;
}

export function panel(title, description) {
  const card = el("section", "surface work-card");
  const top = el("div", "card-head");
  const heading = el("div");
  heading.append(el("h2", null, title));
  if (description) heading.append(el("p", "subtle", description));
  top.append(heading);
  card.append(top);
  return {card, top};
}

// Published priorities and operational ranking must retain their server order.
const fixedOrder = new Set(["ranked-actions", "shortages", "inspection-holds", "criticality", "explanation-items"]);
const naturalOrder = new Intl.Collator("en-US", {numeric: true, sensitivity: "base"});

function sortKey(value) {
  if (value instanceof Node) {
    const stamp = value.matches?.("time") ? value : value.querySelector?.("time");
    if (stamp?.dateTime) return Date.parse(stamp.dateTime);
    value = value.textContent;
  }
  if (value == null) return null;
  const raw = String(value).trim();
  if (["", TEXT.unknown, "—", "Withheld"].includes(raw)) return null;
  const amount = raw.replaceAll(",", "").replace("$", "").replace(/( min|%)$/, "");
  return /^-?\d+(\.\d+)?$/.test(amount) ? Number(amount) : raw;
}

function compareKeys(a, b, direction) {
  if (a == null || b == null) return Number(a == null) - Number(b == null);
  if (typeof a === "number" && typeof b === "number") return direction * (a - b);
  return direction * naturalOrder.compare(String(a), String(b));
}

// Materialize at most 50 additional rows per page. Only a user-requested sort
// derives comparison keys for the remaining records on this API page.
export function table(id, caption, columns, rows, populate, onSort) {
  const wrap = el("div", "work-table");
  const scroll = el("div", "table-panel");
  scroll.tabIndex = 0;
  scroll.setAttribute("aria-label", caption);
  scroll.setAttribute("role", "region");
  const grid = el("table");
  grid.dataset.testid = id;
  grid.createCaption().textContent = caption;
  grid.caption.className = "sr-only";
  const tr = grid.createTHead().insertRow();
  const tbody = grid.createTBody();
  const mobile = el("select", "mobile-table-sort");
  mobile.setAttribute("aria-label", "Sort rows in " + caption);
  mobile.add(new Option("Original order", ""));
  const announcement = el("span", "sr-only");
  announcement.setAttribute("role", "status");
  const sortable = !fixedOrder.has(id) && rows.length > 1;
  let active = null, direction = 0, displayed = 0;
  let ordered = rows;

  function sort(key, order) {
    active = order ? key : null;
    direction = order;
    if (!order) ordered = rows;
    else {
      // Keep the source array immutable. Stable ties retain their supplied order.
      const values = rows.map(row => ({row, value: sortKey(populate(row, el("tr"))[key])}));
      values.sort((a, b) => compareKeys(a.value, b.value, order));
      ordered = values.map(item => item.row);
    }
    const count = displayed;
    tbody.replaceChildren();
    displayed = 0;
    appendRows(count);
    scroll.scrollTop = 0;
    for (const th of tr.cells) {
      if (th.dataset.field === active) th.setAttribute("aria-sort", order === 1 ? "ascending" : "descending");
      else th.removeAttribute("aria-sort");
    }
    mobile.value = order ? key + ":" + order : "";
    announcement.textContent = mobile.selectedOptions[0].textContent;
    onSort?.(ordered);
  }

  for (const [key, name] of columns) {
    const th = el("th");
    th.scope = "col";
    th.dataset.field = key;
    if (!sortable || key === "criticality" || /criticality|^actions?$/i.test(name)) {
      th.textContent = name;
    } else {
      mobile.add(new Option(name + " · ascending", key + ":1"));
      mobile.add(new Option(name + " · descending", key + ":-1"));
      const control = button(name, null, () => sort(key, active === key ? (direction === 1 ? -1 : 0) : 1), "column-sort");
      const arrow = el("span");
      arrow.setAttribute("aria-hidden", "true");
      control.append(arrow);
      control.title = "Sort by " + name + ". Activate again for descending, then original order.";
      control.addEventListener("keydown", event => {
        if (!["ArrowUp", "ArrowDown", "Escape"].includes(event.key)) return;
        event.preventDefault();
        sort(key, event.key === "Escape" ? 0 : event.key === "ArrowUp" ? 1 : -1);
      });
      th.append(control, el("span", "mobile-column-heading", name));
    }
    tr.append(th);
  }
  if (mobile.length > 1) {
    mobile.addEventListener("change", () => {
      const [field, order] = mobile.value.split(":");
      sort(field, Number(order) || 0);
    });
    wrap.append(mobile, announcement);
  }
  const more = button("", null, () => {
    const start = displayed;
    appendRows(50);
    tbody.rows[start].tabIndex = -1;
    tbody.rows[start].focus();
  }, "text-button show-more");
  function appendRows(count) {
    for (const row of ordered.slice(displayed, displayed + count)) {
      const tr = tbody.insertRow();
      const values = populate(row, tr);
      for (const [key, name] of columns) {
        const cell = tr.insertCell();
        cell.dataset.field = key;
        cell.dataset.label = name;
        const value = values[key];
        if (value instanceof Node) cell.append(value);
        else cell.textContent = value ?? TEXT.unknown;
        cell.dataset.value = cell.textContent;
      }
      displayed++;
    }
    more.hidden = displayed >= rows.length;
    more.textContent = "Show " + Math.min(50, rows.length - displayed) + " more";
  }
  appendRows(50);
  scroll.append(grid);
  wrap.append(scroll, more);
  return wrap;
}

export function selection(label, options, current, onChange, emptyLabel) {
  const control = el("label", "filter");
  const select = el("select");
  select.setAttribute("aria-label", label);
  if (!current) select.add(new Option(emptyLabel || "Select", ""));
  for (const [key, name] of options) select.add(new Option(name, key));
  select.value = current || "";
  select.disabled = select.length < 2;
  select.addEventListener("change", () => onChange(select.value));
  control.append(el("span", null, label), select);
  return control;
}

export function detail(title, children) {
  const node = el("details");
  node.append(el("summary", null, title), ...children);
  return node;
}
