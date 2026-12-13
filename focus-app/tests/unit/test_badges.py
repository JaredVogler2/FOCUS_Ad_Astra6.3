"""A63 team badges derived from stored evaluation revisions and live, verified events."""

from dataclasses import replace
from datetime import UTC, datetime, timedelta
from decimal import Decimal
from fractions import Fraction

import pytest

from focus.analytics import progression as p
from focus.analytics.badges import badge_awards
from focus.codec import canonical_bytes, content_sha256, strict_loads
from focus.config import load_settings
from focus.contracts.events import UnitFact
from focus.ids import digest_id
from focus.performance import score
from focus.policy import load_policy_set
from tests.unit.test_progression import SCOPE, TEAM, VALUATION, _unit

OCTOBER = "2026-10"
AS_OF = datetime(2026, 11, 10, tzinfo=UTC)
UNLOCK = digest_id("PHS", "release")
GRAPH = content_sha256("revision")
JOBS = tuple(digest_id("JOB", k) for k in range(3))


@pytest.fixture(scope="module")
def policy():
    return load_policy_set(load_settings({})).grading


def _shift(
    policy,
    index=0,
    *,
    team=TEAM,
    cp=900,
    total=1000,
    prev=None,
    unknown=False,
    age=0,
    unlocks=(),
    scarce=False,
    defended=False,
    self_missed=False,
):
    start = datetime(2026, 10, 26, 10, 30, tzinfo=UTC) + timedelta(
        days=index // 3, hours=8 * (index % 3)
    )
    end = start + timedelta(hours=8)
    shift_id = f"DEMO:2026-10-{26 + index // 3:02}:S{index % 3 + 1}"
    plan = digest_id("PLN", shift_id)
    goal = digest_id("GOAL", (plan, team, shift_id))
    revision = prev.evaluation.revision + 1 if prev else 1
    units = {}
    facts = []
    for ordinal, minutes, earned in ((1, cp, True), (2, total - cp, False)):
        if not minutes:
            continue
        unit = _unit(policy, ordinal, age=age, spm=minutes)
        uid = digest_id("UNIT", (goal, unit.phase.id, None))
        units[uid] = replace(unit, id=uid)
        facts.append(
            UnitFact(
                goal,
                uid,
                "EARNED" if earned else "MISSED",
                Fraction(minutes),
                (),
                digest_id("EVT", uid) if earned else None,
                end - timedelta(minutes=5) if earned else None,
            )
        )
    proof = {"unit_facts": facts, "shift": {"plan_of_record_id": plan}}
    e = score.build_evaluation(
        scope_key=SCOPE,
        series_key=f"GOAL:{team}:{shift_id}:grading-demo-v1",
        revision=revision,
        supersedes=prev.evaluation.evaluation_id if prev else None,
        goal_id=goal if total else None,
        team=team,
        shift_id=shift_id,
        cutoff_utc=end,
        knowledge_time_utc=end + timedelta(days=revision),
        policy=policy,
        goal_set_sha=content_sha256(units),
        evidence_sha=content_sha256(proof),
        components=score.components(facts, (), (), policy),
        coverage_reasons=("COVERAGE_MISSING",) if unknown else (),
    )
    uid = facts[0].unit_id if facts else None
    incumbent = digest_id("ASG", uid)
    return p.Revision(
        e,
        strict_loads(canonical_bytes(proof)),
        units,
        VALUATION,
        unlocks={uid: (UNLOCK, GRAPH, unlocks)} if unlocks else {},
        kept={uid: incumbent} if defended else {},
        scarce=frozenset([uid]) if scarce else frozenset(),
        eligible=frozenset([uid]) if defended else frozenset(),
        self_missed=self_missed,
    )


def _events(policy, *revisions):
    stream = p.EventStream()
    for revision in revisions:
        stream.extend(p.recognition_events(None, revision, stream, policy))
    return stream


def _badges(policy, revisions, stream, badges=(), *, closed=(), flags=None):
    return badge_awards(
        revisions, stream, badges, policy, closed_months=closed, as_of=AS_OF, flags=flags
    )


def test_badges_are_deterministic_and_name_their_evidence(policy):
    rows = [_shift(policy, i) for i in range(2)]
    rows.append(_shift(policy, 2, age=2, unlocks=JOBS, scarce=True, defended=True))
    stream = _events(policy, *rows)
    awards = _badges(policy, rows, stream, closed={OCTOBER})
    assert {item.badge for item in awards} == {
        "Recovery",
        "CommitmentKeeper",
        "SkillSteward",
        "Firebreak",
        "SteadyShift",
        "MonthlyChampion",
    }
    assert canonical_bytes(awards) == canonical_bytes(
        _badges(policy, reversed(rows), reversed(tuple(stream)), closed={OCTOBER})
    )
    for award in awards:
        assert award.revision == 1 and not award.revoked and award.supersedes is None
        assert award.earning_event_ids and set(award.earning_event_ids) <= stream.by_id.keys()
        if award.badge in {"MonthlyChampion", "SteadyShift"}:
            assert award.earning_evaluation_ids == tuple(r.evaluation.evaluation_id for r in rows)
        else:
            assert award.earning_evaluation_ids == (rows[-1].evaluation.evaluation_id,)
        if award.badge == "Firebreak":
            assert award.period == f"{UNLOCK}:{GRAPH}"
            assert {stream.by_id[k].event_type for k in award.earning_event_ids} == {
                "completion_credited",
                "dependency_unlocked",
            }
    limited = _shift(policy, 2, unlocks=(JOBS[0], JOBS[1], JOBS[0]), self_missed=True, defended=True)
    assert not _badges(policy, [limited], _events(policy, limited))


def test_no_duplicate_xp_or_badges_on_rerun_and_month_transition(policy):
    row = _shift(policy, age=3, defended=True)
    stream = _events(policy, row)
    before = tuple(stream)
    flags = set()
    original = _badges(policy, [row], stream, flags=flags)
    assert flags == {"MONTH_NOT_CLOSED"}
    assert {b.badge for b in original} == {"Recovery", "CommitmentKeeper"}
    stream.extend(p.badge_events(original, stream, policy))
    assert not _badges(policy, [row], stream, original)
    (monthly,) = _badges(policy, [row], stream, original, closed={OCTOBER})
    assert monthly.badge == "MonthlyChampion"
    assert monthly.earning_evaluation_ids == (row.evaluation.evaluation_id,)
    all_badges = [*original, monthly]
    stream.extend(p.badge_events(all_badges, stream, policy))
    assert not _badges(policy, [row], stream, all_badges, closed={OCTOBER})
    assert not p.badge_events(all_badges, stream, policy)
    assert sum(e.value for e in stream) == sum(e.value for e in before)


def test_monthly_champion_waits_and_breaks_ties(policy):
    a = _shift(policy, team="A", cp=600)
    b = _shift(policy, team="B", cp=300)
    c = _shift(policy, 1, team="B", cp=300)
    stream = _events(policy, a, b, c)
    pending = _shift(policy, 1, team="B", cp=300, unknown=True)
    flags = set()
    assert not _badges(policy, [a, b, pending], stream, closed={OCTOBER}, flags=flags)
    assert "MONTH_NOT_CLOSED" in flags
    (winner,) = _badges(policy, [a, b, c], stream, closed={OCTOBER})
    assert winner.team == "A" and winner.badge == "MonthlyChampion"
    revised = _shift(policy, team="A", cp=0, prev=a)
    stream.extend(p.recognition_events(a, revised, stream, policy))
    removed, next_winner = _badges(policy, [revised, b, c], stream, [winner], closed={OCTOBER})
    assert removed.badge == "MonthlyChampion" and removed.revoked and removed.revision == 2
    assert removed.supersedes == winner.badge_award_id
    assert removed.earning_event_ids == winner.earning_event_ids
    assert next_winner.team == "B" and next_winner.revision == 1
    assert next_winner.earning_evaluation_ids == (
        b.evaluation.evaluation_id,
        c.evaluation.evaluation_id,
    )
    assert not _badges(
        policy, [revised, b, c], stream, [winner, removed, next_winner], closed={OCTOBER}
    )


def test_badge_revocations_supersede_once_and_verified_return_can_reearn(policy):
    options = {"scarce": True, "age": 2, "defended": True, "unlocks": JOBS}
    row = _shift(policy, cp=1000, **options)
    stream = _events(policy, row)
    initial = _badges(policy, [row], stream)
    assert len(initial) == 4
    stream.extend(p.badge_events(initial, stream, policy))
    lost = _shift(policy, cp=0, prev=row)
    stream.extend(p.recognition_events(row, lost, stream, policy))
    revoked = _badges(policy, [lost], stream, initial)
    assert len(revoked) == 4 and all(r.revoked for r in revoked)
    assert {r.supersedes for r in revoked} == {r.badge_award_id for r in initial}
    stream.extend(p.badge_events(revoked, stream, policy))
    assert not p.live_events(stream)
    history = [*initial, *revoked]
    assert not _badges(policy, [lost], stream, history)
    returned = _shift(policy, cp=1000, prev=lost, **options)
    stream.extend(p.recognition_events(lost, returned, stream, policy))
    reissued = _badges(policy, [returned], stream, history)
    assert len(reissued) == 4 and all(b.revision == 3 and not b.revoked for b in reissued)
    assert {r.supersedes for r in reissued} == {r.badge_award_id for r in revoked}
    assert not _badges(policy, [returned], stream, [*history, *reissued])


def test_steady_shift_runs_skip_neutral_defer_unknown_break_below_threshold(policy):
    rows = [_shift(policy, i) for i in range(7)]
    rows[1] = _shift(policy, 1, cp=0, total=0)
    stream = _events(policy, *rows)
    awards = _badges(policy, rows, stream)
    assert [(r.badge, r.period) for r in awards] == [
        ("SteadyShift", rows[i].evaluation.shift_id) for i in (3, 6)
    ]
    below = _shift(policy, 2, cp=899)
    assert below.evaluation.score == Decimal("89.9")
    broken = [rows[0], rows[1], below, *rows[3:]]
    (last,) = _badges(policy, broken, _events(policy, *broken))
    assert last.period == rows[5].evaluation.shift_id
    flags = set()
    uncertain = [*rows[:2], _shift(policy, 2, unknown=True), *rows[3:]]
    assert not _badges(policy, uncertain, stream, awards, flags=flags)
    assert "STREAK_DEFERRED_UNKNOWN" in flags
    changed = _shift(policy, 2, cp=0, prev=rows[2])
    stream.extend(p.recognition_events(rows[2], changed, stream, policy))
    updates = _badges(policy, [*rows[:2], changed, *rows[3:]], stream, awards)
    assert [r.revoked for r in updates] == [True, True, False]
    assert updates[-1].period == rows[5].evaluation.shift_id


def test_steady_shift_waits_for_missing_correction_before_replacing_streak(policy):
    rows = [_shift(policy, i) for i in range(4)]
    stream = _events(policy, *rows)
    (award,) = _badges(policy, rows, stream)
    assert award.period == rows[2].evaluation.shift_id
    corrected = _shift(policy, cp=0, prev=rows[0])
    unresolved = replace(corrected, evidence=None, units={}, valuation_date=None)
    flags = set()
    assert not _badges(policy, [unresolved, *rows[1:]], stream, [award], flags=flags)
    assert {"AWARD_EVIDENCE_MISSING", "STREAK_DEFERRED_UNKNOWN"} <= flags
    stream.extend(p.recognition_events(rows[0], corrected, stream, policy))
    removed, replacement = _badges(policy, [corrected, *rows[1:]], stream, [award])
    assert removed.revoked and removed.supersedes == award.badge_award_id
    assert not replacement.revoked and replacement.period == rows[3].evaluation.shift_id


def test_no_verified_output_no_award_and_expiry_is_not_revocation(policy):
    zero = _shift(policy, cp=0)
    assert not _badges(policy, [zero], (), closed={OCTOBER})
    row = _shift(policy, age=2)
    stream = _events(policy, row)
    awards = _badges(policy, [row], stream, closed={OCTOBER})
    assert len(awards) == 2
    expired = replace(row, evidence=None, units={}, valuation_date=None)
    flags = set()
    assert not _badges(policy, [expired], stream, awards, closed={OCTOBER}, flags=flags)
    assert "AWARD_EVIDENCE_MISSING" in flags
    for missing in ((), tuple(e for e in stream if e.event_type != "completion_credited")):
        flags = set()
        assert not _badges(policy, [row], missing, closed={OCTOBER}, flags=flags)
        assert "AWARD_EVIDENCE_MISSING" in flags
    with pytest.raises(ValueError, match="DUPLICATE_TEAM_SHIFT"):
        _badges(policy, [row, row], stream)


def test_active_badge_holds_its_earning_proof_on_equivalent_revision(policy):
    row = _shift(policy, age=2)
    stream = _events(policy, row)
    first = _badges(policy, [row], stream, closed={OCTOBER})
    revision = _shift(policy, age=2, prev=row)
    assert not p.recognition_events(row, revision, stream, policy)
    assert not _badges(policy, [revision], stream, first, closed={OCTOBER})


def test_firebreak_survives_updated_qualifying_proof_and_revokes_on_threshold_loss(policy):
    first = _shift(policy, unlocks=(*JOBS, digest_id("JOB", 4)))
    stream = _events(policy, first)
    (issued,) = _badges(policy, [first], stream)
    assert issued.badge == "Firebreak"
    fewer = _shift(policy, unlocks=JOBS, prev=first)
    stream.extend(p.recognition_events(first, fewer, stream, policy))
    assert not _badges(policy, [fewer], stream, [issued])
    only_two = _shift(policy, unlocks=JOBS[:2], prev=fewer)
    stream.extend(p.recognition_events(fewer, only_two, stream, policy))
    (revoked,) = _badges(policy, [only_two], stream, [issued])
    assert revoked.revoked and revoked.supersedes == issued.badge_award_id
    assert not _badges(policy, [only_two], stream, [issued, revoked])


def test_badge_requires_all_eligible_and_scarce_units_and_own_scope(policy):
    row = _shift(policy, defended=True, scarce=True)
    stream = _events(policy, row)
    assert {b.badge for b in _badges(policy, [row], stream)} == {"SkillSteward", "CommitmentKeeper"}
    both = frozenset(row.units)
    partial = replace(row, eligible=both, scarce=both)
    assert not _badges(policy, [partial], stream)
    elsewhere = replace(row, evaluation=replace(row.evaluation, scope_key="OTHER"))
    with pytest.raises(ValueError, match="SCOPE_MISMATCH"):
        _badges(policy, [row, elsewhere], stream)
    flags = set()
    assert not _badges(policy, [row], [replace(e, team="OTHER") for e in stream], flags=flags)
    assert "AWARD_EVIDENCE_MISSING" in flags
