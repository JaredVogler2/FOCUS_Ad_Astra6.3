"""Canonical revisions and immutable evidence. Scoring belongs to score.py."""

from dataclasses import replace
from typing import NamedTuple

from focus.calendar import parse_shift_id
from focus.codec import canonical_bytes, decode_canonical
from focus.contracts.evaluation import Evaluation
from focus.data import performance_store as reads
from focus.data.history_store import History, TeamShift
from focus.data.sql import SqlError
from focus.ids import digest_id
from focus.performance.details import keep_days


class Saved(NamedTuple):
    version: int
    evaluation: Evaluation
    appended: bool


def _store(services, *, write=False):
    if services.settings.role not in (("evaluator",) if write else ("evaluator", "web", "app")):
        raise SqlError("ROLE_MISMATCH")
    return services.repositories.plans.store


def series(services, team, shift_id):
    return f"GOAL:{team}:{shift_id}:{services.policies.grading.policy_key}"


def evaluation_id(scope, series_key, revision, evidence_sha):
    return digest_id("EVL", (scope, series_key, revision, evidence_sha))


def current(services, series_key):
    if services.settings.role == "web":
        return reads.current(_store(services), services.settings.scope_key, series_key)
    return History(_store(services)).current_evaluation(services.settings.scope_key, series_key)


def canonical(services, team, shift_id):
    head = current(services, series(services, team, shift_id))
    return head[1] if head else None


def append(services, evaluation, evidence, *, expected_version=None):
    """Commit a complete evaluation with its projection, or return the unchanged head."""
    store = _store(services, write=True)
    scope = services.settings.scope_key
    if evaluation.scope_key != scope:
        raise SqlError("SCOPE_MISMATCH")
    shift = evidence.get("shift")
    if evaluation.kind == "GOAL":
        if not isinstance(shift, TeamShift):
            raise SqlError("ROW_REQUIRED", 51809)
        if evaluation.series_key != series(services, evaluation.team, evaluation.shift_id):
            raise SqlError("ROW_EVALUATION_MISMATCH", 51810)
        if parse_shift_id(evaluation.shift_id)[1:] != (shift.production_day, shift.shift_number):
            raise SqlError("ROW_EVALUATION_MISMATCH", 51810)
    elif shift is not None:
        raise SqlError("ROW_FOR_AGGREGATE", 51808)
    head = current(services, evaluation.series_key)
    version, previous = head or (0, None)
    if expected_version is not None and (
        type(expected_version) is not int or expected_version != version
    ):
        raise SqlError("HEAD_MOVED", 51801)
    revision = version + 1
    e = replace(
        evaluation,
        revision=revision,
        supersedes=previous.evaluation_id if previous else None,
        evaluation_id=evaluation_id(scope, evaluation.series_key, revision, evaluation.evidence_sha),
    )
    result = History(store).append_evaluation(
        e, version, evidence, keep_days(services), services.clock.now(), shift
    )
    saved = e if result.appended else previous
    if saved is None or (result.evaluation_id, result.version) != (saved.evaluation_id, saved.revision):
        raise SqlError("ROW_EVALUATION_MISMATCH", 51810)
    return Saved(result.version, saved, result.appended)


def freeze(services, evaluation, evidence, *, expected_version=None):
    if evaluation.kind != "AGGREGATE":
        raise SqlError("AGGREGATE_REQUIRED")
    return append(services, evaluation, evidence, expected_version=expected_version)


def job_names(services, names):
    return reads.job_names(
        _store(services, write=True), services.settings.scope_key, names, services.clock.now()
    )


def iter_rows(services, start=None, end=None, **filters):
    return reads.iter_rows(_store(services), services.settings.scope_key, start, end, **filters)


def rows(services, start=None, end=None, **filters):
    return tuple(iter_rows(services, start, end, **filters))


def jobs(services, start, end, **filters):
    return reads.jobs(_store(services), services.settings.scope_key, start, end, **filters)


def job_page(services, start, end, **filters):
    return reads.job_page(_store(services), services.settings.scope_key, start, end, **filters)


def membership(services, start, end, **filters):
    return reads.membership(_store(services), services.settings.scope_key, start, end, **filters)


def revisions(services, team, shift_id=None, *, limit=500):
    if not team or type(limit) is not int or not 1 <= limit <= 500:
        raise SqlError("INVALID_HISTORY_QUERY")
    return tuple(reads.revisions(_store(services), services.settings.scope_key, team, shift_id, limit))


def evidence(services, evaluation):
    scope = services.settings.scope_key
    if evaluation.scope_key != scope:
        raise SqlError("SCOPE_MISMATCH")
    return reads.evidence(_store(services), scope, evaluation, services.repositories.plans.limit)


def rebuild(services, start=None, end=None):
    """Rebuild from sealed evidence only. Expiry cannot remove permanent results."""
    store = _store(services, write=True)
    if start and end and start > end:
        raise SqlError("INVALID_PERIOD")
    counts = {
        "reviewed": 0,
        "inserted": 0,
        "updated": 0,
        "unchanged": 0,
        "stale_skipped": 0,
        "details_expired": 0,
        "jobs_inserted": 0,
    }
    history = History(store)
    for record in reads.revisions(store, services.settings.scope_key, None, None, None, ascending=True):
        e = record.evaluation
        day = parse_shift_id(e.shift_id)[1]
        if (start and day < start) or (end and day > end):
            continue
        counts["reviewed"] += 1
        data = evidence(services, e)
        if data is None:
            counts["details_expired"] += 1
            continue
        shift = decode_canonical(canonical_bytes(data["shift"]), TeamShift)
        outcome, number = history.upsert_team_shift(e, shift, services.clock.now())
        counts[outcome.lower()] += 1
        counts["jobs_inserted"] += number
        if data.get("job_names"):
            reads.job_names(store, e.scope_key, data["job_names"], e.knowledge_time_utc)
    return counts


def shift_count(services, start=None, end=None, **filters):
    return reads.shift_count(_store(services), services.settings.scope_key, start, end, **filters)


def current_keys(services, *, as_of=None):
    return reads.current_keys(_store(services, write=True), services.settings.scope_key, as_of)


def repeat_page(services, start, end, **filters):
    return reads.repeat_page(_store(services), services.settings.scope_key, start, end, **filters)
