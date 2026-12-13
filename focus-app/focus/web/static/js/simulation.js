// Isolated synthetic reads only. The simulator owns plans, exact scores and claim decisions.
import {api} from "./core.js?v=1";
import {gantt, lineChart} from "./charts.js?v=1";
import {badge, button, el, failure, fmtMinutes, fmtMoneyOrUnknown, fmtNumber, fmtRational, icon, label, stateCard, time} from "./views/common.js?v=1";
import {metrics, panel, selection, table} from "./views/widgets.js?v=1";

const sections = {
  overview: ["Overview", "bars", "Each row represents one planning cycle. Select a shift to see what happened on the floor."],
  aircraft: ["Aircraft", "plane", "Delivery projections include only plans that passed final validation."],
  dispatch: ["Dispatch", "plan", "Planned work compared with recorded execution. This simulation cannot authorize work."],
  gantt: ["Crew timeline", "gantt", "Scheduled intervals for the named synthetic crew on this page."],
  performance: ["Performance", "target", "Shift scores out of 100. Select a team to review its planned work and excusals."],
  excusals: ["Excusals", "shield", "Simulated reviews and the evidence cited for each unit."],
  recognition: ["Recognition", "award", "Base and bonus points recorded for completed work."],
  capacity: ["Capacity", "crew", "Roster, absences and planned labor in standard person-minutes."],
  supply: ["Supply", "box", "Changes to parts and kits during the selected shift. Unknown dates stay open."],
  methods: ["Source changes", "source", "Rows added or updated and rows removed in each source pull."],
  profile: ["Study settings", "tools", "Recorded fleet, floor and team assumptions. All inputs are synthetic."]
};
const host = document.querySelector("#sim-view");
const nav = document.querySelector("#sim-sections");
const layout = document.querySelector("#sim-layout");
const switchPath = layout.pathname;
const hasTeam = new Set(["dispatch", "gantt", "performance", "excusals", "recognition", "capacity", "profile"]);
const hasLine = new Set(["aircraft", "dispatch", "gantt", "excusals", "recognition", "supply"]);
const hasPurpose = new Set(["overview", "aircraft"]);
const hasShift = view => !["overview", "profile"].includes(view);
const when = row => row.production_day + " · Shift " + row.shift_number;
const code = value => el("span", "sim-code", value ?? "unknown");

function hash(view, params) {
  const query = new URLSearchParams();
  for (const [key, value] of params) {
    if (!value || key === "cursor") continue;
    if ((key === "shift_id" && hasShift(view)) || (key === "purpose" && hasPurpose.has(view)) ||
        (key === "team" && hasTeam.has(view)) || (key === "line" && hasLine.has(view))) query.set(key, value);
  }
  return "#" + view + (query.size ? "?" + query : "");
}

function link(title, destination, glyph) {
  const a = el("a", null, title);
  if (glyph) a.prepend(icon(glyph));
  a.href = destination;
  return a;
}

function settings(title, entries) {
  const {card} = panel(title);
  const list = el("dl", "sim-details");
  for (const [key, value] of Object.entries(entries)) {
    const pair = el("div");
    pair.append(el("dt", null, label(key)), el("dd", null, value ?? "unknown"));
    list.append(pair);
  }
  card.append(list);
  return card;
}

function controls(view, params, data) {
  const group = el("div", "sim-controls");
  const filters = el("div", "pickers");
  function update(key, value) {
    const next = new URLSearchParams(params);
    next.set(key, value);
    location.hash = hash(view, next);
  }
  if (hasShift(view) && data.shift) {
    const options = data.shifts.map(s => [s.shift_id, when(s)]);
    if (!data.shifts.some(s => s.shift_id === data.shift.shift_id)) options.unshift([data.shift.shift_id, when(data.shift)]);
    filters.append(selection("Simulated shift", options, data.shift.shift_id, id => update("shift_id", id)));
    if (data.earlier_shifts) filters.append(link("Find earlier shifts", "#overview"));
  }
  if (hasTeam.has(view) && data.teams.length) {
    const teams = data.teams.map(t => [t,t]);
    if (params.has("team")) teams.unshift(["","All teams"]);
    filters.append(selection("Team", teams, params.get("team"), team => update("team", team), "All teams"));
  }
  if (hasPurpose.has(view)) {
    filters.append(selection("Plan", [["EXECUTABLE","Executable"],["FORECAST","Forecast"]],
      params.get("purpose") || "EXECUTABLE", purpose => update("purpose", purpose)));
  }
  if (hasLine.has(view)) {
    const form = el("form", "pickers");
    const field = el("label", "filter");
    const input = el("input");
    input.inputMode = "numeric";
    input.pattern = "[1-9][0-9]{0,5}";
    input.placeholder = "All lines";
    input.size = 10;
    input.value = params.get("line") || "";
    field.append(el("span", null, "Aircraft line"), input);
    form.append(field, el("button", "button secondary", "Apply"));
    form.addEventListener("submit", event => {
      event.preventDefault();
      update("line", input.value);
    });
    filters.append(form);
  }
  group.append(filters, button("Refresh", "refresh", () => load(), "text-button"));
  return group;
}

function chart(view, data) {
  const rows = data.rows;
  if (!rows.length) return null;
  if (view === "overview" && rows.some(r => r.assignments != null)) {
    const points = [...rows].reverse();
    return lineChart({
      title: "Plan coverage by shift", xLabel: "Simulated shift", yLabel: "Count",
      labels: points.map(when), series: [
        {label:"Assignments", values:points.map(r => r.assignments)},
        {label:"Unplaced jobs", values:points.map(r => r.unplaced)}
      ]
    });
  }
  if (view === "performance") {
    // A recorded zero and an unscored shift must be readable without hover.
    const list = el("ul","sim-scores");
    const page = new URLSearchParams({shift_id:data.shift.shift_id});
    for (const row of rows) {
      page.set("team",row.team);
      const item = el("li");
      item.append(link(row.team,hash("dispatch",page)));
      if (row.stored_score == null) {
        item.append(el("span","subtle",label(row.stored_status)),el("strong","subtle","No score"));
      } else {
        const score = el("meter");
        score.setAttribute("aria-label",row.team+" score out of 100");
        score.min = 0;
        score.max = 100;
        score.value = Number(row.stored_score);
        item.append(score,el("strong",null,row.stored_score));
      }
      item.append(link("Excusals",hash("excusals",page),"arrow"));
      list.append(item);
    }
    return list;
  }
  if (view === "gantt") {
    const people = new Map();
    for (const row of rows) {
      for (const id of row.crew) {
        if (!people.has(id)) people.set(id, {person_id:id,rows:[]});
        people.get(id).rows.push({...row,kind:"WORK"});
      }
    }
    if (people.size) return gantt({title:"Planned crew activity",people:[...people.values()],shifts:data.shift ? [data.shift] : []});
  }
  return null;
}

const dispatch = [
  ["rank","Rank"],["team","Team"],["line","Line"],["soi","Job"],["phase_kind","Phase",label],
  ["crew","Crew",value => value.join(", ") || "unknown"],["start","Planned start",time],["end","Planned end",time],
  ["status","Execution",badge],["actual_start","Actual start",time],["actual_end","Actual end",time],["cause","Reason",label]
];
const columns = {
  overview: [
    ["shift_id","Shift",(_,row) => link(when(row),hash("dispatch",new URLSearchParams({shift_id:row.shift_id})))],
    ["plan_status","Floor state",badge],["valid","Validated",value => value == null ? "No plan" : value ? "Passed" : "Failed"],
    ["assignments","Assignments",fmtNumber],["unplaced","Unplaced jobs",fmtNumber],
    ["violations","Violations",fmtNumber],["required_skips","Required skips",fmtNumber],
    ["source_upserts","Upserts",fmtNumber],["source_removals","Removals",fmtNumber],["stop_reason","Stop reason",label]
  ],
  aircraft: [
    ["line","Line"],["customer","Customer"],["model","Model"],["due","Due",time],["finish","Finish",time],
    ["late_minutes","Delay",fmtMinutes],["late_cost_cents","Late cost",fmtMoneyOrUnknown],["reason","Basis",label]
  ],
  dispatch, gantt:dispatch,
  performance: [
    ["team","Team"],["stored_status","Evaluation",badge],["stored_score","Score",v => v ?? "No score"],
    ["expected","Expected",(_,row) => fmtMinutes(row.components.D)],
    ["completed","Done on plan",(_,row) => fmtMinutes(row.components.Cp)],
    ["relieved","Excused",(_,row) => fmtMinutes(row.components.E)],
    ["offplan","Off-plan work",(_,row) => fmtMinutes(row.components.U)],
    ["output_spm","Output",fmtMinutes],["worked_minutes","Worked",fmtMinutes],
    ["blocked_minutes_imposed","Other teams blocked",fmtMinutes],["oos_starts","Out of sequence",fmtNumber],
    ["rework_created_spm","Rework created",fmtMinutes],["defect_escapes","Defect escapes",fmtNumber]
  ],
  excusals: [
    ["team","Team"],["line","Line"],["cause","Cause",label],
    ["approved","Review",v => v == null ? "Pending" : v ? "Approved" : "Declined"],
    ["spm","Work",fmtMinutes],["evidence_ref","Evidence",code],["unit_id","Unit",code]
  ],
  recognition: [["team","Team"],["line","Line"],["base","Base",fmtRational],["bonus","Bonus",fmtRational],["unit_id","Unit",code]],
  capacity: [["team","Team"],["team_size","Roster",fmtNumber],["absences","Absences",fmtNumber],
    ["available_spm","Available",fmtMinutes],["planned_spm","Planned",fmtMinutes]],
  supply: [["line","Line"],["part","Part"],["kind","Event",label],["expected_at","Expected date",v => v || "unknown"],["job","Job",code]],
  methods: [["dataset","Source"],["upserts","Added or updated",fmtNumber],["removals","Removed",fmtNumber]],
  profile: [["team","Team"],["archetype","Behavior"],["disruption","Disruption"],
    ["traits","Parameters",v => Object.entries(v).map(([k,x]) => label(k) + " " + (x ?? "unknown")).join(" · ") || "Default"]]
};

function results(view, result, params) {
  const data = result.data;
  host.replaceChildren();
  if (!data.run) {
    const state = stateCard(result.status, result.reasons);
    state.append(el("code", "sim-command", data.build_command), button("Check again", "refresh", () => load()));
    host.append(state);
    return;
  }
  const run = data.run;
  const totals = [
    ["aircraft","Aircraft",fmtNumber(run.aircraft),"Synthetic fleet","plane"],
    ["days","Study days",fmtNumber(run.days),label(run.status),"clock"],
    ["planning","Strategy",label(run.planning),"Requested planning mode","plan"],
    ["seed","Run seed",String(run.seed ?? "unknown"),"Fleet seed " + (run.fleet_seed ?? "unknown"),"source"]
  ];
  if (view === "overview") totals[2] = ["plans","Validated plans",fmtNumber(data.summary.valid),
    fmtNumber(data.summary.plans) + " recorded in " + fmtNumber(data.summary.shifts) + " shifts","shield"];
  host.append(metrics(totals), controls(view, params, data));
  if (result.reasons.length) host.append(stateCard("unknown",result.reasons));
  if (data.profile) {
    const profiles = el("div","sim-params");
    profiles.append(settings("Fleet assumptions",data.profile.fleet),settings("Floor assumptions",data.profile.floor),
      settings("Search settings",{max_moves:data.profile.max_moves,max_repairs:data.profile.max_repairs,traits_enabled:data.profile.traits_enabled}));
    host.append(profiles);
  }
  const [title,,description] = sections[view];
  const {card} = panel(title,description);
  const plot = chart(view,data);
  if (plot) {
    const region = el("div","sim-plot");
    region.append(plot);
    card.append(region);
  }
  if (data.rows.length) {
    const fields = columns[view];
    card.append(table("sim-"+view,title,fields,data.rows,row => Object.fromEntries(fields.map(([key,,format]) => [
      key, format === time || format === fmtRational ? format(row[key]) : format ? format(row[key],row) : row[key]
    ]))));
  } else card.append(stateCard("empty"));
  host.append(card);
  const pages = el("div","pickers");
  if (params.has("cursor")) pages.append(link("First page",hash(view,params)));
  if (result.next_cursor) {
    const next = new URLSearchParams(params);
    next.set("cursor",result.next_cursor);
    pages.append(link("Next page","#"+view+"?"+next,"arrow"));
  }
  if (pages.childElementCount) host.append(pages);
}

let active;
async function load() {
  active?.abort();
  active = new AbortController();
  const {signal} = active;
  const [name, search] = location.hash.slice(1).split("?");
  const view = Object.hasOwn(sections, name) ? name : "overview";
  const params = new URLSearchParams(search);
  layout.href = switchPath + hash(view,params);
  nav.replaceChildren();
  for (const [id,[title,glyph]] of Object.entries(sections)) {
    const tab = link(title,hash(id,params),glyph);
    if (id === view) tab.setAttribute("aria-current","page");
    nav.append(tab);
  }
  const current = nav.querySelector("[aria-current]");
  if (current) nav.scrollLeft = current.offsetLeft - nav.offsetLeft - 12;
  host.setAttribute("aria-busy","true");
  host.replaceChildren(stateCard("loading"));
  try {
    const result = await api("sim/"+view+"?"+params,{signal});
    if (!signal.aborted) results(view,result,params);
  } catch (error) {
    if (!signal.aborted) host.replaceChildren(failure(error),link("Return to overview","#overview"));
  } finally {
    if (!signal.aborted) host.setAttribute("aria-busy","false");
  }
}
addEventListener("hashchange",load);
load();
