"""A62–63. Stored verified team output is the sole source of recognition value."""

from dataclasses import replace
from datetime import UTC, date, datetime, timedelta
from fractions import Fraction

import pytest

from focus.analytics import points
from focus.analytics import progression as p
from focus.codec import canonical_bytes, content_sha256, strict_loads
from focus.config import load_settings
from focus.contracts.evaluation import BadgeAward, badge_base_key
from focus.contracts.events import UnitFact
from focus.contracts.planning import EarningUnit
from focus.ids import digest_id
from focus.performance import score
from focus.performance.amendments import amendment_unit
from focus.policy import load_policy_set
from tests.unit.test_score_facts import PHASE, extra, violation

SCOPE = "SITE=DEMO;PROGRAM=787"
TEAM = "PROD-A"
SHIFT = "DEMO:2026-10-28:S1"
VALUATION = date(2026, 10, 26)
END = datetime(2026, 10, 28, 18, 30, tzinfo=UTC)
PLAN = digest_id("PLN", "day")
GOAL = digest_id("GOAL", (PLAN, TEAM, SHIFT))


@pytest.fixture(scope="module")
def policy():
    return load_policy_set(load_settings({})).grading


def _unit(policy, ordinal=1, *, age=2, added=False, spm=300, segment=None):
    phase = replace(PHASE, ordinal=ordinal)
    if added:
        return amendment_unit(GOAL, phase, Fraction(spm))
    gate = VALUATION - timedelta(days=age) if age is not None else None
    factor = points.behind_factor(VALUATION, gate, policy)
    return EarningUnit(
        digest_id("UNIT", (GOAL, phase.id, segment)),
        phase.job,
        phase,
        segment,
        Fraction(spm),
        points.gate_basis(policy),
        gate,
        factor,
        points.recognition_value(spm, factor, policy),
        "PLAN",
        "FROZEN",
        "v1",
    )


def _revision(policy, units, earned, *, previous=None, offplan=(), oos=(), decisions=(), **kwargs):
    n = 1 if previous is None else previous.evaluation.revision + 1
    facts = tuple(
        UnitFact(
            GOAL,
            u.id,
            "EARNED" if u in earned else "MISSED",
            u.standard_person_minutes,
            (),
            digest_id("EVT", (u.id, n)) if u in earned else None,
            END - timedelta(minutes=1) if u in earned else None,
            u.tier_reason == "AMENDMENT",
        )
        for u in units
    )
    proof = {
        "unit_facts": facts,
        "offplan": offplan,
        "oos": oos,
        "decisions": decisions,
        "shift": {"plan_of_record_id": PLAN},
    }
    evaluation = score.build_evaluation(
        scope_key=SCOPE,
        series_key=f"GOAL:{TEAM}:{SHIFT}:grading-demo-v1",
        revision=n,
        supersedes=previous.evaluation.evaluation_id if previous else None,
        goal_id=GOAL,
        team=TEAM,
        shift_id=SHIFT,
        cutoff_utc=END,
        knowledge_time_utc=END + timedelta(days=n + 6),
        policy=policy,
        goal_set_sha=content_sha256(units),
        evidence_sha=content_sha256(proof),
        components=score.components(facts, offplan, oos, policy),
    )
    return p.Revision(
        evaluation, strict_loads(canonical_bytes(proof)), {u.id: u for u in units}, VALUATION, **kwargs
    )


def _issue(stream, prev, new, policy):
    result = p.recognition_events(prev, new, stream, policy)
    stream.extend(result)
    assert p.recognition_events(prev, new, stream, policy) == []
    return result


def test_frozen_value_earns_once_and_stops_aging(policy):
    u = _unit(policy)
    initial = _revision(policy, [u], [u])
    refreshed = _revision(policy, [u], [u], previous=initial)
    stream = p.EventStream()
    first = _issue(stream, None, initial, policy)
    assert [e.event_type for e in first] == ["completion_credited", "gate_recovery"]
    assert [e.value for e in first] == [60, Fraction("8.4")]
    for event in first:
        assert event.earning_unit_ids == (u.id,) and event.policy_id == policy.policy_id
        assert event.evidence_refs == (initial.evaluation.evaluation_id, initial.earned[u.id].event_id)
        assert event.frozen_context["valuation_date"] == "2026-10-26"
        assert event.frozen_context["effective_gate_date"] == "2026-10-24"
        assert event.frozen_context["behind_factor"] == "2/5"
        assert event.frozen_context["gate_basis"] == "actual_cs_gate"
        assert event.frozen_context["policy_status"] == "DEMONSTRATION"
        assert p.award_week(event) == "2026-W44"
    assert not _issue(stream, initial, refreshed, policy)
    assert canonical_bytes(tuple(stream)) == canonical_bytes(first)
    assert sum(e.value for e in stream) == Fraction("68.4")


def test_correction_appends_a_reversing_revision(policy):
    u = _unit(policy, spm=Fraction(300, 7))
    first = _revision(policy, [u], [u])
    void = _revision(policy, [u], [], previous=first)
    restored = _revision(policy, [u], [u], previous=void)
    stream = p.EventStream()
    original = _issue(stream, None, first, policy)
    reversed_events = _issue(stream, first, void, policy)
    assert [e.value for e in reversed_events] == [Fraction(-60, 7), -Fraction("8.4") / 7]
    for award, negative in zip(original, reversed_events, strict=True):
        assert negative.event_type == "correction_applied" and negative.revision == 1
        assert negative.supersedes == award.recognition_event_id
        assert negative.base_key == negative.dedupe_key == "correction:" + award.dedupe_key
        assert negative.value == -award.value and negative.earning_unit_ids == (u.id,)
    assert not p.live_events(stream) and sum(e.value for e in stream) == 0
    again = _issue(stream, void, restored, policy)
    assert tuple(again) == p.live_events(stream)
    assert [e.dedupe_key for e in again] == [f"completion:{u.id}#r2", f"gate:{u.id}#r2"]
    assert sum(e.value for e in stream) == Fraction("68.4") / 7
    assert not p.recognition_events(first, void, tuple(stream), policy)
    assert not p.recognition_events(None, first, tuple(stream), policy)
    assert list(stream)[:2] == original


def test_stream_is_derived_from_revision_differences(policy):
    a, b = (_unit(policy, i, age=0) for i in (1, 2))
    first = _revision(policy, [a, b], [a])
    changed = _revision(policy, [a, b], [b], previous=first)
    stream = p.EventStream()
    (original,) = _issue(stream, None, first, policy)
    new, correction = _issue(stream, first, changed, policy)
    assert new.earning_unit_ids == (b.id,) and new.value == 60
    assert correction.supersedes == original.recognition_event_id and correction.value == -60
    assert p.live_events(stream) == (new,)


def test_offplan_output_earns_no_xp_and_planned_oos_keeps_frozen_value(policy):
    u = _unit(policy)
    off = _revision(policy, [], [], offplan=(extra(200),))
    assert off.evaluation.components.Uc == 200
    assert not p.recognition_events(None, off, (), policy)
    oos = replace(violation(300), goal_id=GOAL, unit_id=u.id, work=u.phase)
    held = _revision(policy, [u], [u], oos=(oos,))
    assert held.evaluation.score == 90 and held.evaluation.components.O == 30
    assert sum(e.value for e in p.recognition_events(None, held, (), policy)) == Fraction("68.4")


def test_amendment_unit_earns_base_without_gate_bonus(policy):
    u = _unit(policy, added=True, spm=120)
    revision = _revision(policy, [u], [u])
    (event,) = p.recognition_events(None, revision, (), policy)
    assert event.value == 24 and event.event_type == "completion_credited"
    assert event.frozen_context["reason"] == "GATE_NOT_FROZEN_FOR_AMENDMENT"


def test_missing_gate_is_explicit_and_missing_evidence_cannot_mint_xp(policy):
    u = _unit(policy, age=None)
    row = _revision(policy, [u], [u])
    (award,) = p.recognition_events(None, row, (), policy)
    assert award.value == 60 and award.frozen_context["reason"] == "GATE_UNAVAILABLE"
    assert not award.frozen_context["behind_factor"]
    no_event = replace(row.earned[u.id], event_id=None)
    missing = replace(row, evidence={**row.evidence, "unit_facts": (no_event,)})
    wrong_amount = replace(row, units={u.id: replace(u, recognition_value=Fraction(90))})
    for bad in (replace(row, units={}), replace(row, evidence=None), missing, wrong_amount):
        with pytest.raises(ValueError, match="AWARD_EVIDENCE_MISSING"):
            p.recognition_events(None, bad, (), policy)
    dated = _unit(policy)
    mismatched = replace(
        _revision(policy, [dated], [dated]), valuation_date=VALUATION + timedelta(days=1)
    )
    with pytest.raises(ValueError, match="AWARD_EVIDENCE_MISSING"):
        p.recognition_events(None, mismatched, (), policy)


def _badge(row, event, prior=None, revoked=False):
    n = prior.revision + 1 if prior else 1
    key = f"{badge_base_key('Recovery', TEAM, SHIFT)}#r{n}"
    return BadgeAward(
        digest_id("BDG", (SCOPE, key)),
        SCOPE,
        key,
        "Recovery",
        TEAM,
        SHIFT,
        n,
        revoked,
        prior.badge_award_id if prior else None,
        row.evaluation.knowledge_time_utc,
        (row.evaluation.evaluation_id,),
        (event.recognition_event_id,),
    )


def test_zero_value_events_carry_no_xp(policy):
    u = _unit(policy)
    release = digest_id("PHS", "release")
    graph = digest_id("SNP", "admitted")
    jobs = tuple(digest_id("JOB", n) for n in range(3))
    incumbent = digest_id("ASG", "kept")
    review = {"decision_id": digest_id("DEC", "approval"), "decision": "REJECTED", "approved_units": ()}
    revision = _revision(
        policy,
        [u],
        [u],
        unlocks={u.id: (release, graph, (*jobs, jobs[0]))},
        kept={u.id: incumbent},
        decisions=(review,),
    )
    events = p.recognition_events(None, revision, (), policy)
    badge = _badge(revision, events[1])
    (mirror,) = p.badge_events([badge], events, policy)
    assert mirror.dedupe_key == badge.dedupe_key
    assert mirror.earning_unit_ids == (u.id,) and badge.badge_award_id in mirror.evidence_refs
    assert p.badge_events([badge], [*events, mirror], policy) == []
    zero = {e.event_type: e for e in [*events, mirror] if not e.value}
    key = "xp.zero_value_events"
    assert zero.keys() == set(policy.seq(key))
    assert zero["dependency_unlocked"].evidence_refs[-3:] == tuple(sorted(jobs))
    assert zero["commitment_kept"].base_key == f"commitment:{PLAN}:{incumbent}"
    assert zero["excusal_decided"].evidence_refs[-1] == review["decision_id"]
    for event in zero:
        values = {
            **policy.values,
            key: replace(policy.raw(key), value=tuple(sorted(zero.keys() - {event}))),
        }
        with pytest.raises(ValueError, match="RECOGNITION_POLICY_INVALID"):
            p.recognition_events(None, revision, (), replace(policy, values=values))


def test_split_commitment_waits_for_all_segments_and_reverses_when_lost(policy):
    parts = tuple(_unit(policy, segment=i, age=0) for i in (1, 2))
    kept = {u.id: digest_id("ASG", "frozen") for u in parts}
    partial = _revision(policy, parts, parts[1:], kept=kept)
    full = _revision(policy, parts, parts, kept=kept, previous=partial)
    changed = _revision(policy, parts, parts[:1], kept=kept, previous=full)
    stream = p.EventStream()
    (only,) = _issue(stream, None, partial, policy)
    assert only.event_type == "completion_credited"
    _, award = _issue(stream, partial, full, policy)
    assert award.earning_unit_ids == tuple(sorted(kept))
    assert award.event_type == "commitment_kept" and not award.value
    _, correction = _issue(stream, full, changed, policy)
    assert correction.supersedes == award.recognition_event_id and not correction.value
    assert sum(e.value for e in stream) == 60


def test_badge_mirror_and_revocation_follow_the_badge_revision(policy):
    u = _unit(policy)
    row = _revision(policy, [u], [u])
    stream = p.EventStream(p.recognition_events(None, row, (), policy))
    initial = _badge(row, tuple(stream)[1])
    revoked = _badge(row, tuple(stream)[1], initial, True)
    reissued = _badge(row, tuple(stream)[1], revoked)
    before, negative, after = p.badge_events([initial, revoked, reissued], stream, policy)
    assert before.revision == 1 and after.revision == 3
    assert (
        negative.event_type == "correction_applied"
        and negative.supersedes == before.recognition_event_id
    )
    assert all(e.value == 0 for e in (before, negative, after))
    stream.extend((before, negative, after))
    assert p.live_badges([revoked, initial]) == ()
    assert p.live_badges([reissued, initial, revoked]) == (reissued,)
    assert not p.badge_events([initial, revoked, reissued], stream, policy)


def test_inflation_alert(policy):
    units = tuple(_unit(policy, i + 1, age=2 if i == 0 else 0) for i in range(39))
    row = _revision(policy, units, units)
    events = p.recognition_events(None, row, (), policy)
    assert len(events) == 40 and not p.inflation_report(events, (), policy)
    frozen = canonical_bytes(events)
    gate = next(e for e in events if e.event_type == "gate_recovery")
    badge = _badge(row, gate)
    (mirror,) = p.badge_events([badge], events, policy)
    issued = (*events, mirror)
    # Count the award through BadgeAward, excluding the companion recognition event.
    assert p.inflation_report(issued, [badge], policy, week="2026-W44", scope=SCOPE) == [
        p.Alert(TEAM, "2026-W44", 41, 40, "INFLATION_ALERT")
    ]
    revoked = _badge(row, gate, badge, True)
    (correction,) = p.badge_events([revoked], issued, policy)
    assert p.inflation_report([*issued, correction], [badge, revoked], policy, include_below=True) == [
        p.Alert(TEAM, "2026-W44", 40, 40, None)
    ]
    assert not p.inflation_report(issued, [badge], policy, scope="OTHER")
    assert not p.inflation_report(issued, [badge], policy, week="2026-W45")
    assert canonical_bytes(events) == frozen


def test_team_level_exact_thresholds(policy):
    assert p.team_level(0, policy) == p.Level(1, 0, 0, 1000)
    assert p.team_level(1000, policy) == p.Level(2, 1000, 0, 2000)
    assert p.team_level(2350, policy) == p.Level(3, 2350, 350, 3000)
    xp = Fraction(3001, 3)
    assert p.team_level(xp, policy) == p.Level(2, xp, Fraction(1, 3), 2000)
    for invalid in (-1, 0.01, True):
        with pytest.raises(ValueError, match="INVALID_TEAM_XP"):
            p.team_level(invalid, policy)


def test_xp_never_feeds_eligibility_crews_or_scores():
    """Forbid importing the award stream or querying its tables in decision paths."""
    import ast
    from pathlib import Path

    root = Path(__file__).resolve().parents[2] / "focus"
    consumed = {
        root / "eligibility.py",
        root / "pipeline_schedule.py",
        root / "data/pools.py",
        root / "data/qualifications.py",
        root / "data/holdings.py",
        root / "data/workforce.py",
        root / "performance/score.py",
        root / "performance/evaluation.py",
    }
    for folder in ("engine", "validation", "valuation", "economics", "gridiron"):
        consumed.update((root / folder).rglob("*.py"))
    forbidden = {
        "recognition_store",
        "recognition_worker",
        "progression",
        "recognition_api",
        "badges",
        "recognitionevent",
        "badgeaward",
        "vteamxp",
        "recognitionstore",
        "team_level",
        "xp",
    }
    for path in sorted(consumed):
        for node in ast.walk(ast.parse(path.read_text(encoding="utf-8"))):
            if isinstance(node, (ast.Import, ast.ImportFrom)):
                names = [alias.name for alias in node.names]
                if isinstance(node, ast.ImportFrom) and node.module:
                    names.append(node.module)
                for name in names:
                    assert not forbidden.intersection(name.lower().split(".")), (path, name)
            elif isinstance(node, ast.Attribute):
                assert node.attr.lower() not in forbidden, (path, node.attr)
            elif isinstance(node, ast.Constant) and isinstance(node.value, str):
                token = node.value.lower()
                assert not any(
                    key in token
                    for key in ("vteamxp", "recognitionevent", "badgeaward", "xp.level_size")
                ), (path, token)


def test_corrected_predecessor_revises_only_the_unlock_proof(policy):
    unit = _unit(policy)
    release = digest_id("PHS", "release")
    graph = digest_id("SNP", "admitted")
    jobs = tuple(digest_id("JOB", i) for i in range(3))
    first = _revision(policy, [unit], [unit], unlocks={unit.id: (release, graph, jobs)})
    fewer = _revision(
        policy, [unit], [unit], previous=first, unlocks={unit.id: (release, graph, jobs[1:])}
    )
    stream = p.EventStream()
    original = _issue(stream, None, first, policy)
    reversal, unlock = _issue(stream, first, fewer, policy)
    assert reversal.supersedes == original[-1].recognition_event_id
    assert unlock.event_type == "dependency_unlocked" and unlock.revision == 2
    assert unlock.evidence_refs[2:] == tuple(sorted(jobs[1:]))
    assert reversal.value == unlock.value == 0
    assert sum(e.value for e in stream) == Fraction("68.4")
