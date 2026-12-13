import {el} from "./common.js?v=1";
import {franchise, gridiron, receiptTable, showState, teamChip, weekPicker} from "./gridiron-common.js?v=1";
import {section, value} from "./gridiron-card-widgets.js?v=1";

export async function render(host, params, api) {
  await gridiron(host, api, "Leaders", async (body, ctx, get) => {
    const week = params.get("week") || ctx.week?.number;
    const query = week ? "?" + new URLSearchParams({week}) : "";
    const reply = await get("leaders" + query);
    if (!showState(body, reply)) return;
    if (ctx.gates?.individual_leaderboard !== true) {
      body.append(el("p", "gr-note", "Individual leaderboards are unavailable in this league."));
      return;
    }
    body.append(weekPicker(params, ctx, reply.data.week?.number));
    const leaders = section("Football statistics", "gr-leaders");
    if (reply.data.rows?.length) {
      leaders.append(receiptTable("gr-leaders-table", "Football statistics", [
        ["alias", "Alias"], ["team", "Team"], ["mvp", "MVP points"], ["games", "Games"]
      ], reply.data.rows, row => ({
        alias: value(row.alias), team: teamChip(franchise(ctx, row.franchise), week),
        mvp: value(row.mvp_points), games: value(row.games)
      })));
    } else leaders.append(el("p", "gr-note", "No published statistics for this week."));
    body.append(leaders);
  });
}
