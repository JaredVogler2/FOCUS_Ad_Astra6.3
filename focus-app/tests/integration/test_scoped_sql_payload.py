"""Exercise scoped app replay through the real SQL reader with a synthetic cursor."""

from contextlib import nullcontext
from datetime import UTC, datetime
from gzip import compress
from hashlib import sha256
from types import SimpleNamespace
from unittest.mock import Mock

import pytest

from focus.codec import canonical_bytes
from focus.data import capture_journal, snapshot_builder
from focus.data import snapshot_store as store
from focus.data.payloads import Payload
from focus.data.sql import SqlError

SCOPE = "Factory-A"
RAW = canonical_bytes({"jobs": [{"job": "a", "late": None}]})
SHA = sha256(RAW).hexdigest()
SID = "SNP-" + SHA
RUN = "RUN-" + "1" * 64
POLICY = "POL-" + "2" * 64
PROJECTION = "3" * 64
REBUILD = "SNAPSHOT_REBUILD_MISMATCH"


class SqlRows:
    """Return a digest only for the exact HASHBYTES projection, never implicitly."""

    def __init__(self):
        self.scope = SCOPE
        self.content_sha = SHA
        self.blob = compress(RAW, mtime=0)
        self.checks = []
        self.reads = []
        self.fields = {
            "SourceRunId": RUN,
            "PolicyId": POLICY,
            "Namespace": "FIXTURE",
            "CensusAircraft": 1,
            "CensusJobs": 1,
            "AdmittedJobs": 1,
            "BlockedJobs": 0,
            "QuarantinedJobs": 0,
            "ExcludedJobs": 0,
            "ProjectionManifestSha": PROJECTION,
        }

    def transaction(self):
        return nullcontext(self)

    def resolve(self, name):
        assert name in {"focus.Snapshot", "focus.SourceRun"}
        return name

    def execute(self, query, params):
        assert "FROM focus.Snapshot" in query and SID not in query and SCOPE not in query
        if query.startswith("SELECT r.ScopeKey "):
            assert "JOIN focus.SourceRun" in query
            assert "s.SnapshotId=%s AND r.ScopeKey=%s" in query
            assert params == (SID, SCOPE)
            self.checks.append(params)
            self.answer = None if self.scope is None else (self.scope,)
            return
        assert len(self.checks) > len(self.reads) and params == (SID,)
        assert query.endswith("WHERE SnapshotId=%s")
        data = self.blob
        if "ContentSha,HASHBYTES('SHA2_256',PayloadGzip) FROM" in query:
            self.reads.append("hash")
            data = None if data is None else sha256(data).digest()
        else:
            assert "ContentSha,PayloadGzip FROM" in query
            self.reads.append("gzip")
        fields = tuple(self.fields[k] for k in store._FIELDS)
        self.answer = (*fields, self.content_sha, data)

    def fetchone(self):
        return self.answer


@pytest.fixture
def app(monkeypatch):
    db = SqlRows()
    repo = store.Snapshots(db, max_payload_bytes=len(RAW))
    sources = store.Sources(db)
    entries = [{"name": "work", "rows": 1, "receipt_sha": "4" * 64}]
    manifest = canonical_bytes(
        {
            "code_ref": "synthetic",
            "datasets": entries,
            "snapshot": {"content_sha": SHA, "projection_manifest_sha": PROJECTION},
        }
    )
    evidence = SimpleNamespace(policy_id=POLICY, code_ref="synthetic", manifest=manifest)
    run = SimpleNamespace(
        id=RUN,
        status="COMPLETE",
        scope=SCOPE,
        mode="FIXTURE",
        cutoff=datetime(2026, 7, 1, tzinfo=UTC),
        manifest_sha=sha256(manifest).hexdigest(),
        datasets=("work",),
    )
    job = SimpleNamespace(job_id="a", key=SimpleNamespace(line=1))
    snapshot = SimpleNamespace(
        id=SID,
        payload=Payload(RAW),
        policy_id=POLICY,
        source_run_id=RUN,
        source_manifest_sha=run.manifest_sha,
        scope=SCOPE,
        namespace=run.mode,
        cutoff=run.cutoff,
        census=SimpleNamespace(jobs={"a": job}, lines=(1,)),
        dispositions={"a": "ADMITTED"},
        counts={k: db.fields[k] for k in store._COUNTS},
    )
    services = SimpleNamespace(
        settings=SimpleNamespace(scope_key=SCOPE, role="app"),
        policies=SimpleNamespace(planning=SimpleNamespace(policy_id=POLICY)),
        repositories=SimpleNamespace(plans=repo, sources=sources),
    )
    deps = {"settings": services.settings, "policies": services.policies}
    rebuild = Mock(return_value=snapshot)
    journal = Mock(return_value=SimpleNamespace(entries=entries))
    monkeypatch.setattr(snapshot_builder, "rebuild_from_run", rebuild)
    monkeypatch.setattr(capture_journal, "read_journal", journal)
    monkeypatch.setattr(store.Sources, "read_for_seal", Mock(return_value=(run, evidence)))
    monkeypatch.setattr(sources, "read_evidence", Mock(return_value=evidence))
    return SimpleNamespace(
        db=db,
        services=services,
        repo=repo,
        rebuild=rebuild,
        journal=journal,
        snapshot=snapshot,
        evidence=evidence,
        schedule=lambda: repo.replay_run(SCOPE, RUN, sources, **deps),
        validate=lambda: repo.replay_scoped(SCOPE, SID, sources, **deps),
    )


def test_only_adjacent_validation_can_use_compressed_hash_once(app):
    with store.paired_replay(app.services) as pair:
        assert app.schedule() is app.snapshot
        assert pair.compressed_sha == sha256(app.db.blob).digest()
        assert app.rebuild.call_args.kwargs["expected_raw"] == RAW
        app.validate()  # still in the scheduling step
        assert app.db.reads == ["gzip", "gzip"] and not pair.reused
        pair.validating = True
        assert app.validate() is app.snapshot and pair.reused
        app.journal.assert_called_once_with(pair.seal.run, app.services.repositories.sources)
        app.validate()  # later reads must perform a fresh replay
        assert app.db.reads == ["gzip", "gzip", "hash", "gzip"]
        assert len(app.db.checks) == 4 and app.rebuild.call_count == 3
    assert pair.snapshot is pair.seal is pair.compressed_sha is None
    assert store._paired.get() is None


@pytest.mark.parametrize("scope", [None, SCOPE.lower(), SCOPE + " "])
@pytest.mark.parametrize("validation", [False, True])
def test_exact_scope_precedes_either_payload_query(app, scope, validation):
    with store.paired_replay(app.services) as pair:
        if validation:
            app.schedule()
        pair.validating = validation
        app.db.scope = scope
        with pytest.raises(SqlError, match="SNAPSHOT_NOT_FOUND"):
            (app.validate if validation else app.schedule)()
        assert app.db.reads == (["gzip"] if validation else [])
        app.journal.assert_not_called()
        assert not pair.reused


@pytest.mark.parametrize("blob", [compress(RAW + b" "), compress(b"wrong"), compress(RAW)[:-1], None])
def test_initial_gzip_must_pass_limit_hash_and_trailer_before_reuse(app, blob):
    app.db.blob = blob
    with store.paired_replay(app.services) as pair, pytest.raises(SqlError, match=REBUILD):
        try:
            app.schedule()
        finally:
            assert pair.compressed_sha is pair.snapshot is None
            app.rebuild.assert_not_called()


@pytest.mark.parametrize(
    "field,value,code",
    [
        ("blob", compress(RAW, mtime=1), REBUILD),  # same raw data, different compressed bytes
        ("blob", compress(b"changed", mtime=0), REBUILD),
        ("blob", None, REBUILD),
        ("content_sha", "e" * 64, REBUILD),
        ("SourceRunId", "RUN-" + "b" * 64, REBUILD),
        ("PolicyId", "POL-" + "b" * 64, REBUILD),
        ("Namespace", "LIVE", REBUILD),
        ("CensusJobs", 2, REBUILD),
        ("AdmittedJobs", True, REBUILD),
        ("ProjectionManifestSha", "e" * 64, "PROJECTION_READBACK_MISMATCH"),
    ],
)
def test_validation_rechecks_payload_identity_and_headers(app, field, value, code):
    with store.paired_replay(app.services) as pair:
        app.schedule()
        pair.validating = True
        if field in app.db.fields:
            app.db.fields[field] = value
        else:
            setattr(app.db, field, value)
        with pytest.raises(SqlError, match=code):
            app.validate()
        assert app.db.reads == ["gzip", "hash"]
        app.journal.assert_not_called()
        assert not pair.reused


def test_matching_compressed_hash_does_not_authorize_a_different_cached_payload(app):
    with store.paired_replay(app.services) as pair:
        app.schedule()
        app.snapshot.payload = Payload(b"changed after scheduling")
        pair.validating = True
        with pytest.raises(SqlError, match=REBUILD):
            app.validate()
        app.journal.assert_not_called()
        assert not pair.reused


@pytest.mark.parametrize("change", ["receipt", "code", "manifest"])
def test_valid_hash_still_requires_fresh_sealed_lineage(app, change):
    with store.paired_replay(app.services) as pair:
        app.schedule()
        pair.validating = True
        if change == "receipt":
            app.journal.return_value.entries[0]["receipt_sha"] = "b" * 64
        elif change == "code":
            app.evidence.code_ref = "different revision"
        else:
            app.evidence.manifest += b" "
        with pytest.raises(SqlError, match=REBUILD):
            app.validate()
        assert app.db.reads == ["gzip", "hash"] and not pair.reused


@pytest.mark.parametrize("failure", [None, "CONTENDED", "SQL_UNAVAILABLE"])
def test_hash_reuse_stops_before_status_save_even_on_validation_errors(app, failure):
    from focus.orchestration import Pipeline

    step = SimpleNamespace(name="validate_executable", needs=(), after=())
    row = SimpleNamespace(name=step.name, status="pending")
    worker = Mock(spec=Pipeline, pid="pipeline", role="app")
    worker.steps.return_value = [row]

    def validating(spec, current):
        assert store._paired.get().validating
        if failure:
            raise SqlError(failure)
        app.validate()

    def save():
        assert not store._paired.get().validating
        app.validate()  # any lookup during reporting must re-read and rebuild
        return {"state": "running"}

    worker.run_step.side_effect = validating
    worker._save.side_effect = save
    with store.paired_replay(app.services) as pair:
        app.schedule()
        if failure == "SQL_UNAVAILABLE":
            with pytest.raises(SqlError, match=failure):
                Pipeline._run_selected(worker, [step], paired=pair)
        else:
            result = Pipeline._run_selected(worker, [step], paired=pair)
            assert result["status"] == ("blocked" if failure else "ok")
        assert app.db.reads == (["gzip", "gzip"] if failure else ["gzip", "hash", "gzip"])
        assert app.rebuild.call_count == 2
