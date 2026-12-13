"""Independent fleet completion and economic checks from admitted terms and derived releases."""

from collections import Counter, defaultdict
from collections.abc import Mapping
from types import SimpleNamespace

from focus.codec import canonical_bytes
from focus.economics.evaluator import (
    JobDisposition,
    JobRelease,
    aircraft_completions,
    line_costs,
    objective_status,
    readiness_gaps,
    summarize,
)
from focus.economics.model_rates import ESTIMATE
from focus.economics.registry import EconomicsRegistry
from focus.ids import digest_id
from focus.valuation.criticality import aircraft_criticality, report

_CHECK = "E_ECONOMICS"
_COST = "ECONOMICS_MISMATCH"
_FINISH = "COMPLETION_MISMATCH"
_VERIFIED = JobDisposition("VERIFIED_COMPLETE")
_PLACED = JobDisposition("SCHEDULED")
_CONDITIONAL = JobDisposition("CONDITIONAL")


def _deferred_reason(row, phases, times):
    """Only use reported diagnostics after establishing that a phase actually lacks a time."""
    causes = {
        item[0]: item[1]
        for item in row.get("deferred", ()) or ()
        if isinstance(item, tuple) and len(item) == 2 and all(isinstance(v, str) for v in item)
    }
    missing = min(
        (p for p in phases if p.id not in times),
        key=lambda p: p.sequence_in_job,
        default=None,
    )
    return (missing and causes.get(missing.id)) or "RELEASE_MISSING"


def derive_outcomes(inp, plan, run):
    """Rebuild the economic inventory without trusting declared states or release minutes.

    All census jobs participate, including blocked jobs with no placement. Only a verified
    anchor can drop out of the open inventory. Unresolved work remains unpriced even when
    other work on the same aircraft is complete.
    """
    snap = inp.snapshot
    admissions = snap.dispositions
    declarations = {
        row["job"]: row
        for row in plan.dispositions
        if isinstance(row, Mapping) and row.get("deferred") and isinstance(row.get("job"), str)
    }
    releases, dispositions = {}, {}
    for job in snap.census.by_id:
        status = admissions[job]
        if status == "VERIFIED_COMPLETE":
            dispositions[job] = _VERIFIED
            continue
        reasons = admissions.reasons(job, "executable_only") if inp.purpose == "EXECUTABLE" else ()
        if status != "ADMITTED":
            blocked = admissions.reasons(job, status) or admissions.reasons(job)
            reason = blocked[0] if blocked else status
        elif reasons:
            status = "BLOCKED"
            reason = (admissions.reasons(job) or reasons)[0]
        else:
            phases = inp.by_job.get(job, ())
            minute = None
            conditional = False
            for phase in phases:
                interval = run.times.get(phase.id)
                if interval is None:
                    minute = None
                    break
                if phase.kind == "RELEASE":
                    minute = interval[1]
                conditional |= phase.id in run.conditional
            if minute is not None:
                releases[job] = JobRelease(minute, conditional)
                dispositions[job] = _CONDITIONAL if conditional else _PLACED
                continue
            status = "DEFERRED"
            reason = _deferred_reason(declarations.get(job, {}), phases, run.times)
        releases[job] = JobRelease(None, reason=reason)
        dispositions[job] = JobDisposition(status, reason)

    terms = snap.sections["economics"]
    completions = aircraft_completions(
        snap.census.by_id.values(), admissions, releases, snap.census.lines
    )
    costs = line_costs(EconomicsRegistry(terms, inp.policy), completions, inp.cutoff)
    return completions, costs, summarize(costs), dispositions


def _same(actual, expected):
    # A detached plan contains immutable mappings instead of the in-memory records.
    # Comparing the canonical representation also rejects bool/int substitutions,
    # extra fields, rounded prices and noncanonical rational numerators.
    return canonical_bytes(actual) == canonical_bytes(expected)


def _field(record, name):
    return record.get(name) if isinstance(record, Mapping) else getattr(record, name, None)


def _cost_key(summary):
    return (
        ("unknown_completion_aircraft", len(summary.unknown_lines)),
        ("controllable_known_cents", summary.controllable_known_cents),
    )


def _performance_key(inp, plan, run, summary, deferred):
    # Each crewed phase contributes once, even when split over a break.
    # Include derived zero-duration job releases in the signature, but not
    # anchor facts for completed work or material-availability milestones.
    work = defaultdict(list)
    placed = []
    for ident, phase in inp.phases.items():
        if phase.status == "COMPLETE" or ident not in run.times:
            continue
        start = run.times[ident][0]
        crew = ()
        if phase.kind != "RELEASE":
            crew = tuple(run.person(seat.person) for seat in run.groups[ident][0].crew)
        placed.append((ident, start, crew))
        if phase.kind == "WORK":
            work[phase.job].append((start, ident, crew))
    changes = 0
    for rows in work.values():
        previous = None
        for _, _, crew in sorted(rows):
            if previous is not None and previous != crew and set(previous) != set(crew):
                changes += 1
            previous = crew

    # E_COMMITMENT separately proves these outcomes against the accepted
    # incumbent at FINAL. At PATH we can already verify the reported credit.
    outcomes = Counter(_field(result, "outcome") for result in plan.commitment_results)
    levels = {
        "FEASIBILITY": (),
        "COMMITMENT_DEFENSE": (
            ("commitments_defended", -outcomes["KEPT"] - outcomes["CREW_CHANGED"]),
            ("commitments_exact", -outcomes["KEPT"]),
        ),
        "CONTROLLABLE_COST": _cost_key(summary),
        "NVA_MINUTES": (("travel_plus_wait_minutes", run.travel_plus_wait_minutes),),
        "OT_AND_CHURN": (("ot_minutes", run.ot_minutes), ("continuity_breaks", changes)),
        "SCARCITY_AFFINITY_GATE": (("deferred_phases", deferred),),
    }
    ordered = tuple(pair for level in inp.policy.seq("objective.order") for pair in levels[level])
    return (*ordered, ("signature", digest_id("SIG", sorted(placed))))


def _baseline_matches(comparison, expected):
    """The baseline isn't in the candidate. Verify its declared comparison, not its schedule."""
    baseline = comparison.get("baseline_key")
    costs = comparison.get("baseline_costs")
    unknown = _field(costs, "unknown_lines")
    if not isinstance(baseline, tuple) or len(baseline) != len(expected):
        return False
    first = None
    for pair, (name, value) in zip(baseline, expected, strict=True):
        if not isinstance(pair, tuple) or len(pair) != 2 or pair[0] != name:
            return False
        if first is None and not _same(pair[1], value):
            first = name
    return (
        comparison.get("improved_level") == first
        and isinstance(unknown, (tuple, frozenset))
        and _same(baseline[2][1], len(unknown))
        and _same(baseline[3][1], _field(costs, "controllable_known_cents"))
    )


def _receipt(inp, plan, run, completions, costs, summary, dispositions):
    receipt = plan.receipt
    # Search gates carry the current objective but have no winning/baseline comparison.
    algorithm = "algorithm" in receipt
    final = algorithm and (run.kind != "PATH" or "path" not in receipt)

    def verify(field, expected):
        if not _same(receipt.get(field), expected):
            run.report(_CHECK, _COST, "PLAN", plan.id, field)

    # Count missing nodes from the independently timed inventory. Job counts
    # and repair-hint deferrals have different units from deferred phases.
    deferred = sum(ident not in run.times for ident in inp.phases)
    if not algorithm and _same(plan.objective_key, _cost_key(summary)):
        # An unranked core fixture can carry only the two economic fields.
        expected = _cost_key(summary)
    else:
        expected = _performance_key(inp, plan, run, summary, deferred)
    if not _same(plan.objective_key, expected):
        run.report(_CHECK, _COST, "PLAN", plan.id, "objective_key")
    if (algorithm or "planning" in receipt) and not _same(
        _field(receipt.get("planning"), "deferred_phases"), deferred
    ):
        run.report(_CHECK, _COST, "PLAN", plan.id, "planning.deferred_phases")
    if final or "jobs" in receipt:
        verify("jobs", len(inp.snapshot.census.by_id))
    if final or "phases" in receipt:
        verify("phases", len(inp.phases))
    if final or "deferred_by_reason" in receipt:
        # E_INVENTORY checks the reason-bearing rows for exact phase coverage.
        causes = Counter(
            reason.partition(":")[0]
            for row in plan.dispositions
            for ident, reason in row.get("deferred", ())
            if ident in inp.phases and ident not in run.times and isinstance(reason, str)
        )
        verify("deferred_by_reason", causes)
    if algorithm or "objective" in receipt:
        evaluation = SimpleNamespace(
            purpose=inp.purpose, completions=completions, costs=costs, dispositions=dispositions
        )
        verify("objective", objective_status(evaluation, inp.snapshot, inp.cutoff))
    if final or "baseline_comparison" in receipt:
        comparison = receipt.get("baseline_comparison")
        if not isinstance(comparison, Mapping) or not _same(comparison.get("final_costs"), summary):
            run.report(_CHECK, _COST, "PLAN", plan.id, "baseline_comparison.final_costs")
        if not isinstance(comparison, Mapping) or not _same(
            comparison.get("final_key"), plan.objective_key
        ):
            run.report(_CHECK, _COST, "PLAN", plan.id, "baseline_comparison.final_key")
        if final and isinstance(comparison, Mapping):
            if not _same(comparison.get("planning"), receipt.get("planning")):
                run.report(_CHECK, _COST, "PLAN", plan.id, "baseline_comparison.planning")
            if not _baseline_matches(comparison, expected):
                run.report(_CHECK, _COST, "PLAN", plan.id, "baseline_comparison.baseline_key")
    if final or "model_rate_estimates" in receipt:
        # D-36 estimates retain the exact rational, customer, operator when known,
        # minor model and source (sample count and active rate table digest).
        estimates = tuple(
            {
                "line": line,
                "customer": term.customer_code,
                "operator": term.operator_name,
                "minor_model": term.minor_model,
                "daily_rate_cents": term.daily_rate_cents,
                "source": term.rate_source_reference,
            }
            for line, term in sorted(inp.snapshot.sections["economics"].items())
            if ESTIMATE in term.reasons
        )
        verify("model_rate_estimates", estimates)
    if final or "criticality" in receipt:
        verify("criticality", report(aircraft_criticality(costs, completions, inp.cutoff)))
    if final or "disposition_counts" in receipt:
        verify("disposition_counts", Counter(row.disposition for row in dispositions.values()))
    if final or "readiness_gaps" in receipt:
        verify("readiness_gaps", readiness_gaps(inp.snapshot))


def check_economics(inp, plan, run):
    """Verify one complete outcome per census aircraft, without relying on row order."""
    completions, costs, summary, dispositions = derive_outcomes(inp, plan, run)
    run.counts[_CHECK] += len(completions)
    seen = set()
    for row in plan.aircraft_outcomes:
        line = row.get("line") if isinstance(row, Mapping) else None
        if type(line) is not int or line not in completions or line in seen:
            run.report(_CHECK, _FINISH, "PLAN", plan.id, "Unrecognized or duplicate aircraft outcome")
            continue
        seen.add(line)
        if not _same(row.get("completion"), completions[line]):
            run.report(
                _CHECK, _FINISH, "AIRCRAFT", str(line), "Completion does not match required releases"
            )
        if row.keys() != {"line", "completion", "cost"} or not _same(row.get("cost"), costs[line]):
            run.report(
                _CHECK,
                _COST,
                "AIRCRAFT",
                str(line),
                "Cost does not match admitted terms and completion",
            )
    for line in completions.keys() - seen:
        run.report(_CHECK, _FINISH, "AIRCRAFT", str(line), "Missing aircraft outcome")
    _receipt(inp, plan, run, completions, costs, summary, dispositions)
