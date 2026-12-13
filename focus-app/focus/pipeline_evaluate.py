"""Collect dated evidence independently and bind evaluation to that exact run."""

from collections import Counter
from contextlib import contextmanager

from focus.codec import canonical_bytes, content_sha256, strict_loads
from focus.data.observation_store import ObservationRun, Observations
from focus.data.runtime_store import PipelineRequest
from focus.data.sql import SqlError
from focus.ids import digest_id
from focus.performance import actuals
from focus.pipeline_source import pipeline_store, verify_input
from focus.runtime import RepositoryUnavailable, Services


@contextmanager
def _repository(services: Services):
    try:
        yield Observations(pipeline_store(services))
    except SqlError as exc:
        if exc.code in {"SQL_UNAVAILABLE", "SQL_NOT_CONFIGURED", "REPOSITORY_UNAVAILABLE"}:
            raise RepositoryUnavailable from None
        raise


def _collection(run: ObservationRun) -> dict:
    return {
        "observation_run_id": run.id,
        "as_of": run.as_of.isoformat().replace("+00:00", "Z"),
        "content_sha": content_sha256(run),
        "feeds": {
            item.feed: {
                "status": item.status,
                "required": item.required,
                "complete": item.complete,
                "covered_through_utc": item.covered_through_utc,
                "rows_seen": item.rows_seen,
                "admitted": item.admitted,
                "duplicates": item.duplicates,
                "quarantined": item.quarantined,
                "reason": item.reason,
            }
            for item in run.receipts
        },
    }


def collect_step(services: Services, request: PipelineRequest) -> dict:
    """A fresh collection never changes the frozen plan or reruns scheduling."""
    verify_input(services, request, part="evaluate")
    with _repository(services):
        run = actuals.collect_observations(services.settings.mode, request.cutoff, services=services)
    return _collection(run)


def evaluate_step(services: Services, request: PipelineRequest, collection: dict) -> dict:
    """Verify the lease's exact input receipt and its sealed batch, never the moving head."""
    settings = services.settings
    if settings.role != "evaluator":
        raise SqlError("ROLE_MISMATCH")
    if request.scope != settings.scope_key:
        raise SqlError("SCOPE_MISMATCH")
    if settings.mode == "live" and (
        not settings.ci_ref_protected or settings.ci_code_ref != request.code_ref
    ):
        raise SqlError("UNPROTECTED_CODE_REF")
    body = strict_loads(request.payload)
    if (
        body.get("part") != "evaluate"
        or body.get("grading_policy_id") != services.policies.grading.policy_id
        or body.get("source_mode") != settings.mode
    ):
        raise SqlError("INVALID_PIPELINE_INPUT")
    expected = digest_id("OBR", (request.scope, request.cutoff, settings.mode.upper()))
    with _repository(services) as repo:
        run = repo.read_run(request.scope, expected)
    if (
        not run
        or run.id != expected
        or canonical_bytes(_collection(run)) != canonical_bytes(collection)
    ):
        raise SqlError("OBSERVATION_RECEIPT_MISMATCH")
    # This summary is the feed check only. Stage 22 evaluates a separate
    # deadline per team and cannot use this count as team or grade evidence.
    failures = Counter(
        item.status
        if not item.complete or item.status not in ("ROWS", "CERTIFIED_EMPTY")
        else "NO_WATERMARK"
        for item in run.receipts
        if item.required
        and (
            not item.complete
            or item.status not in ("ROWS", "CERTIFIED_EMPTY")
            or item.covered_through_utc is None
        )
    )
    missing = sum(failures.values())
    return {
        "observation_run_id": run.id,
        "status": "UNKNOWN",
        "scoring": "NOT_INSTALLED",
        "evaluated": 0,
        "appended": 0,
        "unchanged": 0,
        "unknown": missing,
        "unknown_unit": "required_feeds",
        "reasons": dict(failures),
    }
