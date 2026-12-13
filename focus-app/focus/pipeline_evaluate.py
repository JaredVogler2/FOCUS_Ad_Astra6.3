"""Persist explicit evidence gaps before observation normalization and scoring are installed.

The stage-20 contract counts missing required feeds only. Team results, score revisions
and recognition must be derived by the stage-21 and stage-22 services.
"""

from contextlib import contextmanager

from focus.codec import canonical_bytes, content_sha256, strict_loads
from focus.data.observation_store import FeedReceipt, ObservationRun, Observations
from focus.data.registry import observation_feeds
from focus.data.runtime_store import PipelineRequest
from focus.data.sql import SqlError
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


def _uncertified(services: Services, request: PipelineRequest) -> ObservationRun:
    rows_sha = content_sha256(())
    receipts = tuple(
        FeedReceipt(
            spec.name,
            "NOT_PROBED",
            False,
            0,
            0,
            0,
            0,
            None,
            rows_sha,
            "Observation collection is not installed.",
        )
        for spec in observation_feeds()
    )
    return ObservationRun(request.scope, request.cutoff, services.settings.mode.upper(), receipts)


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
            }
            for item in run.receipts
        },
    }


def collect_step(services: Services, request: PipelineRequest) -> dict:
    """Seal incomplete receipts without inventing a coverage watermark or any events."""
    verify_input(services, request, part="evaluate")
    run = _uncertified(services, request)
    with _repository(services) as repo:
        current = repo.head(run.scope)
        repo.record_observation_run(run, current[0] if current else 0, services.clock.now())
        if repo.read_run(run.scope, run.id) != run:
            raise SqlError("OBSERVATION_RECEIPT_MISMATCH")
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
    expected = _uncertified(services, request)
    with _repository(services) as repo:
        run = repo.read_run(expected.scope, expected.id)
    if run != expected or canonical_bytes(_collection(run)) != canonical_bytes(collection):
        raise SqlError("OBSERVATION_RECEIPT_MISMATCH")
    missing = sum(item.required and not item.complete for item in run.receipts)
    return {
        "observation_run_id": run.id,
        "status": "UNKNOWN",
        "scoring": "NOT_INSTALLED",
        "evaluated": 0,
        "appended": 0,
        "unchanged": 0,
        "unknown": missing,
        "unknown_unit": "required_feeds",
        "reasons": {"NOT_PROBED": missing},
    }
