import {button, el, fmtMinutes, fmtNumber, label, siteZone, TEXT, time} from "./common.js?v=1";
import {teamDay} from "./gantt.js?v=1";
import {metrics, panel, table} from "./widgets.js?v=1";

const civil = new Intl.DateTimeFormat("en-CA", {
  timeZone: siteZone, year: "numeric", month: "2-digit", day: "2-digit",
  hour: "2-digit", minute: "2-digit", second: "2-digit", hourCycle: "h23", timeZoneName: "longOffset"
});
const columns = [
  ["line", "Line"], ["job", "Job"], ["phase", "Phase"], ["start", "Start"], ["end", "End"], ["crew", "Crew"]
];

function siteISO(utc) {
  if (!utc || !Number.isFinite(Date.parse(utc))) return TEXT.unknown;
  const p = Object.fromEntries(civil.formatToParts(new Date(utc)).map(({type, value}) => [type, value]));
  const offset = p.timeZoneName.slice(3) || "+00:00";
  return p.year + "-" + p.month + "-" + p.day + "T" + p.hour + ":" + p.minute + ":" + p.second + offset;
}

// Only already scoped names from the shift response may reach either output.
function fields(row) {
  const names = (row.crew || []).map(member => member.display_name || member.person_id || TEXT.unknown);
  if (row.crew_count > names.length) names.push("Withheld");
  return {
    line: row.line ?? TEXT.unknown, job: row.soi || row.job || TEXT.unknown,
    phase: label(row.phase_kind), start: siteISO(row.start), end: siteISO(row.end),
    crew: names.join(", ") || TEXT.unknown
  };
}

function quote(value) {
  const raw = String(value);
  const safe = /^\s*[=+@-]|^[\r\n\t]/u.test(raw) ? "'" + raw : raw;
  return '"' + safe.replaceAll('"', '""') + '"';
}

function download(data) {
  const lines = [columns.map(([, name]) => quote(name)).join(",")];
  for (const row of data.assignments) {
    const values = fields(row);
    lines.push(columns.map(([key]) => quote(values[key])).join(","));
  }
  const csv = new Blob([lines.join("\r\n") + "\r\n"], {type: "text/csv;charset=utf-8"});
  const link = el("a");
  link.href = URL.createObjectURL(csv);
  link.download = ("shiftbook-" + data.team + "-" + data.shift_id + ".csv").replace(/[\/\\\x00-\x1f]/g, "_");
  link.click();
  setTimeout(() => URL.revokeObjectURL(link.href), 1000);
}

function assignment(row, tr) {
  tr.dataset.assignmentId = row.assignment_id;
  const values = fields(row);
  const job = el("strong", null, values.job);
  job.title = row.job;
  const start = time(row.start, true);
  const end = time(row.end, true);
  start.dataset.iso = values.start;
  end.dataset.iso = values.end;
  return {...values, job, start, end};
}

function canonical(data) {
  const {card, top} = panel("Canonical evaluation of this goal", data.shift_id);
  const e = data.evaluation;
  let outcome;
  if (e?.status === "neutral") outcome = "no score — neutral (no plan or all excused)";
  else if (e?.status === "unknown" || e?.score == null) {
    const reasons = (e?.reasons || []).map(r => r.message || r.code || label(r));
    outcome = "no score — unknown (" + (reasons.join(", ") || "evaluation unavailable") + ")";
  } else {
    outcome = [label(e.status), "Score " + e.score, e.grade && "Grade " + e.grade].filter(Boolean).join(" · ");
  }
  card.append(el("p", "no-data", outcome));
  if (e && data.shift_id && data.team) {
    const link = el("a", "text-button", "View shift performance");
    link.href = "#performance?" + new URLSearchParams({team: data.team, shift_id: data.shift_id});
    top.append(link);
  }
  return card;
}

export async function render(host, params, api) {
  const data = await teamDay("shiftbook", "Shift Book", host, params, api);
  if (!data?.assignments) return;
  const {assignments, goal} = data;
  host.append(metrics([
    ["assignments", "Assignments", fmtNumber(assignments.length), data.team, "rows"],
    ["people", "People", fmtNumber(data.crew_count), "Distinct crew", "person"],
    ["b0", "Goal B0", fmtMinutes(goal?.b0), "Frozen person-minutes", "target"],
    ["units", "Goal units", fmtNumber(goal?.units?.length), "Including amendments", "plan"]
  ]));
  const {card, top} = panel("Assignments", [data.shift_id, siteZone].filter(Boolean).join(" · "));
  if (assignments.length) {
    let ordered = assignments;
    top.append(button("Export CSV", null, () => download({...data, assignments: ordered}), "button primary"));
    card.append(table("shiftbook", "Assignments in time order", columns, assignments, assignment, rows => { ordered = rows; }));
  } else {
    card.append(el("p", "no-data", "No assignments returned for this shift."));
  }
  host.append(card, canonical(data));
}
