import {lineChart, palette} from "../charts.js?v=1";
import {el} from "./common.js?v=1";
import {attributeBar, fmtRating} from "./gridiron-common.js?v=1";
import {panel} from "./widgets.js?v=1";

// Use the stored decimal text for details. Percentages are display formatting.
const percent = new Intl.NumberFormat("en-US", {style: "percent", maximumFractionDigits: 6});

export function value(input) {
  return input == null || input === "" ? fmtRating(null) : String(input);
}

export function percentage(decimal) {
  return decimal == null || decimal === "" ? fmtRating(null) : percent.format(decimal);
}

export function section(title, testId, description) {
  const {card} = panel(title, description);
  card.dataset.testid = testId;
  card.classList.add("gr-card-block");
  return card;
}

export function attributes(body, items) {
  if (!items?.length) return;
  const card = section("Attribute ratings", "gr-attributes", "Prior and current week · weights from the game policy");
  const grid = el("div", "gr-attribute-grid");
  for (const item of items) {
    const bar = attributeBar(item);
    bar.dataset.attribute = item.code;
    grid.append(bar);
  }
  card.append(grid);
  body.append(card);
}

function chartInk(chart) {
  // Reuse the shared chart geometry and non-color series shapes on the dark canvas.
  for (const shape of chart.querySelectorAll("svg [fill], svg [stroke]")) {
    const channel = shape.hasAttribute("stroke") ? "stroke" : "fill";
    const series = palette.indexOf(shape.getAttribute(channel));
    if (series >= 0) shape.setAttribute(channel, ["var(--gr-accent)", "var(--gr-gold)", "var(--gr-steel)"][series]);
  }
  for (const cell of chart.querySelectorAll(".chart-values tbody tr td:last-child")) {
    if (cell.textContent === "unknown") cell.replaceChildren(fmtRating(null));
  }
}

export function history(body, data, team) {
  // The API returns the permitted window in order. Do not show an inconsistent window.
  const rows = data.history;
  if (!rows?.length) return;
  const selected = data.week?.number;
  const block = el("section", "gr-panel gr-history");
  block.dataset.testid = "gr-history";
  body.append(block);
  if (!selected || rows.some(row => !(row.week > 0 && row.week <= selected))) {
    block.append(el("p", "gr-note", "History unavailable for the selected week. Refresh this view."));
    return;
  }
  const series = [{label: team ? "Team rating" : "Overall", values: rows.map(item => item.overall)}];
  if (team) {
    series.push({label: "Offense rating", values: rows.map(item => item.offense)});
    series.push({label: "Defense rating", values: rows.map(item => item.defense)});
  }
  const plot = lineChart({
    title: "Rating history", xLabel: "Week", yLabel: "Rating",
    labels: rows.map(item => "W" + item.week), series, includeZero: false,
    format: n => n.toFixed(1),
    summary: "Through week " + selected + ". Gaps indicate weeks without a published rating."
  });
  chartInk(plot);
  block.append(plot);
}
