"""R02-06. The stager proves feasibility from a single, verified snapshot read."""

import subprocess
import sys
from contextlib import nullcontext
from dataclasses import FrozenInstanceError, replace
from functools import partial
from hashlib import sha256
from pathlib import Path
from unittest.mock import Mock

import pytest

from focus.codec import canonical_bytes, strict_loads
from focus.data import acquisition, snapshot_builder
from focus.data.runtime_store import RuntimeRepositories
from focus.data.snapshot_store import _FIELDS, Snapshots
from focus.data.source_store import Sources
from focus.data.sql import SqlError
from focus.data.sql_store import SqlStore
from focus.data.staging_snapshot import load_staging_snapshot
from focus.engine.max.optimizer.orchestrator import solve
from focus.engine.model import EngineContext
from focus.ids import digest_id
from focus.validation.plan import validate
from focus.validation.publication import ArtifactBindings, artifact_bytes, validate_artifact
from tests.integration.validator_cases import prepare


def _stager(services, **overrides):
    return replace(services, settings=replace(services.settings, role="stager", **overrides))


@pytest.fixture(scope="module")
def trial(tmp_path_factory):
    services, snap = prepare(tmp_path_factory.mktemp("staging"))
    return _stager(services), snap


def test_one_cold_load_without_source_datasets(trial, monkeypatch):
    services, snap = trial
    store = services.repositories.plans.store
    fetch = store.get
    keys = []

    def permitted(key):
        keys.append(key)
        assert key in {"artifact:" + snap.id, "source:" + snap.source_run_id}
        state = fetch(key)
        state.pop("datasets", None)
        state.pop("rows", None)
        return state

    monkeypatch.setattr(store, "get", permitted)
    monkeypatch.setattr(snapshot_builder, "rebuild_from_run", lambda *_: pytest.fail("rebuild"))
    monkeypatch.setattr(Sources, "read_run", lambda *_: pytest.fail("dataset read"))
    cut = load_staging_snapshot(services, snap.id)
    assert keys == ["artifact:" + snap.id, "source:" + snap.source_run_id]
    assert cut.payload == snap.payload and cut.source_manifest_sha == snap.source_manifest_sha
    assert cut.grading_policy == services.policies.grading == snap.grading_policy
    assert cut.census.lines == snap.census.lines
    assert cut.census.verified_complete == snap.census.verified_complete
    assert cut.sections["economics"] == snap.sections["economics"]
    assert cut.sections["pools"].book == snap.sections["pools"].book
    assert cut.sections["graph"].edges == snap.sections["graph"].edges
    assert cut.sections["phases"] == snap.sections["phases"]
    assert cut.sections["cs_facts"].cs_facts == snap.sections["cs_facts"].cs_facts
    assert dict(cut.dispositions) == dict(snap.dispositions)
    for ident, job in snap.census.by_id.items():
        row = cut.census.by_id[ident]
        assert cut.census.job_index[job.key.line, job.key.native_id] == ident
        assert (row.key, row.station, row.team) == (job.key, job.station, job.team)
        for field in ("earliest", "actual_start", "actual_complete"):
            assert getattr(cut.job_facts[ident], field) == getattr(snap.job_facts[ident], field)
        for kind in (None, "conditional", "executable_only"):
            assert cut.dispositions.reasons(ident, kind) == snap.dispositions.reasons(ident, kind)
    with pytest.raises(TypeError):
        cut.sections["economics"][1301] = None
    with pytest.raises(FrozenInstanceError):
        cut.sections["phases"][0].id = "other"


@pytest.mark.parametrize("purpose", ["EXECUTABLE", "FORECAST"])
def test_stager_receipts_equal_source_reconstruction(trial, purpose):
    services, snap = trial
    _, plan, final = solve(
        EngineContext.from_snapshot(snap, purpose), max_moves=0, max_repairs=0, solver_enabled=False
    )
    cut = load_staging_snapshot(services, snap.id)
    assert final.valid and validate(cut, cut.policy, plan, kind="FINAL") == final
    raw = artifact_bytes(snap, snap.policy, plan)
    expected = ArtifactBindings.from_plan(
        snap, snap.policy, plan, stage_id=digest_id("STG", (snap.scope, "recheck"))
    )
    assert artifact_bytes(cut, cut.policy, plan) == raw
    doc = strict_loads(raw)
    doc["hard_edges"].pop()

    def verify(snapshot, wire):
        return validate_artifact(
            wire, kind="READBACK", expected=expected, snapshot=snapshot, policy=snapshot.policy
        )

    for modified, valid in ((raw, True), (canonical_bytes(doc), False)):
        rb = verify(cut, modified)
        assert rb.valid is valid and rb == verify(snap, modified)
        if not valid:
            assert "GRAPH_LINEAGE_MISMATCH" in {v.code for v in rb.violations}


@pytest.mark.parametrize("role", ["app", "web", "signer", "source"])
def test_stager_role_before_fetch(trial, role, monkeypatch):
    services, snap = trial

    def forbidden(*_):
        pytest.fail("read before role check")

    monkeypatch.setattr(services.repositories.plans.store, "get", forbidden)
    with pytest.raises(SqlError, match="STAGER_ROLE_REQUIRED"):
        load_staging_snapshot(
            replace(services, settings=replace(services.settings, role=role)), snap.id
        )


def test_unauthorized_scope_before_inflation(trial, monkeypatch):
    services, snap = trial
    monkeypatch.setattr(Snapshots, "_inflate", lambda *_: pytest.fail("read before scope check"))
    for other in (snap.scope.swapcase(), snap.scope + " ", ""):
        with pytest.raises(SqlError, match="SNAPSHOT_NOT_FOUND"):
            load_staging_snapshot(_stager(services, scope_key=other), snap.id)


@pytest.mark.parametrize(
    "case,code",
    [
        ("damaged_gzip", "SNAPSHOT_REBUILD_MISMATCH"),
        ("status", "SNAPSHOT_NOT_ADMITTED"),
        ("counts", "SNAPSHOT_REBUILD_MISMATCH"),
        ("policy", "POLICY_MISMATCH"),
        ("manifest", "MANIFEST_HASH_MISMATCH"),
        ("lineage", "SNAPSHOT_REBUILD_MISMATCH"),
        ("projection", "PROJECTION_READBACK_MISMATCH"),
        ("wrong_source", "SNAPSHOT_NOT_FOUND"),
    ],
)
def test_cannot_hydrate_incomplete_or_corrupted_evidence(trial, case, code, monkeypatch):
    services, snap = trial
    store = services.repositories.plans.store
    get = store.get

    def altered(key):
        state = get(key)
        if key == "artifact:" + snap.id:
            if case == "damaged_gzip":
                state["gzip"] = "bad"
            if case == "counts":
                state["fields"]["AdmittedJobs"] += 1
            if case == "projection":
                state["fields"]["ProjectionManifestSha"] = "0" * 64
        if key == "source:" + snap.source_run_id:
            if case == "status":
                state["run"].update(status="CAPTURING", capture_end=None, manifest_sha=None)
            if case == "policy":
                state["policy_id"] = digest_id("POL", "different")
            if case == "wrong_source":
                state["run"]["scope"] = snap.scope + "!"
            if case in {"manifest", "lineage"}:
                state["manifest"]["datasets"][0]["content_sha"] = "0" * 64
                if case == "lineage":
                    state["run"]["manifest_sha"] = sha256(
                        canonical_bytes(state["manifest"])
                    ).hexdigest()
        return state

    monkeypatch.setattr(store, "get", altered)
    with pytest.raises(SqlError, match=code):
        load_staging_snapshot(services, snap.id)


def test_revision_nine_still_replays_without_fabricating_missing_timestamps(
    tmp_path, monkeypatch, trial
):
    with monkeypatch.context() as m:
        m.setattr(
            acquisition,
            "AdmissionContext",
            partial(snapshot_builder.AdmissionContext, admission_revision=9),
        )
        services, old = prepare(tmp_path)
    # prepare() performs a fresh replay from the sealed manifest via rebuild_from_run.
    _, current = trial
    current_doc = strict_loads(current.payload.raw)
    for row in current_doc["census"]["jobs"]:
        for key in ("team", "station", "earliest", "actual_start", "actual_complete"):
            row.pop(key)
    assert current.id != old.id and canonical_bytes(current_doc) == old.payload.raw
    with pytest.raises(SqlError, match="SNAPSHOT_READBACK_FACTS_UNAVAILABLE"):
        load_staging_snapshot(_stager(services), old.id)


def test_sql_query_shape_includes_scope_without_capture_or_projection_access(trial):
    """A transport double checks the calls. The SQL rehearsal exercises the actual grant."""
    services, snap = trial
    store = services.repositories.plans.store
    artifact = store.get("artifact:" + snap.id)
    source = store.get("source:" + snap.source_run_id)
    run = source["run"]
    header = (
        *(artifact["fields"][name] for name in _FIELDS),
        snap.content_sha,
        snap.payload.payload_gzip,
    )
    record = (
        snap.source_run_id,
        snap.scope,
        run["idempotency_key"],
        snap.namespace,
        "COMPLETE",
        snap.cutoff,
        run["capture_start"],
        run["capture_end"],
        snap.source_manifest_sha,
        snap.policy_id,
        canonical_bytes(source["manifest"]),
    )
    sql = Mock(spec=SqlStore)
    cur = Mock()
    sql.transaction.return_value = nullcontext(cur)
    sql.resolve.side_effect = lambda name: {"focus.SourceRun": "runs", "focus.Snapshot": "snaps"}[name]
    cur.fetchone.side_effect = [(snap.scope,), header, record]
    staged = replace(services, repositories=RuntimeRepositories(sql))
    assert load_staging_snapshot(staged, snap.id).id == snap.id
    calls = cur.execute.call_args_list
    assert len(calls) == 3
    assert calls[0].args[1] == (snap.id, snap.scope)
    assert sum("PayloadGzip" in call.args[0] for call in calls) == 1
    assert "ManifestPayload" in calls[2].args[0]
    cur.reset_mock()
    cur.fetchone.side_effect = [(snap.scope.swapcase(),)]
    with pytest.raises(SqlError, match="SNAPSHOT_NOT_FOUND"):
        load_staging_snapshot(staged, snap.id)
    assert cur.execute.call_count == 1 and "PayloadGzip" not in cur.execute.call_args.args[0]


def test_load_staging_snapshot_does_not_import_the_scheduler(trial):
    services, snap = trial
    code = """
import sys
from pathlib import Path
from dataclasses import replace
from focus.config import load_settings
from focus.data.fixture_store import FixtureStore
from focus.data.runtime_store import RuntimeRepositories
from focus.data.staging_snapshot import load_staging_snapshot
from focus.runtime import build_services
from focus.validation.input import ValidationInput
repos = RuntimeRepositories(FixtureStore(Path(sys.argv[1])))
services = build_services(replace(load_settings({}), role="stager"), repositories=repos)
cut = load_staging_snapshot(services, sys.argv[2])
ValidationInput.build(cut, cut.policy, "EXECUTABLE")
assert not [name for name in sys.modules if name.startswith("focus.engine")]
"""
    subprocess.run(
        [sys.executable, "-c", code, services.repositories.plans.store.path, snap.id],
        check=True,
        cwd=Path(__file__).resolve().parents[2],
    )
