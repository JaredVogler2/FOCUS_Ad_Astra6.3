"""G25 and P16-01. Reseal every edit so transport checks cannot stand in for proof."""

from dataclasses import replace
from datetime import timedelta
from importlib import import_module

import pytest

from focus.codec import canonical_bytes, decode_canonical
from focus.contracts.planning import CandidatePlan
from focus.engine.commitments import (
    IncumbentLookup,
    defense_for,
    incumbent_assignment,
    incumbent_from_candidate,
    production_positions,
)
from focus.engine.max.optimizer.orchestrator import plan, solve
from focus.engine.model import EngineContext
from focus.ids import digest_id
from focus.validation.input import ValidationInput
from focus.validation.plan import validate
from tests.integration.test_incumbent_defense import fleet
from tests.unit.test_commitments import DAY, _plan, _progress_cut, _row
from tests.unit.test_validation_core import _change

__all__ = ["fleet"]

CHECK = "E_COMMITMENT"


@pytest.fixture(scope="module")
def previous(tmp_path_factory):
    scenario = import_module("evidence.17.previous_shift")
    pair = scenario.trial(tmp_path_factory.mktemp("previous"), purpose="FORECAST")
    snap = pair.cut
    ctx = EngineContext.from_snapshot(snap, pair.prior.purpose)
    candidate, check, decision = plan(ctx, pair.services, requested_mode="repair")
    assert decision.ran == "REPAIR"
    assert check.valid and not check.required_skips, check.violations
    assert check.check_counts[CHECK] == len(pair.prior.assignments)
    assert any(any(name.startswith("VIRTUAL-") for name in row.crew) for row in pair.prior.assignments)
    assert {"KEPT", "OUT_OF_HORIZON", "MERGED"} <= {row.outcome for row in candidate.commitment_results}
    return ValidationInput.build(snap, snap.policy, candidate.purpose), candidate, pair.prior


def _validate(inp, candidate, incumbent, **options):
    return validate(inp.snapshot, inp.policy, candidate, inp=inp, incumbent=incumbent, **options)


def _failure(inp, candidate, prior, code="COMMITMENT_MISREPORTED"):
    check = _validate(inp, candidate, prior)
    assert not check.valid and not check.required_skips
    assert (CHECK, code) in {(v.check, v.code) for v in check.violations}, check.violations


def _edit(candidate, row, **changes):
    return _change(
        candidate,
        commitment_results=tuple(
            replace(item, **changes) if item is row else item for item in candidate.commitment_results
        ),
    )


def test_accepted_plan_proof_survives_canonical_reload_and_reordered_inputs(previous):
    inp, candidate, prior = previous
    restored = decode_canonical(canonical_bytes(candidate), CandidatePlan)
    check = _validate(inp, restored, prior)
    assert check.valid and check.coverage[CHECK].required
    assert check == _validate(inp, candidate, prior)
    # Earliest instant, rather than accepted artifact order, selects the defended piece.
    flipped = replace(prior, assignments=prior.assignments[::-1], positions=prior.positions[::-1])
    assert check == _validate(inp, candidate, flipped)
    # Text-only changes to a policy revision stay compatible (Q03-13).
    text = replace(prior, policy_id=digest_id("POL", "edited wording"))
    assert check == _validate(inp, candidate, text)


def test_zero_violations_with_a_skipped_required_check_is_invalid(previous):
    inp, candidate, prior = previous
    for version in (
        candidate,
        _change(
            candidate,
            commitment_results=(),
            receipt={
                **candidate.receipt,
                "incumbent_id": None,
                "incumbent": {"status": "NO_INCUMBENT"},
                "assignment_commitments": {},
                "commitment_outcomes": {},
            },
        ),
    ):
        check = _validate(inp, version, None)
        assert not check.valid and check.required_skips == 1
        assert check.coverage[CHECK].status == "SKIPPED"
        if version is candidate:
            assert not check.violations
        else:
            # Even with all references stripped, the prior is still pinned.
            # The independent credit check detects the now-unearned objective.
            assert ("E_ECONOMICS", "ECONOMICS_MISMATCH") in {
                (v.check, v.code) for v in check.violations
            }
    path = _validate(inp, candidate, None, kind="PATH")
    assert path.valid and CHECK not in path.coverage
    _failure(inp, candidate, replace(prior, id=digest_id("PLN", "another head")), "INCUMBENT_MISMATCH")


def test_externally_proven_incompatible_head_is_not_a_missing_check(previous):
    inp, _, prior = previous
    ctx = EngineContext.from_snapshot(inp.snapshot, inp.purpose)
    lookup = IncumbentLookup(None, "INCOMPATIBLE_POLICY", "Policy values differ.", prior.id)
    rejected = replace(
        defense_for(ctx, None, status=lookup.status, detail=lookup.detail), head_id=prior.id
    )
    _, candidate, check = solve(ctx, defense=rejected, max_moves=0, solver_enabled=False)
    assert check.valid and check.coverage[CHECK].status == "VACUOUS"
    assert _validate(inp, candidate, lookup) == check
    missing = _validate(inp, candidate, None)
    assert not missing.valid and missing.coverage[CHECK].status == "SKIPPED"
    _failure(inp, candidate, prior, "INCUMBENT_MISMATCH")
    _failure(inp, candidate, replace(lookup, status="INCOMPATIBLE_SOURCE"), "INCUMBENT_MISMATCH")


def test_one_result_per_real_accepted_assignment(previous):
    inp, candidate, prior = previous
    rows = candidate.commitment_results
    _failure(inp, _change(candidate, commitment_results=rows[:-1]), prior, "COMMITMENT_RESULT_MISSING")
    _failure(
        inp,
        _change(candidate, commitment_results=rows + rows[:1]),
        prior,
        "COMMITMENT_RESULT_DUPLICATE",
    )
    other = replace(rows[0], incumbent_assignment_id=digest_id("ASG", "unrelated"))
    _failure(
        inp,
        _change(candidate, commitment_results=rows + (other,)),
        prior,
        "COMMITMENT_WITHOUT_INCUMBENT",
    )
    _failure(
        inp, _edit(candidate, rows[0], outcome="PENDING_MOVE"), prior, "COMMITMENT_OUTCOME_UNKNOWN"
    )


def test_assignment_identity_and_all_split_flags_are_checked(previous):
    inp, candidate, prior = previous
    rows = candidate.commitment_results
    ids = {r.new_assignment_id for r in rows if r.outcome == "KEPT"}
    flags = candidate.receipt["assignment_commitments"]
    segment = next(a for a in candidate.assignments if a.segment > 1 and a.id in flags)
    first = next(a for a in candidate.assignments if a.phase == segment.phase and a.segment == 1)
    assert first.id in ids
    row = next(r for r in rows if r.new_assignment_id == first.id)
    for change in (
        {"new_assignment_id": segment.id},
        {"job": digest_id("JOB", "different")},
        {"phase": digest_id("PHS", "different")},
        {"attempt1": "NOT_TRIED"},
        {"outcome": "MERGED"},
    ):
        _failure(inp, _edit(candidate, row, **change), prior)
    _failure(
        inp,
        _change(
            candidate,
            receipt={**candidate.receipt, "assignment_commitments": {**flags, segment.id: "MOVED"}},
        ),
        prior,
    )
    _failure(
        inp, _edit(candidate, row, day_offset=row.day_offset + 1), prior, "COMMITMENT_OFFSET_MISMATCH"
    )
    foreign = replace(segment, shift_id="DEMO:2000-01-02:S1")
    _failure(
        inp,
        _change(
            candidate, assignments=tuple(foreign if a is segment else a for a in candidate.assignments)
        ),
        prior,
    )


def test_crew_and_clock_rebuilt_from_prior_even_if_all_receipt_maps_agree(previous):
    inp, candidate, prior = previous
    kept = next(r for r in candidate.commitment_results if r.outcome == "KEPT")
    entry = next(a for a in prior.assignments if a.assignment_id == kept.incumbent_assignment_id)
    for version in (
        replace(entry, crew=("changed", *entry.crew[1:])),
        replace(entry, start_utc_minute=entry.start_utc_minute + 1),
    ):
        altered = replace(
            prior, assignments=tuple(version if a is entry else a for a in prior.assignments)
        )
        _failure(inp, candidate, altered)


def test_past_and_midnight_pieces_use_local_start_date_and_performed_minutes(tmp_path):
    old = _progress_cut(tmp_path / "previous", 0)
    current = _progress_cut(tmp_path / "current", 160)
    _, accepted, check = solve(old, max_moves=0, solver_enabled=False)
    assert check.valid
    prior = tuple(incumbent_assignment(old, a) for a in accepted.assignments)
    positions = production_positions(old)
    minutes = tuple(positions[a.phase.id] for a in accepted.assignments)
    past = _row(901, day=DAY - timedelta(days=1), shift=3, wall="23:15")
    midnight = _row(902, day=past.day, shift=3, wall="00:15")
    before = _plan(old, prior + (past, midnight), minutes + (None, None))
    _, candidate, check = solve(
        current, defense=defense_for(current, before), max_moves=0, solver_enabled=False
    )
    assert check.valid, check.violations
    outcomes = {r.incumbent_assignment_id: r for r in candidate.commitment_results}
    assert past.assignment_id not in outcomes
    assert outcomes[midnight.assignment_id].day_offset == 0
    assert check.coverage[CHECK].items == len(before.assignments) - 1
    inp = ValidationInput.build(current.snapshot, current.policy, current.purpose)
    for outcome in ("PERFORMED", "MERGED", "UNSAFE"):
        row = next(r for r in outcomes.values() if r.outcome == outcome)
        _failure(inp, _edit(candidate, row, outcome="COMPLETED"), before)
    extra = replace(outcomes[midnight.assignment_id], incumbent_assignment_id=past.assignment_id)
    _failure(
        inp,
        _change(candidate, commitment_results=candidate.commitment_results + (extra,)),
        before,
        "COMMITMENT_WITHOUT_INCUMBENT",
    )


def test_e_commitment_rederives_outcomes(fleet):
    ctx = EngineContext.from_snapshot(fleet)
    rows = []
    for line, wall, crew in (
        (1301, "06:15", (1, 2)),
        (1302, "06:15", (1, 2)),
        (1303, "07:00", (1, 4)),
        (1304, "05:50", (1, 2)),
        (1305, "06:15", (1, 2, 4)),
    ):
        row = _row(line, wall=wall, soi=f"FX-{line}-J01", line=line)
        rows.append(replace(row, crew=tuple(f"FX-A1-{n:03}" for n in crew)))
    prior = _plan(ctx, rows)
    _, candidate, check = solve(ctx, defense=defense_for(ctx, prior), max_moves=0, solver_enabled=False)
    assert check.valid, check.violations
    outcomes = {r.outcome: r for r in candidate.commitment_results}
    assert set(outcomes) == {"KEPT", "CREW_CHANGED", "MOVED", "UNSAFE", "DEFERRED"}
    inp = ValidationInput.build(fleet, ctx.policy, ctx.purpose)
    _failure(
        inp,
        _change(
            candidate,
            commitment_results=tuple(
                r for r in candidate.commitment_results if r.outcome != "CREW_CHANGED"
            ),
        ),
        prior,
        "COMMITMENT_RESULT_MISSING",
    )
    for expected, forged in (
        ("MOVED", "KEPT"),
        ("UNSAFE", "DEFERRED"),
        ("DEFERRED", "UNSAFE"),
        ("CREW_CHANGED", "KEPT"),
        ("KEPT", "CREW_CHANGED"),
    ):
        _failure(inp, _edit(candidate, outcomes[expected], outcome=forged), prior)
    _failure(inp, _edit(candidate, outcomes["MOVED"], reason="MOVED: +1 minutes"), prior)
    # Even a correctly formed row has no authority without an incumbent.
    _, fresh, check = solve(ctx, max_moves=0, solver_enabled=False)
    assert check.valid and check.coverage[CHECK].status == "VACUOUS"
    _failure(
        inp,
        _change(fresh, commitment_results=(outcomes["KEPT"],)),
        None,
        "COMMITMENT_WITHOUT_INCUMBENT",
    )


def test_inflated_exact_crew_objective_cannot_use_a_consistent_copy(previous):
    inp, candidate, prior = previous
    objective = tuple((k, v - 1 if k == "commitments_exact" else v) for k, v in candidate.objective_key)
    report = {**candidate.receipt["baseline_comparison"], "final_key": objective}
    _failure(
        inp,
        _change(
            candidate,
            objective_key=objective,
            receipt={
                **candidate.receipt,
                "baseline_comparison": report,
            },
        ),
        prior,
    )


def test_past_only_head_is_vacuous_and_missing_accepted_artifact_is_not(fleet):
    ctx = EngineContext.from_snapshot(fleet)
    old = _plan(ctx, (_row(1, day=DAY - timedelta(days=1)),))
    _, candidate, check = solve(ctx, defense=defense_for(ctx, old), max_moves=0, solver_enabled=False)
    assert check.valid and check.coverage[CHECK].status == "VACUOUS"
    inp = ValidationInput.build(fleet, ctx.policy, ctx.purpose)
    unavailable = IncumbentLookup(None, "ARTIFACT_MISSING", "No verified bytes", old.id)
    receipt = _validate(inp, candidate, unavailable)
    assert not receipt.valid and receipt.coverage[CHECK].status == "SKIPPED"
    # No pin at admission. A claim that a later head was incompatible still needs
    # independent evidence, even if its identifier is removed from the candidate.
    _, fresh, check = solve(ctx, max_moves=0, solver_enabled=False)
    assert check.valid
    forged = _change(fresh, receipt={**fresh.receipt, "incumbent": {"status": "INCOMPATIBLE_POLICY"}})
    receipt = _validate(inp, forged, None)
    assert not receipt.valid and receipt.coverage[CHECK].status == "SKIPPED"


@pytest.mark.parametrize("kind", ["DETACHED", "READBACK"])
def test_artifact_cannot_supply_its_own_prior(previous, kind):
    from focus.validation.bindings import ArtifactBindings, artifact_bytes
    from focus.validation.publication import publication_capability, validate_artifact

    inp, candidate, prior = previous
    ctx = EngineContext.from_snapshot(inp.snapshot, candidate.purpose)
    draft = incumbent_from_candidate(ctx, candidate)
    raw = artifact_bytes(inp.snapshot, inp.policy, candidate, incumbent=draft)
    expected = ArtifactBindings.from_plan(
        inp.snapshot,
        inp.policy,
        candidate,
        raw_bytes=raw,
        incumbent=draft,
        stage_id=digest_id("STG", "accepted") if kind == "READBACK" else None,
    )
    options = {
        "kind": kind,
        "expected": expected,
        "snapshot": inp.snapshot,
        "policy": inp.policy,
        "inp": inp,
    }
    missing = validate_artifact(raw, **options)
    assert not missing.violations and missing.required_skips == 1
    assert missing.coverage[CHECK].status == "SKIPPED"
    assert "REQUIRED_SKIPS" in publication_capability(candidate, missing, kind=kind, expected=expected)
    clean = validate_artifact(raw, incumbent=prior, **options)
    assert clean.valid and clean.check_counts[CHECK] == len(prior.assignments)
    changed = replace(prior, id=digest_id("PLN", "replaced"))
    stale = validate_artifact(raw, incumbent=changed, **options)
    assert (CHECK, "INCUMBENT_MISMATCH") in {(v.check, v.code) for v in stale.violations}
    assert publication_capability(candidate, stale, kind=kind, expected=expected)
    # A valid prior is authority only for this cut. Replaying its old assignments
    # as the new plan would corrupt the next shift's commitment evidence.
    replay = artifact_bytes(inp.snapshot, inp.policy, candidate, incumbent=prior)
    options["expected"] = ArtifactBindings.from_plan(
        inp.snapshot,
        inp.policy,
        candidate,
        raw_bytes=replay,
        incumbent=prior,
        stage_id=expected.stage_id,
    )
    rejected = validate_artifact(replay, incumbent=prior, **options)
    assert [(v.check, v.code) for v in rejected.violations] == [("E_ARTIFACT", "INCUMBENT_MISMATCH")]
