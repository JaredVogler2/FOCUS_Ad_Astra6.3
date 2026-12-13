import {gantt, lineChart} from "../charts.js?v=1";
import {badge, el, fmtMoneyOrUnknown, fmtNumber, fmtUtcAsSite, label, present, stateCard, TEXT, time} from "./common.js?v=1";
import {panel, selection, table} from "./widgets.js?v=1";
import {comparePlan, counts, empty, factList, identifier, link, optional, projectionScope, supplement} from "./fleet-widgets.js?v=1";

function timeline(data) {
  const {card} = panel("Timeline", label(data.timeline_purpose) + " jobs by control station. Hatched bars are conditional.");
  if (!data.timeline?.length) {
    card.append(empty("No scheduled work is visible for this line."));
    return card;
  }
  const stations = new Map();
  for (const task of data.timeline) {
    const station = task.station ?? TEXT.unknown;
    // Separate overlapping assignments so concurrent work stays visible.
    if (!stations.has(station)) stations.set(station, []);
    const lanes = stations.get(station);
    let lane = lanes.find(l => Date.parse(l.rows.at(-1).end) <= Date.parse(task.start));
    if (!lane) {
      lane = {person_id: station + "-" + lanes.length, display_name: "CS " + station, rows: []};
      lanes.push(lane);
    }
    lane.rows.push({...task, kind: "WORK"});
  }
  const plot = el("div", "fleet-chart");
  plot.append(gantt({
    title: "Line " + data.line + " work by station", shifts: [], xLabel: "Site time", yLabel: "Station",
    people: [...stations.values()].flat()
  }));
  card.append(plot);
  return card;
}

function stationLoads(card, data) {
  if (!data.station_loads?.length) return;
  const note = el("p", "subtle", "Plan cutoff ");
  note.append(time(data.cutoff, false, true), ". Only visible jobs are counted. Dispatch checks still apply.");
  card.append(el("h3", "fleet-subhead", "Station loads"), note,
    table("station-loads", "Released jobs by control station at the plan cutoff", [
      ["station", "Station"], ["jobs", "Released jobs"], ["load", "Scheduled load"], ["state", "At cutoff"]
    ], data.station_loads, row => ({
      station: row.station || TEXT.unknown, jobs: fmtNumber(row.released_jobs),
      load: time(row.earliest_utc, false, true), state: badge(row.state)
    })));
}

function history(records) {
  const {card} = panel("Completion history", "Finish projected at each accepted plan.");
  if (!records?.length) {
    card.append(empty("No accepted completion history returned."));
    return card;
  }
  const format = value => value == null ? TEXT.unknown : fmtUtcAsSite(new Date(value).toISOString());
  if (records.some(r => r.finish_utc)) {
    const chronological = [...records].reverse();
    const plot = el("div", "fleet-chart");
    plot.append(lineChart({
      title: "Projected completion", includeZero: false, xLabel: "Plan accepted", yLabel: "Finish (site time)",
      labels: chronological.map(r => label(r.purpose) + " · " + fmtUtcAsSite(r.accepted_at)),
      series: [{label: "Projected finish", values: chronological.map(r => r.finish_utc ? Date.parse(r.finish_utc) : null)}],
      format
    }));
    card.append(plot);
  }
  card.append(table("completion-history", "Accepted finish projections", [
    ["purpose", "Plan type"], ["accepted", "Accepted"], ["state", "Finish state"], ["finish", "Finish"], ["plan", "Plan"]
  ], records, r => ({
    purpose: label(r.purpose), accepted: time(r.accepted_at), state: badge(r.finish_state),
    finish: time(r.finish_utc), plan: identifier(r.plan_id)
  })));
  return card;
}

export async function render(host, params, api) {
  const ctx = api.context.data;
  const lines = (ctx.choices?.lines || []).map(String);
  const line = params.get("line") || lines[0];
  const controls = el("div", "pickers");
  controls.append(link("Fleet delivery", "management"), selection("Aircraft line", lines.map(v => [v, v]),
    lines.includes(line) ? line : "", value => {
      if (value) location.hash = "project?" + new URLSearchParams({line: value});
    }));
  if (!line || !lines.includes(line)) {
    present(host, "Project", {...api.context, status: "empty", reasons: [{
      message: line ? "This line is outside the current selection." : "No aircraft lines are visible.",
      next_action: lines.length ? "Choose an available line." : "Check the source cut and team scope."
    }]}, controls);
    return;
  }
  const result = await api.get("aircraft/" + encodeURIComponent(line));
  if (!present(host, "Project", result, controls)) return;
  const d = result.data;
  if (!d.line) return;
  const {card} = panel("Line " + d.line, "Model " + (d.model ?? TEXT.unknown) + " · " + (d.customer ?? TEXT.unknown));
  if (d.forecast_completion) card.append(projectionScope(ctx.capabilities?.economics));
  card.append(factList([
    ["station", "Control station", d.cs?.station], ["gate", "Gate date", d.cs?.gate], [null, "Due", time(d.cs?.due)],
    [null, "Forecast completion", badge(d.forecast_completion?.finish_state)], [null, "Projected finish", time(d.forecast_completion?.finish_utc)],
    ["cost", "Modeled controllable cost", ctx.capabilities?.economics ? fmtMoneyOrUnknown(d.cost?.controllable_cents) : "Withheld"]
  ]));
  if (d.cost?.reason) card.append(empty(d.cost.reason));
  const selected = params.get("job");
  const cursor = params.get("cursor");
  const browse = params.has("browse") || !!cursor;
  const jobs = panel("Jobs", "Visible " + fmtNumber(d.visible_jobs) + " · Outside scope " + fmtNumber(d.census?.restricted));
  let rows = d.jobs;
  if (browse) {
    const query = new URLSearchParams({line, limit: 50});
    if (cursor) query.set("cursor", cursor);
    const page = comparePlan(await optional(api, "jobs?" + query), result.plan_id);
    rows = page.data?.jobs;
    jobs.top.append(link("Return to preview", "project", {line}));
    if (cursor) jobs.top.append(link("First page", "project", {line, browse: 1}));
    if (!rows) jobs.card.append(supplement(page, reply => stateCard(reply.status, reply.reasons)));
    if (page.next_cursor) jobs.top.append(link("Next page", "project", {line, cursor: page.next_cursor}));
  } else if (d.jobs_truncated) {
    jobs.top.append(link("Browse all jobs", "project", {line, browse: 1}));
    jobs.card.append(empty("Showing a preview of " + fmtNumber(rows.length) + " jobs."));
  }
  let highlight = selected && rows?.find(job => job.job_id === selected);
  // A release or QA deep link can refer to a job beyond the bounded preview.
  if (!highlight && /^JOB-[0-9a-f]{64}$/.test(selected)) {
    const details = comparePlan(await optional(api, "jobs/" + selected), result.plan_id);
    const item = details.data?.job;
    if (item?.job_id === selected && item.line === d.line) highlight = item;
    else if (details.status === "stale") card.append(stateCard(details.status, details.reasons));
  }
  if (highlight) {
    card.append(factList([
      [null, "Selected job", highlight.soi], [null, "Description", highlight.description], [null, "Team", highlight.team],
      [null, "Disposition", badge(highlight.disposition)], [null, "Reason", highlight.reason_code || "—"]
    ]));
  } else if (selected) {
    card.append(empty("The linked job is unavailable for this line and scope."));
  }
  stationLoads(card, d);
  const pageParams = cursor ? {cursor} : browse ? {browse: 1} : {};
  if (rows) jobs.card.append(rows.length ? table("project-jobs", "Jobs on line " + d.line, [
    ["job", "Job"], ["team", "Team"], ["status", "Disposition"], ["reason", "Reason"], ["release", "Release"]
  ], rows, (r, tr) => {
    if (r === highlight) tr.setAttribute("aria-current", "true");
    const job = link(r.soi, "project", {line, job: r.job_id, ...pageParams});
    return {job, team: r.team, status: badge(r.disposition), reason: r.reason_code ?? "—", release: time(r.release_utc)};
  }) : empty("No visible jobs returned."));
  const parts = panel("Shortages");
  parts.card.append(d.shortages?.length ? table("project-shortages", "Shortages on line " + d.line, [
    ["item", "Item"], ["status", "Status"], ["ecd", "ECD"], ["eta", "ETA"], ["receipt", "Received"]
  ], d.shortages, r => ({item: r.item, status: badge(r.status), ecd: r.ecd, eta: time(r.eta_utc), receipt: time(r.received_at)}))
    : empty("No visible shortages returned."));
  const calendar = panel("Line calendar", "Admitted dates in site time");
  calendar.card.append(factList([
    [null, "Status", d.calendar?.status], ["min", "First day", d.calendar?.min], ["max", "Last day", d.calendar?.max]
  ]));
  if (d.calendar?.statuses) calendar.card.append(counts(d.calendar.statuses, "calendar"));
  for (const gap of d.calendar?.gaps || []) {
    calendar.card.append(empty([gap.code || gap, gap.effect && label(gap.effect)].filter(Boolean).join(" · ")));
  }
  host.append(card, timeline(d), jobs.card, parts.card, calendar.card, history(d.completion_history));
}
