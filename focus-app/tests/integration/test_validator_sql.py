"""S18 readback gate on SQL Server 2022, with immutable valid stages and altered copies."""

import os
from dataclasses import fields, replace
from hashlib import sha256
from uuid import uuid4

import pytest

from focus.clock import FIXTURE_CLOCK
from focus.codec import canonical_bytes, strict_loads
from focus.config import load_settings
from focus.data.datasets import FixtureDatasetReader, SqlDatasetReader
from focus.data.payloads import encode_payload
from focus.data.runtime_store import RuntimeRepositories
from focus.data.snapshot_store import Snapshots
from focus.data.sql import SqlError
from focus.economics.rate_table_store import RateTableStore
from focus.engine.schedule_cli import _launch, _projection
from focus.runtime import build_services
from focus.validation.decode import decode_candidate
from focus.validation.input import ValidationInput
from focus.validation.publication import (
    ArtifactBindings,
    artifact_bytes,
    publication_capability,
    validate_artifact,
    validate_final_artifact,
)
from focus.validation.stored import persist_receipt, validate_stored
from tests.integration.test_economics_admission import _capture
from tests.integration.test_rate_table_sql import _load
from tests.integration.test_validation_artifact import _A48
from tests.integration.test_validator_mutations import _damaged_payload, _edits, _forged_stations
from tests.integration.validator_cases import _input_variant, cases, change

pytestmark = [
    pytest.mark.sqlserver,
    pytest.mark.skipif(
        os.environ.get("FOCUS_CONTRACT_SQL") != "1", reason="disposable replica required"
    ),
]


class _VariantReader(SqlDatasetReader):
    """Admit the same six synthetic changes without mutating shared replica source tables."""

    def __init__(self, store, cfg, directory):
        super().__init__(catalog=store.catalog, scope_key=cfg.scope_key, clock=FIXTURE_CLOCK)
        self.files = FixtureDatasetReader(scope_key=cfg.scope_key, clock=FIXTURE_CLOCK)
        self.directory = directory
        source = cfg.app_root / "fixtures/inputs/manufacturing_demo"
        for name in (
            "buyoff_plan",
            "person_team_map",
            "shift_roster",
            "mechanic_certs",
            "carry_in",
            "ot_authorizations",
        ):
            file = source / (name + ".json")
            doc = strict_loads(file.read_bytes())
            _input_variant(name, doc["rows"])
            doc["receipt"]["certified_empty"] = False
            (directory / file.name).write_bytes(canonical_bytes(doc))

    def capture(self, spec, conn, cutoff_utc, stage_entry=None):
        if (self.directory / (spec.name + ".json")).is_file():
            result = self.files.capture(spec, self.directory, cutoff_utc)
            assert result.status == "ROWS", spec.name
            return result
        return super().capture(spec, conn, cutoff_utc, stage_entry)


def _stage_valid(services, snap, purpose):
    repos = services.repositories
    result = _launch(
        services,
        {
            "source_run": snap.source_run_id,
            "purpose": purpose,
            "budget_seconds": 30,
            "max_moves": 0,
            "solver_enabled": False,
        },
    )
    assert result["status"] == "ok" and result["validation"].valid
    raw = repos.plans.read_candidate(snap.scope, result["candidate_id"])
    plan = decode_candidate(raw, candidate_id=result["candidate_id"])
    assert plan.purpose == purpose and plan.snapshot_id == snap.id
    good = artifact_bytes(snap, snap.policy, plan)
    bindings = ArtifactBindings.from_plan(snap, snap.policy, plan, raw_bytes=good)
    now = max(services.clock.now(), snap.cutoff)
    args = {"snapshot": snap, "policy": snap.policy, "expected": bindings}
    for checked in (
        validate_final_artifact(good, **args),
        validate_artifact(good, kind="DETACHED", **args),
    ):
        assert checked.valid and not checked.required_skips and not checked.violations
        assert checked.content_sha == sha256(good).hexdigest()
        persist_receipt(repos, checked, plan, scope=snap.scope, at=now)
    stage = repos.plans.stage(
        snap.scope,
        plan.id,
        plan.purpose,
        snap.policy.semantic_sha,
        "s18-" + uuid4().hex,
        good,
        now,
    )
    readback = repos.plans.read_stage(snap.scope, stage)
    assert readback == good
    bound = replace(bindings, stage_id=stage)
    receipt = validate_artifact(
        readback, kind="READBACK", expected=bound, snapshot=snap, policy=snap.policy
    )
    assert receipt.stage_id == stage and receipt.valid and not receipt.required_skips
    assert receipt.candidate_id == plan.id and receipt.content_sha == sha256(good).hexdigest()
    assert not publication_capability(plan, receipt, kind="READBACK", expected=bound)
    persist_receipt(repos, receipt, plan, stage_id=stage, scope=snap.scope, at=now)
    return plan, good, bound


def test_readback_receipt_requires_stage_id(_disposable):
    """The database itself rejects detached bytes relabelled as a stage readback."""
    table = _disposable.resolve("focus.ValidationReceipt")
    with _disposable.transaction() as cursor:
        cursor.execute(
            f"SELECT TOP (1) ValidationId FROM {table} WHERE Kind='READBACK' AND StageId IS NOT NULL ORDER BY ValidationId"
        )
        existing = cursor.fetchone()
        assert existing
    with pytest.raises(SqlError) as refused, _disposable.transaction() as cursor:
        cursor.execute(
            f"""
            INSERT INTO {table} (ValidationId, CandidateId, StageId, Kind, SnapshotSha, PolicySha,
                ContentSha, ValidatorVersion, ChecksRun, ChecksVacuous, RequiredSkips, Violations,
                Valid, ReceiptPayload)
            SELECT %s, CandidateId, NULL, Kind, SnapshotSha, PolicySha, ContentSha, ValidatorVersion,
                ChecksRun, ChecksVacuous, RequiredSkips, Violations, Valid, ReceiptPayload
            FROM {table} WHERE ValidationId=%s""",
            ("VAL-" + uuid4().hex + uuid4().hex, existing[0]),
        )
        pytest.fail("Database accepted READBACK without StageId")
    assert refused.value.number == 547


def _persist_invalid(services, snap, case):
    """Store a distinct, unsigned test candidate. Its failed FINAL never references a valid stage."""
    repos = services.repositories
    worker = repos.worker_runs.get(
        case.plan.receipt["worker_run_id"], scope_key=snap.scope, requested_by=None
    )
    # The real worker only produced the baseline. This alteration has no worker.
    bad = change(case.plan, receipt={**case.plan.receipt, "worker_run_id": None})
    summary = _projection(bad, worker, bad.receipt)
    summary["WorkerRunId"] = None
    payload = encode_payload(
        {f.name: getattr(bad, f.name) for f in fields(bad) if f.name not in bad.__hash_exclude__}
    )
    assert repos.plans.put_candidate(snap.scope, payload, summary) == bad.id
    assert repos.plans.read_candidate(snap.scope, bad.id) == payload.raw
    saved, receipt, reason = validate_stored(services, bad.id)
    assert reason == "FINAL_VALIDATION_FAILED" and not receipt.valid and not receipt.required_skips
    assert saved.id == receipt.candidate_id == bad.id and receipt.stage_id is None
    assert repos.plans.validation(snap.scope, receipt.id) == receipt
    assert publication_capability(saved, receipt)
    actual = [(violation.check, violation.code) for violation in receipt.violations]
    assert set(case.expected) <= set(actual)
    store = repos.plans.store
    with store.transaction() as cursor:
        cursor.execute(
            f"SELECT CheckId, Code FROM {store.resolve('focus.ValidationViolation')} "
            "WHERE ValidationId=%s ORDER BY Seq",
            (receipt.id,),
        )
        assert list(cursor.fetchall()) == actual
        cursor.execute(
            f"SELECT COUNT_BIG(*) FROM {store.resolve('focus.PlanStage')} WHERE CandidateId=%s",
            (bad.id,),
        )
        assert cursor.fetchone() == (0,)
    return receipt.id


def _changed_bytes(services, snap, staged):
    """Check the corpus against the detached hash and the SQL stage independently."""
    executable = staged["EXECUTABLE"][0]
    inputs = {purpose: ValidationInput.build(snap, snap.policy, purpose) for purpose in staged}
    rejected = {"DETACHED": {}, "READBACK": {}}

    def check(name, purpose, changed, expected):
        baseline, untouched, binding = staged[purpose]
        assert changed != untouched
        for kind, edits in rejected.items():
            trusted = binding if kind == "READBACK" else replace(binding, stage_id=None)
            receipt = validate_artifact(
                changed,
                kind=kind,
                expected=trusted,
                snapshot=snap,
                policy=snap.policy,
                inp=inputs[purpose],
            )
            assert receipt.stage_id == trusted.stage_id and not receipt.valid, name
            assert receipt.content_sha == sha256(changed).hexdigest()
            assert receipt.candidate_id == baseline.id and receipt.plan_sha == baseline.sha
            blockers = publication_capability(baseline, receipt, kind=kind, expected=trusted)
            assert {"INVALID_RECEIPT", "ARTIFACT_HASH_MISMATCH"} <= set(blockers)
            codes = {(v.check, v.code) for v in receipt.violations}
            if name == "V5-duplicate":
                assert ("E_ARTIFACT", "ARTIFACT_UNDECODABLE") in codes
            else:
                assert not receipt.required_skips and set(expected) <= codes, (name, codes)
                assert ("E_ARTIFACT", "ARTIFACT_HASH_MISMATCH") in codes, name
            assert name not in edits
            edits[name] = receipt.id

    variants = (*cases(snap, executable, staged["FORECAST"][0]), *_edits(executable))
    for case in variants:
        assert case.plan.id != staged[case.plan.purpose][0].id
        check(case.name, case.plan.purpose, artifact_bytes(snap, snap.policy, case.plan), case.expected)

    # Start each A48 case with a fresh decode of the original SQL stage.
    _, raw, binding = staged["EXECUTABLE"]
    readback = services.repositories.plans.read_stage(snap.scope, binding.stage_id)
    assert readback == raw
    for name, edit, code in _A48:
        doc = strict_loads(readback)
        edit(doc)
        check("A48-detached-" + name, "EXECUTABLE", canonical_bytes(doc), (("E_ARTIFACT", code),))
    for edits in rejected.values():
        assert len(edits) == len(set(edits.values())) == 45
    return rejected, next(case for case in variants if case.name == "V8-cap")


def _source_checks(services, snap, staged):
    """Revalidate exact stored bytes against a damaged copy of source evidence, without updating SQL."""
    plan, raw, binding = staged["EXECUTABLE"]
    repo = services.repositories.plans
    assert repo.read_stage(snap.scope, binding.stage_id) == raw
    assert repo.read_snapshot(snap.scope, snap.id) == snap.payload.raw
    observed = {}
    for name, source, expected in (
        ("E-cs-forged", _forged_stations(snap, plan), ("E_CS", "CS_RAW_FIELD_MISMATCH")),
        ("E-lineage-hash", _damaged_payload(snap), ("E_LINEAGE", "SNAPSHOT_HASH_MISMATCH")),
    ):
        results = {}
        for kind, trusted in (("DETACHED", replace(binding, stage_id=None)), ("READBACK", binding)):
            receipt = validate_artifact(
                raw, kind=kind, expected=trusted, snapshot=source, policy=snap.policy
            )
            assert receipt.stage_id == trusted.stage_id and not receipt.valid
            assert receipt.content_sha == binding.content_sha and receipt.candidate_id == plan.id
            assert "INVALID_RECEIPT" in publication_capability(
                plan, receipt, kind=kind, expected=trusted
            )
            codes = {(v.check, v.code) for v in receipt.violations}
            assert expected in codes, (name, kind, codes)
            if name == "E-lineage-hash":
                assert codes == {expected} and receipt.required_skips == len(receipt.coverage) - 1
            else:
                assert not receipt.required_skips
            # Same plan, bytes, validator version and stage imply the same validation
            # ID. The existing stored success must never replace this fresh failure.
            original = repo.validation(snap.scope, receipt.id)
            assert original.valid and not original.violations and original.kind == kind
            results[kind] = {"violations": sorted(codes), "required_skips": receipt.required_skips}
        observed[name] = results
    return observed


def test_sql_server_validator_readback_rejects_core_mutations(_disposable, tmp_path, capsys):
    cfg = load_settings({})
    scope = cfg.scope_key + ":" + uuid4().hex
    cfg = replace(cfg, scope_key=scope)
    rates = RateTableStore(_disposable)
    revision = _load(rates, scope)
    assert rates.activate(scope, revision.rate_table_id, 0, "D-31") == 1
    reader = _VariantReader(_disposable, cfg, tmp_path)
    snap, _, _ = _capture(_disposable, reader, sql=True, cfg=cfg)
    assert snap.scope == scope and all(
        item.rate_table_id == revision.rate_table_id and item.daily_rate_cents is not None
        for item in snap.sections["economics"].values()
    )
    services = build_services(replace(cfg, role="app"), repositories=RuntimeRepositories(_disposable))
    repos = services.repositories
    snapshots = Snapshots(_disposable)
    assert snapshots.get_scoped(scope, snap.id).payload.raw == snap.payload.raw
    for other in (scope.swapcase(), scope + " ", scope + "other"):
        with pytest.raises(SqlError, match="SNAPSHOT_NOT_FOUND"):
            snapshots.get_scoped(other, snap.id)
    before = repos.heads(scope)
    assert before.executable is None and before.forecast is None
    staged = {purpose: _stage_valid(services, snap, purpose) for purpose in ("EXECUTABLE", "FORECAST")}
    rejected, invalid = _changed_bytes(services, snap, staged)
    invalid_receipt = _persist_invalid(services, snap, invalid)
    damaged = _source_checks(services, snap, staged)
    assert len(rejected["READBACK"]) + len(damaged) == 47
    for _, raw, binding in staged.values():
        assert repos.plans.read_stage(scope, binding.stage_id) == raw
    assert repos.heads(scope) == before
    with _disposable.transaction() as cursor:
        cursor.execute(
            f"SELECT COUNT_BIG(*) FROM {_disposable.resolve('focus.PublishedPlan')} WHERE ScopeKey=%s",
            (scope,),
        )
        assert cursor.fetchone() == (0,)
    with capsys.disabled():
        print(
            "S18SQL",
            canonical_bytes(
                {
                    "snapshot": snap.id,
                    "valid_stages": [binding.stage_id for _, _, binding in staged.values()],
                    "rejected_readbacks": rejected["READBACK"],
                    "rejected_detached": len(rejected["DETACHED"]),
                    "damaged_source": damaged,
                    "invalid_final_persisted": invalid_receipt,
                    "published": 0,
                }
            ).decode(),
        )
