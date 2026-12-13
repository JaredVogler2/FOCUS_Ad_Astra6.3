import {el} from "./common.js?v=1";
import {fmtRating, franchise, gridiron, receiptTable, showState, statusBadge, teamChip, weekPicker} from "./gridiron-common.js?v=1";
import {fixtures, seasonCounts} from "./gridiron-schedule.js?v=1";
import {standings} from "./gridiron-standings.js?v=1";
import {panel} from "./widgets.js?v=1";

function hero(ctx, params, schedule, number) {
  const banner = el("section", "gr-panel gr-hero");
  const heading = el("header", "gr-section-head");
  const copy = el("div");
  copy.append(el("p", "gr-kicker", ctx.season.title), el("h2", null, ctx.league.title));
  heading.append(copy, weekPicker(params, ctx, number));
  const badges = el("div", "gr-row");
  badges.append(el("strong", null, "Week " + number));
  const week = ctx.weeks.find(item => String(item.number) === String(number));
  for (const value of [week?.state, ctx.league_mode, ctx.policy_status]) badges.append(statusBadge(value));
  banner.append(heading, badges);
  if (schedule) banner.append(seasonCounts(schedule));
  banner.append(el("p", "gr-note", "Game only · built from canonical team facts · not an employment evaluation"));
  return banner;
}

function ratings(ctx, data) {
  const {card} = panel("Team ratings", "Week " + data.week.number + " · Published order");
  card.append(receiptTable("gr-team-ratings", "Team ratings", [
    ["rank", "Rank"], ["team", "Team"], ["overall", "Week team rating"], ["offense", "Offense rating"],
    ["defense", "Defense rating"], ["status", "Status"]
  ], data.ratings, row => {
    const state = el("div", "gr-rating-state");
    state.append(statusBadge(row.status));
    if (row.status === "NEUTRAL") state.append(el("p", "gr-note", "No planned work this week — ratings carried forward"));
    return {
      team: teamChip(franchise(ctx, row.franchise_id), data.week.number), rank: fmtRating(row.rank),
      overall: fmtRating(row.overall), offense: fmtRating(row.offense), defense: fmtRating(row.defense),
      status: state
    };
  }));
  return card;
}

function playoffs(ctx, data) {
  const box = el("section", "gr-panel");
  box.append(el("h2", null, "Playoff picture"));
  const list = el("div", "gr-seeds");
  for (const row of data.seeds) {
    const seat = el("div", "gr-row");
    seat.append(el("strong", null, "Seed " + row.playoff_seed),
      teamChip(franchise(ctx, row.franchise_id), data.week.number));
    list.append(seat);
  }
  box.append(list, el("p", "gr-note", "Provisional seeds through week " + data.through_week));
  return box;
}

export async function render(host, params, api) {
  await gridiron(host, api, "League", async (body, ctx, get) => {
    const number = params.get("week") ?? ctx.week?.number;
    const suffix = number ? "?week=" + encodeURIComponent(number) : "";
    const [schedule, table] = await Promise.all([get("schedule" + suffix), get("standings" + suffix)]);
    body.append(hero(ctx, params, schedule.status === "ready" ? schedule.data : null, number));
    if (showState(body, schedule)) {
      const week = schedule.data.weeks.find(item => String(item.number) === String(number));
      if (week) body.append(fixtures(week, ctx, true));
    }
    if (showState(body, table)) {
      body.append(standings(table.data, ctx, true), ratings(ctx, table.data), playoffs(ctx, table.data));
    }
  });
}
