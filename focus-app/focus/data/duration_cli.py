"""Read verified source-run statistics or a single diagnostic clock episode."""

from dataclasses import fields
from fractions import Fraction
from hashlib import sha256

from focus.codec import canonical_bytes, decode_canonical, strict_loads
from focus.commands import InvalidArguments, _guard, _Parser
from focus.config import load_settings
from focus.data.capture_journal import read_inputs
from focus.data.dense_snapshot import document as snapshot_document
from focus.data.duration_gauge import DurationStatistic, display_minutes, episode_metrics
from focus.data.duration_projection import EPISODES, STATISTICS
from focus.data.fixture_access import fixture_store, in_scope
from focus.data.projections import ProjectionManifest
from focus.data.snapshot_store import Snapshots
from focus.data.source_store import Sources
from focus.data.sql import SqlError
from focus.ids import require_id


def _show(value):
    return format(display_minutes(value), ".6f") if isinstance(value, Fraction) else value


def _episode(run, repo, key):
    capture = read_inputs(run, repo, {"clock_observations"})["clock_observations"]
    if not capture.captured:
        return {"status": "unavailable", "code": "CLOCK_OBSERVATIONS_UNAVAILABLE"}
    metrics = episode_metrics(capture, episode_key=key, cutoff=run.cutoff)
    if not metrics.islands and not (metrics.voided or metrics.invalid):
        return {"status": "invalid", "code": "EPISODE_NOT_FOUND"}
    values = {f.name: _show(getattr(metrics, f.name)) for f in fields(metrics)}
    values["crew_profile"] = {str(k): _show(v) for k, v in metrics.crew_profile.items()}
    return {
        "status": "ok",
        "episode": key,
        "metrics": values,
        "clock_sha": capture.content_sha,
        "boundaries": "UTC epoch microseconds",
    }


def _groups(store, run, evidence):
    snapshots = Snapshots(store)
    snapshot = snapshots.for_run(run.id)
    if snapshot is None:
        return {"status": "unavailable", "code": "SNAPSHOT_UNAVAILABLE"}
    manifest = strict_loads(evidence.manifest)
    record = manifest.get("projection_manifest")
    if record is None:
        return {"status": "unavailable", "code": "DURATION_PROJECTION_DEFERRED"}
    projection = decode_canonical(canonical_bytes(record), ProjectionManifest)
    if snapshot.projection_manifest_sha != projection.sha256:
        raise SqlError("PROJECTION_READBACK_MISMATCH")
    if not {EPISODES, STATISTICS} <= {entry.table for entry in projection.tables}:
        return {"status": "unavailable", "code": "DURATION_PROJECTION_DEFERRED"}
    snapshots.verify(snapshot.id, projection)
    raw = snapshot_document(
        snapshot.payload.raw,
        keep={("sections", "durations", "estimates"), ("sections", "durations", "statistics")},
    )["sections"]["durations"]
    groups = decode_canonical(canonical_bytes(raw["statistics"]), tuple[DurationStatistic, ...])
    blocked = sorted(
        job
        for job, estimate in raw["estimates"].items()
        if any(r.split(":", 1)[0] == "DURATION_UNAVAILABLE" for r in estimate.get("reasons", ()))
    )
    result = {
        "status": "invalid" if blocked else "ok",
        "parity": "ok",
        "snapshot_id": snapshot.id,
        "projection_sha": projection.sha256,
        "unusable_jobs": blocked,
        "groups": [{f.name: _show(getattr(g, f.name)) for f in fields(g)} for g in groups],
    }
    if blocked:
        result["code"] = "DURATION_UNAVAILABLE"
    return result


@_guard
def duration_stats(argv):
    parser = _Parser("duration-stats")
    parser.add_argument("--source-run", required=True)
    parser.add_argument("--episode")
    parser.add_argument("--policy")
    parser.add_argument("--measurement", choices=("elapsed",), default="elapsed")
    parser.add_argument("--json", action="store_true")
    args = parser.parse_args(argv)
    try:
        run_id = require_id(args.source_run, "RUN")
        if args.policy is not None:
            require_id(args.policy, "POL")
        if args.episode is not None and not args.episode.strip():
            raise InvalidArguments()
    except ValueError:
        raise InvalidArguments() from None
    cfg = load_settings()
    missing = {"status": "unavailable", "code": "SOURCE_RUN_UNAVAILABLE"}
    if cfg.role != "source":
        return missing
    store = fixture_store(cfg)
    try:
        if store is None or not in_scope(store, cfg.scope_key, run_id, snapshot=False):
            return missing
        repo = Sources(store)
        run = repo.read_run(run_id)
        if run.status != "COMPLETE" or run.scope != cfg.scope_key:
            return missing
        evidence = repo.read_evidence(run.id)
        if not evidence.manifest or sha256(evidence.manifest).hexdigest() != run.manifest_sha:
            raise SqlError("DATASET_HASH_MISMATCH")
        if args.policy is not None and args.policy != evidence.policy_id:
            return {"status": "invalid", "code": "POLICY_MISMATCH"}
        detail = _episode(run, repo, args.episode) if args.episode else _groups(store, run, evidence)
        return {
            "run_id": run.id,
            "manifest_sha": run.manifest_sha,
            "policy_id": evidence.policy_id,
            "cutoff": run.cutoff,
            **detail,
        }
    except SqlError as exc:
        if exc.code == "DURATION_SQL_PARITY_DRIFT":
            return {"status": "invalid", "parity": "drift", "code": exc.code, "run_id": run_id}
        return {
            "status": "unavailable"
            if exc.code in {"SQL_UNAVAILABLE", "REPOSITORY_UNAVAILABLE"}
            else "error",
            "code": exc.code,
        }
