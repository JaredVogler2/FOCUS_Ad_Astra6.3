// The server owns the catalog. Keep the module allowlist local so that a
// response or fragment can never name executable code.
function lazy(load) {
  return {async render(...args) { return (await load()).render(...args); }};
}

const implemented = new Map([
  ["team-lead", lazy(() => import("./team-lead.js?v=1"))],
  ["mechanic", lazy(() => import("./mechanic.js?v=1"))],
  ["supply", lazy(() => import("./supply.js?v=1"))],
  ["gantt", lazy(() => import("./gantt.js?v=1"))],
  ["shiftbook", lazy(() => import("./shiftbook.js?v=1"))],
  ["myday", lazy(() => import("./myday.js?v=1"))],
  ["management", lazy(() => import("./management.js?v=1"))],
  ["staffing", lazy(() => import("./staffing.js?v=1"))],
  ["scenario", lazy(() => import("./scenario.js?v=1"))],
  ["project", lazy(() => import("./project.js?v=1"))],
  ["budget", lazy(() => import("./budget.js?v=1"))],
  ["commitments", lazy(() => import("./commitments.js?v=1"))],
  ["economics", lazy(() => import("./economics.js?v=1"))],
  ["capacity", lazy(() => import("./capacity.js?v=1"))],
  ["performance", lazy(() => import("./performance.js?v=1"))],
  ["ie", lazy(() => import("./ie.js?v=1"))],
  ["development", lazy(() => import("./development.js?v=1"))],
  ["inbox", lazy(() => import("./inbox.js?v=1"))],
  ["quality", lazy(() => import("./quality.js?v=1"))],
  ["twin", lazy(() => import("./twin.js?v=1"))],
  ["arena", lazy(() => import("./arena.js?v=1"))],
  ["turnover", lazy(() => import("./turnover.js?v=1"))],
  ["history", lazy(() => import("./history.js?v=1"))],
  ["rollups", lazy(() => import("./rollups.js?v=1"))],
  ["objective", lazy(() => import("./objective.js?v=1"))],
  ["gridiron-league", lazy(() => import("./gridiron-league.js?v=1"))],
  ["gridiron-schedule", lazy(() => import("./gridiron-schedule.js?v=1"))],
  ["gridiron-standings", lazy(() => import("./gridiron-standings.js?v=1"))],
  ["gridiron-team", lazy(() => import("./gridiron-team.js?v=1"))],
  ["gridiron-game", lazy(() => import("./gridiron-game.js?v=1"))],
  ["gridiron-player", lazy(() => import("./gridiron-player.js?v=1"))],
  ["gridiron-leaders", lazy(() => import("./gridiron-leaders.js?v=1"))],
  ["gridiron-about", lazy(() => import("./gridiron-about.js?v=1"))]
]);

export function registry(views) {
  return new Map(views.filter(view => implemented.has(view.id)).map(view => [view.id, implemented.get(view.id)]));
}
