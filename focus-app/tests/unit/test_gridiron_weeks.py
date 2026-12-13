"""Week lease, receipt, fixture identity, projection input and domain outbox invariants."""

from dataclasses import replace
from datetime import UTC, datetime, timedelta
from hashlib import sha256
from pathlib import Path
from types import SimpleNamespace

import pytest

from focus.codec import canonical_bytes, content_sha256, strict_loads
from focus.data.fixture_store import FixtureStore
from focus.data.gridiron_weeks import (
    SqlWeeks,
    WeekHead,
    _fixture_rows,
    _Season,
    claim,
    finish,
)
from focus.data.runtime_store import PipelineRequest, Pipelines, StepDefinition, _week_events
from focus.data.sql import SqlCatalog, SqlError, bulk_insert
from focus.gridiron.contracts import Phase
from focus.gridiron.game_contracts import FixtureSpec
from focus.gridiron.identity import gridiron_id
from tests.unit.test_gridiron_results import _Formatter

_NOW = datetime(2026, 3, 23, 8, 59, 59, 123456, tzinfo=UTC)
_SID = gridiron_id("GSN", "demo")
_WID = gridiron_id("GWK", _SID, 1)
_KEY = "scheduled|2026-03-23T08:59Z"
_TEAMS = tuple(gridiron_id("GFR", i) for i in range(7))


def _claim(existing=None, *, now=_NOW, **override):
    params = {
        "week_id": _WID,
        "key": _KEY,
        "trigger_kind": "PIPELINE",
        "owner": "alice",
        "lease_seconds": 30,
        "max_attempts": 3,
    }
    return claim(existing, now=now, **(params | override))


@pytest.mark.parametrize("status", ["completed", "not_due"])
def test_week_lease_finished_key_replays_exactly(status):
    first = _claim()
    assert first.id == "GWR-" + sha256(f"{_WID}|{_KEY}".encode()).hexdigest()
    assert (first.attempts, first.version, first.lease_until) == (1, 1, _NOW + timedelta(seconds=30))
    receipt = {"week_id": _WID, "counts": {"slots": 1}, "reply": ("A", "B")}
    saved = finish(first, first, status, receipt, now=_NOW)
    receipt["counts"]["slots"] = 2
    assert saved.receipt == {"week_id": _WID, "counts": {"slots": 1}, "reply": ["A", "B"]}
    assert saved.status == status and saved.lease_until is None and saved.owner is None
    assert _claim(saved, owner="other", now=_NOW + timedelta(days=1), trigger_kind="COMMAND") is saved
    with pytest.raises(SqlError, match="IDEMPOTENCY_CONFLICT"):
        _claim(saved, key=_KEY.lower())
    with pytest.raises(SqlError, match="RECEIPT_MISSING"):
        _claim(replace(saved, receipt=None))


def test_week_lease_only_current_owner_before_expiry_may_finish():
    first = _claim()
    expiry = first.lease_until
    with pytest.raises(SqlError, match="WEEK_BUSY"):
        _claim(first, owner="other", now=expiry - timedelta(microseconds=1))
    with pytest.raises(SqlError, match="LEASE_LOST"):
        finish(first, first, "completed", {}, now=expiry)
    revived = _claim(first, owner="other", now=expiry, trigger_kind="REVISION")
    assert (revived.attempts, revived.version, revived.trigger_kind) == (2, 2, "PIPELINE")
    with pytest.raises(SqlError, match="LEASE_LOST"):
        finish(revived, first, "completed", {}, now=_NOW)
    with pytest.raises(SqlError, match="RECEIPT_INVALID"):
        finish(revived, revived, "failed", {}, now=expiry)
    failed = finish(revived, revived, "failed", {"reason": "LOCK"}, now=expiry, error_code="LOCK")
    with pytest.raises(SqlError, match="ATTEMPTS_EXHAUSTED"):
        _claim(failed, now=expiry, max_attempts=2)
    last = _claim(failed, now=expiry)
    assert last.attempts == 3 and last.version == 4
    assert last.error_code is None and last.receipt is None
    with pytest.raises(SqlError, match="ATTEMPTS_EXHAUSTED"):
        _claim(last, now=last.lease_until)


@pytest.mark.parametrize(
    "invalid",
    [
        {"key": "x" * 129},
        {"key": "A "},
        {"owner": " "},
        {"trigger_kind": "WEB"},
        {"lease_seconds": True},
        {"lease_seconds": 0},
        {"max_attempts": 4},
        {"max_attempts": False},
    ],
)
def test_reject_ambiguous_identifiers_and_invalid_policy(invalid):
    with pytest.raises(SqlError, match="LEASE_INVALID"):
        _claim(**invalid)


def test_week_run_sql_readback_rejects_corrupt_noncanonical_and_alias_rows():
    repo = SqlWeeks("DEMO", SimpleNamespace(resolve=str))
    run = _claim()
    payload = canonical_bytes({"week_id": run.week_id, "count": 1})
    header = (run.id, run.week_id, run.key, run.trigger_kind, "completed", None, None, 1, 2)

    def read(body, *, digest=None, key=_KEY):
        row = (*header, body, None, digest or sha256(body).hexdigest(), _NOW)
        return repo._read_run(SimpleNamespace(execute=lambda *_: None, fetchone=lambda: row), _WID, key)

    assert read(payload) == finish(run, run, "completed", strict_loads(payload), now=_NOW)
    for raw in (b"not JSON", b"[]", b"{ }", b'{"k":1,"k":1}'):
        with pytest.raises(SqlError, match="RECEIPT_INVALID"):
            read(raw)
    with pytest.raises(SqlError, match="RECEIPT_INVALID"):
        read(payload, digest="f" * 64)
    with pytest.raises(SqlError, match="IDEMPOTENCY_CONFLICT"):
        read(payload, key=_KEY.lower())


def _match(i, *, number=1, phase=Phase.REGULAR, seeds=(None, None)):
    return FixtureSpec(
        gridiron_id("GFX", _SID, number, i),
        _SID,
        gridiron_id("GWK", _SID, number),
        number,
        i,
        phase,
        *_TEAMS[2 * i - 2 : 2 * i],
        *seeds,
    )


def _week(n, phase):
    return WeekHead(
        gridiron_id("GWK", _SID, n),
        _SID,
        n,
        phase,
        "OPEN",
        2,
        None,
        0,
        _NOW - timedelta(days=7),
        _NOW,
        _NOW,
        "2026-W12",
    )


_SEASON = _Season(_SID, "demo", 10, 4, 7, None, "FIXTURE", False, False)


def test_one_bye_and_immutable_schedule_validation():
    fixtures = tuple(_match(i) for i in range(1, 4))
    week = _week(1, Phase.REGULAR)

    def verify(rows):
        return _fixture_rows(week, _SEASON, set(_TEAMS), rows, _NOW)

    ordered, records = verify(reversed(fixtures))
    assert ordered == fixtures
    catalog = SqlCatalog(Path(__file__).resolve().parents[2])
    assert bulk_insert(_Formatter(), catalog, "gridiron.Fixture", records).rows == 3
    with pytest.raises(SqlError, match="FIXTURE_COUNT"):
        verify(fixtures[:2])
    first, *rest = fixtures
    for change in (
        {"week_id": "wrong"},
        {"home_franchise_id": _TEAMS[2]},
        {"home_franchise_id": "not enrolled"},
        {"slot": True},
        {"home_seed": 1},
        {"id": "wrong"},
        {"away_franchise_id": _TEAMS[0]},
    ):
        with pytest.raises(SqlError, match="FIXTURE_"):
            verify([replace(first, **change), *rest])


def test_playoff_seeds_never_reassigned_to_another_bracket():
    week = _week(11, Phase.SEMIFINAL)
    a, b = (
        _match(i, number=11, phase=week.phase, seeds=seeds)
        for i, seeds in enumerate(((1, 4), (2, 3)), 1)
    )

    def verify(first, second):
        return _fixture_rows(week, _SEASON, set(_TEAMS), [first, second], _NOW)[0]

    assert verify(a, b) == (a, b)
    with pytest.raises(SqlError, match="FIXTURE_SEEDS"):
        verify(replace(a, away_seed=3), replace(b, away_seed=4))
    final = _week(12, Phase.FINAL)
    game = _match(1, number=12, phase=final.phase, seeds=(3, 4))
    assert _fixture_rows(final, _SEASON, set(_TEAMS), [game], _NOW)[0] == (game,)
    with pytest.raises(SqlError, match="FIXTURE_SEEDS"):
        _fixture_rows(final, _SEASON, set(_TEAMS), [replace(game, home_seed=4, away_seed=3)], _NOW)


def test_projection_source_uses_only_complete_regular_results_in_sorted_order():
    repo = SqlWeeks("DEMO", SimpleNamespace(resolve=str))
    games = [(gridiron_id("GGR", i), 1) for i in range(30)]

    def execute(sql, args):
        assert "g.RatingRunId=w.CurrentRatingRunId" in sql and "g.Phase='REGULAR'" in sql
        assert args == (_SID, 12)

    cur = SimpleNamespace(execute=execute, fetchall=lambda: list(reversed(games)))
    digest = repo._source_sha(cur, _SEASON, 12)
    assert digest == content_sha256(sorted(games))
    games[-1] = (gridiron_id("GGR", 29, 2), 2)
    assert repo._source_sha(cur, _SEASON, 12) != digest
    games.pop()
    with pytest.raises(SqlError, match="52025"):
        repo._source_sha(cur, _SEASON, 12)


def test_week_domain_events_commit_and_dedupe_per_revision(tmp_path):
    pipelines = Pipelines(FixtureStore(tmp_path))
    scope = "SITE=DEMO"
    step = StepDefinition("gridiron_week", 1, "gridiron")
    first = {"week_id": _WID, "revision": 1, "status": "completed", "timing": 30}
    next_week = {**first, "week_id": gridiron_id("GWK", _SID, 2)}
    skipped = {"week_id": gridiron_id("GWK", _SID, 3), "status": "not_due", "revision": 0}
    for i, weeks in enumerate(
        (
            [first, first, next_week, skipped],
            [dict(first, timing=39)],
            [dict(first, revision=2)],
            [skipped],
        )
    ):
        request = PipelineRequest(
            scope,
            f"event-{i}",
            _NOW.date(),
            1,
            _NOW + timedelta(minutes=20),
            _NOW,
            "AUTO",
            20,
            b"{}",
            "test",
        )
        pipelines.ensure(request, (step,))
        lease = pipelines.claim(
            scope,
            request.pipeline_id,
            step,
            role="gridiron",
            owner="alice",
            expected_version=1,
            lease_seconds=60,
            max_attempts=2,
        )
        if i == 0:
            bad = canonical_bytes({"weeks": [first, dict(first, revision=False)]})
            with pytest.raises(SqlError, match="DOMAIN_EVENT_NOT_ALLOWED"):
                pipelines.complete(lease, sha256(bad).hexdigest(), bad, 1)
            assert pipelines.outbox(scope) == ()
            assert pipelines.steps(scope, request.pipeline_id)[0].status == "running"
        raw = canonical_bytes({"weeks": weeks})
        for _ in range(2):
            pipelines.complete(lease, sha256(raw).hexdigest(), raw, 1)
        scoped = pipelines.outbox_for(scope, request.pipeline_id)
        assert len(scoped) == 1 and scoped[0].topic == "step.completed"
    events = pipelines.outbox(scope)
    assert len(events) == 7
    closed = {e.key: strict_loads(e.payload) for e in events if e.topic == "gridiron.week.closed"}
    assert closed == {
        f"gridiron.week.closed:{w}:{r}": {"week_id": w, "revision": r}
        for w, r in ((_WID, 1), (_WID, 2), (next_week["week_id"], 1))
    }
    assert _week_events("evaluate", "evaluator", {"weeks": [first]}) == ()
    with pytest.raises(SqlError, match="DOMAIN_EVENT_NOT_ALLOWED"):
        _week_events("gridiron_week", "app", {"weeks": [first]})
    for change in (
        {"week_id": "plausible"},
        {"revision": 0},
        {"revision": 2**31},
        {"rating_revision": 3},
        {"to_state": "OPEN"},
    ):
        with pytest.raises(SqlError, match="DOMAIN_EVENT_NOT_ALLOWED"):
            _week_events("gridiron_week", "gridiron", {"weeks": [dict(first, **change)]})
