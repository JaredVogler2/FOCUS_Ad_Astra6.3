"""Stage 18 corpus. Stored checks and artifact rechecks never substitute a cached verdict."""

from dataclasses import fields, replace
from fractions import Fraction
from hashlib import sha256
from importlib import import_module
from pathlib import Path
from tempfile import TemporaryDirectory
from types import SimpleNamespace

import pytest

from focus.codec import canonical_bytes, strict_loads
from focus.data.payloads import encode_payload
from focus.data.sql import SqlError
from focus.engine.max.optimizer.orchestrator import run_plan, solve
from focus.engine.model import EngineContext
from focus.engine.schedule_cli import _projection
from focus.ids import digest_id
from focus.validation.input import ValidationInput
from focus.validation.plan import cli_validate, persist_receipt, validate
from focus.validation.publication import (
    ArtifactBindings,
    artifact_bytes,
    publication_capability,
    validate_artifact,
    validate_final_artifact,
)
from focus.validation.stored import StoredCut, load_cut
from tests.integration.test_validation_artifact import _A48
from tests.integration.validator_cases import Mutation, cases, change, prepare


def _edits(plan):
    for field, bad, code in (
        ("snapshot_id", digest_id("SNP", "wrong cut"), "SNAPSHOT_MISMATCH"),
        ("policy_sha", "0" * 64, "POLICY_MISMATCH"),
        ("global_optimality_proven", True, "UNTRUTHFUL_PROOF"),
    ):
        label = {
            "snapshot_id": "snapshot",
            "policy_sha": "policy",
            "global_optimality_proven": "proof",
        }[field]
        yield Mutation(
            "E-lineage-" + label,
            change(plan, receipt={**plan.receipt, field: bad}),
            (("E_LINEAGE", code),),
        )
    row = next(r for r in plan.aircraft_outcomes if r["cost"].penalty_cents is not None)
    for field, value, code in (
        (
            "completion",
            replace(row["completion"], finish_minute=row["completion"].finish_minute + 1),
            "COMPLETION_MISMATCH",
        ),
        (
            "cost",
            replace(row["cost"], penalty_cents=row["cost"].penalty_cents + Fraction(1, 1440)),
            "ECONOMICS_MISMATCH",
        ),
    ):
        outcomes = tuple({**r, field: value} if r is row else r for r in plan.aircraft_outcomes)
        yield Mutation(
            "E-economics-" + field, change(plan, aircraft_outcomes=outcomes), (("E_ECONOMICS", code),)
        )
    first, *rest = plan.assignments
    bad = replace(first, conditional_reasons=("DATE_ONLY_ECD_FLOOR",))
    yield Mutation(
        "E-capability-conditional",
        change(plan, assignments=(bad, *rest)),
        (("E_CAPABILITY", "CONDITIONAL_IN_EXECUTABLE"),),
    )


def _save(services, plan, projection):
    payload = encode_payload(
        {f.name: getattr(plan, f.name) for f in fields(plan) if f.name not in plan.__hash_exclude__}
    )
    store = services.repositories.plans
    scope = services.settings.scope_key
    assert payload.content_sha == plan.sha
    assert store.put_candidate(scope, payload, projection) == plan.id
    assert store.read_candidate(scope, plan.id) == payload.raw


def _record(services, cut, original, incumbent=None):
    snapshot, inputs = cut.snapshot, cut.inputs
    repos = services.repositories
    cfg = {"snapshot": snapshot, "policy": snapshot.policy, "incumbent": incumbent, "inp": inputs}
    projection = _projection(
        original, SimpleNamespace(run_id=None, budget_seconds=30), original.receipt
    )
    _save(services, original, projection)
    raw = artifact_bytes(snapshot, snapshot.policy, original)
    expected = ArtifactBindings.from_plan(snapshot, snapshot.policy, original)
    assert expected.content_sha == sha256(raw).hexdigest()
    bound = validate_final_artifact(raw, expected=expected, **cfg)
    detached = validate_artifact(raw, kind="DETACHED", expected=expected, **cfg)
    for result in (bound, detached):
        assert result.valid and not result.violations and not result.required_skips, result
        assert not publication_capability(original, result, kind=result.kind, expected=expected)
        persist_receipt(repos, result, original, at=snapshot.cutoff)
    ident = repos.plans.stage(
        snapshot.scope,
        original.id,
        original.purpose,
        snapshot.policy.semantic_sha,
        "validation-" + original.id,
        raw,
        snapshot.cutoff,
    )
    back = repos.plans.read_stage(snapshot.scope, ident)
    assert raw == back
    staged = replace(expected, stage_id=ident)
    receipt = validate_artifact(back, kind="READBACK", expected=staged, **cfg)
    assert receipt.valid and not receipt.required_skips and receipt.stage_id == ident
    persist_receipt(repos, receipt, original, stage_id=ident, at=snapshot.cutoff)
    return projection, expected, staged, back


def _observed(receipt, plan, expected):
    assert not receipt.valid and publication_capability(plan, receipt)
    actual = {(v.check, v.code) for v in receipt.violations}
    assert set(expected) <= actual, (expected, actual)
    assert not receipt.required_skips, receipt.coverage
    return sorted(f"{k}/{code}" for k, code in actual)


def _matrix(services, cut, plan, variants, incumbent=None, *, bad_cut=None):
    projection, expected, staged, back = _record(services, cut, plan, incumbent)
    snap = cut.snapshot
    rows = {}
    for case in variants:
        candidate = case.plan
        assert candidate.id != plan.id or bad_cut
        if candidate.id != plan.id:
            _save(services, candidate, projection)
        args = SimpleNamespace(candidate=candidate.id, kind="FINAL")
        test = bad_cut or cut
        context = {
            "snapshot": test.snapshot,
            "policy": snap.policy,
            "incumbent": incumbent,
            "inp": test.inputs,
        }
        row = {}
        checking_prior = case.expected[0][0] == "E_COMMITMENT"
        for kind in ("PATH", "FINAL"):
            proof = validate(plan=candidate, kind=kind, **context)
            if kind == "PATH" and checking_prior:
                assert "E_COMMITMENT" not in proof.coverage
                # A changed claim of KEPT also changes the objective credit,
                # whereas omitting a MOVED outcome cannot change that credit.
                if case.name == "E-commitment-misreported":
                    row[kind] = _observed(proof, candidate, (("E_ECONOMICS", "ECONOMICS_MISMATCH"),))
                else:
                    assert proof.valid
                    row[kind] = ["FINAL_ONLY"]
            else:
                row[kind] = _observed(proof, candidate, case.expected)
        cli = cli_validate(services, args, cut=test)
        assert cli["status"] == "error", cli
        duplicate = case.name == "V5-duplicate"
        if duplicate:
            assert cli["reason"] == "CREW_DUPLICATE_PERSON"
            row["CLI"] = [cli["code"] + "/" + cli["reason"]]
        else:
            stored = services.repositories.plans.validation(snap.scope, cli["id"])
            assert stored == proof, case.name
            row["CLI"] = _observed(stored, candidate, case.expected)
        altered = artifact_bytes(snap, snap.policy, candidate)
        for kind, binding in (("DETACHED", expected), ("READBACK", staged)):
            receipt = validate_artifact(altered, kind=kind, expected=binding, **context)
            if duplicate:
                assert not receipt.valid and publication_capability(candidate, receipt)
                assert "ARTIFACT_UNDECODABLE" in {v.code for v in receipt.violations}
                row[kind] = ["E_ARTIFACT/ARTIFACT_UNDECODABLE"]
            else:
                row[kind] = _observed(receipt, candidate, case.expected)
            if not bad_cut:
                assert receipt.content_sha != binding.content_sha
                if kind == "DETACHED":
                    persist_receipt(services.repositories, receipt, plan, at=snap.cutoff)
                else:
                    with pytest.raises(SqlError, match="VALIDATION_STAGE_MISMATCH"):
                        persist_receipt(
                            services.repositories,
                            receipt,
                            plan,
                            at=snap.cutoff,
                            stage_id=staged.stage_id,
                        )
        rows[case.name] = {"expected": [f"{k}/{code}" for k, code in case.expected], "observed": row}
    assert services.repositories.plans.read_stage(snap.scope, staged.stage_id) == back
    return rows


def _artifact_matrix(services, cut, plan):
    snap = cut.snapshot
    _, expected, staged, back = _record(services, cut, plan)
    rows = {}
    for name, edit, code in _A48:
        doc = strict_loads(back)
        edit(doc)
        altered = canonical_bytes(doc)
        checks = (("E_ARTIFACT", code),)
        row = {}
        for kind, binding in (("DETACHED", expected), ("READBACK", staged)):
            result = validate_artifact(
                altered, kind=kind, expected=binding, snapshot=snap, policy=snap.policy, inp=cut.inputs
            )
            row[kind] = _observed(result, plan, checks)
        rows["A48-detached-" + name] = {"expected": ["E_ARTIFACT/" + code], "observed": row}
    return rows


def _forged_stations(snap, plan):
    stations = snap.sections["cs_facts"]
    facts = dict(stations.cs_facts)
    first = plan.assignments[0].phase.job
    key = (first.line, snap.census.by_id[first.id].station)
    facts[key] = replace(facts[key], station=799, load_id=12345, load_offset=-42)
    return replace(snap, sections={**snap.sections, "cs_facts": replace(stations, cs_facts=facts)})


def _damaged_payload(snap):
    changed = replace(snap.payload, raw=snap.payload.raw + b" ")
    object.__setattr__(changed, "content_sha", snap.content_sha)
    return replace(snap, payload=changed)


def _source_damage(services, cut, plan):
    snap = cut.snapshot
    forged = _forged_stations(snap, plan)
    bad = StoredCut(forged, ValidationInput.build(forged, forged.policy, plan.purpose), cut.store)
    case = Mutation("E-cs-forged", plan, (("E_CS", "CS_RAW_FIELD_MISMATCH"),))
    rows = _matrix(services, cut, plan, [case], bad_cut=bad)
    damaged = _damaged_payload(snap)
    row = {}
    for kind in ("PATH", "FINAL"):
        proof = validate(damaged, snap.policy, plan, kind=kind)
        assert not proof.valid and proof.required_skips == len(proof.coverage) - 1
        assert {v.code for v in proof.violations} == {"SNAPSHOT_HASH_MISMATCH"}
        assert publication_capability(plan, proof)
        row[kind] = ["E_LINEAGE/SNAPSHOT_HASH_MISMATCH"]
    raw = artifact_bytes(snap, snap.policy, plan)
    binding = ArtifactBindings.from_plan(snap, snap.policy, plan)
    for kind in ("DETACHED", "READBACK"):
        if kind == "READBACK":
            binding = replace(binding, stage_id=digest_id("STG", (snap.scope, "validation-" + plan.id)))
        receipt = validate_artifact(
            raw, kind=kind, expected=binding, snapshot=damaged, policy=snap.policy
        )
        assert not receipt.valid and receipt.required_skips == len(receipt.coverage) - 1
        assert {v.code for v in receipt.violations} == {"SNAPSHOT_HASH_MISMATCH"}
        assert publication_capability(plan, receipt)
        row[kind] = ["E_LINEAGE/SNAPSHOT_HASH_MISMATCH"]
    # A corrupted stored snapshot is rejected during the authorized read before plan checks.
    with cut.store.transaction("artifact:" + snap.id) as doc:
        saved = doc["gzip"]
        doc["gzip"] = "AAAA"
    try:
        cli = cli_validate(services, SimpleNamespace(candidate=plan.id, kind="FINAL"))
        assert cli["status"] == "error"
        row["CLI"] = [cli["code"]]
    finally:
        with cut.store.transaction("artifact:" + snap.id) as doc:
            doc["gzip"] = saved
    rows["E-lineage-hash"] = {"expected": ["E_LINEAGE/SNAPSHOT_HASH_MISMATCH"], "observed": row}
    return rows


def _reserve_crew(target, prior):
    # On the next cut five team members have a short competing duty.
    # The original slot is safe but no longer staffed, so try a later start.
    from zoneinfo import ZoneInfo

    from focus.timebase import from_minute

    source = target / "availability_exceptions.json"
    doc = strict_loads(source.read_bytes())
    current = next(a for a in prior.assignments if a.soi == "DEMO-1301-FGI")
    roster = strict_loads((target / "shift_roster.json").read_bytes())["rows"]
    team = next(r["TEAM"] for r in roster if r["PERSON_KEY"] == current.crew[0])

    def instant(delta):
        return (
            from_minute(current.start_utc_minute + delta)
            .astimezone(ZoneInfo("America/New_York"))
            .replace(tzinfo=None)
            .isoformat()
        )

    attending = (
        member
        for member in roster
        if member["TEAM"] == team and member["SHIFT_NUMBER"] == current.shift
    )
    for member in sorted(attending, key=lambda m: m["PERSON_KEY"])[:5]:
        key = member["PERSON_KEY"]
        doc["rows"].append(
            {
                **doc["rows"][0],
                "PERSON_KEY": key,
                "KIND": "OTHER",
                "PRODUCTION_DAY": current.day.isoformat(),
                "SHIFT_NUMBER": current.shift,
                "START_LOCAL": instant(0),
                "END_LOCAL": instant(10),
                "OBSERVED_AT_UTC": doc["receipt"]["captured_at_utc"],
                "EVIDENCE_REF": "MEETING",
                "EXCEPTION_KEY": "MEETING-" + key,
            }
        )
    doc["receipt"]["certified_empty"] = False
    source.write_bytes(canonical_bytes(doc))


def corpus(root):
    services, snap = prepare(root / "demo")

    def baseline(purpose):
        _, original, check = solve(
            EngineContext.from_snapshot(snap, purpose), max_moves=0, max_repairs=0, solver_enabled=False
        )
        assert check.valid and not check.required_skips
        return original

    exe, forecast = baseline("EXECUTABLE"), baseline("FORECAST")
    variants = (*cases(snap, exe, forecast), *_edits(exe))
    rows = {}
    for original in (forecast, exe):
        cut = load_cut(services, snap.id, original.purpose)
        relevant = [case for case in variants if case.plan.purpose == original.purpose]
        rows.update(_matrix(services, cut, original, relevant))
    rows.update(_artifact_matrix(services, cut, exe))
    rows.update(_source_damage(services, cut, exe))
    rows.update(_commitment_rows(root))
    assert len(rows) == 49, rows.keys()
    return rows


def _commitment_rows(root):
    services, prior, snap = import_module("evidence.17.previous_shift").prepare(
        root / "prior", purpose="EXECUTABLE", change=_reserve_crew
    )
    ctx = EngineContext.from_snapshot(snap, "EXECUTABLE")
    _, plan, check, _ = run_plan(
        ctx, services, requested_mode="repair", max_moves=0, solver_enabled=False
    )
    assert check.valid and not check.required_skips
    results = plan.commitment_results
    moved = next((r for r in results if r.outcome == "MOVED"), None)
    assert moved is not None, [(r.outcome, r.reason) for r in results]
    misreported = tuple(replace(item, outcome="KEPT") if item is moved else item for item in results)
    missing = tuple(r for r in results if r is not moved)
    variants = (
        Mutation(
            "E-commitment-misreported",
            change(plan, commitment_results=misreported),
            (("E_COMMITMENT", "COMMITMENT_MISREPORTED"),),
        ),
        Mutation(
            "E-commitment-missing",
            change(plan, commitment_results=missing),
            (("E_COMMITMENT", "COMMITMENT_RESULT_MISSING"),),
        ),
    )
    cut = load_cut(services, snap.id, plan.purpose)
    return _matrix(services, cut, plan, variants, prior)


def test_every_corpus_entry_has_a_publication_reason(tmp_path):
    rows = corpus(tmp_path)
    for name, case in rows.items():
        paths = {"DETACHED", "READBACK"}
        if not name.startswith("A48-"):
            paths |= {"PATH", "FINAL", "CLI"}
        assert case["observed"].keys() == paths
        assert all(case["observed"].values())


if __name__ == "__main__":
    with TemporaryDirectory() as temp:
        print(canonical_bytes(corpus(Path(temp))).decode())
