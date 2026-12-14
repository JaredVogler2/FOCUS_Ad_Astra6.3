"""Only an authenticated, timely and unambiguous My Day report explains a missed phase."""

from dataclasses import replace
from types import SimpleNamespace

import pytest

from focus.codec import canonical_bytes
from focus.config import load_settings
from focus.ids import digest_id
from focus.performance import outcomes, reported_reasons, score
from focus.performance.commands import REPORT_ROUTES
from focus.performance.disruption import TAXONOMY
from focus.policy import load_policy_set
from tests.unit.test_lifecycle import END, TEAM, A, B, C, event, facts, registry, t

SCOPE = "DEMO"


@pytest.fixture(scope="module")
def policy():
    return load_policy_set(load_settings({})).grading


def _report(goal, *, phase=A, reason="WRONG_ETRAC_JOB", at=None, **fields):
    at = at or t(8)
    key = digest_id("WRK", (reason, at)) + ":" + ("5" * 64)
    detail = {
        "team": TEAM,
        "plan_id": goal.plan_id,
        "source_run_id": digest_id("RUN", 2),
        "reason": reason,
        "notes": "private notes",
        "item_ref": "private item",
        **fields,
    }
    return replace(
        event(at, "REPORTED_BLOCKER", phase=phase, key=key),
        id=digest_id("EVT", (SCOPE, f"reported_observations:{key}#1")),
        origin="REPORTED",
        feed="reported_observations",
        job=phase.job,
        detail=canonical_bytes(detail).decode(),
    )


def _explain(reg, goal, events, *, original=None, claims=(), effective=None):
    indexed = reported_reasons.index(reg, SCOPE, events, END)
    return reported_reasons.explain(
        goal.units, original or facts(reg, goal), claims, indexed.get(goal.id), effective or {}
    )


def test_reported_reasons_respect_phase_identity_and_never_trigger_or_erase_relief(policy):
    qa = replace(A, kind="FINAL_QA")
    reg, goal = registry(policy, phases=((A, None), (B, None), (qa, None), (C, None)))
    original = facts(reg, goal, event(t(9), phase=C), approved=(goal.units[1].id,))
    exact = _report(goal, reason="MECHANIC_DAMAGE")
    reports = (
        exact,
        exact,
        replace(_report(goal, reason="WRONG_PREDECESSOR"), work=None),  # ambiguous on A
        replace(_report(goal, phase=B, reason="LOST_PART"), work=None),
        _report(goal, phase=C),
    )
    result, projected = _explain(reg, goal, reports, original=original)
    assert result == projected
    assert result[0].reasons == ("REPORTED_MECHANIC_DAMAGE",) and not result[0].approved
    assert result[1].reasons == ("REPORTED_LOST_PART",) and result[1].approved
    assert result[2].reasons == ("NO_REASON_ON_RECORD",)
    assert result[3].status == "EARNED" and not result[3].reasons
    assert score.components(result, (), (), policy) == score.components(original, (), (), policy)
    assert b"private" not in canonical_bytes(result)


def test_unbound_untrusted_or_mistimed_reports_cannot_hide_misses(policy):
    reg, goal = registry(policy, ot=True)
    valid = _report(goal)
    invalid = (
        _report(goal, team="OTHER"),
        _report(goal, plan_id=digest_id("PLN", 2)),
        _report(goal, reason="FREE-TEXT-SECRET"),
        _report(goal, at=goal.window.end),
        _report(goal, at=t(5)),
        _report(goal, phase=B),
        replace(valid, detail="{"),
        replace(valid, kind="REPORTED_COMPLETION"),
        replace(valid, id=digest_id("EVT", "other")),
        replace(valid, source_key="unvalidated"),
        replace(valid, ingested_at=t(40)),
        replace(valid, job=B.job),
    )
    assert not reported_reasons.index(reg, "OTHER", (valid,), END)
    original = facts(reg, goal)
    assert _explain(reg, goal, invalid) == (original, original)
    assert _explain(reg, goal, [valid], effective={goal.units[0].id: t(9)}) == (original, original)


def test_many_reasons_retain_complete_evidence_and_all_verified_causes(policy):
    reg, goal = registry(policy)
    reports = [_report(goal, reason=code) for code in REPORT_ROUTES]
    claims = tuple(
        SimpleNamespace(status="SUBMITTED", cause=cause, units=(goal.units[0].id,))
        for cause in TAXONOMY
    )
    result, projected = _explain(reg, goal, reports, claims=claims)
    assert set(result[0].reasons) == {"REPORTED_" + code for code in REPORT_ROUTES}
    (row,) = outcomes.job_rows(goal.units, projected, (), (), claims)
    assert len(row.causes) <= 256
    assert set(row.causes.split(",")) >= TAXONOMY | {"REPORTED_MORE"}
    assert row.outcome == "missed"
