"""S19. The ranking and dispatch use the same operational rule over current facts."""

from dataclasses import replace
from datetime import timedelta

import pytest

from focus.data.source_store import ReadinessGap
from focus.data.sql import SqlError
from focus.ids import digest_id
from focus.publication.dispatch import CurrentFacts, assess_action, ranked_actions
from tests.integration.test_validation_dispatch import _source, fresh, scheduled, stored

__all__ = ["fresh", "scheduled", "stored"]


def _facts(scheduled, current, at=None):
    snap, plan = scheduled
    return CurrentFacts(digest_id("PLN", plan.id), plan, snap, current, at or plan.assignments[0].start)


def test_team_ranking_requires_actual_predecessor_release(scheduled, fresh, tmp_path):
    facts = _facts(scheduled, fresh)
    a, b, c = facts.plan.assignments
    result = ranked_actions(facts.plan_id, a.pool.team, a.shift_id, facts)
    assert tuple(r.rank for r in result) == (1, 2, 3)
    assert [r.assignment_id for r in result] == [a.id, b.id, c.id]
    assert [r.decision.code for r in result] == ["DISPATCH_OK", "DISPATCH_OK", "PREDECESSOR_INCOMPLETE"]
    for item in result:
        assert item.decision == assess_action(facts.actions[item.assignment_id], facts)
    assert not ranked_actions(facts.plan_id, "another-team", a.shift_id, facts)
    with pytest.raises(SqlError, match="NOT_EXECUTABLE_CAPABILITY"):
        ranked_actions(digest_id("PLN", "different"), a.pool.team, a.shift_id, facts)
    for done, code in ((True, "DISPATCH_OK"), (False, "PREDECESSOR_INCOMPLETE")):
        current = _source(tmp_path / str(done), done=done, drop_edge=True)
        facts = _facts(scheduled, current)
        assert assess_action(c, facts).code == code


def test_rank_blocks_cert_revocation_withdrawal_and_elapsed_work(scheduled, fresh, tmp_path):
    first = scheduled[1].assignments[0]
    for changes, code in [
        ({"revoked": True}, "CERT_REVOKED"),
        ({"adverse": True}, "ATTENDANCE_WITHDRAWN"),
    ]:
        current = _source(tmp_path / code, **changes)
        facts = _facts(scheduled, current)
        assert assess_action(first, facts).code == code
    for moment, code in [
        (first.start + timedelta(minutes=2), "INSUFFICIENT_REMAINING_TIME"),
        (first.end, "ASSIGNMENT_ELAPSED"),
        (fresh.cutoff + timedelta(hours=24, seconds=1), "SOURCE_STALE"),
        (fresh.cutoff - timedelta(seconds=1), "SOURCE_CLOCK_MISMATCH"),
    ]:
        assert assess_action(first, _facts(scheduled, fresh, moment)).code == code
    moment = first.start + timedelta(minutes=10)
    current = _source(tmp_path / "progress", progress=moment)
    assert assess_action(first, _facts(scheduled, current, moment)).code == "DISPATCH_OK"


def test_rank_requires_credential_through_exclusive_end(scheduled, fresh):
    qualifications = fresh.sections["qualifications"]
    (row,) = qualifications.holdings
    first = scheduled[1].assignments[0]
    for expires, code in [
        (first.end, "DISPATCH_OK"),
        (first.end - timedelta(seconds=1), "CERT_EXPIRES_DURING_WORK"),
        (first.start, "CERT_NOT_HELD"),
    ]:
        changed = replace(qualifications, holdings=(replace(row, valid_to=expires),))
        current = replace(fresh, sections={**fresh.sections, "qualifications": changed})
        assert assess_action(first, _facts(scheduled, current)).code == code


def test_rank_carries_blocking_source_and_inspection_reasons(scheduled, fresh, tmp_path):
    first, _, dependent = scheduled[1].assignments
    gap = ReadinessGap(
        "SOURCE_CLOCK_UNKNOWN", "DATASET", "BLOCKS_EXECUTABLE", "unknown clock", "shift_roster"
    )
    current = replace(fresh, gaps=(*fresh.gaps, gap))
    verdict = assess_action(first, _facts(scheduled, current))
    assert verdict.status == "unknown" and verdict.code == "SOURCE_CLOCK_UNKNOWN"
    current = _source(tmp_path / "inspection", qa=True)
    assert assess_action(dependent, _facts(scheduled, current)).code == "QA_HOLD_OPEN"
