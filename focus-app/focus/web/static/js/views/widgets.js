import {button, el, icon, TEXT} from "./common.js?v=1";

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

// Keep DOM cost bounded on first paint. Preserve the server's row order.
export function table(id, caption, columns, rows, populate) {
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
  for (const [key, name] of columns) {
    const th = el("th", null, name);
    th.scope = "col";
    th.dataset.field = key;
    tr.append(th);
  }
  let displayed = 0;
  const more = button("", null, () => {
    const start = displayed;
    appendRows();
    tbody.rows[start].tabIndex = -1;
    tbody.rows[start].focus();
  }, "text-button show-more");
  function appendRows() {
    for (const row of rows.slice(displayed, displayed + 50)) {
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
  appendRows();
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
