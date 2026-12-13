import {gantt} from "../charts.js?v=1";
import {el, present, siteZone} from "./common.js?v=1";
import {selection} from "./widgets.js?v=1";

// Both operating views use the same team and production date. Let the API choose
// the published date and shift when a deep link omits them.
export async function teamDay(view, title, host, params, api) {
  const {scope, choices} = api.context.data;
  const teams = new Set([...(choices.teams || []), ...(scope.teams || [])]);
  const query = new URLSearchParams();
  const team = params.get("team") || choices.default_team || teams.values().next().value;
  if (team) query.set("team", team);
  const plan = view === "gantt";
  const extra = plan ? "purpose" : "shift";
  for (const key of ["date", extra]) {
    if (params.get(key)) query.set(key, params.get(key));
  }
  const result = team ? await api.get(view + "?" + query) : {
    ...api.context, data: {}, status: "blocked",
    reasons: [{code: "NO_TEAM_SCOPE", next_action: "Check your team assignment."}]
  };
  const data = result.data || {};
  for (const key of ["date", extra]) if (data[key]) query.set(key, data[key]);
  function change(key, value) {
    if (value) query.set(key, value);
    else query.delete(key);
    location.hash = view + "?" + query;
  }
  const controls = el("div", "pickers");
  const field = el("label", "filter");
  const date = el("input");
  date.type = "date";
  date.setAttribute("aria-label", "Production date");
  date.value = query.get("date") || choices.default_date || "";
  date.addEventListener("change", () => change("date", date.value));
  field.append(el("span", null, "Date"), date);
  controls.append(selection("Team", Array.from(teams, t => [t, t]), team, t => change("team", t)),
    field, plan ? selection("Plan", [["EXECUTABLE", "Executable"], ["FORECAST", "Forecast"]],
      query.get("purpose") || result.purpose || "EXECUTABLE", p => change("purpose", p)) :
      selection("Shift", [1, 2, 3].map(n => [n, "Shift " + n]), query.get("shift") || choices.default_shift,
        n => change("shift", n), "Current"));
  if (present(host, title, result, controls)) return data;
  return null;
}

export async function render(host, params, api) {
  const data = await teamDay("gantt", "Worker Gantt", host, params, api);
  if (!data?.people) return;
  const card = el("section", "surface work-card");
  const title = [data.team, data.date, siteZone].filter(Boolean).join(" · ");
  card.append(gantt({title, shifts: data.shifts || [], people: data.people}));
  host.append(card);
}
