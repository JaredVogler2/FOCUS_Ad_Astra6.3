"""A132, A133, A134, A135, A136. Canonical parity and proposal-only controls."""

import ast
from dataclasses import replace
from datetime import date
from decimal import Decimal
from fractions import Fraction as F
from pathlib import Path

import pytest
from hypothesis import given, settings
from hypothesis import strategies as st

from focus.performance import score as canonical
from tests.unit.test_score_facts import facts as components
from tests.unit.test_score_facts import vectors
from tools.scoring_lab.axioms import evaluate, expected, mixed_probe, probe
from tools.scoring_lab.candidates import SC0, ExtendedComponents, candidate, candidates, score
from tools.scoring_lab.components import extended, pool
from tools.scoring_lab.environment import SAFETY, TOOL, Options, transform
from tools.scoring_lab.facts import FIELDS, OffplanFact, TeamShiftFacts, UnitFact, grading
from tools.scoring_lab.recognition import capacity_recovered


def sample(done=300, miss=100, *, relief=False, extra=0, kind=SAFETY, evidence=("NCR:abc",), oos=False):
    b = done + miss
    c = components(grading(), b, done, miss if relief else 0, extra)
    if oos:
        c = replace(c, Uc=F())
    state, number, _, _ = canonical.status_and_score(c, grading())
    return TeamShiftFacts(
        "fixture",
        "scope",
        "team",
        "shift",
        date(2026, 10, 26),
        1,
        9,
        F(900),
        {k: getattr(c, k) for k in FIELDS},
        state,
        number,
        grading().semantic_sha,
        (
            UnitFact("1", 1, F(done), "PLAN", "EARNED", False, False, (), False, "planned"),
            UnitFact(
                "2",
                2,
                F(miss),
                "MUST",
                "MISSED",
                relief,
                not relief,
                (),
                False,
                "planned",
                kind,
                False,
                evidence,
            ),
        ),
        (OffplanFact(2, F(extra), oos),),
    )


def test_sc0_parity_with_score_py_on_all_vectors():
    cases = vectors(grading())
    assert len(cases) == 25
    for c, shown in cases.values():
        result = score(ExtendedComponents.from_components(c), SC0, grading())
        status, rounded, _, _ = canonical.status_and_score(c, grading())
        assert (result.status, result.rounded) == (status, rounded)
        if shown is not None:
            assert result.value == canonical.formula(c.B, c.E, c.Cp, c.Uc, c.O, grading()).final


@given(st.integers(1, 2000), st.integers(1, 1000), st.integers(0, 500), st.booleans())
@settings(max_examples=16, deadline=None)
def test_splits_add_up_to_stored_components(done, miss, extra, relief):
    f = sample(done, miss, extra=extra, relief=relief)
    c = extended(f)
    assert sum(c.D_tier.values()) == c.D and sum(c.Cp_tier.values()) == c.Cp
    assert tuple(map(sum, zip(*c.by_line.values()))) == (c.D, c.Cp, c.Uc, c.O)
    assert c.S_M == c.Q == c.Q_M == (0 if relief else miss)
    assert pool([c, c]).D == 2 * c.D


@given(
    st.integers(30, 3000),
    st.integers(0, 90),
    st.integers(0, 100),
    st.sampled_from(["PLAN", "MUST", "FILL"]),
)
@settings(max_examples=8, deadline=None)
def test_random_axioms(b, progress, affected, tier):
    for cand in candidates():
        assert probe(cand, b, tier, progress, 150, affected) <= expected(cand) or cand.family == "SC7"
        failed = mixed_probe(cand, b, tier, progress, 150, affected)
        assert failed <= expected(cand) or cand.family == "SC7"


def test_axioms_expected_outcomes():
    table = evaluate()
    assert table["status"] == "ok"
    assert table["mixed_examples_per_variant"] == 21
    assert len(table["candidates"]) == 20
    assert all(v["control_matched"] for v in table["candidates"].values())


@given(st.integers(0, 400), st.integers(0, 500))
@settings(max_examples=20, deadline=None)
def test_sc2_equals_sc0_without_must_shortfall(done, extra):
    c = ExtendedComponents.from_components(components(grading(), 400, done, u=extra))
    baseline = score(c, SC0, grading())
    assert score(c, candidate("SC2", F("0.3")), grading()) == baseline
    assert score(replace(c, S_M=F(400 - done)), candidate("SC2", F("0.8")), grading()) == baseline


@pytest.mark.parametrize(
    "exc,done,must,extra,wanted",
    [
        (0, 300, 0, 100, 95),
        (0, 300, 100, 100, F("82.5")),
        (0, 300, 100, 0, 75),
        (0, 200, 100, 150, F("67.5")),
        (100, 200, 100, 100, F(485, 6)),
        (0, 200, 100, 100, F("57.5")),
        (100, 300, 0, 0, 100),
        (0, 400, 0, 100, 100),
    ],
)
def test_sc2_vectors(exc, done, must, extra, wanted):
    c = ExtendedComponents.from_components(components(grading(), 400, done, exc, extra), S_M=F(must))
    assert score(c, candidate("SC2", F("0.3")), grading()).value == wanted
    if wanted == F("82.5"):
        assert score(c, candidate("SC2", F("0.5")), grading()).value == F("87.5")


@pytest.mark.parametrize("done,extra", [(0, 50), (40, 60)])
def test_sc2_excusal_never_lowers(done, extra):
    def value(exc):
        c = ExtendedComponents.from_components(components(grading(), 100, done, exc, extra), S_M=F(50))
        return score(c, candidate("SC2", F("0.3")), grading()).value

    assert value(10) > value(0)


@pytest.mark.parametrize("adopted", ["SP-B1", "SP-B2", "SP-B3"])
def test_part_b_policy_revision_requires_a_new_study(adopted):
    key = "score.sp_part_b_adopted"
    current = grading()
    changed = replace(
        current, values={**current.values, key: replace(current.raw(key), value=(adopted,))}
    )
    with pytest.raises(ValueError, match="SCORING_BASELINE_CHANGED"):
        transform(sample(), Options("TAX10", True), policy=changed)
    assert not current.seq(key)


def test_tax10_safety_stop_vectors():
    options = Options("TAX10", True)
    f = sample()
    assert score(transform(f), SC0, grading()).rounded == 75
    waiting = transform(f, options, decisions={})
    assert score(waiting, SC0, grading()).status == "unknown"
    assert waiting.reasons == ("SAFETY_CLAIM_PENDING",)
    assert score(transform(f, options), SC0, grading()).rounded == 100
    with pytest.raises(ValueError, match="STOP_EVIDENCE_REQUIRED"):
        transform(sample(kind=TOOL, evidence=()), options, decisions={"2": "APPROVED"})
    assert transform(sample(kind=TOOL, evidence=("MAINT:X",)), options).E == 100
    assert transform(replace(f, archetype="TB6"), options).E == 0
    # Counterfactual TB6 reuses the same recorded work while withholding a
    # claim, even when that claim had previously been approved.
    approved = sample(relief=True)
    for environment in (Options(), options):
        silent = transform(approved, environment, never_claims=True)
        assert silent.E == 0 and silent.D == 400 and silent.Cp == 300
        assert extended(approved).E == 100


def test_capacity_recovered_vectors():
    def grant(row, **opts):
        return capacity_recovered(extended(row), team="t", shift_id="s", **opts)

    f = sample(relief=True, extra=120)
    assert grant(f, revision=1).xp == 0
    event = grant(f, level="b2", revision=1)
    assert (event.key, event.recovered, event.xp) == ("capacity:t:s#r1", 100, 20)
    assert grant(sample(extra=120), revision=1, level="b2").xp == 0
    correction = grant(sample(relief=True, extra=120, oos=True), revision=2, previous=event, level="b2")
    assert (correction.recovered, correction.correction_applied) == (0, -20)
    assert score(extended(f), SC0, grading()).rounded == f.stored_score == 100


def test_retro_parity_refuses_mismatch():
    f = sample()
    with pytest.raises(ValueError, match="RETRO_PARITY_FAILED"):
        extended(replace(f, stored_score=Decimal(70)))
    with pytest.raises(ValueError, match="RETRO_PARITY_FAILED"):
        extended(replace(f, units=f.units[:1]))


def test_focus_never_imports_lab():
    for p in (Path(__file__).resolve().parents[2] / "focus").rglob("*.py"):
        for node in ast.walk(ast.parse(p.read_text())):
            if isinstance(node, (ast.Import, ast.ImportFrom)):
                assert "scoring_lab" not in ast.unparse(node), p
