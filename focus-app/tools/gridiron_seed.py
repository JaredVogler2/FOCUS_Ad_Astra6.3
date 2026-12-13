"""Load only verified synthetic league history on a disposable local SQL Server.

The test administrator installs synthetic plan prerequisites in this isolated
database. These are historical membership checks, never solver validation or
a usable production publication. An ephemeral evaluator alone appends actual
evaluations and observation evidence. No Gridiron table is written here.
"""

from __future__ import annotations

import importlib
import os
import secrets
from base64 import b64encode
from collections import defaultdict
from contextlib import contextmanager
from datetime import timedelta
from decimal import Decimal
from hashlib import sha256
from types import SimpleNamespace
from uuid import uuid4

from focus.calendar import parse_shift_id
from focus.codec import canonical_bytes, content_sha256
from focus.config import Secret
from focus.contracts.events import _FEEDS, FeedReceipt, ObservationRun
from focus.contracts.planning import CheckCoverage, PublishedPlan, ValidationReceipt
from focus.contracts.runs import SourceDataset, SourceRun
from focus.data.history_store import History
from focus.data.observation_store import Observations
from focus.data.payloads import encode_payload
from focus.data.plan_store import Plans, projection_sha
from focus.data.runtime_store import PipelineRequest, Pipelines, StepDefinition
from focus.data.source_store import Sources
from focus.data.sql import SqlConnectionFactory, SqlError, bulk_insert
from focus.data.sql_store import SqlStore
from focus.duration_migration import current_catalog
from focus.ids import digest_id
from focus.migrations import build_baseline, verify_catalog
from focus.performance.details import keep_days
from focus.publication.signing import SigningKey, display_envelope, plan_envelope, sign

LABEL = "gridiron_demo"
VERSION = "gridiron-history-fixture"


def disposable_settings():
    required = {
        "FOCUS_MODE": "fixture",
        "FOCUS_CONTRACT_SQL": "1",
        "FOCUS_VERIFY_DB": "FOCUS_VERIFY",
        "FOCUS_VERIFY_PORT": "16393",
    }
    if not os.environ.get("FOCUS_VERIFY_PASSWORD") or any(
        os.environ.get(k) != v for k, v in required.items()
    ):
        raise SqlError("DISPOSABLE_REPLICA_REQUIRED")
    # This helper ignores operational SQL connection variables and uses a fixed
    # loopback address, database, port and login.
    return importlib.import_module("evidence.04.rehearse").settings(os.environ)


class _Bound(SqlStore):
    """Use one transaction for the entire import, including its temporary user."""

    def __init__(self, store, cur):
        super().__init__(store.factory, store.catalog)
        self.cur = cur

    @contextmanager
    def transaction(self):
        yield self.cur


def _guard(cur, root, demo, last):
    cur.execute(
        "SELECT DB_NAME(), USER_NAME(), ORIGINAL_LOGIN(), CONVERT(int,SERVERPROPERTY('ProductMajorVersion')),compatibility_level FROM sys.databases WHERE database_id=DB_ID()"
    )
    if cur.fetchone() != ("FOCUS_VERIFY", "dbo", "sa", 16, 160):
        raise SqlError("DISPOSABLE_REPLICA_REQUIRED")
    verify_catalog(cur, current_catalog(root, build_baseline(root)))
    cur.execute(
        "SELECT 1 FROM focus.SourceRun WITH (UPDLOCK,HOLDLOCK) WHERE Mode<>'FIXTURE' OR CodeRef<>%s OR ScopeKey<>%s",
        (LABEL, demo.scope),
    )
    if cur.fetchone():
        raise SqlError("NON_DEMO_DATABASE")
    cur.execute("SELECT Version,PlanId FROM focus.PlanHeadHistory ORDER BY Version")
    history = cur.fetchall()
    if history != [(n, demo.plans[n][0]) for n in range(1, min(last, len(history)) + 1)]:
        raise SqlError("NON_DEMO_OR_NEWER_HISTORY")
    return len(history)


def _authority(store, demo, week, snapshot):
    people = [
        {
            "SnapshotId": snapshot,
            "PersonId": p["person_id"],
            "Namespace": "fixture-demo",
            "BemsId": "DEMO-GR-" + p["code"],
            "Origin": "FIXTURE_DEMO",
            "IsSynthetic": False,
            "PurposeScope": "ANY",
            "InRoster": True,
            "InAssignment": True,
            "InInference": False,
            "InAttendance": False,
            "IsConflicted": False,
        }
        for p in demo.league["people"]
    ]
    authority = [
        {
            "SnapshotId": snapshot,
            "PersonId": r["person_id"],
            "InferenceIsTie": False,
            "InferenceIsStale": False,
            "EffectiveTeam": r["effective_team"],
            "EffectiveBasis": "EFFECTIVE_ASSIGNMENT",
        }
        for r in demo.out.tables["SnapshotTeamAuthority"]
        if r["week"] == week
    ]
    for name, rows in (("SnapshotPerson", people), ("SnapshotTeamAuthority", authority)):
        bulk_insert(store.cur, store.catalog, "focus." + name, rows, columns=rows[0].keys())


def _source(store, demo, key, payload, stamp):
    sources = Sources(store)
    run = digest_id("RUN", (demo.scope, key))
    sources.begin(
        SourceRun(run, demo.scope, key, "FIXTURE", "CAPTURING", stamp, stamp, None, (), None),
        policy_id=demo.planning.policy_id,
        code_ref=LABEL,
        actor="fixture",
    )
    ds = SourceDataset(
        digest_id("DS", (run, "cs_windows")),
        run,
        "cs_windows",
        "fixture.gridiron_demo",
        True,
        "CERTIFIED_EMPTY",
        0,
        content_sha256(LABEL),
        content_sha256(()),
        sha256(b"").hexdigest(),
        stamp,
        "UTC",
        None,
    )
    sources.put_dataset(ds, None, receipt=canonical_bytes({"fixture": LABEL}))
    manifest = canonical_bytes({"fixture": payload, "source_sha": ds.content_sha})
    sources.complete(run, manifest, Decimal(0))
    return run, sha256(manifest).hexdigest()


def _columns(row):
    return {"".join(word.capitalize() for word in k.split("_")): v for k, v in row.items()}


def _projection(demo, plan, goals):
    tables = demo.out.tables
    members = defaultdict(set)
    crew = []
    for c in tables["PlanCrewMember"]:
        if c["plan_id"] != plan:
            continue
        members[c["assignment_id"]].add(c["person_id"])
        crew.append({**_columns(c), "QualificationSha": content_sha256((LABEL, c["person_id"]))})
    assignments = []
    expected = {(g.team, g.shift_id, u.phase.id, u.segment): u for g in goals for u in g.units}
    for a in tables["PlanAssignment"]:
        if a["plan_id"] != plan:
            continue
        _, day, number = parse_shift_id(a["shift_id"])
        unit = expected.pop((a["team"], a["shift_id"], a["phase_id"], a["segment_ordinal"]))
        minutes = a["elapsed_minutes"] * a["crew_size"]
        if (
            len(members.pop(a["assignment_id"])) != a["crew_size"]
            or unit.job.id != a["job_id"]
            or unit.standard_person_minutes != minutes
        ):
            raise SqlError("DEMO_MEMBERSHIP_MISMATCH")
        assignments.append(
            {
                **_columns(a),
                "ShiftDate": day,
                "ShiftNumber": number,
                "StandardPersonMinutesDisplay": Decimal(minutes),
                "DurationBasis": "FLOW_STANDARD",
                "Conditional": False,
            }
        )
    if expected or members:
        raise SqlError("DEMO_MEMBERSHIP_MISMATCH")
    return {"PlanAssignment": assignments, "PlanCrewMember": crew}


def _plan(store, demo, week, secret):
    plan, key, payload, key_id = demo.plans[week]
    scope = demo.scope
    plans = Plans(store)
    goals = tuple(g for g in demo.out.tables["FrozenGoal"] if g.plan_id == plan)
    stamp = min(g.window.start for g in goals) - timedelta(minutes=5)
    model = _projection(demo, plan, goals)
    n = len(model["PlanAssignment"])
    aircraft = len({a["LineNumber"] for a in model["PlanAssignment"]})
    projection = projection_sha(plan, model)
    run, source_sha = _source(store, demo, key, payload, stamp)
    snapshot = plans.put_snapshot(
        scope,
        encode_payload((LABEL, plan)),
        {
            "SourceRunId": run,
            "PolicyId": demo.planning.policy_id,
            "Namespace": "FIXTURE",
            "CensusAircraft": aircraft,
            "CensusJobs": n,
            "AdmittedJobs": n,
            "BlockedJobs": 0,
            "QuarantinedJobs": 0,
            "ExcludedJobs": 0,
        },
    )
    if isinstance(store, _Bound):
        _authority(store, demo, week, snapshot)
    candidate = plans.put_candidate(
        scope,
        encode_payload(payload),
        {
            "SnapshotId": snapshot,
            "PolicyId": demo.planning.policy_id,
            "Purpose": "EXECUTABLE",
            "Mode": "FULL_SOLVE",
            "AlgorithmVersion": VERSION,
            "StopReason": "MOVE_LIMIT",
            "SolverStatus": "DISABLED",
            "GlobalOptimalityProven": False,
            "Seed": demo.seed,
            "BudgetSeconds": 1,
            "ElapsedMs": 0,
            "AircraftTotal": aircraft,
            "CostKnownAircraft": 0,
            "CostUnknownAircraft": aircraft,
            "NvaMinutes": 0,
            "OvertimeMinutes": 0,
            "CrewChanges": 0,
            "UnplacedForCapacity": 0,
            "DefendedCommitments": 0,
            "ExactCommitments": 0,
            "CostSteering": "none",
        },
    )
    policy = demo.planning.semantic_sha
    raw = canonical_bytes(payload)

    def check(kind, stage=None):
        data = plans.read_stage(scope, stage) if stage else plans.read_candidate(scope, candidate)
        if data != raw or sha256(data).hexdigest() != candidate[4:]:
            raise SqlError("DEMO_HISTORY_BYTES_MISMATCH")
        tag = "SYNTHETIC_HISTORY_ONLY"
        receipt = ValidationReceipt(
            digest_id("VAL", (plan, kind)),
            candidate,
            stage,
            kind,
            snapshot[4:],
            policy,
            candidate[4:],
            candidate[4:],
            VERSION,
            {tag: n},
            {
                tag: CheckCoverage(
                    n, "CHECKED", True, "Synthetic history only. Fixture bytes and crew membership."
                )
            },
            (),
            0,
            True,
        )
        plans.record_validation(scope, receipt, stamp)
        return receipt.id

    check("FINAL")
    check("DETACHED")
    stage = plans.stage(scope, candidate, "EXECUTABLE", policy, key, raw, stamp)
    readback = check("READBACK", stage)
    signer = SigningKey(key_id, secret, "fixture")
    signature = sign(plan_envelope(scope, "EXECUTABLE", source_sha, policy, candidate[4:]), signer)
    published = PublishedPlan(
        plan,
        stage,
        candidate,
        readback,
        scope,
        "EXECUTABLE",
        candidate[4:],
        key_id,
        b64encode(signature).decode(),
        projection,
        LABEL,
        stamp,
    )
    plans.accept(published, goals)
    plans.write_read_model(
        scope, plan, model, key_id, sign(display_envelope(plan, projection), signer), stamp
    )
    plans.finalize(scope, plan, week - 1, stamp)


def _watermark(store, demo):
    observations = Observations(store)
    batch = observations.append(demo.scope, tuple(demo.out.tables["DefectEvidence"]))
    if batch.conflicts or batch.inserted + batch.duplicates != batch.offered:
        raise SqlError("DEMO_EVIDENCE_CONFLICT")
    (receipt,) = demo.out.tables["ObservationFeedReceipt"]
    watermark = receipt.covered_through_utc
    receipts = tuple(
        receipt
        if name == receipt.feed
        else FeedReceipt(name, "NOT_PROBED", False, 0, 0, 0, 0, None, content_sha256(()))
        for name in sorted(_FEEDS)
    )
    observations.record_observation_run(
        ObservationRun(demo.scope, watermark, "FIXTURE", receipts), 0, watermark
    )
    # A single synthetic evaluate step, never a pre-shift scheduler run.
    raw = canonical_bytes({"fixture": LABEL, "evaluated_through_utc": watermark})
    pipelines = Pipelines(store)
    request = PipelineRequest(
        demo.scope,
        LABEL,
        watermark.date(),
        1,
        watermark + timedelta(minutes=20),
        watermark,
        "AUTO",
        20,
        raw,
        LABEL,
    )
    step = StepDefinition("evaluate", 1, "evaluator")
    if not pipelines.ensure(request, (step,)):
        lease = pipelines.claim(
            demo.scope,
            request.pipeline_id,
            step,
            role="evaluator",
            owner=LABEL,
            expected_version=1,
            lease_seconds=300,
            max_attempts=3,
        )
        pipelines.complete(lease, sha256(raw).hexdigest(), raw, 0)


def _evaluate(store, demo, last, corrected):
    cur = store.cur
    principal = "fixture_evaluator_" + uuid4().hex
    cur.execute(
        f"CREATE USER [{principal}] WITHOUT LOGIN; ALTER ROLE focus_evaluator ADD MEMBER [{principal}]"
    )
    cur.execute(f"EXECUTE AS USER = '{principal}'")
    cur.execute("SELECT IS_ROLEMEMBER('focus_evaluator'), IS_MEMBER('db_owner')")
    if cur.fetchone() != (1, 0):
        raise SqlError("EVALUATOR_ROLE_REQUIRED")
    history = History(store)
    plans = {demo.plans[n][0] for n in range(1, last + 1)}
    keep = keep_days(SimpleNamespace(policies=SimpleNamespace(grading=demo.grading)))
    cur.execute(
        "SELECT EvaluationId,EvidenceSha FROM focus.Evaluation WHERE ScopeKey=%s", (demo.scope,)
    )
    existing = dict(cur.fetchall())
    current = {}
    evaluations = {}
    for e, evidence in demo.out.evaluations:
        shift = evidence["shift"]
        if shift.plan_of_record_id not in plans or not corrected and e.revision > 1:
            continue
        evaluations[e.evaluation_id] = e.evidence_sha
        current[e.team, e.shift_id] = e.evaluation_id
        if e.evaluation_id in existing:
            if existing.pop(e.evaluation_id) != e.evidence_sha:
                raise SqlError("DEMO_EVIDENCE_CONFLICT")
            continue
        history.append_evaluation(e, e.revision - 1, evidence, keep, e.knowledge_time_utc, shift)
    if existing:
        raise SqlError("NON_DEMO_OR_NEWER_HISTORY")
    cur.execute(
        "SELECT EvaluationId,EvidenceSha FROM focus.Evaluation WHERE ScopeKey=%s", (demo.scope,)
    )
    if dict(cur.fetchall()) != evaluations:
        raise SqlError("DEMO_EVIDENCE_CONFLICT")
    cur.execute(
        "SELECT Team,ShiftId,EvaluationId FROM focus.TeamShiftPerformance WHERE ScopeKey=%s",
        (demo.scope,),
    )
    if {(t, s): ev for t, s, ev in cur.fetchall()} != current:
        raise SqlError("DEMO_CURRENT_REVISIONS_MISMATCH")
    if last == len(demo.plans):
        _watermark(store, demo)
    cur.execute("REVERT")
    cur.execute(f"DROP USER [{principal}]")


def seed_disposable(demo, expected, *, through_week=None, corrected=True, on_plan=None):
    """Optional SQL test hook runs immediately after each newly finalized demo week.

    The outer transaction is still active. Use the bound store for readback,
    and always revert any temporary test role before returning.
    """
    cfg = disposable_settings()
    last = len(demo.plans) if through_week is None else through_week
    if (
        not 1 <= last <= len(demo.plans)
        or demo.scope != cfg.scope_key
        or not demo.out.sql
        or demo.out.close() != expected
    ):
        raise SqlError("INVALID_DEMO_SELECTION")
    admin = SqlStore(SqlConnectionFactory(cfg))
    with admin.transaction() as cur:
        prior = _guard(cur, cfg.app_root, demo, last)
        store = _Bound(admin, cur)
        sources = Sources(store)
        sources.register(demo.planning)
        sources.register(demo.grading)
        # No operational signing key, no private fixture data stored in git.
        secret = Secret(secrets.token_hex(32))
        for n in range(prior + 1, last + 1):
            _plan(store, demo, n, secret)
            if on_plan is not None:
                on_plan(n, store)
        _evaluate(store, demo, last, corrected)
