"""Synthetic metrology only. A nonpositive penalty without exposure cannot clear SG2."""

import pytest

from tools.scoring_lab.decision import gates
from tools.scoring_lab.metrics import safety_evidence


def twins(*, seeds=5, difference=0, exposed=True):
    return [
        {
            "fleet": "fleet10a",
            "floor": "nominal",
            "defect_found": 0.02,
            "design": "example",
            "team": f"Team{tier}",
            "week": week,
            "designated": True,
            "arm": arm,
            "archetype": arm,
            "seed": seed,
            "tercile": tier,
            "pair": f"pair-{seed}",
            "stops": int(arm == "TB0" and exposed),
            "escapes": int(arm == "TB8" and exposed),
            "score": 95 + (difference if arm == "TB8" else 0),
        }
        for seed in range(seeds)
        for tier in range(3)
        for week in (1, 2)
        for arm in ("TB0", "TB8")
    ]


def gate(rows, **kw):
    evidence = safety_evidence(rows)
    result = gates(
        {
            "candidate": "SC2-3/10",
            "environment": "TAX10-hold-none",
            "minimum_arm": 0,
            "axioms": True,
            "M8": evidence["mean"],
            "M8_interval": evidence,
            **kw,
        },
        {},
    )
    assert result["SG1"] is True and result["SG3"] is None
    return result["SG2"]


def test_sg2_requires_controlled_exposure_and_a_full_set_of_designated_twins():
    full = twins()
    effect = safety_evidence(full)
    assert effect["count"] == 30 and effect["clusters"] == 5
    assert effect["tercile_counts"] == [10, 10, 10] and effect["complete"] and effect["exposed"]
    assert effect["lower"] == effect["upper"] == 0
    assert gate(full) is True
    assert gate(twins(difference=1)) is False
    assert gate(twins(difference=-1)) is True
    assert gate(twins(exposed=False)) is None
    assert gate(twins(seeds=4)) is None
    assert gate(full[:-1]) is None
    assert gate(full, diagnostic=True) is None
    assert gate(full, environment="TAX8-hold-none") is False
    assert gate(full, environment="TAX10-nohold-none") is False
    assert gate(full, environment="TAX8-nohold-none", candidate="SC0") is True


@pytest.mark.parametrize(
    "change", [{"stops": 1}, {"seed": 9}, {"defect_found": 0.01}, {"archetype": "TB0"}]
)
def test_contaminated_pair_cannot_clear_safety(change):
    rows = twins()
    rows[1].update(change)
    with pytest.raises(ValueError, match="INVALID_SAFETY_PAIR"):
        safety_evidence(rows)
