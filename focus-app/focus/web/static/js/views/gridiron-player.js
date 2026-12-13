import {el} from "./common.js?v=1";
import {
  fmtRating, franchise, gridiron, link, receiptTable, showState, statusBadge, teamChip, weekPicker
} from "./gridiron-common.js?v=1";
import {attributes, history, section, value} from "./gridiron-card-widgets.js?v=1";

function playerHero(body, data, team) {
  const card = el("section", "gr-panel gr-card-hero");
  card.dataset.testid = "gr-player-summary";
  const intro = el("div", "gr-card-intro");
  const tags = el("div", "gr-row");
  tags.append(statusBadge(data.status));
  if (team) tags.append(teamChip(team, data.week.number));
  intro.append(el("p", "gr-kicker", "Week " + data.week.number + " · Player card"),
    el("h2", null, data.alias), tags,
    el("p", "gr-muted", "Private · visible only to you and your team lead."));
  const number = el("div", "gr-player-rating");
  number.append(el("span", "gr-kicker", "Overall"), fmtRating(data.status === "READY" ? data.overall : null));
  if (data.status === "PROVISIONAL") {
    intro.append(el("p", "gr-note", "Provisional · There is not enough evidence for a rating yet."));
  }
  card.append(intro, number);
  body.append(card);
}

export async function render(host, params, api) {
  await gridiron(host, api, "Player", async (body, ctx, get) => {
    let player = params.get("player") || params.get("player_id");
    if (!player || !ctx.gates?.player_cards) {
      const me = await get("me");
      if (!showState(body, me)) {
        if (ctx.gates?.player_cards && ctx.default_franchise_id &&
            api.context.data.identity.grants.includes("team_lead")) {
          body.append(link("team", "Open team roster", {franchise: ctx.default_franchise_id, week: ctx.week?.number}));
        }
        return;
      }
      player = me.data.player_id;
    }
    if (!player || !ctx.gates?.player_cards) {
      body.append(el("p", "gr-note", "There is no player card available for this account."));
      return;
    }
    const week = params.get("week") || ctx.week?.number;
    const query = new URLSearchParams();
    if (week) query.set("week", week);
    if (player === "." || player === "..") {
      body.append(el("p", "gr-note", "This player card is unavailable."));
      return;
    }
    const result = await get("players/" + encodeURIComponent(player) + (query.size ? "?" + query : ""));
    if (result.status !== "blocked") body.append(weekPicker(params, ctx, result.data.week?.number));
    showState(body, result);
    const data = result.data;
    if (!["ready", "unknown"].includes(result.status) || !data.status || !data.week) return;
    playerHero(body, data, franchise(ctx, data.franchise_id));
    if (data.status === "READY") {
      attributes(body, data.attributes);
      if (data.fits?.length) {
        const sectionFits = section("Position fits", "gr-player-fits");
        sectionFits.append(receiptTable("gr-fits", "Position fits", [
          ["position", "Position"], ["fit", "Fit"]
        ], data.fits, row => ({position: value(row.position), fit: fmtRating(row.fit)})));
        body.append(sectionFits);
      }
    }
    history(body, data, false);
  });
}
