import {button, el} from "./common.js?v=1";
import {detail} from "./widgets.js?v=1";
import {
  fmtRating, franchise, gridiron, link, notPlayedCard, provenanceFooter,
  receiptTable, revisedChip, showState, teamChip
} from "./gridiron-common.js?v=1";
import {Replay} from "./gridiron-field.js?v=1";

const stats = {
  Offense: {
    pass_att: "Pass attempts", pass_cmp: "Completions", pass_yds: "Passing yards", pass_td: "Passing TD",
    int_thrown: "Interceptions thrown", sacked: "Times sacked", rec: "Receptions",
    rec_yds: "Receiving yards", rec_td: "Receiving TD", rush_att: "Carries", rush_yds: "Rushing yards",
    rush_td: "Rushing TD", fumbles_lost: "Fumbles lost", two_pt_att: "Two-point attempts",
    two_pt_made: "Two-point conversions"
  },
  Defense: {tackles: "Tackles", sacks: "Sacks", def_int: "Interceptions", forced_fumbles: "Forced fumbles"},
  Special: {
    fg_att: "Field goal attempts", fg_made: "Field goals", xp_att: "Extra point attempts",
    xp_made: "Extra points", punts: "Punts", punt_yds: "Punting yards",
    kick_returns: "Kick returns", kick_return_yds: "Return yards"
  }
};

function gameHeader(game, ctx) {
  const {result, teams, revisions} = game;
  const card = el("section", "gr-panel gr-match");
  const head = el("div", "gr-row");
  const week = game.week.number;
  head.append(el("h2", "gr-kicker", "Week " + week + " · Revision " + result.revision));
  for (const {revision} of revisions) {
    if (revision === result.revision) continue;
    const other = link("game", "Revision " + revision, {fixture: result.fixture_id, revision});
    head.append(revision === result.previous_revision ? revisedChip(revision, other.hash) : other);
  }
  const points = el("div", "gr-final");
  for (const side of ["home", "away"]) {
    const team = teams[side];
    const row = el("div", "gr-opponent");
    const total = el("strong");
    total.append(fmtRating(result[side + "_points"]));
    row.append(el("span", "gr-muted", side === "home" ? "Home" : "Away"),
      teamChip(team, week), total, el("span", "gr-muted", "points"));
    points.append(row);
  }
  card.append(head, points);
  if (result.outcome === "RATING_UNKNOWN") {
    card.append(notPlayedCard(result, ctx, week));
  } else if (result.outcome === "SIMULATED") {
    const winner = franchise(ctx, result.winner);
    const final = ["Final", result.went_to_overtime && "Overtime",
      result.tiebreak_rule && result.tiebreak_rule !== "OVERTIME" &&
        "Tiebreak · " + result.tiebreak_rule.replaceAll("_", " ").toLowerCase(),
      winner ? "Winner · " + winner.name : "Tie"];
    card.append(el("strong", "gr-verdict", final.filter(Boolean).join(" · ")));
  }
  for (const team of Object.values(teams)) {
    if (result.neutral?.[team.id]) {
      card.append(el("p", "gr-note", team.name + " · No planned work this week — ratings carried forward"));
    }
  }
  return card;
}

function boxStatistics(box, ctx) {
  const card = el("section", "gr-panel");
  const strip = el("div", "gr-row gr-stat-tabs");
  strip.setAttribute("role", "tablist");
  strip.setAttribute("aria-label", "Box statistics");
  const content = el("div");
  content.setAttribute("role", "tabpanel");
  content.id = "gr-statistics";
  function choose(tab) {
    for (const node of strip.children) {
      node.tabIndex = node === tab ? 0 : -1;
      node.setAttribute("aria-selected", String(node === tab));
    }
    content.setAttribute("aria-labelledby", tab.id);
    const labels = stats[tab.textContent];
    const rows = box.filter(row => Object.keys(row.stats).some(key => Object.hasOwn(labels, key)));
    if (!rows.length) {
      content.replaceChildren(el("p", "gr-note", "No statistics recorded for this unit."));
      return;
    }
    const table = receiptTable("gridiron-box", tab.textContent + " statistics",
      [["alias", "Alias"], ["team", "Team"], ["stats", "Statistics"]], rows, (row, tr) => {
        tr.dataset.order = row.display_order;
        const entries = el("div", "gr-row");
        for (const [key, value] of Object.entries(row.stats)) {
          if (!Object.hasOwn(labels, key)) continue;
          const entry = el("span", "gr-stat", labels[key] + " ");
          entry.append(fmtRating(value));
          entries.append(entry);
        }
        return {alias: row.alias, team: franchise(ctx, row.franchise_id)?.name, stats: entries};
      });
    content.replaceChildren(table);
  }
  for (const name of Object.keys(stats)) {
    const tab = button(name, null, () => choose(tab), "");
    tab.id = "gr-tab-" + name.toLowerCase();
    tab.setAttribute("role", "tab");
    tab.setAttribute("aria-controls", content.id);
    strip.append(tab);
  }
  strip.addEventListener("keydown", event => {
    const tabs = Array.from(strip.children);
    const index = tabs.indexOf(event.target);
    const keys = {ArrowRight: index + 1, ArrowLeft: index - 1, Home: 0, End: tabs.length - 1};
    if (!Object.hasOwn(keys, event.key)) return;
    event.preventDefault();
    const target = tabs[(keys[event.key] + tabs.length) % tabs.length];
    choose(target);
    target.focus();
  });
  choose(strip.firstChild);
  card.append(el("h2", "", "Box statistics"), strip, content);
  return card;
}

function lineups(game) {
  const card = el("section", "gr-panel");
  card.append(el("h2", "", "Lineups"));
  for (const side of ["home", "away"]) {
    const title = game.teams[side].name + " · " + side;
    const table = receiptTable("gridiron-lineup-" + side, title, [
      ["alias", "Alias"], ["position", "Position"], ["jersey", "Jersey"],
      ["kind", "Player type"], ["two_way", "Two-way"]
    ], game.lineups[side], slot => ({
      alias: slot.alias, position: slot.position, jersey: slot.jersey,
      kind: slot.kind === "AVATAR" ? "Avatar" : "Person", two_way: slot.two_way ? "Yes" : "No"
    }));
    card.append(detail(title, [table]));
  }
  return card;
}

// Request the selected revision explicitly on every page, including if it was
// the head revision on initial load. Never stitch a correction into a replay.
async function fetchPlays(body, get, path, result) {
  const query = new URLSearchParams({revision: result.revision});
  const plays = [];
  do {
    const page = await get(path + "/plays?" + query);
    if (!showState(body, page)) return null;
    if (page.data.revision !== result.revision || page.data.play_count !== result.play_count
        || !page.data.plays.length) throw new TypeError("Inconsistent play log");
    for (const play of page.data.plays) {
      if (play.number !== plays.length + 1 || plays.length >= result.play_count) {
        throw new TypeError("Inconsistent play sequence");
      }
      plays.push(play);
    }
    if (!page.next_cursor) break;
    query.set("cursor", page.next_cursor);
  } while (true);
  if (plays.length !== result.play_count) throw new TypeError("Incomplete play log");
  return plays;
}

export async function render(host, params, api) {
  await gridiron(host, api, "Gamecenter", async (body, ctx, get) => {
    let fixture = params.get("fixture");
    if (!fixture) {
      const week = params.get("week") ?? ctx.week.number;
      const schedule = await get("schedule?" + new URLSearchParams({week}));
      if (!showState(body, schedule)) return;
      fixture = schedule.data.default_fixture_id;
    }
    if (!fixture || !/^GFX-[a-f0-9]{64}$/.test(fixture)) {
      body.append(link("schedule", "Choose a game from the schedule"));
      return;
    }
    const path = "games/" + fixture;
    const suffix = params.has("revision") ? "?" + new URLSearchParams({revision: params.get("revision")}) : "";
    const reply = await get(path + suffix);
    const {result, provenance} = reply.data;
    const ready = showState(body, reply);
    if (!ready && !(reply.status === "unknown" && result?.outcome === "RATING_UNKNOWN")) return;
    const teams = {home: franchise(ctx, result.home), away: franchise(ctx, result.away)};
    const game = {...reply.data, teams};
    body.append(gameHeader(game, ctx));
    if (ready && result.outcome === "SIMULATED") {
      const plays = await fetchPlays(body, get, path, result);
      if (plays) {
        const replay = el("section");
        body.append(replay);
        new Replay(replay, game, plays, {signal: api.signal, playNumber: Number(params.get("play"))});
      }
      body.append(boxStatistics(game.box, ctx), lineups(game));
    }
    if (provenance) body.append(provenanceFooter([
      ["Engine version", provenance.engine_version], ["Seed", provenance.seed],
      ["Play-log hash", provenance.play_log_sha], ["Lineup hash", provenance.lineup_sha],
      ["Box hash", provenance.box_sha], ["Rating run", provenance.rating_run_id],
      ["Rating revision", provenance.rating_revision]
    ]));
  });
}
