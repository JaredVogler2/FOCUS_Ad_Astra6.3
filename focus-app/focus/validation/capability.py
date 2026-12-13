"""Independent station-source and purpose checks on actual placements."""

from collections import defaultdict
from datetime import date
from types import MappingProxyType

from focus.ids import digest_id
from focus.timebase import start_of_local_day


def index_cs(rows):
    """Index every active source ordinal without choosing a winning generation."""
    active = defaultdict(lambda: defaultdict(list))
    for ordinal, row in enumerate(rows):
        if row.get("IS_ACTIVE") is not True:
            continue
        line, station, load = (row.get(k) for k in ("LINE_NUMBER", "CONTROL_STATION", "LOAD_ID"))
        if type(line) is int and type(station) is int and type(load) is int:
            active[line, station][load].append(ordinal)
    return MappingProxyType(
        {
            pair: MappingProxyType({load: tuple(indices) for load, indices in loads.items()})
            for pair, loads in active.items()
        }
    )


def _source_day(value):
    if type(value) is str:
        try:
            result = date.fromisoformat(value)
        except ValueError:
            return None
        return result if result.isoformat() == value else None
    return value if type(value) is date else None


def _mismatches(fact, rows, indices, zone):
    """Compare both sides of the gate against *each* contributing source row."""
    modified = []
    for index in indices:
        row = rows[index]
        if (day := _source_day(row.get("LAST_MODIFIED_DT"))) is not None:
            modified.append(day)
        for field in (
            "mbu",
            "load_ref_pos",
            "load_offset",
            "cs_op_load",
            "unload_ref_pos",
            "unload_offset",
            "cs_op_unload",
        ):
            source = row.get(field.upper())
            if field in ("cs_op_load", "cs_op_unload"):
                source = _source_day(source)
            actual = getattr(fact, field)
            if type(source) is not type(actual) or actual != source:
                return field
    if fact.last_modified != max(modified, default=None):
        return "last_modified"
    if fact.date_mode == "RESOLVED" and (
        not fact.cs_op_load
        or fact.earliest_at != start_of_local_day(fact.cs_op_load, zone)
        or fact.gate_date != fact.cs_op_unload
    ):
        return "resolved_dates"
    return None


def check_cs(inp, plan, run):
    """Check one fact per distinct placed census station. Never look up by a claimed load."""
    snap = inp.snapshot
    stations = snap.sections["cs_facts"]
    expected_dataset = digest_id("DS", (snap.source_run_id, "cs_windows"))
    placed = set()
    for key in run.groups:
        job = snap.census.by_id[inp.phases[key].job]
        placed.add((job.key.line, job.station or ""))
    run.counts["E_CS"] += len(placed)
    for line, text in placed:
        fact = stations.cs_facts.get((line, text))
        if fact is None:
            run.report("E_CS", "CS_FACT_MISSING", "AIRCRAFT", str(line), text)
            continue
        if fact.status != "ADMITTED" or fact.reason is not None or fact.earliest_at is None:
            run.report("E_CS", "CS_FACT_NOT_ADMITTED", "AIRCRAFT", str(line), text)
        if fact.source_dataset_id != expected_dataset:
            run.report("E_CS", "CS_FACT_FOREIGN_RUN", "AIRCRAFT", str(line), text)
        station = int(text) if len(text) <= 10 and text.isascii() and text.isdigit() else None
        loads = inp.cs_index.get((line, station))
        if not loads:
            run.report("E_CS", "CS_RAW_ROW_MISSING", "AIRCRAFT", str(line), text)
            continue
        if (
            fact.line != line
            or type(fact.line) is not int
            or fact.station_text != text
            or fact.station != station
            or type(fact.station) is not int
            or type(fact.load_id) is not int
            or len(loads) != 1
            or fact.load_id not in loads
            or fact.active_load_ids != (fact.load_id,)
            or fact.source_row_ordinals != loads[fact.load_id]
        ):
            mismatch = "station, load or source ordinals"
        else:
            mismatch = _mismatches(
                fact, stations.raw_cs_rows, loads[fact.load_id], snap.sections["calendars"].timezone
            )
        if mismatch:
            run.report("E_CS", "CS_RAW_FIELD_MISMATCH", "AIRCRAFT", str(line), f"{text} {mismatch}")


def _forecast_crew(inp, assignment, run):
    # A filtered-out person can still be *conditional* in the original pool.
    # An unlabelled forecast-only member must not pass as executable by omission.
    for seat in assignment.crew:
        person = run.person(seat.person)
        if person in inp.synthetic or seat.person.namespace.startswith("virtual:"):
            return True
        if (person, assignment.shift_id) not in inp.windows:
            original = inp.snapshot.sections["pools"].book.member(run.pool(assignment.pool), person)
            if (
                original
                and original.forecast
                and (
                    original.how != "ASSIGNED"
                    or original.basis not in ("ATTENDANCE_CONFIRMED", "SCHEDULED_ROSTER")
                )
            ):
                return True
    return False


def check_capability(inp, plan, run):
    """Check purpose against admission and independently reconstructed dependency/crew labels."""
    book = inp.snapshot.dispositions
    executable = inp.purpose == "EXECUTABLE"
    run.counts["E_CAPABILITY"] += len(plan.assignments)
    for assignment in plan.assignments:
        key = run.ident(assignment.phase)
        phase = inp.phases.get(key)
        restricted = phase is not None and book.executable_only_any(phase.job)
        if (
            phase is None
            or phase.status == "COMPLETE"
            or assignment.purpose != inp.purpose
            or book.get(phase.job) != "ADMITTED"
            or (executable and restricted)
        ):
            run.report("E_CAPABILITY", "NOT_PLACEABLE_FOR_PURPOSE", "ASSIGNMENT", assignment.id)
        labels = run.conditional.get(key, ())
        claimed = assignment.conditional_reasons
        if executable:
            if (
                claimed
                or labels
                or restricted
                or (phase is not None and book.conditional_any(phase.job))
                or _forecast_crew(inp, assignment, run)
            ):
                run.report("E_CAPABILITY", "CONDITIONAL_IN_EXECUTABLE", "ASSIGNMENT", assignment.id)
        elif labels and not claimed:
            run.report("E_CAPABILITY", "CONDITIONAL_UNLABELLED", "ASSIGNMENT", assignment.id)
        elif claimed != tuple(sorted(labels)):
            run.report("E_CAPABILITY", "CONDITIONAL_MISLABELLED", "ASSIGNMENT", assignment.id)
