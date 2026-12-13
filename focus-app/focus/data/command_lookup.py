"""Read the work coordinates of one finalized plan for a floor report.

These queries use the source worker's sealed, read-back projections. A SQL
worker retrieves at most two jobs, one phase and two possible people, even
for a fleet-sized cut. No mutable head can substitute another snapshot.
"""

from dataclasses import dataclass
from datetime import date, datetime

from focus.codec import canonical_bytes, decode_canonical, strict_loads
from focus.data.fixture_store import FixtureStore
from focus.data.projections import ProjectionManifest, verify_projections
from focus.data.publication_store import accepted_plan, finalization, find_stage
from focus.data.sql import SqlError
from focus.ids import JobKey, PersonKey, PhaseKey, require_id


@dataclass(frozen=True, slots=True)
class WorkRefs:
    source_run_id: str
    jobs: dict[str, tuple[JobKey, str | None]]
    phase: PhaseKey | None
    person: PersonKey | None


def _check(ok):
    if not ok:
        raise SqlError("WORK_REFERENCE_MISMATCH")


def _cut(services, plan_id):
    cfg = services.settings
    scope, plans = cfg.scope_key, services.repositories.plans
    plan = accepted_plan(plans, scope, plan_id)
    final = finalization(plans, scope, "EXECUTABLE", plan_id)
    stage = find_stage(plans, scope, stage_id=plan.stage_id)
    proof = plans.validation(scope, plan.readback_validation_id)
    policy = services.policies.planning
    _check(
        final
        and final[1] >= plan.accepted_at
        and stage
        and stage.candidate == plan.candidate_id == proof.candidate_id
        and stage.purpose == plan.purpose == "EXECUTABLE"
        and stage.namespace == cfg.mode.upper()
        and not (cfg.mode == "live" and plan.key_id.startswith("TEST-"))
        and proof.stage_id == plan.stage_id
        and proof.kind == "READBACK"
        and proof.valid
        and not proof.violations
        and not proof.required_skips
        and proof.content_sha == stage.sha == plan.content_sha
        and proof.policy_sha == stage.policy_sha == policy.semantic_sha
    )
    return _sealed(services, stage.source, proof.snapshot_sha)


def _sealed(services, source, snapshot_sha=None):
    cfg = services.settings
    evidence = services.repositories.sources.read_evidence(source)
    manifest = strict_loads(evidence.manifest)
    _check(
        manifest["run_id"] == source
        and manifest["scope_key"] == cfg.scope_key
        and manifest["policy_id"] == evidence.policy_id == services.policies.planning.policy_id
        and manifest["mode"] == cfg.mode.upper()
        and snapshot_sha in (None, manifest["snapshot"]["content_sha"])
    )
    projection = decode_canonical(canonical_bytes(manifest["projection_manifest"]), ProjectionManifest)
    _check(manifest["snapshot"]["projection_manifest_sha"] == projection.sha256)
    return (
        require_id("SNP-" + manifest["snapshot"]["content_sha"], "SNP"),
        source,
        projection,
        datetime.fromisoformat(manifest["cutoff_utc"]),
    )


_JOB = (
    "JobId",
    "Site",
    "Program",
    "LineNumber",
    "Soi",
    "Revision",
    "Operation",
    "EffectiveFromDate",
    "EffectiveToDate",
    "Team",
)
_PHASE = ("PhaseId", "JobId", "PhaseKind", "Ordinal")
_PERSON = ("PersonId", "BemsId", "Namespace", "IsSynthetic")


def _rows(services, plan_id, cut, job_ids, phase_id, person_ids):
    cfg = services.settings
    store = services.repositories.plans.store
    sid, source, manifest, _ = cut
    expected = (source, cfg.mode.upper(), services.policies.planning.policy_id, manifest.sha256)
    if isinstance(store, FixtureStore):
        record = store.get("artifact:" + sid)
        _check(record and record["scope"] == cfg.scope_key)
        fields = record["fields"]
        _check(
            tuple(fields[k] for k in ("SourceRunId", "Namespace", "PolicyId", "ProjectionManifestSha"))
            == expected
        )
        rows = record["rows"]
        verify_projections(rows, sid, manifest)

        def selected(table, columns, ids):
            return [
                tuple(row[k] for k in columns)
                for row in rows["focus." + table]
                if row[columns[0]] in ids
            ]

        return (
            selected("SnapshotJob", _JOB, job_ids),
            selected("SnapshotPhase", _PHASE, (phase_id,)) if phase_id else [],
            selected("SnapshotPerson", _PERSON, person_ids) if person_ids else [],
        )

    with store.transaction() as cur:
        if plan_id is None:
            cur.execute(
                f"""SELECT s.SourceRunId,s.Namespace,s.PolicyId,s.ProjectionManifestSha,r.ScopeKey
                    FROM {store.resolve("focus.SourceRun")} r
                    JOIN {store.resolve("focus.Snapshot")} s ON r.SourceRunId=s.SourceRunId
                    WHERE r.SourceRunId=%s AND r.Status='COMPLETE' AND r.ScopeKey=%s
                      AND s.SnapshotId=%s AND s.ContentSha=%s""",
                (source, cfg.scope_key, sid, sid[4:]),
            )
        else:
            cur.execute(
                f"""SELECT s.SourceRunId,s.Namespace,s.PolicyId,s.ProjectionManifestSha,p.ScopeKey
                    FROM {store.resolve("focus.PublishedPlan")} p
                    JOIN {store.resolve("focus.Snapshot")} s ON p.SnapshotId=s.SnapshotId
                        AND p.PolicyId=s.PolicyId AND p.SourceRunId=s.SourceRunId
                    WHERE p.PlanId=%s AND p.ScopeKey=%s AND s.SnapshotId=%s AND s.ContentSha=%s""",
                (plan_id, cfg.scope_key, sid, sid[4:]),
            )
        _check(cur.fetchone() == (*expected, cfg.scope_key))

        def selected(table, columns, ids):
            if not ids:
                return []
            placeholders = ",".join(["%s"] * len(ids))
            cur.execute(
                f"SELECT {','.join(columns)} FROM {store.resolve('focus.' + table)} "
                f"WHERE SnapshotId=%s AND {columns[0]} IN ({placeholders})",
                (sid, *ids),
            )
            return cur.fetchall()

        return (
            selected("SnapshotJob", _JOB, job_ids),
            selected("SnapshotPhase", _PHASE, (phase_id,)) if phase_id else [],
            selected("SnapshotPerson", _PERSON, person_ids),
        )


def _date(value):
    return date.fromisoformat(value) if isinstance(value, str) else value


def work_refs(services, plan_id, job_ids, phase_id=None, person=None, *, reported_at=None) -> WorkRefs:
    """No lookup by unqualified SOI. Verify the typed identity on readback."""
    if services.settings.role != "evaluator":
        raise SqlError("ROLE_MISMATCH")
    _check(1 <= len(job_ids) <= 2)
    ids = tuple(require_id(k, "JOB") for k in job_ids)
    if phase_id is not None:
        require_id(phase_id, "PHS")
    people = tuple(PersonKey(person, n).id for n in ("BEMS", "fixture-demo")) if person else ()
    cut = _cut(services, plan_id)
    jobs, phases, workers = _rows(services, plan_id, cut, ids, phase_id, people)
    # New work can enter during a shift. Resolve *all* coordinates against
    # one newer promoted source, only when the job is absent from the plan.
    # Never switch cuts to bypass team scope on a known job.
    if reported_at is not None and not any(row[0] == ids[0] for row in jobs):
        sources, scope = services.repositories.sources, services.settings.scope_key
        head = sources.head(scope)
        if (
            head
            and head.run_id != cut[1]
            and head.updated_at <= reported_at
            and cut[3] <= head.cutoff_utc <= reported_at
        ):
            run = sources.read_run(head.run_id)
            _check(
                run.status == "COMPLETE"
                and run.scope == scope
                and run.capture_end
                and run.capture_end <= reported_at
                and run.cutoff == head.cutoff_utc
            )
            cut = _sealed(services, head.run_id)
            _check(cut[3] == head.cutoff_utc)
            jobs, phases, workers = _rows(services, None, cut, ids, phase_id, people)
            _check(sources.head(scope) == head)
    found = {}
    for ident, site, program, line, soi, revision, operation, start, end, team in jobs:
        key = JobKey(site, program, line, soi, revision, operation, _date(start), _date(end))
        _check(
            key.id == ident
            and ident in ids
            and ident not in found
            and (site, program) == (services.settings.site, services.settings.program)
        )
        found[ident] = (key, team)
    work = who = None
    for ident, job, kind, ordinal in phases:
        if job == ids[0] and kind != "RELEASE" and job in found:
            work = PhaseKey(found[job][0], kind, ordinal)
            _check(work.id == ident == phase_id)
    if len(workers) == 1:
        ident, native, namespace, synthetic = workers[0]
        who = PersonKey(native, namespace)
        _check(who.id == ident and ident in people and not synthetic)
    return WorkRefs(cut[1], found, work, who)
