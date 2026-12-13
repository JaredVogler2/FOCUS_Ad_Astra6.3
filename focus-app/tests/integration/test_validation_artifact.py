"""A48. Independently validate the bytes on either side of a real private fixture stage."""

from collections import defaultdict
from dataclasses import dataclass, replace
from fractions import Fraction
from hashlib import sha256
from zoneinfo import ZoneInfo

import pytest

from focus.calendar import build_shift
from focus.codec import canonical_bytes, content_sha256, strict_loads
from focus.config import load_settings
from focus.contracts.planning import EarningUnit, FrozenGoal
from focus.data.fixture_store import FixtureStore
from focus.data.runtime_store import RuntimeRepositories
from focus.data.sql import SqlError
from focus.engine.commitments import incumbent_from_candidate
from focus.engine.model import EngineContext
from focus.engine.schedule_cli import _launch
from focus.ids import digest_id
from focus.policy import load_policy_set
from focus.runtime import build_services
from focus.timebase import Interval, from_minute
from focus.validation.decode import decode_candidate
from focus.validation.plan import ARTIFACT_CHECKS, VALIDATOR_VERSION
from focus.validation.publication import (
    ArtifactBindings,
    artifact_bytes,
    publication_capability,
    validate_artifact,
    validate_final_artifact,
)
from focus.validation.stored import persist_receipt
from tests.integration.test_economics_admission import _capture


@dataclass
class Trial:
    repos: object
    snap: object
    candidate: object
    original: bytes
    readback: bytes
    bindings: ArtifactBindings
    stage: str
    final: object
    detached: object

    def inputs(self, kind):
        stage = self.stage if kind == "READBACK" else None
        return {
            "expected": replace(self.bindings, stage_id=stage),
            "snapshot": self.snap,
            "policy": self.snap.policy,
        }

    def raw(self, kind):
        return self.readback if kind == "READBACK" else self.original


@pytest.fixture(scope="module")
def trial(tmp_path_factory):
    store = FixtureStore(tmp_path_factory.mktemp("artifact"))
    snap, _, _ = _capture(store)
    repos = RuntimeRepositories(store)
    services = build_services(replace(load_settings({}), role="app"), repositories=repos)
    result = _launch(
        services,
        {
            "source_run": snap.source_run_id,
            "purpose": "EXECUTABLE",
            "budget_seconds": 30,
            "max_moves": 0,
            "solver_enabled": False,
        },
    )
    assert result["status"] == "ok"
    candidate = decode_candidate(repos.plans.read_candidate(snap.scope, result["candidate_id"]))
    original = artifact_bytes(snap, snap.policy, candidate)
    expected = ArtifactBindings.from_plan(snap, snap.policy, candidate)
    args = {"expected": expected, "snapshot": snap, "policy": snap.policy}
    final = validate_final_artifact(original, **args)
    assert final.valid and final.content_sha != result["validation"].content_sha
    persist_receipt(repos, final, candidate, at=snap.cutoff)
    params = (snap.scope, candidate.id, candidate.purpose, snap.policy.semantic_sha, "artifact-demo")
    with pytest.raises(SqlError, match="NO_VALID_DETACHED_VALIDATION_FOR_THESE_BYTES"):
        repos.plans.stage(*params, original, snap.cutoff)
    detached = validate_artifact(original, kind="DETACHED", **args)
    assert detached.valid
    persist_receipt(repos, detached, candidate, at=snap.cutoff)
    stage = repos.plans.stage(*params, original, snap.cutoff)
    readback = repos.plans.read_stage(snap.scope, stage)
    assert readback == original
    return Trial(repos, snap, candidate, original, readback, expected, stage, final, detached)


def test_exact_bound_validation_and_persisted_readback(trial):
    t = trial
    snap = t.snap
    doc = strict_loads(t.readback)
    assert (
        doc["manifest_sha"]
        == sha256(t.repos.sources.read_evidence(snap.source_run_id).manifest).hexdigest()
    )
    assert doc["source_sha"] == sha256(snap.payload.raw).hexdigest() == t.bindings.source_sha
    assert t.bindings == ArtifactBindings.from_plan(
        snap, snap.policy, t.candidate, raw_bytes=t.original
    )
    assert doc["obligation_dates"] == [
        snap.cutoff.astimezone(ZoneInfo(doc["timezone"])).date().isoformat()
    ]
    assert doc["hard_edges"] and len(doc["hard_edges"]) == sum(
        e.hard for e in snap.sections["graph"].edges
    )
    assert len(doc["cs_facts"]) == len(snap.sections["cs_facts"].cs_facts)
    args = t.inputs("READBACK")
    rb = validate_artifact(t.readback, kind="READBACK", **args)
    assert rb.stage_id == t.stage
    persist_receipt(t.repos, rb, t.candidate, stage_id=t.stage, at=snap.cutoff)
    assert t.repos.plans.validation(snap.scope, rb.id) == rb
    assert rb == validate_artifact(t.readback, kind="READBACK", **args)
    assert t.repos.heads(snap.scope).executable is None
    assert len({r.id for r in (t.final, t.detached, rb)}) == 3
    for record in (t.final, t.detached, rb):
        assert record.valid and not record.violations and not record.required_skips
        assert record.content_sha == t.bindings.content_sha == sha256(t.original).hexdigest()
        assert record.check_counts == rb.check_counts
        assert set(record.coverage) == set(ARTIFACT_CHECKS)
        assert record.coverage["E_ARTIFACT"].status == "CHECKED"
        assert not publication_capability(
            t.candidate, record, kind=record.kind, expected=t.inputs(record.kind)["expected"]
        )


def test_retained_search_path_cannot_authorize_publication(trial):
    t = trial
    path = t.candidate.receipt["path_validations"][0]
    candidate = decode_candidate(t.repos.plans.read_candidate(t.snap.scope, path["candidate_id"]))
    valid_path = t.repos.plans.validation(t.snap.scope, path["validation_id"])
    assert valid_path.kind == "PATH" and valid_path.valid
    assert "PATH_NOT_PUBLISHABLE" in publication_capability(candidate, valid_path)
    raw = artifact_bytes(t.snap, t.snap.policy, candidate)
    args = {
        "snapshot": t.snap,
        "policy": t.snap.policy,
        "expected": ArtifactBindings.from_plan(t.snap, t.snap.policy, candidate, raw_bytes=raw),
    }
    for record in (
        validate_final_artifact(raw, **args),
        validate_artifact(raw, kind="DETACHED", **args),
    ):
        assert not record.valid
        assert ("E_ARTIFACT", "PATH_NOT_PUBLISHABLE") in {(v.check, v.code) for v in record.violations}


@pytest.fixture(scope="module")
def frozen(trial):
    t = trial
    snap = t.snap
    assignments = defaultdict(list)
    dates = strict_loads(t.original)["obligation_dates"]
    for a in t.candidate.assignments:
        if a.pool.shift_date.isoformat() in dates:
            assignments[a.pool.team, a.shift_id].append(a)
    plan_id = digest_id("PLN", ("test-goal", t.candidate.id))
    policy_id = load_policy_set(load_settings({})).grading.policy_id
    goals = []
    for (team, shift_id), rows in assignments.items():
        pool = rows[0].pool
        shift = build_shift(
            pool.shift_date, pool.shift_number, snap.sections["calendars"].shift_policy, snap.site
        )
        goal_id = digest_id("GOAL", (plan_id, team, shift_id))
        units = tuple(
            EarningUnit(
                digest_id("UNIT", (goal_id, a.phase.id, a.segment)),
                a.phase.job,
                a.phase,
                a.segment,
                Fraction(len(a.crew) * (a.end - a.start).seconds, 60),
                None,
                None,
                None,
                None,
                "MUST",
                "fixture",
                "tiers-1",
            )
            for a in rows
        )
        goals.append(
            FrozenGoal(
                goal_id,
                plan_id,
                team,
                shift_id,
                Interval(from_minute(shift.start), from_minute(shift.end)),
                None,
                units,
                sum(u.standard_person_minutes for u in units),
                content_sha256(tuple(u.id for u in units)),
                policy_id,
            )
        )
    return tuple(goals)


def test_declared_goal_cannot_replace_an_independently_frozen_tier(trial, frozen):
    t = trial
    snap = t.snap
    expected = ArtifactBindings.from_plan(snap, snap.policy, t.candidate, goals=frozen)
    params = {"snapshot": snap, "policy": snap.policy, "kind": "DETACHED", "expected": expected}
    good = artifact_bytes(snap, snap.policy, t.candidate, goals=frozen)
    assert validate_artifact(good, **params).valid
    first = frozen[0]
    wrong = replace(first, units=(replace(first.units[0], tier="FILL"), *first.units[1:]))
    bad = artifact_bytes(snap, snap.policy, t.candidate, goals=(wrong, *frozen[1:]))
    # The replacement includes an internally consistent goal digest and whole artifact SHA.
    params["expected"] = replace(expected, content_sha=sha256(bad).hexdigest())
    result = validate_artifact(bad, **params)
    assert {v.code for v in result.violations} == {"GOALS_MISMATCH", "GOAL_HASH_MISMATCH"}


def _self_bound(trial, kind, **rows):
    t = trial
    raw = artifact_bytes(t.snap, t.snap.policy, t.candidate, **rows)
    args = t.inputs(kind)
    args["expected"] = ArtifactBindings.from_plan(
        t.snap,
        t.snap.policy,
        t.candidate,
        raw_bytes=raw,
        stage_id=args["expected"].stage_id,
        **rows,
    )
    check = validate_artifact(raw, kind=kind, **args)
    assert check.content_sha == args["expected"].content_sha and not check.required_skips
    assert (
        bool(publication_capability(t.candidate, check, expected=args["expected"], kind=kind))
        != check.valid
    )
    return {(v.check, v.code) for v in check.violations}


@pytest.mark.parametrize("kind", ["DETACHED", "READBACK"])
@pytest.mark.parametrize(
    "rows",
    [
        {"goals": (None,)},
        {"goals": ({"unrelated": False},)},
        {"incumbent": {"bogus": True}},
    ],
)
def test_malformed_projections_rejected_even_with_matching_hashes(trial, kind, rows):
    failures = _self_bound(trial, kind, **rows)
    assert ("E_ARTIFACT", "ARTIFACT_UNDECODABLE") in failures
    assert ("E_ARTIFACT", "GOALS_MISMATCH" if "goals" in rows else "INCUMBENT_MISMATCH") in failures


def test_membership_and_standard_effort_come_from_candidate_and_cut(trial, frozen):
    first = frozen[0]
    unit = first.units[0]
    rows = strict_loads(canonical_bytes(frozen))
    rows[0]["units"][0]["extra"] = 1
    assert ("E_ARTIFACT", "ARTIFACT_UNDECODABLE") in _self_bound(trial, "DETACHED", goals=rows)
    for goals in (
        (first, *frozen),
        frozen[1:],
        (replace(first, membership_sha="0" * 64), *frozen[1:]),
        (
            replace(
                first,
                units=(
                    replace(unit, standard_person_minutes=unit.standard_person_minutes + 1),
                    *first.units[1:],
                ),
                b0=first.b0 + 1,
            ),
            *frozen[1:],
        ),
    ):
        assert _self_bound(trial, "DETACHED", goals=goals) == {("E_ARTIFACT", "GOALS_MISMATCH")}


def test_outgoing_assignments_are_exactly_this_cut(trial):
    ctx = EngineContext.from_snapshot(trial.snap, trial.candidate.purpose)
    draft = incumbent_from_candidate(ctx, trial.candidate)
    assert not _self_bound(trial, "DETACHED", incumbent=draft)
    first = draft.assignments[0]
    for changed in (
        replace(draft, id=digest_id("PLN", "old")),
        replace(draft, scope="other"),
        replace(draft, purpose="FORECAST"),
        replace(draft, namespace="BEMS"),
        replace(draft, policy_sha="0" * 64),
        replace(draft, positions=(draft.positions[0] + 1, *draft.positions[1:])),
        replace(draft, assignments=(replace(first, crew=("forged",)), *draft.assignments[1:])),
        replace(draft, assignments=draft.assignments[:-1], positions=draft.positions[:-1]),
    ):
        assert _self_bound(trial, "DETACHED", incumbent=changed) == {
            ("E_ARTIFACT", "INCUMBENT_MISMATCH")
        }
    row = strict_loads(canonical_bytes(draft))
    row["assignments"][0]["extra"] = False
    assert ("E_ARTIFACT", "ARTIFACT_UNDECODABLE") in _self_bound(trial, "DETACHED", incumbent=row)


@pytest.mark.parametrize("field", ["cs_facts", "hard_edges", "rework_links"])
def test_nested_lineage_rejects_unknown_fields(trial, field):
    doc = strict_loads(trial.original)
    doc[field][0]["unrecognized"] = False
    result = validate_artifact(canonical_bytes(doc), kind="DETACHED", **trial.inputs("DETACHED"))
    assert ("E_ARTIFACT", "ARTIFACT_UNDECODABLE") in {(v.check, v.code) for v in result.violations}


def _crew(doc):
    plan = doc["plan"]
    person = plan["assignments"][0]["crew"][0]["person"]
    person["native_id"] = "SYNTHETIC-MUTATION"
    # Make a self-consistent new CND. Merely trusting its digest would miss this.
    payload = {k: v for k, v in plan.items() if k not in ("id", "sha")}
    plan["sha"] = content_sha256(payload)
    plan["id"] = "CND-" + plan["sha"]


def _root(doc):
    edge = next(e for e in doc["hard_edges"] if e["rule"] == "REWORK_INJECTED")
    edge["pred"] = digest_id("PHS", "changed root")


_A48 = (
    ("crew", _crew, "CREW_MISMATCH"),
    ("root", _root, "GRAPH_LINEAGE_MISMATCH"),
    ("timezone", lambda d: d.update(timezone="UTC"), "TIMEZONE_MISMATCH"),
    (
        "station_load",
        lambda d: d["cs_facts"][0].update(station=750, load_id=123),
        "CS_LINEAGE_MISMATCH",
    ),
    ("offset", lambda d: d["cs_facts"][0].update(load_offset=-3), "CS_LINEAGE_MISMATCH"),
    ("source_hash", lambda d: d.update(source_sha="0" * 64), "SOURCE_HASH_MISMATCH"),
)


@pytest.mark.parametrize("kind", ["DETACHED", "READBACK"])
@pytest.mark.parametrize("case,mutate,code", _A48, ids=[r[0] for r in _A48])
def test_a48_artifact_tampering_is_never_approved(trial, kind, case, mutate, code, capsys):
    t = trial
    doc = strict_loads(t.raw(kind))
    mutate(doc)
    damaged = canonical_bytes(doc)
    result = validate_artifact(damaged, kind=kind, **t.inputs(kind))
    assert result.candidate_id == t.candidate.id and result.plan_sha == t.candidate.sha
    assert not result.valid and result.content_sha == sha256(damaged).hexdigest()
    assert not result.required_skips and set(result.coverage) == set(ARTIFACT_CHECKS)
    failures = {(v.check, v.code) for v in result.violations}
    assert {("E_ARTIFACT", code), ("E_ARTIFACT", "ARTIFACT_HASH_MISMATCH")} <= failures
    if case == "crew":
        assert ("E_ARTIFACT", "CANDIDATE_MISMATCH") in failures and any(k == "V5" for k, _ in failures)
    assert publication_capability(t.candidate, result)
    assert "ARTIFACT_HASH_MISMATCH" in publication_capability(
        t.candidate, t.detached, expected=replace(t.bindings, content_sha=result.content_sha)
    )
    assert t.repos.heads(t.snap.scope).executable is None
    if kind == "DETACHED":
        persist_receipt(t.repos, result, t.candidate, at=t.snap.cutoff)
    with capsys.disabled():
        print("A48", case, kind, sorted(failures), "required_skips", result.required_skips)


@pytest.mark.parametrize(
    "change,code",
    [
        ({"scope": "other"}, "SCOPE_MISMATCH"),
        ({"purpose": "FORECAST"}, "PURPOSE_MISMATCH"),
        ({"capability": {"namespace": "FIXTURE", "executable": 1}}, "CAPABILITY_MISMATCH"),
        ({"source_run_id": digest_id("RUN", "foreign")}, "SOURCE_RUN_MISMATCH"),
        ({"manifest_sha": "a" * 64}, "MANIFEST_MISMATCH"),
        ({"policy_sha": "a" * 64}, "POLICY_MISMATCH"),
        ({"obligation_dates": []}, "OBLIGATION_DATES_MISMATCH"),
        ({"goals": [{"tier": "FILL"}]}, "GOALS_MISMATCH"),
        ({"goal_hashes": ["a" * 64]}, "GOAL_HASH_MISMATCH"),
        ({"rework_links": []}, "GRAPH_LINEAGE_MISMATCH"),
        ({"incumbent": {}}, "INCUMBENT_MISMATCH"),
        ({"artifact_type": "other"}, "ARTIFACT_TYPE"),
    ],
)
def test_source_reconstruction_even_if_serializer_hashed_the_wrong_metadata(trial, change, code):
    t = trial
    raw = canonical_bytes({**strict_loads(t.original), **change})
    expected = ArtifactBindings.from_plan(t.snap, t.snap.policy, t.candidate, raw_bytes=raw)
    result = validate_artifact(
        raw, kind="DETACHED", snapshot=t.snap, policy=t.snap.policy, expected=expected
    )
    assert not result.valid and not result.required_skips
    assert ("E_ARTIFACT", code) in {(v.check, v.code) for v in result.violations}


@pytest.mark.parametrize(
    "mutate,code",
    [
        (lambda b: b"[" + b + b"]", "ARTIFACT_TYPE"),
        (lambda b: b'{"scope":"dup",' + b[1:], "ARTIFACT_UNDECODABLE"),
        (lambda b: b'{"unexpected":null,' + b[1:], "ARTIFACT_UNDECODABLE"),
        (lambda b: b.replace(b'"goals":[]', b'"goals":[NaN]'), "ARTIFACT_UNDECODABLE"),
        (lambda b: b + b"\n", "NON_CANONICAL"),
        (lambda b: b[:-1], "ARTIFACT_UNDECODABLE"),
    ],
)
def test_malformed_bytes_never_borrow_clean_receipt(trial, mutate, code):
    raw = mutate(trial.readback)
    result = validate_artifact(raw, kind="READBACK", **trial.inputs("READBACK"))
    assert result.content_sha == sha256(raw).hexdigest() and result.stage_id == trial.stage
    assert result.candidate_id == trial.candidate.id
    assert not result.valid and result.required_skips
    assert [(v.check, v.code) for v in result.violations] == [("E_ARTIFACT", code)]
    assert "REQUIRED_SKIPS" in publication_capability(trial.candidate, result)


def test_stage_binding_and_kind_are_mandatory(trial):
    args = trial.inputs("DETACHED")
    with pytest.raises(ValueError, match="MISSING_READBACK_STAGE"):
        validate_artifact(trial.original, kind="READBACK", **args)
    with pytest.raises(ValueError, match="ARTIFACT_KIND_REQUIRED"):
        validate_artifact(trial.original, kind="FINAL", **args)
    with pytest.raises(ValueError, match="UNEXPECTED_STAGE_ID"):
        validate_artifact(trial.readback, kind="DETACHED", **trial.inputs("READBACK"))
    with pytest.raises(ValueError, match="MANIFEST_MISMATCH"):
        ArtifactBindings.from_plan(
            replace(trial.snap, source_manifest_sha=None), trial.snap.policy, trial.candidate
        )
    args = trial.inputs("READBACK")
    rb = validate_artifact(trial.readback, kind="READBACK", **args)
    other = replace(args["expected"], stage_id=digest_id("STG", "second stage"))
    replay = validate_artifact(
        trial.readback, kind="READBACK", expected=other, snapshot=trial.snap, policy=trial.snap.policy
    )
    assert rb.id != replay.id
    assert rb.id == digest_id(
        "VAL", (trial.candidate.id, "READBACK", rb.content_sha, VALIDATOR_VERSION, trial.stage)
    )
    assert "RECEIPT_STAGE_MISMATCH" in publication_capability(trial.candidate, rb, expected=other)
    assert "MISSING_RECEIPT" in publication_capability(trial.candidate, None)
    assert "RECEIPT_KIND_MISMATCH" in publication_capability(trial.candidate, rb, kind="FINAL")
    assert "FOREIGN_RECEIPT" in publication_capability(trial.candidate, replace(rb, plan_sha="a" * 64))
    assert "RECEIPT_ID_MISMATCH" in publication_capability(
        trial.candidate, replace(rb, content_sha="a" * 64)
    )
