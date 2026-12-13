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
    # With no closed goals, report disconnected feeds independently. A missing
    # feed is never a missed job or a fabricated team result.
    from focus.performance.evaluation import evaluate_cut

    with _repository(services):
        saved, unassigned = evaluate_cut(services, request.cutoff, run=run)
    queue_twin(services, saved)
    if saved:
        from datetime import timedelta

        from focus.analytics.recognition_worker import after_evaluation
        from focus.calendar import parse_shift_id
        from focus.performance import diagnostics, history

        unknown = [s.evaluation for s in saved if s.evaluation.status == "unknown"]
        # Consecutive production shifts only. Do not carry a historical alarm
        # into a new pair or silently bridge a missing shift.
        current = max(parse_shift_id(s.evaluation.shift_id)[1:] for s in saved)
        day, number = current
        prior = (day, number - 1) if number > 1 else (day - timedelta(days=1), 3)
        with _repository(services):
            pair = diagnostics.pooled_diagnostics(
                (
                    r
                    for r in history.iter_rows(services, prior[0], day)
                    if (r.shift.production_day, r.shift.shift_number) in (current, prior)
                ),
                fleet=True,
            )["executability"]

        return {
            "observation_run_id": run.id,
            "status": "UNKNOWN" if unknown or unassigned else "COMPLETED",
            "scoring": "TEAM_SHIFT",
            "recognition": after_evaluation(services, request.cutoff),
            "plan_quality_alarm": pair.plan_quality_alarm if pair else None,
            "evaluated": len(saved),
            "appended": sum(s.appended for s in saved),
            "unchanged": sum(not s.appended for s in saved),
            "unknown": len(unknown),
            "unknown_unit": "team_shifts",
            "unassigned_completions": unassigned,
            "reasons": dict(Counter(r for e in unknown for r in e.status_reasons)),
            "results": dict(Counter(s.evaluation.status for s in saved)),
        }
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
        "scoring": "NO_CLOSED_GOALS",
        "unassigned_completions": unassigned,
        "evaluated": 0,
        "appended": 0,
        "unchanged": 0,
        "unknown": missing,
        "unknown_unit": "required_feeds",
        "reasons": dict(failures),
    }


def queue_twin(services: Services, saved) -> None:
    """Replay the same command after a crash, but refresh even for same-cut revisions."""
    if not saved:
        return
    from focus.workers import enqueue

    digest = content_sha256(sorted(row.evaluation.evaluation_id for row in saved))
    enqueue(
        "twin_build",
        services.settings.scope_key,
        "twin:ev:" + digest,
        {"revision_sha": digest},
        "pipeline",
        services=services,
    )
