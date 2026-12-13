import {button, el, fmtUtcAsSite, label} from "./common.js?v=1";
import {
  gridiron, link, provenanceFooter, ratingDial, receiptTable, revisedChip,
  showState, statusBadge, teamChip, weekPicker
} from "./gridiron-common.js?v=1";
import {attributes, history, percentage, section, value} from "./gridiron-card-widgets.js?v=1";
import {detail, selection} from "./widgets.js?v=1";

function pickers(body, params, ctx, franchise, week) {
  const controls = el("div", "gr-row gr-card-pickers");
  controls.append(selection("Franchise", ctx.franchises.map(f => [f.id, f.name]), franchise, id => {
    location.hash = "gridiron-team?" + new URLSearchParams({franchise: id, week});
  }), weekPicker(params, ctx, week));
  body.append(controls);
}

function teamSummary(body, result, team, revision, versions) {
  const {summary, week} = result.data;
  const summaryCard = el("section", "gr-panel gr-card-hero");
  summaryCard.dataset.testid = "gr-team-summary";
  const intro = el("div", "gr-card-intro");
  const row = el("div", "gr-row");
  row.append(teamChip(team, week.number));
  const selected = versions.findIndex(item => item.revision === revision);
  if (selected > 0) {
    const previous = versions[selected - 1].revision;
    const path = new URLSearchParams({franchise: team.id, week: week.number, revision: previous});
    row.append(revisedChip(previous, "#gridiron-team?" + path));
  }
  intro.append(el("p", "gr-kicker", "Week " + week.number + " · Team card"), row);
  intro.append(el("p", "gr-muted", "Ratings come from this team's canonical FOCUS facts for the week, pooled. " +
    "Game only · not an employment evaluation."));
  summaryCard.append(intro, ratingDial(summary));
  body.append(summaryCard);
  return intro;
}

function revisionLinks(body, versions, team, week) {
  if (versions.length < 2) return;
  const entries = versions.map(item => {
    const target = {franchise: team.id, week: week.number, revision: item.revision};
    const anchor = link("team", "Revision " + item.revision, target);
    if (item.revision === week.rating_revision) anchor.setAttribute("aria-current", "page");
    const row = el("div", "gr-row gr-revision");
    row.append(anchor);
    if (item.created_at) row.append(el("span", "gr-muted", fmtUtcAsSite(item.created_at)));
    if (item.reason) row.append(el("span", null, label(item.reason)));
    return row;
  });
  const panel = detail("Rating revisions", entries);
  panel.className = "gr-panel gr-card-details";
  body.append(panel);
}

function digest(text) {
  if (!text) return value(null);
  const code = el("code", "gr-digest", text.slice(0, 12));
  code.title = text;
  return code;
}

function amountText(amount) {
  if (amount == null) return value(null);
  return String(amount).replace(/(\.[0-9]+?)0+$/, "$1").replace(/\.0$/, "");
}

function quantity(name, amount) {
  const pair = el("span", "gr-pair");
  pair.append(value(name), " = ", amountText(amount));
  return pair;
}

function measureRows(rows) {
  return receiptTable("gr-measures", "Measure receipts", [
    ["item", "Measure"], ["status", "Status"], ["num", "Numerator"], ["den", "Denominator"],
    ["unit", "Unit"], ["raw", "Raw"], ["sample", "Sample"], ["source", "Source object"],
    ["rows", "Rows"], ["digest", "Digest"]
  ], rows, (m, tr) => {
    const measure = el("div", "gr-measure");
    measure.append(el("strong", null, label(m.attribute)), el("code", null, m.measure));
    tr.dataset.measure = m.measure;
    const sample = el("span");
    sample.append(amountText(m.sample));
    if (m.sample_unit) sample.append(" " + m.sample_unit);
    return {
      item: measure, status: statusBadge(m.status), num: quantity(m.numerator_label, m.numerator),
      den: quantity(m.denominator_label, m.denominator), unit: value(m.unit), raw: percentage(m.raw),
      sample, source: value(m.source_object), rows: value(m.source_rows), digest: digest(m.digest)
    };
  });
}

function feedRows(rows) {
  return receiptTable("gr-feeds", "Feed receipts", [
    ["feed", "Feed"], ["coverage", "Coverage"], ["rows", "Rows"],
    ["through", "Covered through"], ["issue", "Issue"], ["digest", "Digest"]
  ], rows, feed => ({
    feed: value(feed.feed), coverage: statusBadge(feed.coverage), rows: value(feed.rows),
    through: value(fmtUtcAsSite(feed.covered_through)), issue: value(feed.issue), digest: digest(feed.digest)
  }));
}

async function receipts(body, get, path, data) {
  if (!data.receipts_ref) return;
  const block = section("Rating receipts", "gr-receipts", "Frozen measures and feed coverage for this revision.");
  body.append(block);
  const revision = data.week.rating_revision;
  const query = new URLSearchParams({week: data.week.number, revision});
  // A reference permits a drilldown. Always construct a local, revision-bound
  // request from the selected franchise. Never follow an arbitrary response URL.
  const response = await get(path + "/receipts?" + query);
  const evidence = response.data;
  showState(block, response);
  if (!["ready", "unknown"].includes(response.status)) return;
  if (evidence.week?.number !== data.week.number || evidence.week?.rating_revision !== revision) {
    block.append(el("p", "gr-note", "The receipt revision differs. Refresh the team card."));
    return;
  }
  if (evidence.measures?.length) block.append(measureRows(evidence.measures));
  else block.append(el("p", "gr-note", "No measure receipts available for this week."));
  if (evidence.feeds?.length) block.append(el("h3", "gr-card-heading", "Feed receipts"), feedRows(evidence.feeds));
  const checks = evidence.reconciliation?.checks;
  if (checks?.length) {
    const list = el("ul", "gr-checks");
    for (const check of checks) {
      const item = el("li");
      item.append(el("code", null, check.id), statusBadge(
        check.passed === true ? "PASSED" : check.passed === false ? "FAILED" : "UNKNOWN"
      ));
      list.append(item);
    }
    const disclosure = detail("Reconciliation checks", [list]);
    disclosure.className = "gr-card-details";
    block.append(disclosure);
  }
  return evidence.reconciliation?.sha;
}

function personnel(body, data, playerCards) {
  const group = el("div", "gr-grid gr-personnel");
  const lineup = section("Lineup of the week", "gr-lineup");
  if (data.lineup?.length) {
    lineup.append(receiptTable("gr-lineup-table", "Lineup of the week", [
      ["side", "Side"], ["position", "Position"], ["alias", "Alias"], ["jersey", "Jersey"],
      ["kind", "Player"], ["two", "Two-way"]
    ], data.lineup, row => ({
      side: label(row.side), position: value(row.position), alias: value(row.alias),
      jersey: value(row.jersey), kind: label(row.kind),
      two: row.two_way == null ? value(null) : row.two_way ? "Yes" : "No"
    })));
  } else lineup.append(el("p", "gr-note", "No published lineup for this week."));
  const roster = section("Roster", "gr-roster");
  if (data.roster?.length) {
    roster.append(receiptTable("gr-roster-table", "Roster", [
      ["name", "Alias"], ["position", "Position"], ["kind", "Player"]
    ], data.roster, row => ({
      name: playerCards && row.player_id ?
        link("player", row.alias, {player: row.player_id, week: data.week.number}) : value(row.alias),
      position: value(row.position), kind: label(row.kind)
    })));
  } else roster.append(el("p", "gr-note", "No roster entries for this week."));
  group.append(lineup, roster);
  body.append(group);
}

export async function render(host, params, api) {
  await gridiron(host, api, "Team", async (body, ctx, get) => {
    const week = params.get("week") || ctx.week?.number;
    const franchise = params.get("franchise") || ctx.default_franchise_id || ctx.franchises[0]?.id;
    if (!week || !franchise) {
      body.append(el("p", "gr-note", "No franchise week is available yet."));
      return;
    }
    pickers(body, params, ctx, franchise, week);
    const team = ctx.franchises.find(item => item.id === franchise);
    if (!team) {
      body.append(el("p", "gr-note", "This team is unavailable. Choose a franchise."));
      return;
    }
    const path = "franchises/" + encodeURIComponent(franchise);
    const query = new URLSearchParams({week});
    if (params.has("revision")) query.set("revision", params.get("revision"));
    const result = await get(path + "?" + query);
    const data = result.data;
    showState(body, result);
    if (!["ready", "unknown"].includes(result.status) || !data.summary) return;
    const revision = data.week.rating_revision;
    const versions = data.revisions || [];
    const selected = versions.find(item => item.revision === revision);
    const intro = teamSummary(body, result, team, revision, versions);
    revisionLinks(body, versions, team, data.week);
    const restricted = result.reasons.some(reason => reason.code === "DETAIL_OUT_OF_SCOPE");
    let sha;
    if (!restricted) {
      attributes(body, data.attributes);
      sha = await receipts(body, get, path, data);
    }
    history(body, data, true);
    personnel(body, data, !restricted && ctx.gates?.player_cards);
    const rows = [["Rating run", selected?.rating_run_id], ["Rating revision", revision],
      ["Canonical status", data.summary.canonical_status]];
    if (sha) rows.push(["Reconciliation SHA", sha]);
    body.append(provenanceFooter(rows));
    const jumps = el("nav", "gr-row gr-jumps");
    jumps.setAttribute("aria-label", "Team card sections");
    for (const [target, name] of [["gr-receipts", "Receipts"], ["gr-history", "History"], ["gr-roster", "Roster"]]) {
      const section = body.querySelector('[data-testid="' + target + '"]');
      if (!section) continue;
      section.tabIndex = -1;
      jumps.append(button(name, null, () => {
        section.focus({preventScroll: true});
        section.scrollIntoView({block: "start"});
      }, "gr-jump"));
    }
    intro.append(jumps);
  });
}
