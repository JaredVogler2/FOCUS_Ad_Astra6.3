import {el} from "./common.js?v=1";
import {gridiron, link, receiptTable, showState, statusBadge} from "./gridiron-common.js?v=1";
import {percentage, section, value} from "./gridiron-card-widgets.js?v=1";

const legend = [
  ["READY", "The evidence checks passed and a rating is available."],
  ["NEUTRAL", "No planned work or no sample. The previous rating carries forward."],
  ["UNKNOWN", "Required evidence is missing or could not be verified. Ratings are withheld."],
  ["UNAVAILABLE", "The game policy excludes the attribute or the required source is unavailable."]
];

function statusLegend() {
  const statuses = section("Rating states", "gr-legend");
  const list = el("dl", "gr-legend-list");
  for (const [status, text] of legend) {
    const term = el("dt");
    term.append(statusBadge(status));
    list.append(term, el("dd", null, text));
  }
  statuses.append(list);
  return statuses;
}

function policy(ctx) {
  const info = section("Data sources and governance", "gr-policy");
  const copy = el("div", "gr-policy-copy");
  copy.append(
    el("p", null, "Weekly team ratings pool the team’s verified FOCUS facts. " +
      "Inputs include planned and completed work, work sequence, defect evidence and recovery of delayed work."),
    el("p", null, "Open a team card to trace its measures, feed coverage and reconciliation checks. " +
      "Detailed receipts require access to that team."),
    el("p", null, "Game results and awards do not affect production assignments or qualifications."),
    link("team", "Explore team cards", {franchise: ctx.default_franchise_id, week: ctx.week?.number})
  );
  info.append(copy);
  return info;
}

function catalog(rows) {
  const block = section("Attribute catalog", "gr-catalog", "The current league policy supplies all formulas and weights.");
  if (!rows?.length) {
    block.append(el("p", "gr-note", "No attributes published for this policy."));
    return block;
  }
  block.append(receiptTable("gr-catalog-table", "Attribute catalog", [
    ["name", "Attribute"], ["measure", "Measure"], ["formula", "Formula"], ["weight", "Overall weight"],
    ["offense", "Offense"], ["defense", "Defense"], ["status", "Availability"]
  ], rows, item => {
    const name = el("div", "gr-measure");
    name.append(el("strong", null, item.name), el("code", null, item.code));
    const status = el("div", "gr-measure");
    status.append(statusBadge(item.availability));
    if (item.reason) status.append(el("code", null, item.reason));
    return {
      name, measure: value(item.measure), formula: value(item.formula), weight: percentage(item.weight),
      offense: percentage(item.unit_weights?.offense), defense: percentage(item.unit_weights?.defense), status
    };
  }));
  return block;
}

export async function render(host, params, api) {
  await gridiron(host, api, "About Gridiron", async (body, ctx, get) => {
    const response = await get("attributes");
    if (!showState(body, response)) return;
    const group = el("div", "gr-grid");
    group.append(statusLegend(), policy(ctx));
    body.append(group, catalog(response.data.attributes));
  });
}
