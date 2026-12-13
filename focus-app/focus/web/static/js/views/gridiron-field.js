// A view of a retained play. The engine owns yards, points and possession.
import {button, el} from "./common.js?v=1";

const ns = "http://www.w3.org/2000/svg";
const offsets = {QB: 58, RB: 96, WR: 14, TE: 20, OL: 4, K: 58, P: 96, DL: 22, LB: 58, DB: 100};
const slotY = {QB: [262], RB: [310], WR: [66, 457, 118], TE: [403], OL: [182, 222, 262, 302, 342],
  K: [262], P: [262]};
const clamp = (x, low, high) => Math.max(low, Math.min(high, x));

function draw(parent, tag, attrs, text) {
  const node = document.createElementNS(ns, tag);
  for (const [name, value] of Object.entries(attrs)) node.setAttribute(name, value);
  if (text != null) node.textContent = text;
  parent.append(node);
  return node;
}

function turf(svg, teams) {
  const art = draw(svg, "g", {"aria-hidden": true});
  draw(art, "rect", {width: 1000, height: 525, fill: "#0B3827"});
  for (let i = 0; i < 10; i++) {
    draw(art, "rect", {x: 100 + i * 80, y: 12, width: 80, height: 501,
      fill: i % 2 ? "#276747" : "#215E41"});
  }
  for (const [team, x, angle] of [[teams.home, 50, -90], [teams.away, 950, 90]]) {
    draw(art, "rect", {x: x - 49, y: 12, width: 98, height: 501, fill: team.color,
      stroke: "var(--gr-ink)", "stroke-width": 2});
    draw(art, "text", {fill: team.ink, "font-weight": 800, "font-size": 34, "letter-spacing": 3,
      transform: "translate(" + x + " 262) rotate(" + angle + ")", y: 12,
      "text-anchor": "middle"}, team.short_name.toUpperCase());
  }
  const lines = draw(art, "g", {stroke: "#E4FFE2", fill: "none"});
  draw(lines, "rect", {x: 1, y: 12, width: 998, height: 501, "stroke-width": 2});
  for (let yard = 0; yard <= 100; yard += 5) {
    const x = 100 + 8 * yard;
    draw(lines, "line", {x1: x, y1: 12, x2: x, y2: 513,
      "stroke-width": yard % 10 ? 1 : 2, "stroke-dasharray": yard % 10 ? "3 9" : "none"});
    if (yard && yard < 100 && yard % 10 === 0) {
      for (const y of [40, 499]) {
        draw(art, "text", {x: x + 6, y, fill: "#D5E9DC", "font-size": 18,
          "font-weight": 750}, Math.min(yard, 100 - yard));
      }
    }
  }
  for (const y of [207, 317]) {
    draw(lines, "line", {x1: 100, y1: y, x2: 900, y2: y, "stroke-dasharray": "1 7", "stroke-width": 7});
  }
}

function marker(svg, team, slot, x, y, active) {
  const group = draw(svg, "g", {role: "img", "aria-label": [slot.alias, slot.position, team.short_name].join(", "),
    transform: "translate(" + x + " " + y + ")", "data-position": slot.position});
  const r = active ? 19 : 14;
  draw(group, "circle", {r: r + 3, fill: "#081E18"});
  draw(group, "circle", {r, fill: team.color, stroke: "#FFFFFF", "stroke-width": 2.5});
  draw(group, "text", {"font-size": 12, "font-weight": 700, y: 4, fill: team.ink,
    "text-anchor": "middle"}, slot.jersey);
}

function playClock(play) {
  const seconds = play.clock;
  if (seconds == null) return "Untimed";
  return Math.floor(seconds / 60) + ":" + String(seconds % 60).padStart(2, "0");
}

function situation(play) {
  if (play.down == null) return play.play_type.replaceAll("_", " ").toLowerCase();
  return "Down " + play.down + " · " + play.distance + " yd";
}

export function renderField(svg, game, play, opts = {}) {
  const {lineups, result} = game;
  const teams = opts.teams || game.teams;
  const home = play.possession === result.home;
  const [off, def, dir] = home ? ["home", "away", 1] : ["away", "home", -1];
  const x = yard => home ? 100 + 8 * yard : 900 - 8 * yard;
  const los = clamp(x(play.yard_line), 120, 880);
  svg.setAttribute("viewBox", "0 0 1000 525");
  svg.setAttribute("role", "img");
  svg.setAttribute("aria-label", "Offense: " + teams[off].short_name + ", defense: " + teams[def].short_name
    + ", down " + (play.down ?? "not applicable") + ", distance "
    + (play.distance == null ? "not applicable" : play.distance + " yards") + ", ball spot " + play.yard_line);
  svg.replaceChildren();
  turf(svg, teams);
  draw(svg, "line", {class: "gr-los", x1: los, x2: los, y1: 12, y2: 513, stroke: "#FFDF71", "stroke-width": 5});
  if (play.distance != null && !["PAT", "TWO_POINT", "KICKOFF"].includes(play.play_type)) {
    const first = x(Math.min(100, play.yard_line + play.distance));
    draw(svg, "line", {class: "gr-first", x1: first, x2: first, y1: 12, y2: 513, stroke: "#ECF7B7",
      "stroke-width": 5, "stroke-dasharray": "12 7"});
  }
  const end = x(play.end_yard_line);
  const path = "M" + los + " 262 Q" + (los + end) / 2 + " 144 " + end + " 262";
  draw(svg, "path", {class: "gr-flight", d: path, stroke: "#081E18", "stroke-width": 7,
    "stroke-dasharray": "10 6", fill: "none"});
  draw(svg, "path", {d: path, stroke: "#E2A16C", "stroke-width": 4, "stroke-dasharray": "10 6", fill: "none"});
  const ball = draw(svg, "g", {transform: "translate(" + end + " 262) rotate(-28)"});
  draw(ball, "ellipse", {rx: 11, ry: 7, fill: "#E2A16C", stroke: "#081E18", "stroke-width": 2});
  draw(ball, "path", {d: "M-5 0H5 M-3 -2v4 M0 -2v4 M3 -2v4", stroke: "#081E18", fill: "none"});
  // On kicking plays, substitute the recorded specialist and returner into the formation.
  const kicker = lineups[off].find(s => s.side === "SPECIAL" && s.player_id === play.actor);
  const returner = play.play_type === "KICKOFF" && lineups[def].find(s => s.player_id === play.target);
  const formation = lineups[off].filter(s => s.side === "OFFENSE");
  const coverage = lineups[def].filter(s => s.side === "DEFENSE");
  const active = new Set([play.actor, play.target, play.defender]);
  formation.forEach((player, i) => {
    const slot = kicker && player.position === "QB" ? kicker : player;
    const delta = offsets[slot.position] + (slot.position === "OL" ? (i % 3) * 4 : 0);
    marker(svg, teams[off], slot, clamp(los - dir * delta, 110, 890),
      slotY[slot.position][slot.slot - 1], active.has(slot.player_id));
  });
  coverage.forEach((slot, i) => {
    const player = i === 0 && returner && !coverage.some(s => s.player_id === play.target) ? returner : slot;
    const delta = offsets[slot.position] + (slot.position === "DB" ? (i % 2) * 4 : 0);
    marker(svg, teams[def], player, clamp(los + dir * delta, 110, 890),
      75 + (i * 36) % 385, active.has(player.player_id));
  });
}

export class Replay {
  constructor(host, game, plays, {signal, playNumber} = {}) {
    this.game = game;
    this.plays = plays;
    this.index = Math.max(0, plays.findIndex(p => p.number === playNumber));
    this.playing = false;
    this.motion = matchMedia("(prefers-reduced-motion: reduce)");
    this.host = host;
    host.classList.add("gr-replay");
    host.setAttribute("aria-label", "Game replay");
    this.svg = document.createElementNS(ns, "svg");
    this.caption = el("strong", "gr-caption");
    this.points = el("span");
    const ribbon = el("div", "gr-ribbon");
    ribbon.append(this.caption, this.points);
    this.live = el("p", "gr-description");
    this.live.setAttribute("aria-live", "polite");
    this.live.setAttribute("aria-atomic", "true");
    this.controls = el("div", "gr-transport");
    this.toggle = button("Play", null, () => this.playing ? this.pause() : this.play(), "gr-play");
    this.next = button("Next play", null, () => this.seek(this.index + 1), "");
    const text = button("Text replay", null, () => {
      this.pause();
      const textOnly = this.svg.toggleAttribute("hidden");
      text.setAttribute("aria-pressed", String(textOnly));
      host.classList.toggle("gr-text-mode", textOnly);
    }, "");
    text.setAttribute("aria-pressed", "false");
    this.controls.append(button("Previous play", null, () => this.seek(this.index - 1), ""),
      this.toggle, this.next, button("Restart", null, () => this.seek(0), ""), text);
    const field = el("div", "gr-pitch");
    field.append(this.svg, ribbon, this.live, this.controls,
      el("p", "gr-muted gr-keys", "← / → Step · Space Play or pause · Home Restart"));
    this.list = el("ol", "gr-plays");
    this.list.setAttribute("aria-label", "All plays");
    plays.forEach((play, index) => {
      const item = el("li");
      const jump = button("", null, () => this.seek(index), "");
      jump.dataset.play = play.number;
      jump.append(el("strong", "", "Play " + play.number + " · Q" + play.quarter + " · " + playClock(play)),
        el("span", "gr-down", situation(play)), el("span", "", play.description),
        el("span", "gr-after", this.pointsAfter(play)));
      item.append(jump);
      this.list.append(item);
    });
    const log = el("div", "gr-log");
    log.append(el("h3", "", "Play by play"), this.list);
    host.append(field, log);
    this.motion.addEventListener("change", () => {
      if (this.motion.matches && this.playing) this.noMotion();
    }, {signal});
    signal?.addEventListener("abort", () => this.pause(), {once: true});
    window.addEventListener("pagehide", () => this.pause(), {signal});
    // The shell initially focuses the view heading, so stepping also works before first click.
    const scope = host.closest(".gridiron") || host;
    scope.addEventListener("keydown", event => this.key(event), {signal});
    this.render(this.index);
  }

  pointsAfter(play) {
    const {teams} = this.game;
    return teams.home.short_name + " " + play.home_points_after + " · "
      + teams.away.short_name + " " + play.away_points_after;
  }

  key(event) {
    if (event.defaultPrevented || event.ctrlKey || event.metaKey || event.altKey) return;
    if (event.key === "Escape") return this.pause();
    if (event.target.closest("input,select,textarea,summary,a,dialog,[role=tablist],[contenteditable]")) return;
    if (event.target.closest("button") && !this.host.contains(event.target)) return;
    switch (event.key) {
      case "ArrowLeft": this.seek(this.index - 1); break;
      case "ArrowRight": this.seek(this.index + 1); break;
      case "Home": this.seek(0); break;
      case " ":
        if (!event.repeat) this.playing ? this.pause() : this.play();
        break;
      default: return;
    }
    event.preventDefault();
  }

  noMotion() {
    this.pause();
    this.next.focus({preventScroll: true});
    this.live.textContent = "Autoplay is off (reduced motion)";
  }

  play() {
    if (this.motion.matches) return this.noMotion();
    if (this.playing || this.index === this.plays.length - 1) return;
    this.playing = true;
    this.toggle.textContent = "Pause";
    this.timer = setInterval(() => {
      this.render(this.index + 1);
      if (this.index === this.plays.length - 1) this.pause();
    }, 750);
  }

  pause() {
    clearInterval(this.timer);
    this.playing = false;
    this.toggle.textContent = "Play";
  }

  seek(index) {
    this.pause();
    this.render(clamp(index, 0, this.plays.length - 1));
  }

  render(index) {
    this.list.children[this.index].firstChild.removeAttribute("aria-current");
    this.index = index;
    const play = this.plays[index];
    renderField(this.svg, this.game, play);
    this.caption.textContent = "Play " + play.number + " of " + this.game.result.play_count
      + " · Q" + play.quarter + " · " + playClock(play);
    this.points.textContent = this.pointsAfter(play);
    this.live.textContent = play.description;
    const current = this.list.children[index].firstChild;
    current.setAttribute("aria-current", "step");
    const reveal = () => {
      const bounds = this.list.getBoundingClientRect(), row = current.getBoundingClientRect();
      if (row.y < bounds.y || row.bottom > bounds.bottom) this.list.scrollTop += row.y - bounds.y;
    };
    if (this.list.isConnected) reveal();
    else requestAnimationFrame(reveal);
  }
}
