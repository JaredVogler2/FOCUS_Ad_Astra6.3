"""Retention is preview-only by default. The purge procedure owns its receipt."""

from dataclasses import replace

from focus import retention as ledger
from focus.clock import FixedClock
from focus.data.sql import SqlError

MIN_KEEP_DAYS = 7


def keep_days(services):
    days = services.policies.grading.int("performance.evidence_retention_days")
    if days < MIN_KEEP_DAYS:
        raise SqlError("KEEP_DAYS_TOO_SHORT", 51807)
    return days


def retention(services, *, apply=False, keep_days=None, as_of=None, key=None):
    days = services.policies.grading.int("performance.evidence_retention_days")
    if days < MIN_KEEP_DAYS:
        raise SqlError("KEEP_DAYS_TOO_SHORT", 51807)
    if keep_days is not None and keep_days != days:
        raise SqlError("RETENTION_POLICY_MISMATCH")
    if as_of is not None:
        services = replace(services, clock=FixedClock(as_of))
    run = ledger.run(services, "EVALUATION_EVIDENCE", apply, key=key)
    receipt = run.receipts[0]
    return {
        "applied": run.applied,
        "keep_days": days,
        "eligible": run.eligible,
        "deleted": run.deleted,
        "receipt_id": receipt.id,
        "kept": receipt.details,
        "surface": "DETAILS_EXPIRED",
    }
