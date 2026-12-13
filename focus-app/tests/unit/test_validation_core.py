"""Corruptions are re-sealed as real candidates, without calling any search code."""

import subprocess
import sys
from dataclasses import fields, replace
from datetime import timedelta
from pathlib import Path

import pytest

from focus.clock import FIXTURE_CLOCK
from focus.codec import canonical_bytes, content_sha256
from focus.config import load_settings
from focus.contracts.planning import Assignment, CandidatePlan, CrewRole, Duty
from focus.data.acquisition import AcquireRequest, Dependencies, acquire_admit
from focus.data.fixture_store import FixtureStore
from focus.data.snapshot_builder import rebuild_from_run
from focus.data.snapshot_store import Snapshots
from focus.data.source_store import Sources
from focus.eligibility import qualification_sha
from focus.ids import digest_id
from focus.policy import load_policy_set
from focus.timebase import ceil_minute, from_minute, to_minute
from focus.validation.input import ValidationInput
from focus.validation.plan import GATE_CHECKS, REQUIRED_CHECKS, receipt_summary, validate

SHIFT = "DEMO:2026-10-26:S1"


@pytest.fixture(scope="module")
def inp(tmp_path_factory):
    cfg = load_settings({})
    store = FixtureStore(tmp_path_factory.mktemp("validation-cut"))
    sources = Sources(store, clock=FIXTURE_CLOCK)
    deps = Dependencies(cfg, load_policy_set(cfg), sources, Snapshots(store))
    request = AcquireRequest(
        "fixture", cfg.scope_key, FIXTURE_CLOCK.now() - timedelta(minutes=20), "validator"
    )
    result = acquire_admit(request, deps)
    assert result.outcome == "PROMOTED"
    snap = rebuild_from_run(
        result.run_id, sources, deps.policy, request.code_ref, settings=cfg, policy_set=deps.policy_set
    )
    return ValidationInput.build(snap, snap.policy, "EXECUTABLE")


def _seal(**payload):
    sha = content_sha256(payload)
    return CandidatePlan(id="CND-" + sha, sha=sha, **payload)


def _change(plan, **changes):
    raw = {f.name: getattr(plan, f.name) for f in fields(plan) if f.name not in ("id", "sha")}
    return _seal(**(raw | changes))


def _phase(inp, name):
    return next(
        p
        for p in inp.phases.values()
        if p.kind == "WORK" and inp.snapshot.census.label(p.job).endswith(name)
    )


def _assignment(inp, phase):
    snap = inp.snapshot
    shift = inp.shifts[SHIFT]
    start = shift.regular_windows[0][0]
    end = start + phase.elapsed_minutes
    qualifications = snap.sections["qualifications"].requirements[phase.job]
    pool = next(p for p in inp.pools.values() if p.team == "PROD-A" and p.shift_id == SHIFT)
    crew = []
    for person in sorted(inp.members[pool.id]):
        ids = [h.id for h in inp.holdings.get((person, "A"), ())]
        if not ids:
            continue
        evidence = qualification_sha(
            person, qualifications.bundle_id, start, end, ids[:1], "CERT_BUNDLE_HELD"
        )
        crew.append(
            CrewRole(
                snap.sections["workforce"].people[person].key,
                "MECHANIC",
                evidence,
                inp.windows[person, SHIFT].availability_id,
            )
        )
        if len(crew) == phase.role_demands[0].count:
            break
    return Assignment(
        digest_id("ASG", (snap.id, phase.id, 1)),
        phase.key,
        1,
        from_minute(start),
        from_minute(end),
        SHIFT,
        pool.key,
        tuple(crew),
        inp.purpose,
        (),
        None,
        (),
    )


@pytest.fixture(scope="module")
def candidate(inp):
    snap = inp.snapshot
    p = _phase(inp, "-A1")
    a = _assignment(inp, p)
    duties = tuple(
        Duty(m.person, a.start, a.end, "WORK", None, p.line, a.id, p.elapsed_minutes, 0, SHIFT)
        for m in a.crew
    )
    rows = []
    for job in snap.census.by_id:
        status = snap.dispositions[job]
        stamp = None
        if job == p.job:
            status, stamp = "SCHEDULED", to_minute(a.end)
        elif status == "VERIFIED_COMPLETE":
            stamp = min(inp.cutoff, ceil_minute(snap.job_facts[job].actual_complete))
        elif status == "ADMITTED":
            status = "BLOCKED" if snap.dispositions.reasons(job, "executable_only") else "DEFERRED"
        rows.append(
            {
                "job": job,
                "disposition": status,
                "reason": "NO_ELIGIBLE_SHIFT" if stamp is None else None,
                "release_minute": stamp,
                "deferred": tuple(
                    (phase.id, "NO_ELIGIBLE_SHIFT")
                    for phase in inp.by_job.get(job, ())
                    if stamp is None
                ),
            }
        )
    receipt = {
        "snapshot_id": snap.id,
        "source_run_id": snap.source_run_id,
        "scope": snap.scope,
        "policy_id": snap.policy_id,
        "policy_sha": snap.policy.semantic_sha,
        "purpose": inp.purpose,
        "mode": "FULL_SOLVE",
    }
    draft = _seal(
        snapshot_id=snap.id,
        purpose=inp.purpose,
        mode="FULL_SOLVE",
        assignments=(a,),
        duties=duties,
        dispositions=tuple(rows),
        aircraft_outcomes=(),
        commitment_results=(),
        objective_key=(),
        receipt=receipt,
        global_optimality_proven=False,
    )

    return _with_outcomes(inp, draft)


def _with_outcomes(inp, draft):
    # This hand-built fixture must supply the same complete inventory of economics
    # as a scheduled plan, including aircraft still missing a usable finish.
    from focus.validation.assignments import check_assignments
    from focus.validation.dependencies import check_graph
    from focus.validation.economics import derive_outcomes
    from focus.validation.plan import _Run

    run = _Run(draft)
    check_assignments(inp, draft, run)
    check_graph(inp, draft, run)
    completions, costs, summary, _ = derive_outcomes(inp, draft, run)
    return _change(
        draft,
        aircraft_outcomes=tuple(
            {"line": line, "completion": completions[line], "cost": costs[line]}
            for line in sorted(completions)
        ),
        objective_key=(
            ("unknown_completion_aircraft", len(summary.unknown_lines)),
            ("controllable_known_cents", summary.controllable_known_cents),
        ),
    )


def _receipt(inp, candidate, **kwargs):
    return validate(inp.snapshot, inp.policy, candidate, inp=inp, **kwargs)


def _codes(inp, candidate):
    result = _receipt(inp, candidate)
    assert not result.required_skips, receipt_summary(result)
    assert not result.valid
    return {v.code for v in result.violations}


def test_no_scheduler_imports():
    script = """
import sys
import focus.validation.plan, focus.validation.assignments
import focus.validation.dependencies, focus.validation.duty
assert not any(name.startswith('focus.engine') for name in sys.modules)
"""
    subprocess.run([sys.executable, "-c", script], check=True, cwd=Path(__file__).resolve().parents[2])


def test_path_all_core_checks(inp, candidate):
    result = _receipt(inp, candidate, kind="PATH", required=())
    assert result.valid, (result.violations, result.coverage)
    assert set(result.coverage) == set(GATE_CHECKS)
    assert all(c.status == "CHECKED" for c in result.coverage.values())
    assert result.check_counts["E_INVENTORY"] == len(inp.snapshot.census.by_id)
    assert canonical_bytes(result) == canonical_bytes(
        validate(inp.snapshot, inp.policy, candidate, kind="PATH")
    )


def test_required_skips_fail_closed(inp, candidate, monkeypatch):
    def missing(*args):
        raise RuntimeError("test check failure")

    monkeypatch.setattr("focus.validation.duty.check_duty", missing)
    receipt = _receipt(inp, candidate, required=("EXTRA",))
    assert not receipt.valid
    assert receipt.required_skips == 4
    assert {k for k, v in receipt.coverage.items() if v.status == "SKIPPED"} == {
        "V6",
        "V7",
        "V8",
        "EXTRA",
    }
    assert not receipt.violations


def test_duration_crew_and_window(inp, candidate):
    (a,) = candidate.assignments
    seat = replace(a.crew[0], qualification_sha="0" * 64)
    short = replace(a, crew=(seat,), end=a.end - timedelta(minutes=1))
    assert {"WORK_NOT_CONSERVED", "CREW_SIZE_MISMATCH", "CERT_EVIDENCE_FORGED"} <= _codes(
        inp, _change(candidate, assignments=(short,))
    )
    bad = replace(a, shift_id="INVALID")
    assert {"SHIFT_ID_INVALID", "SHIFT_UNKNOWN", "NO_AVAILABILITY", "NO_ADMITTED_WINDOW"} <= _codes(
        inp, _change(candidate, assignments=(bad,))
    )
    bad = replace(a, start=a.start - timedelta(minutes=1))
    assert {
        "START_NOT_IN_REGULAR_WINDOW",
        "SEGMENT_OUTSIDE_SHIFT_WINDOWS",
        "OUTSIDE_ADMITTED_WINDOW",
    } <= _codes(inp, _change(candidate, assignments=(bad,)))


def test_precedence_and_parts(inp, candidate):
    a = _assignment(inp, _phase(inp, "-A2"))
    assert "PREDECESSOR_UNRESOLVED" in _codes(inp, _change(candidate, assignments=(a,)))
    child = _assignment(inp, _phase(inp, "-CHILD5"))
    assert {"PART_NOT_RECEIVED", "SCHEDULED_NOT_ADMITTED"} <= _codes(
        inp, _change(candidate, assignments=(child,))
    )
    forecast = ValidationInput.build(inp.snapshot, inp.policy, "FORECAST")
    assert {"BEFORE_PART_FLOOR", "PART_CONDITIONAL_UNLABELLED"} <= _codes(
        forecast,
        _change(candidate, purpose="FORECAST", assignments=(replace(child, purpose="FORECAST"),)),
    )


def test_independent_duty_overlap_transfer_and_ot(inp, candidate):
    (a,) = candidate.assignments
    b = _assignment(inp, _phase(inp, "-B1"))
    assert {"PERSON_OVERLAP", "TRANSFER_MISSING"} <= _codes(inp, _change(candidate, assignments=(a, b)))
    rows = candidate.duties
    duty = replace(rows[0], ot_minutes=1, regular_minutes=rows[0].regular_minutes - 1)
    assert "OT_MISREPORTED" in _codes(inp, _change(candidate, duties=(duty, *rows[1:])))
    assert "DUTY_MISMATCH" in _codes(inp, _change(candidate, duties=()))


def test_lineage_and_inventory(inp, candidate):
    rows = candidate.dispositions
    corrupt = _change(
        candidate,
        dispositions=(*rows[1:], rows[-1]),
        global_optimality_proven=True,
        receipt={**candidate.receipt, "source_run_id": "alien"},
    )
    assert {
        "INVENTORY_DUPLICATE",
        "INVENTORY_MISSING",
        "UNTRUTHFUL_PROOF",
        "SOURCE_RUN_MISMATCH",
    } <= _codes(inp, corrupt)


def test_stored_pool_cap_is_ignored(inp, candidate):
    (a,) = candidate.assignments
    people = sorted(inp.members[a.pool.id])
    count = len(people) * 85 // 100
    assert count < len(people)
    assert inp.activation_cap(a.pool.id) == count
    extra = tuple(
        replace(
            a.crew[0],
            person=inp.snapshot.sections["workforce"].people[pid].key,
            availability_id=inp.windows[pid, SHIFT].availability_id,
        )
        for pid in people[: count + 1]
    )
    enlarged = replace(a, crew=extra)
    corrupt = _change(candidate, assignments=(enlarged,), receipt={**candidate.receipt, "cap": 1000})
    assert "ACTIVATION_CAP" in _codes(inp, corrupt)


def test_synthetic_decided_by_origin_not_flag(inp, candidate):
    (a,) = candidate.assignments
    person = inp.snapshot.sections["pools"].support.people[0]
    synthetic = replace(a.crew[0], person=person.key)
    corrupt = _change(
        candidate,
        assignments=(replace(a, crew=(synthetic, a.crew[1])),),
        receipt={**candidate.receipt, "mock_data": False},
    )
    assert {"SYNTHETIC_IN_EXECUTABLE", "NOT_POOL_MEMBER"} <= _codes(inp, corrupt)
    forecast = ValidationInput.build(inp.snapshot, inp.policy, "FORECAST")
    pool = next(p.id for p in forecast.pools.values() if p.synthetic)
    assert forecast.activation_cap(pool) == 8 and inp.activation_cap(pool) == 0


def test_snapshot_hash_mismatch_skips_everything(inp, candidate):
    payload = replace(inp.snapshot.payload, raw=b"altered bytes")
    object.__setattr__(payload, "content_sha", inp.snapshot.content_sha)
    receipt = validate(replace(inp.snapshot, payload=payload), inp.policy, candidate)
    assert not receipt.valid
    assert receipt.required_skips == len(REQUIRED_CHECKS) - 1
    assert {v.code for v in receipt.violations} == {"SNAPSHOT_HASH_MISMATCH"}


def test_calendar_and_cutoff(inp, candidate):
    (a,) = candidate.assignments
    shift = inp.shifts[a.shift_id]
    late = from_minute(shift.cutoff_instant + 1)
    bad = replace(a, start=late, end=late + timedelta(minutes=2))
    assert "NO_START_CUTOFF" in _codes(inp, _change(candidate, assignments=(bad,)))
    dates = dict(inp.days)
    dates[a.phase.job.line, shift.start_date] = "UNKNOWN"
    assert "CALENDAR_DATE_UNKNOWN" in _codes(replace(inp, days=dates), candidate)
    dates[a.phase.job.line, shift.start_date] = "NONWORKING"
    assert "NONWORKING_DAY" in _codes(replace(inp, days=dates), candidate)


def test_part_unknown_reopened_and_inherited(inp, candidate):
    (row,) = inp.snapshot.sections["parts"].shortages
    phase = _phase(inp, "-NEXT5")
    assert phase.job not in row.scope_keys
    for purpose, code in (("EXECUTABLE", "PART_NOT_RECEIVED"), ("FORECAST", "PART_RELEASE_BLOCKED")):
        unknown = replace(row, ecd=None, eta_at=None, reopened_at=inp.snapshot.cutoff)
        sections = dict(inp.snapshot.sections)
        sections["parts"] = replace(sections["parts"], shortages=(unknown,))
        snap = replace(inp.snapshot, sections=sections)
        context = ValidationInput.build(snap, inp.policy, purpose)
        successor = _assignment(context, phase)
        bad = _change(candidate, purpose=purpose, assignments=(successor,))
        assert {code, "PART_SHORTAGE_BLOCKED", "PREDECESSOR_UNRESOLVED"} <= _codes(context, bad)
        reopened = replace(unknown, eta_at=inp.snapshot.cutoff + timedelta(days=3))
        sections["parts"] = replace(sections["parts"], shortages=(reopened,))
        snap = replace(inp.snapshot, sections=sections)
        context = ValidationInput.build(snap, inp.policy, purpose)
        codes = _codes(context, bad)
        if purpose == "EXECUTABLE":
            assert {"PART_RELEASE_BLOCKED", "PART_NOT_RECEIVED"} <= codes
        else:
            assert {"BEFORE_PART_FLOOR", "PART_CONDITIONAL_UNLABELLED"} <= codes


@pytest.mark.parametrize("rows", [1, 128, 129, 256, 257])
def test_bounded_candidate_hashes_match_codec(candidate, rows):
    from hashlib import sha256

    from focus.validation.plan import _hashes

    expanded = _change(
        candidate,
        assignments=candidate.assignments * rows,
        duties=candidate.duties * rows,
        dispositions=candidate.dispositions * 10,
        receipt={**candidate.receipt, "note": "十, [escaped] ‘bytes’"},
    )
    assert _hashes(expanded) == (
        content_sha256(expanded),
        sha256(canonical_bytes(expanded)).hexdigest(),
    )


def test_cross_shift_carry_and_transfer_budget(inp, candidate):
    from focus.data.workforce import LockedDuty
    from focus.validation.duty import reconstruct

    (a,) = candidate.assignments
    person = a.crew[0].person.id
    prior = LockedDuty(
        "prior",
        person,
        a.start - timedelta(minutes=60),
        a.start + timedelta(minutes=1),
        "OTHER",
        None,
        None,
    )
    sections = dict(inp.snapshot.sections)
    sections["workforce"] = replace(sections["workforce"], locked_duty=(prior,))
    snap = replace(inp.snapshot, sections=sections)
    changed = ValidationInput.build(snap, inp.policy, "EXECUTABLE")
    result = reconstruct(changed, candidate)
    assert len({shift for pid, shift in result if pid == person}) == 2
    assert "PERSON_OVERLAP" in _codes(changed, candidate)
    # A -> B -> A uses two independent 15 minute transfers.
    b = _assignment(inp, _phase(inp, "-B1"))
    second = replace(b, start=a.end + timedelta(minutes=15), end=a.end + timedelta(minutes=20))
    third = replace(
        a, segment=2, start=second.end + timedelta(minutes=15), end=second.end + timedelta(minutes=20)
    )
    plan = _change(candidate, assignments=(a, second, third))
    transfers = [i for i in reconstruct(inp, plan)[person, SHIFT].items if i[2] == "TRAVEL"]
    assert [(i[4], i[3], i[1] - i[0]) for i in transfers] == [(1301, 1302, 15), (1302, 1301, 15)]


def test_transfer_cannot_cross_a_break(inp, candidate):
    (a,) = candidate.assignments
    b = _assignment(inp, _phase(inp, "-B1"))
    before = from_minute(inp.shifts[SHIFT].regular_windows[0][1] - 10)
    after = from_minute(inp.shifts[SHIFT].regular_windows[1][0] + 5)
    movement = _change(
        candidate,
        assignments=(
            replace(a, end=before),
            replace(b, start=after, end=after + timedelta(minutes=10)),
        ),
    )
    assert "TRANSFER_MISSING" in _codes(inp, movement)


def test_predecessor_bound_and_claimed_release(inp, candidate):
    (a,) = candidate.assignments
    successor = _assignment(inp, _phase(inp, "-A2"))
    assert {"PRECEDENCE_VIOLATION", "RELEASE_IDS_MISMATCH"} <= _codes(
        inp, _change(candidate, assignments=(a, successor))
    )
    changed = tuple(
        {**d, "release_minute": d["release_minute"] - 1} if d["job"] == a.phase.job.id else d
        for d in candidate.dispositions
    )
    assert "SCHEDULED_UNRELEASED" in _codes(inp, _change(candidate, dispositions=changed))


def test_wait_charges_original_crew_through_inspection(inp, candidate):
    from focus.validation.duty import reconstruct

    work = _phase(inp, "-ROOT3")
    ip = next(p for p in inp.by_job[work.job] if p.kind == "IP_QA")
    (first,) = candidate.assignments
    prior = replace(first, phase=work.key, end=first.start + timedelta(minutes=work.elapsed_minutes))
    check = replace(
        first,
        phase=ip.key,
        id=digest_id("ASG", (inp.snapshot.id, ip.id, 1)),
        start=prior.end + timedelta(minutes=10),
        end=prior.end + timedelta(minutes=10 + ip.elapsed_minutes),
    )
    plan = _change(candidate, assignments=(prior, check))
    retained = replace(inp, phases={**inp.phases, ip.id: replace(ip, retained_crew_from=work.id)})
    rows = reconstruct(retained, plan)
    for seat in prior.crew:
        waits = [d for d in rows[seat.person.id, SHIFT].items if d[2] == "WAIT"]
        assert waits == [
            (to_minute(prior.end), to_minute(check.end), "WAIT", ip.line, None, check.id, False)
        ]
    released = reconstruct(inp, plan)
    assert not any(item[2] == "WAIT" for row in released.values() for item in row.items)


def test_locked_unknown_location_requires_transfer(inp, candidate):
    from focus.data.workforce import LockedDuty
    from focus.validation.duty import reconstruct

    (a,) = candidate.assignments
    person = a.crew[0].person.id
    prior = LockedDuty("prior", person, a.start, a.start + timedelta(minutes=5), "OTHER", None, None)
    sections = dict(inp.snapshot.sections)
    sections["workforce"] = replace(sections["workforce"], locked_duty=(prior,))
    changed = ValidationInput.build(replace(inp.snapshot, sections=sections), inp.policy, "EXECUTABLE")
    shifted = replace(a, start=a.start + timedelta(minutes=20))
    plan = _change(candidate, assignments=(shifted,))
    row = reconstruct(changed, plan)[person, SHIFT]
    assert [(item[2], item[3], item[4]) for item in row.items] == [
        ("OTHER", None, None),
        ("TRAVEL", 1301, None),
        ("WORK", 1301, None),
    ]
    no_policy = replace(changed, rules=replace(changed.rules, unknown=None))
    assert "TRAVEL_ORIGIN_UNKNOWN" in _codes(no_policy, plan)


def test_regular_and_overtime_budget(inp, candidate):
    (a,) = candidate.assignments
    person = a.crew[0].person.id
    key = (person, SHIFT)
    reduced = replace(inp.windows[key], regular_cap=100)
    lowered = replace(inp, windows={**inp.windows, key: reduced})
    assert "REGULAR_CAP" in _codes(lowered, candidate)
    shift = inp.shifts[SHIFT]
    left, right = shift.ot_windows[0]
    forged = replace(a, start=from_minute(left), end=from_minute(right))
    plan = _change(candidate, assignments=(forged,))
    assert {"OT_NOT_AUTHORIZED", "OUTSIDE_ADMITTED_WINDOW"} <= _codes(inp, plan)
    partial = replace(inp.windows[key], ot_window=(left, right), ot_cap=right - left - 1)
    authorized = replace(inp, windows={**inp.windows, key: partial})
    assert "OT_CAP" in _codes(authorized, plan)


def test_forecast_labels_follow_the_roster_and_part_source(inp, candidate):
    forecast = ValidationInput.build(inp.snapshot, inp.policy, "FORECAST")
    (a,) = candidate.assignments
    assignments = (replace(a, purpose="FORECAST", conditional_reasons=("SCHEDULED_ROSTER",)),)
    rows = []
    for row in candidate.dispositions:
        status = row["disposition"]
        updated = row
        if status == "BLOCKED" and inp.snapshot.dispositions[row["job"]] == "ADMITTED":
            updated = {**row, "disposition": "DEFERRED"}
        elif status == "SCHEDULED":
            updated = {**row, "disposition": "CONDITIONAL", "reason": "SCHEDULED_ROSTER"}
        rows.append(updated)
    plan = _change(
        candidate,
        assignments=assignments,
        purpose="FORECAST",
        dispositions=tuple(rows),
        receipt={**candidate.receipt, "purpose": "FORECAST"},
    )
    plan = _with_outcomes(forecast, plan)
    result = _receipt(forecast, plan)
    assert result.valid, (result.violations, result.coverage)
    wrong = replace(assignments[0], conditional_reasons=("ATTENDANCE_CONFIRMED",))
    assert "CONDITIONAL_MISLABELLED" in _codes(forecast, _change(plan, assignments=(wrong,)))
    child = replace(
        _assignment(forecast, _phase(forecast, "-CHILD5")), conditional_reasons=("SCHEDULED_ROSTER",)
    )
    assert "PART_CONDITIONAL_UNLABELLED" in _codes(forecast, _change(plan, assignments=(child,)))


@pytest.mark.parametrize(
    "mode,offset,valid",
    [
        ("REQUIRED_OVERLAP", 119, True),
        ("REQUIRED_OVERLAP", 120, False),
        ("NO_OVERLAP", 119, False),
        ("NO_OVERLAP", 120, True),
        ("SAME_START", 1, False),
        ("SAME_START", 0, True),
    ],
)
def test_hard_concurrency_partner(inp, candidate, mode, offset, valid):
    from focus.contracts.runs import Edge

    (a,) = candidate.assignments
    other = _assignment(inp, _phase(inp, "-B1"))
    start = a.start + timedelta(minutes=offset)
    b = replace(other, start=start, end=start + timedelta(minutes=30))
    kind = "NONCONCURRENT" if mode == "NO_OVERLAP" else "CONCURRENT"
    pred, succ = a.phase.id, b.phase.id
    edge = Edge(
        digest_id("EDG", (pred, succ, kind, 0, "SOURCE_PNET")),
        pred,
        succ,
        kind,
        0,
        True,
        "TEMPLATE",
        "SOURCE_PNET",
        None,
        None,
        mode,
        None,
        (),
    )
    changed = replace(inp, incoming={**inp.incoming, succ: (edge,)})
    codes = _codes(changed, _change(candidate, assignments=(a, b)))
    assert ("CONCURRENCY_VIOLATION" not in codes) == valid


@pytest.mark.parametrize("kind", ["FS", "SS", "FF", "SF"])
def test_typed_lag_allows_equality_only_from_correct_endpoint(inp, candidate, kind):
    from focus.contracts.runs import Edge
    from focus.validation.input import _order

    (a,) = candidate.assignments
    b = _assignment(inp, _phase(inp, "-B1"))
    first = a.end if kind[0] == "F" else a.start
    second = b.end if kind[1] == "F" else b.start
    for offset in (0, 1):
        lag = to_minute(second) - to_minute(first) + offset
        pred, succ = a.phase.id, b.phase.id
        edge = Edge(
            digest_id("EDG", (pred, succ, kind, lag, "SOURCE_PNET")),
            pred,
            succ,
            kind,
            lag,
            True,
            "TEMPLATE",
            "SOURCE_PNET",
            None,
            None,
            None,
            None,
            (),
        )
        incoming, order = _order(inp.phases, (*inp.snapshot.sections["graph"].edges, edge))
        context = replace(inp, incoming=incoming, order=order)
        altered = _change(candidate, assignments=(a, b))
        codes = _codes(context, altered)
        assert ("PRECEDENCE_VIOLATION" in codes) == bool(offset)


def test_cycle_and_unknown_endpoint_fail_closed(inp, candidate):
    from focus.contracts.runs import Edge
    from focus.validation.input import _order

    (a,) = candidate.assignments
    b = _phase(inp, "-B1")

    def edge(pred, succ):
        return Edge(
            digest_id("EDG", (pred, succ, "FS", 0, "SOURCE_PNET")),
            pred,
            succ,
            "FS",
            0,
            True,
            "TEMPLATE",
            "SOURCE_PNET",
            None,
            None,
            None,
            None,
            (),
        )

    edges = (
        *inp.snapshot.sections["graph"].edges,
        edge(a.phase.id, b.id),
        edge(b.id, a.phase.id),
        edge(digest_id("PHS", ("foreign",)), a.phase.id),
    )
    incoming, order = _order(inp.phases, edges)
    context = replace(inp, incoming=incoming, order=order)
    assert {"PRECEDENCE_CYCLE", "UNKNOWN_ENDPOINT"} <= _codes(context, candidate)


def test_cert_expiry_checks_paid_segments_and_gap_as_one_interval(inp, candidate):
    (a,) = candidate.assignments
    key = a.crew[0].person.id, "A"
    original = inp.holdings[key][0]
    middle = a.start + timedelta(minutes=60)
    # Neither half is a continuous grant. Two rows cannot be stitched together.
    fragmented = replace(
        inp,
        holdings={
            **inp.holdings,
            key: (replace(original, valid_to=middle), replace(original, valid_from=middle)),
        },
    )
    assert {"NOT_QUALIFIED", "CERT_EVIDENCE_FORGED"} <= _codes(fragmented, candidate)
    exact = replace(inp, holdings={**inp.holdings, key: (replace(original, valid_to=a.end),)})
    assert _receipt(exact, candidate).valid
    revoked = replace(
        inp,
        holdings={
            **inp.holdings,
            key: (replace(original, revoked_windows=((middle, middle + timedelta(seconds=30)),)),),
        },
    )
    assert "NOT_QUALIFIED" in _codes(revoked, candidate)
