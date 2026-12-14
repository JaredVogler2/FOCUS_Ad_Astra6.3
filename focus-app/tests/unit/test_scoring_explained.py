"""A57–60 and A84. Exact traces, closed-period pooling and policy boundaries."""

from dataclasses import replace
from decimal import Decimal, localcontext
from fractions import Fraction

import pytest

from focus.codec import canonical_bytes, content_sha256, decode_canonical
from focus.config import load_settings
from focus.contracts.evaluation import Evaluation, Ratios
from focus.ids import digest_id
from focus.performance import score
from focus.policy import load_policy_set
from tests.unit.test_score_facts import AT, SHIFT, facts


@pytest.fixture(scope="module")
def policy():
    # Historical D-27 control. Preserve the published 80/20 calibration vectors.
    return load_policy_set(load_settings({"FOCUS_GRADING_POLICY_ID": "grading-demo-v1"})).grading


def _policy(policy, **replacements):
    values = dict(policy.values)
    for key, value in replacements.items():
        name = "score." + key
        values[name] = replace(values[name], value=value)
    return replace(policy, values=values)


def _evaluation(policy, c, team="A", reasons=()):
    return score.build_evaluation(
        scope_key="DEMO",
        series_key=f"GOAL:{team}:{SHIFT}:{policy.policy_key}",
        revision=1,
        supersedes=None,
        goal_id=digest_id("GOAL", team),
        team=team,
        shift_id=SHIFT,
        cutoff_utc=AT,
        knowledge_time_utc=AT,
        policy=policy,
        goal_set_sha=content_sha256((team, SHIFT)),
        evidence_sha=content_sha256((team, c)),
        components=c,
        coverage_reasons=reasons,
    )


def test_owner_example_and_worked_example(policy):
    assert [
        score.formula(600, e, 480, u, 0, policy).score for e, u in ((0, 240), (120, 240), (0, 0))
    ] == [96, 100, 80]
    c = facts(policy, 1000, 720, 100, 80)
    row = _evaluation(policy, c)
    assert (row.score, row.grade) == (Decimal("87.1"), "B")
    assert (row.result.A, row.result.H, row.result.base, row.result.final) == (
        Fraction(8, 9),
        Fraction(4, 5),
        Fraction(784, 9),
        Fraction(784, 9),
    )
    assert row == decode_canonical(canonical_bytes(row), Evaluation)
    assert [
        str(score.formula(1000, 100, cp, u, o, policy).score)
        for cp, u, o in ((720, 0, 0), (800, 0, 0), (720, 80, 10), (900, 100, 0))
    ] == ["80.0", "88.9", "86.0", "100.0"]
    notes = ("NO_REASON_ON_RECORD", "CLAIMS_PENDING_REVIEW: 2")
    assert score.status_and_score(c, policy, notes) == ("demonstration", row.score, row.grade, notes)


def test_rounding_only_after_sums_and_bands(policy):
    for value, display, grade in (
        ("89.95", "90.0", "A"),
        ("89.94", "89.9", "B"),
        ("80", "80.0", "B"),
        ("70", "70.0", "C"),
        ("60", "60.0", "D"),
        ("59.9", "59.9", "F"),
    ):
        with localcontext() as ctx:
            ctx.prec = 2
            result = score.formula(100, 0, Fraction(value), 0, 0, policy)
        assert result.final == Fraction(value) and (str(result.score), result.grade) == (display, grade)
    assert score.round_half_up(Fraction("-1.235"), 2) == Decimal("-1.24")
    assert score.round_half_up(Fraction("0.499999999999999999999999"), 0) == 0
    # Individually rounded 89.9 and 90.0 would average to an A.
    a, b = (facts(policy, 100, Fraction(value)) for value in ("89.90", "89.95"))
    assert score.status_and_score(score.pooled((a, b)), policy)[1:3] == (Decimal("89.9"), "B")


def test_pooled_aggregate_is_60_not_the_average_75(policy):
    a = _evaluation(policy, facts(policy, 400, 200))
    b = _evaluation(policy, facts(policy, 100, 100), "B")
    result = score.aggregate([a, b], policy)
    assert (a.score, b.score, result.score, result.grade) == (50, 100, 60, "D")
    assert result.components.Cp == 300 and result.components.D == 500
    assert result.kind == "AGGREGATE" and result.team is result.goal_id is result.shift_id is None
    assert result.evidence_sha == content_sha256(score.aggregate_evidence((a, b)))
    assert result.evaluation_id == digest_id("EVL", ("DEMO", result.series_key, 1, result.evidence_sha))
    assert result == score.aggregate((b, a), policy)
    assert result.result == score.formula(500, 0, 300, 0, 0, policy)
    with pytest.raises(ValueError, match="OUT_OF_SCOPE"):
        score.aggregate((a, replace(b, scope_key="not-this-site")), policy)
    with pytest.raises(ValueError, match="DUPLICATE_TEAM_SHIFT"):
        score.aggregate((a, a), policy)


def test_ratios_and_period_reasons_are_the_shared_api(policy):
    c = facts(policy, 400, 348, u=24, affected=12)
    assert score.ratios(c) == Ratios(Fraction(372, 400), Fraction(348, 400), Fraction(12, 400))
    assert score.ratios(replace(c, Uc=None)) is None
    assert score.ratios(facts(policy, 100, 0, e=100)) is None
    rows = (
        _evaluation(policy, c),
        _evaluation(policy, c, "B"),
        _evaluation(policy, c, "C", ("WINDOW_OPEN",)),
    )
    assert score.period_reasons(rows) == ("SHIFTS_NOT_SCORED: 1 of 3",)
    assert score.aggregate(rows, policy).status == "unknown"
    mixed = (*rows[:2], replace(rows[2], policy_sha="b" * 64, components=replace(c, Uc=None)))
    assert score.period_reasons(mixed) == (
        "SHIFTS_NOT_SCORED: 1 of 3",
        "MIXED_POLICY",
        "COMPONENT_UNKNOWN",
    )
    assert score.aggregate(mixed, policy).score is None
    assert score.aggregate(mixed[:2], policy).score is not None
    assert score.period_reasons((_evaluation(policy, facts(policy, 0, 0)),)) == ()


def test_official_status_needs_an_applicable_policy_receipt(policy):
    c = facts(policy, 200, 170)
    row = _evaluation(policy, c)
    assert row.status == "demonstration" and row.label == "DEMONSTRATION — not an approved labor grade"
    pending = _policy(policy, policy_status="OFFICIAL")
    e = _evaluation(pending, c)
    assert e.status == "unknown" and e.status_reasons == ("SCORE_POLICY_UNAPPROVED",)
    assert e.policy_status == "DEMONSTRATION" and e.grade is e.score is None
    synthetic = _policy(pending, policy_approval_ref="TEST-ONLY")
    assert _evaluation(synthetic, c).status == "official"
    assert _evaluation(policy, c) == row


def test_personal_grades_stay_disabled_without_their_own_policy(policy):
    assert score.personal_grade_refusal(policy) == "PERSONAL_GRADES_DISABLED"
    personal = _policy(policy, personal_grades_enabled=True)
    assert score.personal_grade_refusal(personal) == "PERSONAL_GRADES_UNAPPROVED"
    assert "SCORE_POLICY_INVALID: personal" in score.score_policy_errors(personal)
    assert score.status_and_score(facts(policy, 100, 100), personal)[:3] == ("unknown", None, None)


def test_weights_are_exact_fractions(policy):
    assert (score.attainment_weight(policy), score.adherence_weight(policy)) == (
        Fraction(4, 5),
        Fraction(1, 5),
    )
    assert not score.score_policy_errors(policy)
    with pytest.raises(TypeError, match="EXACT_INPUT_REQUIRED"):
        score.formula(100, 0, 80.1, 0, 0, policy)
    for kwargs, code in [
        ({"attainment_weight": 0.8}, "weights"),
        ({"attainment_weight": "1.10", "adherence_weight": "-0.10"}, "weights"),
        ({"attainment_weight": "0.81"}, "weights"),
        ({"bands": (("A", 90), ("B", 80), ("C", 80), ("D", 60))}, "bands"),
        ({"shift_cap": 101}, "rounding"),
        ({"rounding": "HALF_EVEN"}, "rounding"),
        ({"oos_rate": "1.10"}, "oos_rate"),
        ({"policy_status": "TENTATIVE"}, "status"),
    ]:
        p = _policy(policy, **kwargs)
        reason = "SCORE_POLICY_INVALID: " + code
        assert reason in score.score_policy_errors(p)
        assert score.status_and_score(facts(p, 200, 100), p) == ("unknown", None, None, (reason,))
        with pytest.raises(ValueError, match=reason):
            score.formula(100, 0, 60, 0, 0, p)


def test_no_obligation_members_never_increment_credited_output(policy):
    from types import SimpleNamespace

    zero = facts(policy, 0, 0)
    extra = facts(policy, 0, 0, u=100)
    held = facts(policy, 200, 100)
    # A covered shift with B=0 can have extra output. Verified work on
    # an uncovered shift is retained only in the job record.
    neutral = _evaluation(policy, zero, "Z", ("NO_OBLIGATION_PLAN",))
    assert score.aggregate((_evaluation(policy, held), neutral), policy).score == 50
    assert (
        score.aggregate((_evaluation(policy, held), _evaluation(policy, extra, "X")), policy).score
        == 90
    )
    assert score.period_reasons([SimpleNamespace(evaluation=neutral)]) == ()
    with pytest.raises(ValueError, match="NO_OBLIGATION_COMPONENTS"):
        _evaluation(policy, extra, "Z", ("NO_OBLIGATION_PLAN",))
    corrupt = replace(held, D=held.D + 1)
    assert score.ratios(corrupt) is None
    assert score.status_and_score(corrupt, policy) == (
        "unknown",
        None,
        None,
        ("INCONSISTENT_DENOMINATOR",),
    )


def test_streamed_period_pools_match_the_frozen_result_in_any_order(policy):
    from itertools import permutations
    from types import SimpleNamespace

    known = _evaluation(policy, facts(policy, 400, 200))
    good = _evaluation(policy, facts(policy, 100, 100), "B")
    neutral = _evaluation(policy, facts(policy, 0, 0, u=100), "C")
    gap = _evaluation(policy, facts(policy, 90, 30), "D", ("WINDOW_OPEN",))
    legacy = replace(gap, components=replace(gap.components, Uc=None), policy_sha="c" * 64)

    def compare(projection, frozen):
        assert projection.components == frozen.components
        assert projection.result == frozen.result
        assert projection.status == frozen.status
        assert projection.status_reasons == frozen.status_reasons
        assert (projection.score, projection.grade) == (frozen.score, frozen.grade)

    for members in ((known, good), (known, neutral, legacy), (gap,), (neutral,), (known, gap, good)):
        frozen = score.aggregate(members, policy)
        scored = tuple(row for row in members if row.status != "unknown")
        missing = len(members) - len(scored)
        for order in permutations(members):
            period = score.RollupAccumulator(policy, scope_key="DEMO")
            for row in order:
                period.add(SimpleNamespace(evaluation=row))
            summary = period.finish()
            assert (summary.count, summary.unscored) == (len(order), missing)
            compare(summary.official, frozen)
            if missing and scored:
                compare(summary.partial, score.aggregate(scored, policy))
            else:
                assert summary.partial is None
            assert summary == period.finish()
    matching_other = (replace(known, policy_sha="b" * 64), replace(good, policy_sha="b" * 64))
    period = score.RollupAccumulator(policy)
    for member in matching_other:
        period.add(member)
    assert period.finish().official.status_reasons == ("MIXED_POLICY",)


def test_period_rejects_cross_scope_and_non_goal_members_before_adding(policy):
    period = score.RollupAccumulator(policy, scope_key="DEMO")
    row = _evaluation(policy, facts(policy, 100, 70))
    with pytest.raises(ValueError, match="OUT_OF_SCOPE"):
        period.add(replace(row, scope_key="OTHER"))
    with pytest.raises(ValueError, match="INVALID_AGGREGATE_MEMBER"):
        period.add(score.aggregate((row,), policy))
    assert period.finish() == score.PeriodSummary(0, 0, None, None)
    period.add(row)
    assert period.finish().official.score == 70


def test_period_releases_members_and_preserves_freeze_proof(policy):
    import gc
    import weakref
    from dataclasses import fields

    class Tracked(Evaluation):
        pass

    base = _evaluation(policy, facts(policy, 120, Fraction(83, 3)))
    args = {f.name: getattr(base, f.name) for f in fields(base)}
    period = score.RollupAccumulator(policy)
    references = []

    def stream():
        for i in range(512):
            row = Tracked(**dict(args, team=f"team-{i}", evaluation_id=digest_id("EVL", i)))
            references.append(weakref.ref(row))
            period.add(row)
            yield row
        # Freezes may retain identifiers, but not the prior projection objects.
        gc.collect()
        assert sum(ref() is not None for ref in references) <= 1

    proposal, evidence = score.aggregate_with_evidence(stream(), policy)
    summary = period.finish()
    assert summary.count == 512 and summary.official.components.Cp == Fraction(83 * 512, 3)
    assert summary.official.result == proposal.result == base.result
    assert evidence == {"members": sorted(digest_id("EVL", i) for i in range(512))}
    assert proposal.evidence_sha == content_sha256(evidence)
    assert proposal.goal_set_sha == content_sha256([base.goal_set_sha] * 512)
    assert proposal.series_key == "AGG:business_unit:ALL:custom:2026-10-26:2026-10-26"
