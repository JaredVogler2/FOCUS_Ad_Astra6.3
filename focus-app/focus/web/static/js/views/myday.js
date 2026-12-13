import {
  TEXT, badge, dispatchEvidence, el, fmtMinutes, fmtUtcAsSite, label, present, siteZone, time
} from "./common.js?v=1";
import {renderReports} from "./reports.js?v=1";
import {metrics, panel, table} from "./widgets.js?v=1";

function crewNames(members) {
  if (!members) return "—";
  if (!members.length) return "No listed crewmates";
  const entries = el("div", "crew");
  for (const member of members) {
    const person = el("span", "crew-person", member.display_name || member.person_id || TEXT.unknown);
    if (member.person_id) person.dataset.personId = member.person_id;
    entries.append(person);
  }
  return entries;
}

function dutyRow(duty, tr, current) {
  tr.dataset.dutyId = duty.duty_id;
  if (duty.assignment) tr.dataset.assignmentId = duty.assignment;
  if (duty.job) tr.dataset.jobId = duty.job;
  const assignment = el("div", "job");
  assignment.append(el("strong", null, label(duty.kind)));
  if (current && current === duty.duty_id) {
    tr.setAttribute("aria-current", "true");
    assignment.append(badge("CURRENT"));
  }
  if (duty.soi || duty.job) assignment.append(el("span", null, duty.soi || duty.job));
  if (duty.description) assignment.append(el("span", "subtle", duty.description));
  if (duty.phase_kind && duty.phase_kind !== duty.kind) assignment.append(el("span", "subtle", label(duty.phase_kind)));
  const slot = el("div", "slot");
  slot.append(time(duty.start), time(duty.end));
  const line = duty.kind === "TRAVEL" ?
    [duty.from_line ?? TEXT.unknown, duty.to_line ?? TEXT.unknown].join(" → ") : duty.line ?? "—";
  return {
    sequence: duty.seq, duty: assignment, time: slot, line, crew: crewNames(duty.crewmates),
    dispatch: duty.readiness ? dispatchEvidence(duty.readiness) : "—",
    regular: fmtMinutes(duty.regular_minutes), ot: fmtMinutes(duty.ot_minutes)
  };
}

function duties(host, title, id, data, rows) {
  const {card} = panel(title, "Site time · " + siteZone.replaceAll("_", " "));
  if (rows.length) {
    card.append(table(id, title, [
      ["sequence", "Order"], ["duty", "Duty"], ["time", "Start / End"], ["line", "Line"],
      ["crew", "Crewmates"], ["dispatch", "Dispatch"], ["regular", "Regular"], ["ot", "OT"]
    ], rows, (row, tr) => dutyRow(row, tr, data.current_duty_id)));
  } else card.append(el("p", "no-data", "No duties listed for this date."));
  host.append(card);
}

function dayPicker(data, params, route) {
  const control = el("label", "filter");
  const picker = el("input");
  picker.type = "date";
  picker.value = data.date || params.get("date") || "";
  picker.setAttribute("aria-label", "Production date");
  picker.addEventListener("change", () => {
    const filters = new URLSearchParams(params);
    if (picker.value) filters.set("date", picker.value);
    else filters.delete("date");
    location.hash = route + "?" + filters;
  });
  control.append(el("span", null, "Date"), picker);
  return control;
}

export async function render(host, params, api) {
  const ownDay = host.dataset.view === "mechanic";
  const title = ownDay ? "Mechanic" : "My Day";
  const person = (ownDay ? null : params.get("person")) || api.context.data.scope.person;
  if (!person) {
    present(host, title, {
      ...api.context, status: "blocked", reasons: [{
        code: "PERSON_REQUIRED", message: "No mechanic is linked to this account.",
        next_action: "Use an authorized crew link or sign in with a mechanic account."
      }]
    });
    return;
  }
  const filters = new URLSearchParams({person});
  if (params.get("date")) filters.set("date", params.get("date"));
  const result = await api.get("myday?" + filters);
  const data = result.data;
  if (!present(host, title, result, dayPicker(data, filters, host.dataset.view)) || !data.person) return;
  const totals = data.totals_minutes;
  host.dataset.personId = data.person_id || data.person;
  host.append(metrics([
    ["person", "Person", data.person, data.teams?.join(" · "), "person"],
    ["first_arrival", "First arrival", fmtUtcAsSite(data.first_arrival) || TEXT.unknown,
      data.last_release ? "End " + fmtUtcAsSite(data.last_release) : null, "clock"],
    ["work", "Work", fmtMinutes(totals?.work), "Travel " + fmtMinutes(totals?.travel) +
      " · Wait " + fmtMinutes(totals?.wait), "tools"],
    ["ot", "Overtime", fmtMinutes(totals?.ot),
      totals?.regular == null ? "Regular minutes by duty" : "Regular " + fmtMinutes(totals.regular), "clock"]
  ]));
  if (data.duties) duties(host, "Duties in order", "duties", data, data.duties);
  if (data.carry_in?.length) duties(host, "Carry-in duty", "carry-in", data, data.carry_in);
  if (ownDay && data.person === api.context.data.scope.person &&
      api.context.data.identity.grants.some(role => ["mechanic", "team_lead"].includes(role))) {
    renderReports(host, api, result);
  }
  if (data.certifications) {
    const {card} = panel("Certificates held", ownDay ?
      "Readiness for upcoming duties · Expiring means within 30 days." :
      "Recorded status and validity at the data cut.");
    if (data.certifications.length) {
      card.append(table("certificates", "Recorded certificates", [
        ["code", "Certificate"], ["start", "Valid from"], ["end", "Valid to"], ["status", "Status"],
        ...(ownDay ? [["readiness", "Readiness"]] : [])
      ], data.certifications, item => ({
        code: item.cert_code, start: time(item.valid_from, false, true),
        end: time(item.valid_to, false, true), status: badge(item.status), readiness: badge(item.readiness)
      })));
    } else card.append(el("p", "no-data", "No certificates listed."));
    host.append(card);
  }
}
