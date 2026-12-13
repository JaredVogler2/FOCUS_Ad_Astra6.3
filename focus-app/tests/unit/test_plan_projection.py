"""Stage 15. Check the sealed planning record against a pre-shift source cut."""

from dataclasses import fields, replace
from datetime import timedelta
from fractions import Fraction
from hashlib import sha256

import pytest

from focus.clock import FIXTURE_CLOCK, FixedClock
from focus.codec import (
    CodecError,
    Envelope,
    canonical_bytes,
    canonical_chunks,
    content_sha256,
    decode_canonical,
    rows_sha256,
)
from focus.config import load_settings
from focus.contracts.planning import CandidatePlan
from focus.data.acquisition import AcquireRequest, Dependencies, acquire_admit
from focus.data.fixture_store import FixtureStore
from focus.data.snapshot_builder import rebuild_from_run
from focus.data.snapshot_store import Snapshots
from focus.data.source_store import Sources
from focus.eligibility import qualification_sha
from focus.engine import projections
from focus.engine.inspection_duty import commit_inspection
from focus.engine.max.optimizer.greedy import Decoder, DecodeResult, DefendedTask, PhasePlacement
from focus.engine.max.optimizer.orchestrator import MaxOptimizer, MaxRun
from focus.engine.model import EngineContext
from focus.engine.projections import build_candidate, decision_digest, project_candidate
from focus.ids import digest_id
from focus.policy import load_policy_set
from focus.timebase import from_minute, to_minute
from focus.validation.plan import validate

S1 = "DEMO:2026-10-26:S1"


@pytest.fixture(scope="module")
def cuts(tmp_path_factory):
    cfg = load_settings({})
    clock = FixedClock(FIXTURE_CLOCK.now() - timedelta(minutes=20))
    store = FixtureStore(tmp_path_factory.mktemp("candidate-cut"))
    sources = Sources(store, clock=clock)
    deps = Dependencies(cfg, load_policy_set(cfg), sources, Snapshots(store))

    def pull(key):
        req = AcquireRequest("fixture", cfg.scope_key, clock.now(), key)
        result = acquire_admit(req, deps)
        assert result.head_moved, result.reject_code
        return rebuild_from_run(
            result.run_id, sources, deps.policy, req.code_ref, settings=cfg, policy_set=deps.policy_set
        )

    return pull("projection-first"), pull("projection-repeat")


def _decode(snapshot, purpose):
    ctx = EngineContext.from_snapshot(snapshot, purpose)
    decode = Decoder(ctx, lambda phase: (phase,)).run()
    evaluation = MaxOptimizer(ctx).evaluate(decode)
    status = {"proof": "HEURISTIC_NO_PROOF", "moves": 0, "stages": ({"name": "neutral_seed"},)}
    run = MaxRun(evaluation, evaluation, {}, algorithm_status=status)
    candidate = build_candidate(ctx, run, snapshot.cutoff)
    assert "decision_digest" not in status
    return ctx, evaluation, candidate


def _materialized_digest(*sections):
    return sha256(canonical_bytes(tuple(tuple(rows) for rows in sections))).hexdigest()


@pytest.mark.parametrize(
    "purpose,original_decision",
    [
        ("EXECUTABLE", "e17aa7751acdcf6168692d166bd52c8892ec6e078cdf5682f60e6c4d1de9706a"),
        ("FORECAST", "8184366f9fd73aac441b5bcf0dfb74f37576c2c12cc7d7b0921546630f8083e0"),
    ],
)
def test_streaming_matches_original_projection_and_rejects_late_edit(
    cuts, monkeypatch, purpose, original_decision
):
    ctx, evaluation, _ = _decode(cuts[0], purpose)
    nested = tuple(
        {"id": f"Δ-{i}", "sha": "untouched", "signature": Fraction(i, 13)} for i in range(800)
    )
    plan = project_candidate(ctx, evaluation, receipt={"evidence": nested})
    raw = canonical_bytes(plan)
    restored = decode_canonical(raw, CandidatePlan)
    for candidate in (plan, restored):
        payload = {
            f.name: getattr(candidate, f.name) for f in fields(candidate) if f.name not in {"id", "sha"}
        }
        old = canonical_bytes(payload)
        assert b"".join(canonical_chunks(payload)) == old
        assert candidate.sha == content_sha256(candidate) == sha256(old).hexdigest()
        assert candidate.id == "CND-" + candidate.sha
        assert content_sha256(Envelope("plan", 1, candidate), stream=True) == candidate.sha
        assert decision_digest(candidate) == candidate.receipt["decision_digest"] == original_decision
        with monkeypatch.context() as scoped:
            scoped.setattr(projections, "rows_sha256", _materialized_digest)
            assert decision_digest(candidate) == original_decision
    # A nested sha is evidence, not an excluded root field. Alter only the final row.
    start, marker, end = raw.rpartition(b'"sha":"untouched"')
    assert marker
    with pytest.raises(ValueError, match="CANDIDATE_HASH_MISMATCH"):
        decode_canonical(start + b'"sha":"changed"' + end, CandidatePlan)


def test_decision_row_stream_hashes_each_section_once_and_checks_its_tail():
    sections = ((), tuple(range(825)), (), ({"nested": tuple(range(425))},), ())
    assert rows_sha256(*map(iter, sections)) == _materialized_digest(*sections)
    with pytest.raises(CodecError, match="UNSUPPORTED_TYPE"):
        content_sha256(iter(sections), stream=True)
    with pytest.raises(CodecError, match="FLOAT_NOT_ALLOWED"):
        rows_sha256(iter(range(600)), iter((*range(300), 0.5)))


def test_frozen_candidate_round_trip_and_repeat(cuts):
    ctx, evaluation, plan = _decode(cuts[0], "EXECUTABLE")
    _, _, replay = _decode(cuts[1], "EXECUTABLE")
    assert plan.snapshot_id != replay.snapshot_id and plan.id != replay.id
    assert plan.assignments and plan.assignments[0].id != replay.assignments[0].id
    assert plan.assignments[0].pool.source_run_id != replay.assignments[0].pool.source_run_id
    assert plan.objective_key == evaluation.key.fields
    assert plan.receipt["policy_sha"] == ctx.policy.semantic_sha
    assert plan.receipt["source_run_id"] == ctx.snapshot.source_run_id
    assert plan.receipt["created_at"] == ctx.snapshot.cutoff
    assert not plan.global_optimality_proven
    payload = canonical_bytes(plan)
    restored = decode_canonical(payload, CandidatePlan)
    assert canonical_bytes(restored) == payload
    # A decoded object can be checked in memory. DETACHED needs the actual
    # envelope bytes and trusted bindings, covered by test_validation_artifact.
    with pytest.raises(ValueError, match="EXACT_ARTIFACT_OR_CURRENT_ACTION_REQUIRED"):
        validate(ctx.snapshot, ctx.policy, restored, kind="DETACHED")
    check = validate(ctx.snapshot, ctx.policy, restored, kind="FINAL")
    assert check.valid and not check.required_skips, check.violations
    digest = decision_digest(plan)
    assert len(bytes.fromhex(digest)) == 32
    assert (
        decision_digest(restored)
        == digest
        == plan.receipt["decision_digest"]
        == decision_digest(replay)
    )
    with pytest.raises(TypeError):
        plan.receipt["stages"][0]["name"] = "edited"
    with pytest.raises(TypeError):
        plan.dispositions[0]["reason"] = "edited"
    # Path projections use the same decisions without claiming to be the final candidate.
    path = project_candidate(ctx, evaluation, receipt={"validation": "PATH"})
    assert path.id != plan.id and decision_digest(path) == digest
    assert path.duties == plan.duties and path.assignments == plan.assignments


def test_census_retains_complete_blocked_and_unplaced(cuts):
    ctx, evaluation, plan = _decode(cuts[0], "EXECUTABLE")
    by_job = {d["job"]: d for d in plan.dispositions}
    assert len(plan.dispositions) == len(by_job) == len(ctx.jobs)
    assert by_job.keys() == ctx.jobs.keys()
    assert {r["line"] for r in plan.aircraft_outcomes} == set(ctx.snapshot.census.lines)
    done = ctx.snapshot.census.job_index[1301, "DEMO-1301-DONE1"]
    blocked = ctx.snapshot.census.job_index[1306, "DEMO-1306-TST6B"]
    assert by_job[done]["disposition"] == "VERIFIED_COMPLETE"
    assert by_job[done]["release_minute"] <= ctx.cutoff_minute
    assert by_job[blocked]["disposition"] == "BLOCKED"
    assert by_job[blocked]["reason"].startswith("REQUIREMENTS_UNKNOWN")
    assert by_job[blocked]["release_minute"] is None
    assert evaluation.completions[1306].state == "UNKNOWN"
    assert evaluation.costs[1306].penalty_cents is None
    assert sum(len(row["deferred"]) for row in by_job.values()) == len(evaluation.decode.deferred)
    assert all(a.phase.kind != "RELEASE" and not a.conditional_reasons for a in plan.assignments)
    assert {r["job"] for r in plan.dispositions if r["disposition"] == "SCHEDULED"}
    del evaluation.dispositions[blocked]
    with pytest.raises(ValueError, match="INCOMPLETE_JOB_INVENTORY"):
        project_candidate(ctx, evaluation, receipt={})


def test_forecast_preserves_virtual_crew_and_evidence(cuts):
    ctx, evaluation, plan = _decode(cuts[0], "FORECAST")
    support = {p.key for p in ctx.snapshot.sections["pools"].support.people}
    placed = [a for a in plan.assignments if any(role.person in support for role in a.crew)]
    assert placed and all(a.conditional_reasons for a in placed)
    assert all(
        row["reason"]
        for row in plan.dispositions
        if row["disposition"] not in ("SCHEDULED", "VERIFIED_COMPLETE")
    )
    for assignment in placed:
        job = assignment.phase.job.id
        assert evaluation.dispositions[job].disposition == "CONDITIONAL"
        for role in assignment.crew:
            member = ctx.snapshot.sections["pools"].book.member(assignment.pool.id, role.person.id)
            assert role.availability_id == member.availability_id
            assert member.forecast and not member.executable
    missing = next(iter(evaluation.costs))
    del evaluation.costs[missing]
    with pytest.raises(ValueError, match="INCOMPLETE_AIRCRAFT_INVENTORY"):
        project_candidate(ctx, evaluation, receipt={})


def test_split_phase_retained_wait_travel_overtime_and_carry_in(cuts):
    """Force rare ledger combinations without relying on an optimizer tie-break."""
    from focus.engine.projections import _activities

    snapshot = cuts[0]
    ctx = EngineContext.from_snapshot(snapshot)
    shift = ctx.shifts[S1]
    phases = {p.id: p for p in ctx.phases.values()}
    ids = snapshot.census.job_index
    start_node = snapshot.sections["phase_index"].start_node
    a1 = phases[start_node(ids[1301, "DEMO-1301-A1"])]
    b1 = phases[start_node(ids[1302, "DEMO-1302-B1"])]
    work = phases[start_node(ids[1303, "DEMO-1303-ROOT3"])]
    qa = next(
        p
        for p in phases.values()
        if p.job == work.job and p.kind == "IP_QA" and p.hold_after_work_minutes == 40
    )
    qa = replace(qa, retained_crew_from=work.id)
    phases[qa.id] = qa
    ctx.phases = phases

    def seats(*ids):
        return tuple(snapshot.sections["workforce"].by_native["fixture-demo", "DEMO-" + i] for i in ids)

    mechanics = seats("A1-01", "A1-02")
    # Authorize 30 OT minutes for exactly this crew. The separate last interval
    # starts after the protected post-shift window.
    windows = dict(ctx.windows)
    for pid in mechanics:
        windows[pid, S1] = replace(windows[pid, S1], ot=((shift.end, shift.end + 30),), ot_cap=30)
    ctx.windows = windows
    ledger = ctx.new_ledger()
    ledger.add_locked(
        "carry", mechanics[0], shift.start - 20, shift.start + 10, "WORK", 1301, "PRIOR", None
    )
    placed = {}

    def place(phase, start, crew):
        aid = digest_id("ASG", (snapshot.id, phase.id, 1))
        end, spans = shift.advance(start, phase.elapsed_minutes, ot_allowed=30)
        pool = ctx.pool_for(phase.role_demands[0].team, shift)
        booking = ledger.plan(aid, crew, phase.line, S1, pool.id, spans)
        if phase.kind == "IP_QA":
            commit_inspection(
                ledger, phase, booking, shift, {k: v.assignment_id for k, v in placed.items()}
            )
        else:
            ledger.commit(booking)
        placed[phase.id] = PhasePlacement(
            phase_id=phase.id,
            job=phase.job,
            line=phase.line,
            kind=phase.kind,
            start=start,
            end=end,
            segments=spans,
            crew=crew,
            pool_id=pool.id,
            shift_id=S1,
            assignment_id=aid,
            conditional=False,
            committed=phase is a1,
            commitment_outcome="KEPT" if phase is a1 else None,
            notes=(),
        )

    place(a1, shift.regular_windows[0][1] - 60, mechanics)
    place(b1, shift.regular_windows[2][1] - 90, mechanics)
    place(work, shift.regular_windows[0][0], seats("B1-01", "B1-02"))
    place(qa, placed[work.id].end + 10, seats("Q1-01"))
    assignments, duties, kept = _activities(ctx, DecodeResult(ledger, placements=placed))
    spans = [a for a in assignments if a.phase == a1.key]
    assert [a.segment for a in spans] == [1, 2]
    assert [a.id for a in spans] == [digest_id("ASG", (snapshot.id, a1.id, n)) for n in (1, 2)]
    assert kept == {a.id: "KEPT" for a in spans}
    assert spans[0].crew == spans[1].crew
    member = spans[0].crew[0]
    bundle = a1.role_demands[0].bundle
    authority = snapshot.sections["qualifications"].requirements[a1.job].bundle_id
    start = to_minute(spans[0].start)
    end = to_minute(spans[-1].end)
    assert end - start == 140
    args = member.person.id, bundle, start, end
    assert member.qualification_sha == qualification_sha(
        member.person.id,
        authority,
        start,
        end,
        ctx.eligibility.evidence(*args),
        ctx.eligibility.check_bundle(*args).code,
    )
    (qa_assignment,) = [a for a in assignments if a.phase == qa.key]
    assert qa_assignment.release_ids == (work.id,)
    assert qa_assignment.crew[0].role == "INSPECTOR"
    assert qa_assignment.duration_estimate_id is None
    for assignment in assignments:
        rows = [d for d in duties if d.assignment_id == assignment.id and d.kind == "WORK"]
        assert {r.person for r in rows} == {c.person for c in assignment.crew}
        assert all((r.start, r.end) == (assignment.start, assignment.end) for r in rows)
    waits = [d for d in duties if d.kind == "WAIT"]
    assert len(waits) == 2 and all(d.assignment_id == qa_assignment.id for d in waits)
    assert all(d.regular_minutes == 30 and d.end == qa_assignment.end for d in waits)
    transfers = [d for d in duties if d.kind == "TRAVEL"]
    assert len(transfers) == 2 and all(d.assignment_id is None for d in transfers)
    assert all((d.from_line, d.to_line, d.regular_minutes) == (1301, 1302, 15) for d in transfers)
    (carry,) = [d for d in duties if d.kind == "CARRY_IN"]
    assert carry.assignment_id is None and carry.start == from_minute(shift.start - 20)
    assert carry.ot_minutes == carry.regular_minutes == 0
    assert sum(d.ot_minutes for d in duties) == 60
    assert all(d.start == from_minute(shift.end) for d in duties if d.ot_minutes)


def test_deferred_and_blocked_inventory_uses_first_cause_and_keeps_raw_details(cuts):
    def deferred(snapshot, cause):
        ctx = EngineContext.from_snapshot(snapshot)
        # Terminal failures may mention the exact ledger assignment key. The
        # audit must retain it, but a new capture alone is not a new decision.
        reason = f"{cause}: D:68:{digest_id('ASG', snapshot.id)}:trial"
        decode = DecodeResult(
            satisfied={
                ctx.job_phases[j][0].id: ctx.anchor_minute(j) for j in snapshot.census.verified_complete
            },
            deferred={
                p.id: reason if p.kind == "WORK" else "PREDECESSOR_UNPLACED" for p in ctx.open_phases
            },
            ledger=ctx.new_ledger(),
        )
        evaluation = MaxOptimizer(ctx).evaluate(decode)
        plan = project_candidate(ctx, evaluation, receipt={})
        rows = {row["job"]: row for row in plan.dispositions}
        job = snapshot.census.job_index[1301, "DEMO-1301-A1"]
        assert rows[job]["disposition"] == "DEFERRED"
        assert rows[job]["reason"] == reason
        assert rows[job]["deferred"] == (
            (ctx.job_phases[job][0].id, reason),
            (ctx.job_phases[job][1].id, "PREDECESSOR_UNPLACED"),
        )
        blocked = snapshot.census.job_index[1305, "DEMO-1305-CHILD5"]
        assert rows[blocked]["disposition"] == "BLOCKED"
        assert rows[blocked]["reason"].startswith("PART_NOT_RECEIVED:")
        return plan

    first = deferred(cuts[0], "TRAVEL_INFEASIBLE")
    replay = deferred(cuts[1], "TRAVEL_INFEASIBLE")
    changed = deferred(cuts[0], "ACTIVATION_CAP")
    assert first.dispositions != replay.dispositions
    assert decision_digest(first) == decision_digest(replay)
    assert decision_digest(first) != decision_digest(changed)


def test_commitment_decisions_survive_reload_and_change_with_outcome(cuts, monkeypatch):
    def defended(snapshot, outcome):
        ctx, evaluation, _ = _decode(snapshot, "EXECUTABLE")
        job = snapshot.census.job_index[1301, "DEMO-1301-A1"]
        phase = ctx.job_phases[job][0]
        slot = evaluation.decode.placements[phase.id]
        incumbent = digest_id("ASG", (snapshot.id, "previous", slot.phase_id))
        crew = slot.crew
        if outcome == "CREW_CHANGED":
            # Incumbent member now belongs to a different shift.
            other = snapshot.sections["workforce"].by_native["fixture-demo", "DEMO-A2-01"]
            assert other not in ctx.pool_members(slot.pool_id)
            crew = (other, *crew[1:])
        task = DefendedTask(phase.id, incumbent, slot.shift_id, slot.start, crew, 0)
        decode = Decoder(ctx, lambda pid: (pid,), defended={phase.id: task}).run()
        best = MaxOptimizer(ctx).evaluate(decode)
        run = MaxRun(evaluation, best, {}, mode="REPAIR")
        prior = digest_id("PLN", (snapshot.id, "previous"))
        candidate = build_candidate(ctx, run, snapshot.cutoff, prior)
        assert candidate.mode == "REPAIR" and candidate.receipt["incumbent_id"] == prior
        assert candidate.receipt["assignment_commitments"][slot.assignment_id] == outcome
        assert candidate.commitment_results[0].incumbent_assignment_id == incumbent
        restored = decode_canonical(canonical_bytes(candidate), CandidatePlan)
        assert restored.commitment_results[0]["outcome"] == outcome
        assert decision_digest(candidate) == decision_digest(restored)
        with monkeypatch.context() as scoped:
            scoped.setattr(projections, "rows_sha256", _materialized_digest)
            assert decision_digest(restored) == candidate.receipt["decision_digest"]
        return candidate

    first = defended(cuts[0], "CREW_CHANGED")
    replay = defended(cuts[1], "CREW_CHANGED")
    changed = defended(cuts[0], "KEPT")
    assert first.commitment_results != replay.commitment_results
    assert decision_digest(first) == decision_digest(replay)
    assert decision_digest(first) != decision_digest(changed)
