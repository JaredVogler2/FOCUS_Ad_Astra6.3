import {el} from "./common.js?v=1";
import {fmtRating, franchise, gridiron, link, percent, receiptTable, showState, signed, teamChip, weekPicker} from "./gridiron-common.js?v=1";
import {panel} from "./widgets.js?v=1";

export function standings(data, ctx, compact = false) {
  const name = compact ? "Standings snapshot" : "Standings through week " + data.through_week;
  const {card, top} = panel(name, data.franchise_count + " franchises · " + data.playoff_slots + " playoff slots");
  const number = data.week.number;
  if (compact) top.append(link("standings", "Full standings", {week: number}));
  const columns = [
    ["rank", "Rank"], ["team", "Team"], ["played", "Played"], ["wins", "W"],
    ["losses", "L"], ["ties", "T"], ["not_played", "NP"]
  ];
  if (!compact) columns.push(["points_for", "PF"], ["points_against", "PA"], ["diff", "Diff"]);
  columns.push(["league_points", "League points"]);
  if (!compact) columns.push(["win_pct", "Win %"], ["seed", "Seed"]);
  card.append(receiptTable("gr-standings", name, columns, data.rows, row => ({
    ...row, team: teamChip(franchise(ctx, row.franchise_id), number),
    diff: signed(row.diff), win_pct: percent(row.win_pct), seed: fmtRating(row.playoff_seed)
  })));
  if (!compact) {
    const notes = el("aside", "gr-guide");
    const rules = Array.isArray(data.tie_break) ? data.tie_break.join(" → ") : data.tie_break;
    notes.append(el("p", null, "NP · Not played. PF · Points for. PA · Points against. Seeds are provisional."),
      el("h3", null, "Tie-break order"), el("p", null, rules));
    card.append(notes);
  }
  return card;
}

export async function render(host, params, api) {
  await gridiron(host, api, "Standings", async (body, ctx, get) => {
    const number = params.get("week") ?? ctx.week?.number;
    body.append(weekPicker(params, ctx, number));
    const result = await get("standings" + (number ? "?week=" + encodeURIComponent(number) : ""));
    if (showState(body, result)) body.append(standings(result.data, ctx));
  });
}
