import {el, label} from "./common.js?v=1";
import {fmtRating, franchise, gridiron, link, notPlayedCard, revisedChip, showState, statusBadge, teamChip} from "./gridiron-common.js?v=1";

function fixtureCard(game, ctx, week) {
  const item = el("article", "gr-fixture");
  item.dataset.fixture = game.fixture_id;
  const title = el("header", "gr-section-head");
  const final = game.outcome === "SIMULATED";
  const withheld = game.outcome === "RATING_UNKNOWN";
  const result = final ? (game.went_to_overtime ? "Final · OT" : "Final") :
    withheld ? "Not played" : game.outcome ? label(game.outcome) : "Scheduled";
  title.append(el("span", "gr-kicker", "Game " + game.slot), el("strong", null, result));
  item.append(title);
  for (const side of ["away", "home"]) {
    const row = el("div", "gr-side");
    const team = franchise(ctx, game[side]);
    if (team && team.id === game.winner) row.classList.add("gr-winner");
    const sideName = el("span", "gr-muted", label(side));
    const points = fmtRating(game[side + "_points"]);
    row.append(teamChip(team, week.number), sideName, points);
    item.append(row);
  }
  if (withheld) item.append(notPlayedCard(game, ctx, week.number));
  else if (game.reason) item.append(el("p", "gr-note", game.reason));
  if (game.tiebreak_rule) item.append(el("p", "gr-note", label(game.tiebreak_rule)));
  if (game.outcome) {
    const links = el("div", "gr-section-head");
    const params = {fixture: game.fixture_id};
    links.append(link("game", "Gamecenter", params));
    if (game.previous_revision != null) {
      const href = link("game", "", {...params, revision: game.previous_revision}).hash;
      links.append(revisedChip(game.previous_revision, href));
    }
    item.append(links);
  }
  return item;
}

export function fixtures(week, ctx, current = false) {
  const section = el("section", "gr-week");
  section.dataset.week = week.number;
  const title = el("header", "gr-section-head");
  const more = current ? link("schedule", "Full schedule") : link("league", "Week overview", {week: week.number});
  const heading = el("div", "gr-row");
  heading.append(el("h2", null, current ? "This week" : "Week " + week.number),
    el("span", "gr-muted", [label(week.phase), week.iso_week].join(" · ")));
  if (!current) heading.append(statusBadge(week.state));
  title.append(heading, more);
  section.append(title);
  const grid = el("div", "gr-grid");
  for (const game of week.fixtures) grid.append(fixtureCard(game, ctx, week));
  if (week.fixture_count === 0) grid.append(el("p", "gr-note", "No fixtures this week."));
  section.append(grid);
  return section;
}

export function seasonCounts(schedule) {
  const counts = el("dl", "gr-counts");
  for (const [name, key] of [
    ["Franchises", "franchise_count"], ["Weeks", "week_count"], ["Games", "fixture_count"],
    ["Played", "played_count"], ["Playoff slots", "playoff_slots"]
  ]) {
    const value = el("dd");
    value.append(fmtRating(schedule[key]));
    const pair = el("div");
    pair.append(el("dt", null, name), value);
    counts.append(pair);
  }
  return counts;
}

export async function render(host, params, api) {
  await gridiron(host, api, "Schedule", async (body, ctx, get) => {
    const season = params.get("season");
    const result = await get("schedule" + (season ? "?season=" + encodeURIComponent(season) : ""));
    if (!showState(body, result)) return;
    const overview = el("section", "gr-panel");
    overview.append(el("h2", null, ctx.season.title), seasonCounts(result.data));
    body.append(overview);
    for (const week of result.data.weeks) body.append(fixtures(week, ctx));
  });
}
