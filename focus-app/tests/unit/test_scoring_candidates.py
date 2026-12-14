"""A131, A136. Compare shadow variants without letting them enter production grading."""

from dataclasses import fields, replace
from datetime import date, timedelta
from decimal import Decimal
from fractions import Fraction as F

import pytest

from focus.codec import canonical_bytes, content_sha256
from focus.config import load_settings
from focus.data.history_store import JobOutcome, TeamShift
from focus.data.performance_store import StoredJob, StoredShift
from focus.ids import digest_id
from focus.performance import score as canonical
from focus.policy import load_policy_set
from tests.unit.test_score_facts import AT, GOAL, SHIFT, facts, vectors, violation
from tools import calibrate_scores as calibration
from tools import right_work_score as right
from tools.scoring_lab import candidates as lab
from tools.scoring_lab.stored import records


@pytest.fixture(scope="module")
def policy():
    # Historical D-27 control. Preserve the published 80/20 calibration vectors.
    return load_policy_set(load_settings({"FOCUS_GRADING_POLICY_ID": "grading-demo-v1"})).grading


def test_candidates_sc0_equals_score_py(policy):
    table = vectors(policy)
    assert set(table) == {f"V{i}" for i in range(1, 26)}
    for name, (c, expected) in table.items():
        status, rounded, _, _ = canonical.status_and_score(c, policy)
        value = lab.score(lab.ExtendedComponents.from_components(c), lab.SC0, policy)
        assert (value.status, value.rounded) == (status, rounded), name
        if expected is None:
            assert value.value is None
        else:
            direct = canonical.formula(c.B, c.E, c.Cp, c.Uc, c.O, policy)
            assert value.value == direct.final and str(value.rounded) == expected


def test_weight_only_changes_keep_v2_oos_charge_with_relief_and_extra_work():
    current = load_policy_set(load_settings({"FOCUS_GRADING_POLICY_ID": "grading-demo-v2"})).grading
    c = facts(current, 400, 150, 100, 100, affected=100)
    row = lab.ExtendedComponents.from_components(c, S_M=F(150))
    # A = 250/300, H = 150/300, OOS = 10/400. Relief leaves the charge at 2.5 points.
    baseline = lab.score(row, lab.SC0, current)
    assert baseline.oos_charge == F("2.5")
    assert baseline.unclamped == baseline.value == F("67.5")
    assert lab.score(row, lab.candidate("SC1", F("0.60")), current) == baseline
    assert right.right_work(row, current, variant="must-only", w_m=F("0.60")) == baseline
    assert right.right_work(row, current, variant="dec33", rho=F("0.60"), flat_tiers=True) == baseline
    historical_weight = lab.score(row, lab.candidate("SC1", F("0.80")), current)
    assert historical_weight.oos_charge == baseline.oos_charge
    assert historical_weight.value - baseline.value == F(20, 3)


def test_right_work_variants_reproduce_canonical_at_flat_settings(policy):
    for c, _ in vectors(policy).values():
        row = lab.ExtendedComponents.from_components(
            c, D_tier={"MUST": c.D}, Cp_tier={"MUST": c.Cp}, O_tier={"MUST": c.O}, S_M=c.D - c.Cp
        )
        baseline = lab.score(row, lab.SC0, policy)
        assert (
            right.right_work(row, policy, variant="dec33", rho=F("0.80"), flat_tiers=True) == baseline
        )
        assert right.right_work(row, policy, variant="must-only", w_m=F("0.80")) == baseline
        assert right.right_work(replace(row, S_M=F()), policy, variant="must-only") == baseline


@pytest.mark.parametrize(
    "relief,planned,must,extra,rate,exact",
    [
        (0, 300, 0, 100, "0.30", 95),
        (0, 300, 100, 100, "0.30", F(165, 2)),
        (0, 300, 100, 100, "0.50", F(175, 2)),
        (0, 300, 100, 0, "0.30", 75),
        (0, 200, 100, 150, "0.30", F(135, 2)),
        (100, 200, 100, 100, "0.30", F(485, 6)),
        (0, 200, 100, 100, "0.30", F(115, 2)),
        (100, 300, 0, 0, "0.30", 100),
        (0, 400, 0, 100, "0.30", 100),
    ],
)
def test_sc2_vectors(policy, relief, planned, must, extra, rate, exact):
    c = facts(policy, 400, planned, relief, extra)
    row = lab.ExtendedComponents.from_components(c, S_M=F(must))
    got = right.right_work(row, policy, variant="must-only", w_m=F(rate))
    assert got.value == exact
    assert got.rounded == canonical.round_half_up(exact, 1)


@pytest.mark.parametrize("cp,extra", [(0, 50), (40, 60)])
def test_sc2_excusal_never_lowers(policy, cp, extra):
    def value(e):
        row = lab.ExtendedComponents.from_components(facts(policy, 100, cp, e, extra), S_M=F(50))
        return lab.score(row, lab.candidate("SC2", F("0.30")), policy).value

    assert value(10) > value(0)


def test_sc2_pooled_from_summed_components(policy):
    a = facts(policy, 400, 300)
    b = facts(policy, 100, 100, u=100)
    row = lab.ExtendedComponents.from_components(canonical.pooled((a, b)), S_M=F(100))
    assert right.right_work(row, policy, variant="must-only").value == 86


def test_candidate_controls_and_unknown_criticality(policy):
    c = facts(policy, 400, 300, u=100, affected=100)
    r = lab.ExtendedComponents.from_components(
        c,
        S_M=F(100),
        Q=F(50),
        available=F(800),
        D_tier={"MUST": 100, "PLAN": 300},
        Cp_tier={"PLAN": 300},
        O_tier={"MUST": 10},
        by_line={1301: (100, 0, 100, 10), 1302: (300, 300, 0, 0)},
    )
    env = lab.Environment(policy, {1301: F(1)})

    def value(name, rate=None):
        return lab.score(r, lab.candidate(name, F(rate) if rate else None), env).value

    assert value("SC0") == F("92.5")
    assert value("SC1", "0.60") == F("87.5")
    assert value("SC2", "0.30") == 80
    assert value("SC3", "0.30") == F("86.25")
    assert value("SC4", "0.30") == 62
    assert value("SC5", "1") == 88
    assert lab.score(r, lab.candidate("SC5", 1), env).unknown_criticality_lines == 1
    assert (
        lab.score(replace(r, by_line={1301: r.by_line[1301]}), lab.candidate("SC5", 1), env)
        == lab.UNKNOWN
    )
    assert value("SC6") == F("72.5")
    assert value("SC7") == 90
    assert value("SC8") == F("47.5")
    assert value("SC9") == F("97.5")
    assert lab.score(replace(r, available=None), lab.candidate("SC8"), env) == lab.UNKNOWN
    assert lab.score(
        replace(r, D_tier={"FILL": 100}, O_tier={"FILL": 10}), lab.candidate("SC4", F("0.50")), env
    ).value == F(640, 7)


def test_candidates_keep_unknown_and_neutral_distinct(policy):
    r = lab.ExtendedComponents.from_components(facts(policy, 100, 0, 100))
    unknown = lab.ExtendedComponents.from_components(
        replace(facts(policy, 100, 100), oos_affected=None)
    )
    grid = list(lab.candidates())
    assert len(grid) == len({cand.sha() for cand in grid}) == 20
    for cand in grid:
        assert cand.sha() == content_sha256((cand.family, cand.params))
        assert lab.score(r, cand, policy) == lab.NEUTRAL
        assert lab.score(unknown, cand, policy) == lab.UNKNOWN
        assert lab.score(replace(r, Uc=None), cand, policy) == lab.UNKNOWN
        assert lab.score(replace(r, reasons=("WINDOW_OPEN",)), cand, policy) == lab.UNKNOWN
    with pytest.raises(TypeError, match="EXACT_INPUT"):
        lab.candidate("SC2", 0.30)
    with pytest.raises(ValueError, match="INVALID_RATE"):
        lab.candidate("SC2", 0)
    assert not any("person" in f.name for f in fields(r))


def test_calibration_blinds_supervisors_and_compares_only_adjacent_weeks(policy):
    weeks = {
        ("PRIVATE", date(2026, 10, 19)): Decimal("91.0"),
        ("PRIVATE", date(2026, 10, 26)): Decimal("89.9"),
        ("PRIVATE", date(2026, 11, 9)): Decimal("91.0"),
        ("PRIVATE", date(2026, 11, 16)): None,
    }
    assert calibration.flips(weeks, policy) == {"changes": 1, "consecutive_pairs": 1, "share": 1}
    key = b"private-fixture-example"
    sample = calibration.blinded_sample(weeks, key, policy)
    assert len(sample["team_week_tokens"]) == 3
    assert b"PRIVATE" not in canonical_bytes(sample) and b"91.0" not in canonical_bytes(sample)
    assert sample == calibration.blinded_sample(weeks, key, policy)
    assert sample != calibration.blinded_sample(weeks, key + b"-new", policy)
    result = calibration.supervisor_check([("F", "A"), ("C", "B"), ("A", "A")])
    assert result["within_one"] == F(2, 3) and not result["sample_size_met"]


def _stored(policy, c, jobs, *, team="TEAM"):
    shift = TeamShift(
        AT.date(),
        1,
        AT - timedelta(hours=8),
        AT,
        "DEMO",
        None,
        None,
        digest_id("PLN", "synthetic"),
        False,
        tuple(jobs),
        hours_available=F(4),
    )
    e = canonical.build_evaluation(
        scope_key="DEMO",
        series_key=team,
        revision=1,
        supersedes=None,
        goal_id=GOAL,
        team=team,
        shift_id=SHIFT,
        cutoff_utc=AT,
        knowledge_time_utc=AT,
        policy=policy,
        goal_set_sha=content_sha256(GOAL),
        evidence_sha=content_sha256(shift),
        components=c,
    )
    return StoredShift(e, shift, False), tuple(
        StoredJob(e.evaluation_id, team, SHIFT, AT.date(), None, j, None) for j in jobs
    )


def test_charge_allocation_keeps_directed_units_and_expired_evidence_out_of_the_weighted_charge(policy):
    charged = violation(100)
    directed = replace(
        violation(100, False, False),
        unit_id=digest_id("UNIT", "directed"),
        violation_id=digest_id("SQV", "directed"),
    )
    ignored = replace(
        violation(100, True, False),
        unit_id=digest_id("UNIT", "directed"),
        violation_id=digest_id("SQV", "ignored"),
    )
    row, jobs = _stored(
        policy,
        facts(policy, 200, 200, affected=100),
        [
            JobOutcome("A", None, "done", F(100), True, unit_id=charged.unit_id, priority_tier="MUST"),
            JobOutcome("B", None, "done", F(100), True, unit_id=directed.unit_id, priority_tier="FILL"),
        ],
    )

    def evidence(e):
        assert e == row.evaluation
        return {"shift": row.shift, "oos": (charged, directed, ignored, charged)}

    report = records([row], jobs, policy, evidence=evidence)
    assert report[0].values.O_tier == {"MUST": F(10)}
    assert right.compare(report, policy, variant="dec33")["pooled"]["shadow"] == Decimal("92.0")
    expired = records([row], jobs, policy, evidence=lambda e: None)
    weighted = right.compare(expired, policy, variant="dec33")
    assert weighted["unresolved_charge_allocations"] == 1 and weighted["pooled"]["shadow"] is None
    for flat in ({"variant": "must-only"}, {"variant": "dec33", "rho": F("0.8"), "flat_tiers": True}):
        result = right.compare(expired, policy, **flat)
        assert result["pooled"]["baseline"] == result["pooled"]["shadow"] == Decimal("95.0")
    with pytest.raises(ValueError, match="RETRO_PARITY_FAILED"):
        records([row], jobs[:1], policy)
    with pytest.raises(ValueError, match="RETRO_PARITY_FAILED"):
        records([row, row], jobs, policy)
    with pytest.raises(ValueError, match="MIXED_SCOPE"):
        records(
            [row, row._replace(evaluation=replace(row.evaluation, scope_key="OTHER"))], jobs, policy
        )


@pytest.mark.parametrize("raises", [True, False])
def test_projection_honors_approved_addition_policy_and_silent_misses(policy, raises):
    name = "score.approved_addition_raises_expected"
    p = replace(policy, values={**policy.values, name: replace(policy.raw(name), value=raises)})
    c = facts(p, 100, 0, added=40)
    row, jobs = _stored(
        p,
        c,
        [
            JobOutcome(
                "A", None, "missed", F(100), False, priority_tier="MUST", causes="NO_REASON_ON_RECORD"
            ),
            JobOutcome("B", None, "done", F(40), False, priority_tier="PLAN", origin="added"),
        ],
    )
    item = records([row], jobs, p)[0].values
    assert item.D == sum(item.D_tier.values()) == (140 if raises else 100)
    assert item.Cp == sum(item.Cp_tier.values()) == 40
    assert item.S_M == item.Q == item.Q_M == 100 and item.available == 240


def test_two_teams_pooled_shadow_matches_extra_work_across_the_combined_denominator(policy):
    first, a = _stored(
        policy,
        facts(policy, 400, 300),
        [
            JobOutcome("A", None, "missed", F(100), False, priority_tier="MUST"),
            JobOutcome("B", None, "done", F(300), False, priority_tier="PLAN"),
        ],
    )
    second, b = _stored(
        policy,
        facts(policy, 100, 100, u=100),
        [
            JobOutcome("C", None, "done", F(100), False, priority_tier="PLAN"),
            JobOutcome("D", None, "unplanned", F(100), False),
        ],
        team="OTHER",
    )
    comparison = right.compare(records([first, second], a + b, policy), policy, variant="must-only")
    assert comparison["same_display_and_status"] == 2
    assert comparison["pooled"]["baseline"] == Decimal("96.0")
    assert comparison["pooled"]["shadow"] == Decimal("86.0")
