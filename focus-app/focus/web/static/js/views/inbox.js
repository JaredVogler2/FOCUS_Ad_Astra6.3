import {el, fmtMinutes, fmtNumber, label, present, time} from "./common.js?v=1";
import {panel, selection, table} from "./widgets.js?v=1";
import {pageLinks, project} from "./support.js?v=1";
import {proposal, reviewAction} from "./ie.js?v=1";

const reasons = {
  PREDECESSOR: "Waiting for predecessor",
  MISSING_PREDECESSOR: "Missing dependency",
  WRONG_PREDECESSOR: "Incorrect dependency",
  UNKNOWN_PREDECESSOR: "Unidentified predecessor",
  WRONG_ETRAC_JOB: "eTRAC hold on the wrong job",
  QA: "QA assistance"
};
const desks = {fulfillment: "Fulfillment", supply_chain: "Supply chain"};

function filters(query, data, choices) {
  function change(field, value) {
    if (value) query.set(field, value);
    else query.delete(field);
    query.delete("cursor");
    if (field !== "date" && data.date) query.set("date", data.date);
    location.hash = "inbox?" + query;
  }
  const controls = el("div", "pickers");
  const field = el("label", "filter");
  const day = el("input");
  day.type = "date";
  day.value = data.date || query.get("date") || choices.default_date || "";
  day.addEventListener("change", () => change("date", day.value));
  field.append(el("span", null, "Production date"), day);
  controls.append(field);
  function select(title, key, values, caption, empty) {
    const current = query.get(key);
    const options = values.map(n => [String(n), caption + n]);
    if (current) {
      if (!options.some(([id]) => id === current)) options.push([current, caption + current]);
      options.unshift(["", empty]);
    }
    controls.append(selection(title, options, current, v => change(key, v), empty));
  }
  select("Shift", "shift", [1, 2, 3], "Shift ", "All shifts");
  select("Aircraft", "line", choices.lines || [], "Line ", "All lines");
  return controls;
}

function job(row) {
  const box = el("div", "job");
  box.append(project(row.line, row.job, row.soi),
    el("span", "subtle", "Line " + row.line + " · " + row.team + " · Shift " + row.shift));
  return box;
}

function issue(row) {
  const box = el("div", "job");
  box.append(el("strong", null, reasons[row.reason] || label(row.reason)));
  if (row.predecessor_job_id) {
    box.append(project(row.line, row.predecessor_job_id, row.predecessor_soi || row.predecessor_job_id));
  } else if (row.reason === "UNKNOWN_PREDECESSOR") {
    box.append(el("span", "subtle", "Identify the blocking job on this aircraft."));
  }
  if (row.item_ref) box.append(el("span", null, row.item_ref));
  return box;
}

function reports(data, editor) {
  const {card} = panel("Floor reports", "Unverified reports by submission shift, newest first. These reports do not change the plan or grade.");
  if (data.report_total == null) {
    card.append(el("p", "no-data", "Report history is unavailable until the next observation update."));
  } else if (!data.reports.length) {
    card.append(el("p", "no-data", "No matching reports for your support teams."));
  } else {
    card.append(el("p", "subtle", fmtNumber(data.reports.length) + " shown of " + fmtNumber(data.report_total)));
    const columns = [["job", "Affected job"], ["issue", "Issue and reference"], ["notes", "Report"],
      ["routes", "Routed to"], ["when", "Submitted"]];
    if (editor) columns.push(["action", "Action"]);
    card.append(table("support-reports", "Routed floor reports", columns, data.reports, row => ({
      job: job(row), issue: issue(row), notes: row.notes,
      routes: row.routes.map(r => desks[r] || r).join(" · "), when: time(row.reported_at),
      action: editor && reviewAction({...row, proposal_kind: row.reason.includes("PREDECESSOR") ?
        "PRECEDENCE" : "DATA_DEFECT"}, editor)
    })));
  }
  return card;
}

function comparison(actual, standard, gap) {
  const box = el("div", "job");
  box.append(el("strong", null, fmtMinutes(actual)));
  box.append(el("span", "subtle", standard == null ? "No standard" :
    "Standard " + fmtMinutes(standard) + " · Over by " + fmtMinutes(gap)));
  return box;
}

function timing(data, editor) {
  const {items, total, covered, omitted, unavailable} = data.overruns;
  const {card} = panel("Work over standard",
    "Verified in-shift work, ranked by excess elapsed time and then labor. Overlapping work counts once for elapsed time and once per person for labor.");
  if (covered) {
    card.append(el("p", "subtle", fmtNumber(covered) + " team-shifts with timing evidence · " +
      fmtNumber(items.length) + " shown of " + fmtNumber(total) + (data.line && omitted ? " retained matches" : " overruns")));
  }
  if (unavailable) card.append(el("p", "subtle", "Timing unavailable for " + fmtNumber(unavailable) + " evaluated team-shifts."));
  if (omitted) card.append(el("p", "subtle", "Only the largest 50 overruns per team-shift are retained. " +
    fmtNumber(omitted) + " additional overruns across all aircraft have no line detail."));
  if (!items.length) {
    card.append(el("p", "no-data", covered ? "No matching overruns in the retained results." :
      "No verified timing comparison is available for this selection."));
    return card;
  }
  card.append(table("support-overruns", "Verified phase overruns", [
    ["job", "Job"], ["phase", "Phase"], ["elapsed", "Active time"], ["labor", "Labor · person-minutes"], ["action", "Action"]
  ], items, row => {
    const phase = el("div", "job", label(row.phase_kind) + " · " + row.ordinal);
    phase.append(el("span", "subtle", row.status === "COMPLETED" ? "Completed" : "No verified finish"));
    return {
      job: job(row), phase,
      elapsed: comparison(row.actual_elapsed, row.standard_elapsed, row.gap_elapsed),
      labor: comparison(row.actual_person_minutes, row.standard_person_minutes, row.gap_person_minutes),
      action: reviewAction({...row, proposal_kind: "DURATION"}, editor)
    };
  }));
  return card;
}

export async function render(host, params, api) {
  const query = new URLSearchParams({limit: "50"});
  for (const key of ["date", "shift", "line", "cursor"]) {
    if (params.get(key)) query.set(key, params.get(key));
  }
  const response = await api.get("support-inbox?" + query);
  const data = response.data || {};
  const {choices, identity} = api.context.data;
  if (!present(host, "Support inbox", response, filters(query, data, choices || {})) || !data.reports) return;
  // The server may have changed the user's grants since the shell opened.
  const editor = data.overruns && identity.grants.includes("IE") ? proposal(api) : null;
  if (editor) host.append(editor.card);
  host.append(reports(data, editor), pageLinks("inbox", query, response));
  if (editor && data.overruns) host.append(timing(data, editor));
}
