"""Retention policy. Preview by default. No stage-20 command can target a live database."""

from dataclasses import dataclass

from focus.codec import Record
from focus.commands import _guard, _Parser
from focus.config import load_settings
from focus.data.fixture_access import fixture_store
from focus.data.fixture_store import FixtureStore
from focus.data.retention_store import PurgeReceipt, purge
from focus.data.runtime_store import RuntimeRepositories
from focus.data.sql import SqlError
from focus.data.sql_store import SqlStore
from focus.ids import digest_id
from focus.runtime import build_services
from focus.timebase import as_utc

KINDS = ("PLAN_READ_MODEL", "SNAPSHOT_PROJECTION", "EVALUATION_EVIDENCE", "ALL")


@dataclass(frozen=True, slots=True)
class RetentionRunReceipt(Record):
    id: str
    kind: str
    applied: bool
    eligible: int
    deleted: int
    receipts: tuple[PurgeReceipt, ...]
    excluded_legacy_days: tuple[tuple[str, int], ...]


def run(services, kind="ALL", apply=False, *, key=None) -> RetentionRunReceipt:
    """A pipeline retry uses the same key and recovers each durable receipt."""
    cfg = services.settings
    if cfg.role != "retention":
        raise SqlError("RETENTION_ROLE_REQUIRED")
    if (
        cfg.mode != "fixture"
        or cfg.sql_configured
        and (cfg.sql_host, cfg.sql_port, cfg.sql_database) != ("127.0.0.1", 16393, "FOCUS_VERIFY")
    ):
        raise SqlError("DISPOSABLE_REPLICA_REQUIRED")
    if kind not in KINDS or type(apply) is not bool:
        raise SqlError("INVALID_RETENTION_REQUEST")
    policy = services.policies.planning
    # R10-09. A separate receipt for each procedure. The projection minimum is
    # seven days. The 90-day evidence clock is assigned at evaluation creation.
    calls = (
        (
            "PLAN_READ_MODEL",
            "PurgePlanReadModel",
            policy.int("retention.plan_read_model_keep_days"),
            policy.int("retention.plan_read_model_grace_minutes"),
        ),
        ("PLAN_READ_MODEL", "PurgeTwinCells", policy.int("retention.analytics_keep_days"), None),
        (
            "SNAPSHOT_PROJECTION",
            "PurgeSnapshotProjections",
            policy.int("retention.snapshot_projection_keep_days"),
            None,
        ),
        ("EVALUATION_EVIDENCE", "PurgeEvaluationEvidence", None, None),
    )
    if any(days is not None and days < 7 for _, _, days, _ in calls):
        raise SqlError("RETENTION_TOO_SHORT")
    if calls[0][3] < 0:
        raise SqlError("READ_MODEL_GRACE_INVALID")
    # Immutable v1 still declares these five inputs. D-21 and R02-04
    # exclude those purges. Surface them explicitly for operators auditing
    # older bundles, without scheduling any corresponding deletion.
    excluded = (
        (
            ("source_rows", policy.int("retention.unreferenced_source_rows_keep_days")),
            ("candidates", policy.int("retention.candidate_keep_days")),
            ("worker_runs", policy.int("retention.worker_run_keep_days")),
            ("delivered_outbox", policy.int("retention.outbox_keep_days_after_delivery")),
            ("source_minimum", policy.int("retention.minimum_keep_days")),
        )
        if "retention.candidate_keep_days" in policy.values
        else ()
    )
    now = as_utc(services.clock.now())
    store = services.repositories.plans.store
    # A test or embedded worker can inject a repository independently of cfg.
    # Check the actual connection target before the first purge or ledger write.
    if isinstance(store, SqlStore):
        bound = store.factory.settings
        if bound.mode != "fixture" or (bound.sql_host, bound.sql_port, bound.sql_database) != (
            "127.0.0.1",
            16393,
            "FOCUS_VERIFY",
        ):
            raise SqlError("DISPOSABLE_REPLICA_REQUIRED")
    elif not isinstance(store, FixtureStore):
        raise SqlError("REPOSITORY_UNAVAILABLE")
    receipts = tuple(
        purge(
            store,
            cfg.scope_key,
            policy.policy_id,
            part,
            proc,
            days,
            grace,
            apply,
            now,
            ("pipeline", key) if key else ("command", now),
        )
        for part, proc, days, grace in calls
        if kind in (part, "ALL")
    )
    return RetentionRunReceipt(
        digest_id("RET", tuple(item.id for item in receipts)),
        kind,
        apply,
        sum(item.eligible for item in receipts),
        sum(item.deleted for item in receipts),
        receipts,
        excluded,
    )


@_guard
def cli_retention(argv):
    parser = _Parser("retention")
    parser.add_argument("--kind", choices=KINDS, default="ALL")
    parser.add_argument("--apply", action="store_true")
    args = parser.parse_args(argv)
    cfg = load_settings()
    if cfg.role != "retention":
        return {"status": "unavailable", "code": "RETENTION_ROLE_REQUIRED"}
    store = fixture_store(cfg)
    if store is None:
        return {"status": "unavailable", "code": "DISPOSABLE_REPLICA_REQUIRED"}
    try:
        services = build_services(cfg, repositories=RuntimeRepositories(store))
        return {"status": "ok", "receipt": run(services, args.kind, args.apply)}
    except SqlError as exc:
        return {"status": "error", "code": exc.code}
