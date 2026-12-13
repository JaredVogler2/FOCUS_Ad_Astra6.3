"""Reconcile tier and line allocations to exact signed totals before comparisons."""

from collections import Counter, defaultdict
from fractions import Fraction as F

from focus.performance import score as canonical
from tools.scoring_lab.candidates import SC0, ExtendedComponents, score
from tools.scoring_lab.facts import FIELDS, grading

ZERO = F()


def extended(facts, policy=None, *, check=True, additions_raise=True, pending=False):
    policy = policy or grading()
    if facts.policy_sha != policy.semantic_sha:
        raise ValueError("MIXED_POLICY")
    s = facts.stored
    totals, d, cp, o = Counter(), Counter(), Counter(), Counter()
    lines = defaultdict(lambda: [ZERO] * 4)
    seen = set()
    for u in facts.units:
        if u.unit_id in seen or u.spm < 0 or u.origin not in {"planned", "added"}:
            raise ValueError("RETRO_PARITY_FAILED")
        seen.add(u.unit_id)
        m, t = u.spm, u.tier or "PLAN"
        if t not in {"MUST", "PLAN", "FILL"} or u.status not in {
            "EARNED",
            "MISSED",
            "DONE_BEFORE_SHIFT",
            "PENDING",
            "UNKNOWN",
        }:
            raise ValueError("INVALID_UNIT_FACT")
        row = lines[u.line]
        if u.tier is None:
            totals["unknown_tier"] += m
        if u.origin == "planned":
            totals["B0"] += m
        if u.origin == "planned" or additions_raise:
            totals["B"] += m
            if u.status == "DONE_BEFORE_SHIFT" or (u.status == "MISSED" and u.relieved):
                totals["E"] += m
                if u.status == "MISSED":
                    totals["relief"] += m
            else:
                d[t] += m
                row[0] += m
                if u.status == "MISSED" and u.silent:
                    totals["silent"] += m
                    if t == "MUST":
                        totals["silent_must"] += m
        if u.status == "EARNED":
            cp[t] += m
            row[1] += m
        if u.oos_charged:
            charge = m * canonical.oos_rate(policy)
            o[t] += charge
            row[3] += charge
    for u in facts.offplan:
        if u.spm is None:
            continue
        totals["U"] += u.spm
        if u.oos_by_choice is False:
            lines[u.line][2] += u.spm
    totals.update(
        {
            "Cp": sum(cp.values()),
            "D": sum(d.values()),
            "Uc": sum(r[2] for r in lines.values()),
            "O": sum(o.values()),
        }
    )
    tolerance = F(len(facts.units) + len(facts.offplan), 1_000_000) if facts.source == "store" else ZERO
    if facts.stored_status != "unknown" and any(
        s[k] is None or abs(s[k] - totals[k]) > tolerance for k in FIELDS
    ):
        raise ValueError("RETRO_PARITY_FAILED")
    reasons = ()
    if pending:
        reasons = ("SAFETY_CLAIM_PENDING",)
    elif facts.stored_status == "unknown" or any(
        u.status in {"UNKNOWN", "PENDING"} for u in facts.units
    ):
        reasons = ("COMPONENT_UNKNOWN",)
    c = ExtendedComponents(
        *(s[k] for k in FIELDS),
        available=facts.available_spm,
        D_tier=dict(d),
        Cp_tier=dict(cp),
        O_tier=dict(o),
        S_M=max(ZERO, d["MUST"] - cp["MUST"]),
        Q=totals["silent"],
        Q_M=totals["silent_must"],
        E_relief=totals["relief"],
        tier_unknown_spm=totals["unknown_tier"],
        by_line={k: tuple(v) for k, v in lines.items()},
        reasons=reasons,
    )
    if check:
        result = score(c, SC0, policy)
        if (result.status, result.rounded) != (facts.stored_status, facts.stored_score):
            raise ValueError("RETRO_PARITY_FAILED")
    return c


def pool(rows):
    """Allocate by shift and line, as forecast criticality may change across shifts."""
    rows = tuple(rows)
    if not rows:
        raise ValueError("EMPTY_GROUP")

    def total(k):
        values = [getattr(r, k) for r in rows]
        return None if None in values else sum(values, ZERO)

    tiers = {}
    for field in ("D_tier", "Cp_tier", "O_tier"):
        merged = Counter()
        for r in rows:
            merged.update(getattr(r, field))
        tiers[field] = dict(merged)
    return ExtendedComponents(
        *(total(k) for k in FIELDS),
        available=total("available"),
        **tiers,
        S_M=max(ZERO, tiers["D_tier"].get("MUST", ZERO) - tiers["Cp_tier"].get("MUST", ZERO)),
        Q=total("Q"),
        Q_M=total("Q_M"),
        E_relief=total("E_relief"),
        tier_unknown_spm=total("tier_unknown_spm"),
        by_line={(i, k): v for i, r in enumerate(rows) for k, v in r.by_line.items()},
        reasons=tuple(sorted({why for r in rows for why in r.reasons})),
    )
