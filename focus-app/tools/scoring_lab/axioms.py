"""Phase 0. Exact metamorphic checks plus deliberate witnesses for the negative controls."""

from dataclasses import fields, replace
from fractions import Fraction as F
from random import Random

from tools.scoring_lab.candidates import Environment, ExtendedComponents, candidates, score
from tools.scoring_lab.components import pool
from tools.scoring_lab.environment import require_baseline
from tools.scoring_lab.facts import grading

PROPERTIES = tuple(f"SP-P{i}" for i in range(1, 12))


def expected(candidate):
    family = candidate.family
    if family == "SC3" and not candidate.params["rho_s"] or family == "SC6":
        return {"SP-P4", "SP-P10"}
    if family == "SC4" and candidate.params["rho"] == F(1, 2) or family in {"SC8", "SC9"}:
        return {"SP-P3", "SP-P10"}
    if family == "SC5":
        return {"SP-P10"}
    if family == "SC7":
        return {"SP-P2", "SP-P10"}
    return set()


def probe(candidate, b=400, tier="FILL", progress=10, load=100, affected=0):
    """Keep both marginal increments inside the applicable unsaturated region."""
    b = F(b)
    amount = b / 100
    cp = b * progress / 100
    u = (b - cp) / 4
    policy = grading()
    env = Environment(policy, {1: F(0), 2: F(1)})

    def row(done=cp, extra=u, relief=F(), charge=F(), scale=1, initial=b):
        d = initial - relief
        paid = done * scale
        credit = extra * scale
        basis = d * scale
        penalty = charge * scale
        short = basis - paid
        must = short if tier == "MUST" else F()
        return ExtendedComponents(
            initial * scale,
            initial * scale,
            relief * scale,
            basis,
            paid,
            credit,
            credit,
            penalty,
            available=initial * load * scale / 100,
            D_tier={tier: basis},
            Cp_tier={tier: paid},
            O_tier={tier: penalty},
            S_M=must,
            Q=short,
            Q_M=must,
            by_line={1: (basis, paid, F(), penalty), 2: (F(), F(), credit, F())},
        )

    def value(x):
        return score(x, candidate, env)

    x = row()
    std = value(x)

    def extra(cap):
        return value(row(extra=cap)).unclamped

    def raw(x):
        return value(x).unclamped

    delta_u = extra(u + amount) - std.unclamped
    delta_cp = raw(row(done=cp + amount)) - std.unclamped
    zero = row(done=F(), extra=F())
    charge = b * affected / 1000
    charged = value(row(charge=charge))
    relief = value(row(relief=amount))
    # SC5's period vectors use the accepted criticality at each individual cut.
    combined = pool([x, x])
    doubled = score(
        combined,
        candidate,
        Environment(policy, {(i, k): level for i in (0, 1) for k, level in env.criticality.items()}),
    )
    neutral = value(row(relief=b, done=F(), extra=F()))
    no_plan = value(row(initial=F(), done=F(), extra=F()))
    # SP-P3 exchanges minutes on the same line. SP-P10 intentionally compares
    # the critical substitute line against a noncritical planned minute.
    same = Environment(policy, {1: F(), 2: F()})
    same_gain = (
        score(row(done=cp + amount, extra=u - amount), candidate, same).unclamped
        - score(x, candidate, same).unclamped
    )
    data = {
        "SP-P1": 0 <= charged.value <= 100
        and neutral.status == no_plan.status == "neutral"
        and value(replace(x, Uc=None)).status == "unknown",
        "SP-P2": delta_u >= 0 and raw(row(done=F(), extra=amount)) >= raw(zero),
        "SP-P3": same_gain > 0,
        "SP-P4": delta_u > 0,
        "SP-P5": relief.unclamped >= std.unclamped,
        "SP-P6": std.unclamped - charged.unclamped == charged.oos_charge,
        "SP-P7": value(row(done=b, extra=b * 3)).value <= 100,
        "SP-P8": doubled.value == value(row(scale=2)).value,
        "SP-P9": std.value == value(row(scale=F(5, 3))).value,
        "SP-P10": 0 < delta_u < delta_cp and raw(row(done=F(), extra=amount)) > raw(zero),
        "SP-P11": not any(
            word in f.name.lower() for f in fields(x) for word in ("person", "employee", "mechanic")
        ),
    }
    return {name for name, passed in data.items() if not passed}


def mixed_probe(candidate, b, tier, progress, load, affected):
    """Heterogeneous obligations. Each marginal is below the cap in weighted units."""
    policy = grading()
    env = Environment(policy, {1: F(progress, 100), 2: F(100 - progress, 100)})
    tiers = ("MUST", "PLAN", "FILL")
    weights = (F(1, 3), F(1, 4), F(5, 12))
    b = F(b)
    step = b / 500
    credit = b / 40

    def row(*, relief=F(), more=F(), extra=credit, charge=F(), scale=F(1), other=False):
        # Each tier has a positive remaining gap even on the smallest input.
        base = b * scale
        excused = (base * F(affected, 500)) if not other else base / 8
        fraction = F(progress + 20, 180) if not other else F(3, 5)
        d = {k: (base - excused) * w for k, w in zip(tiers, weights, strict=True)}
        cp = {k: v * fraction for k, v in d.items()}
        d[tier] -= relief
        cp[tier] += more
        o = {k: charge * w for k, w in zip(tiers, weights, strict=True)}
        miss = {k: d[k] - cp[k] for k in tiers}
        lines = {
            1: (d["MUST"] + d["FILL"], cp["MUST"] + cp["FILL"], F(), o["MUST"] + o["FILL"]),
            2: (d["PLAN"], cp["PLAN"], extra * scale, o["PLAN"]),
        }
        return ExtendedComponents(
            base,
            base,
            excused + relief,
            sum(d.values()),
            sum(cp.values()),
            extra * scale,
            extra * scale,
            charge,
            available=base * (F(load, 100) if not other else F(7, 6)),
            D_tier=d,
            Cp_tier=cp,
            O_tier=o,
            S_M=miss["MUST"],
            Q=sum(miss.values()),
            Q_M=miss["MUST"],
            by_line=lines,
        )

    def result(x, ctx=env):
        return score(x, candidate, ctx)

    x = row()
    y = row(other=True, scale=F(5, 4), charge=b / 35)
    both = pool((x, y))
    # Compute the independent pooled vector directly from the two obligations.
    # Every cut can have a different aircraft criticality.
    combined = ExtendedComponents(
        **{
            **{
                field: getattr(x, field) + getattr(y, field)
                for field in ("B0", "B", "E", "D", "Cp", "U", "Uc", "O", "available", "S_M", "Q", "Q_M")
            },
            **{
                field: {k: getattr(x, field)[k] + getattr(y, field)[k] for k in tiers}
                for field in ("D_tier", "Cp_tier", "O_tier")
            },
            "by_line": {(i, k): v for i, z in enumerate((x, y)) for k, v in z.by_line.items()},
        }
    )
    period = Environment(
        policy, {(i, k): r if not i else 1 - r for i in (0, 1) for k, r in env.criticality.items()}
    )
    baseline = result(x)
    extra = result(row(extra=credit + step))
    delta = extra.unclamped - baseline.unclamped
    cp_gain = result(row(more=step)).unclamped - baseline.unclamped
    penalty = result(row(charge=b * affected / 1000))
    same_line = Environment(policy, {1: F(1, 3), 2: F(1, 3)})
    swap = result(row(more=step, extra=credit - step), same_line)
    checks = {
        "SP-P1": 0 <= penalty.value <= 100
        and all(
            result(replace(x, **{k: None})).status == "unknown"
            for k in ("B0", "B", "E", "D", "Cp", "U", "Uc", "O")
        ),
        "SP-P2": extra.value >= baseline.value,
        "SP-P3": swap.unclamped > result(x, same_line).unclamped,
        "SP-P4": delta > 0,
        "SP-P5": result(row(relief=step)).unclamped >= baseline.unclamped,
        "SP-P6": baseline.unclamped - penalty.unclamped == penalty.oos_charge,
        "SP-P7": 0 <= result(row(extra=3 * b)).value <= 100,
        "SP-P8": both == combined and result(both, period) == result(combined, period),
        "SP-P9": result(row(scale=F(11, 7))) == baseline,
        "SP-P10": 0 < delta < cp_gain,
    }
    return {name for name, passed in checks.items() if not passed}


def evaluate(selected=None, *, iterations=18, seed=20261101):
    require_baseline(grading())
    rng = Random(seed)
    inputs = [(400, tier, 10, 100, 100) for tier in ("MUST", "FILL", "PLAN")]
    inputs.extend(
        (
            rng.randint(30, 3000),
            rng.choice(("MUST", "FILL", "PLAN")),
            rng.randint(0, 90),
            rng.randint(100, 200),
            rng.randint(0, 100),
        )
        for _ in range(iterations)
    )
    rows = {}
    for cand in selected or candidates():
        failures = set().union(*(probe(cand, *vector) for vector in inputs))
        failures.update(*(mixed_probe(cand, *vector) for vector in inputs))
        wanted = expected(cand)
        rows[cand.id] = {
            "candidate_sha": cand.sha(),
            "failures": sorted(failures),
            "expected": sorted(wanted),
            "passed": not failures,
            "control_matched": wanted <= failures if wanted else not failures,
            "checks": {name: name not in failures for name in PROPERTIES},
        }
    return {
        "status": "ok" if all(r["control_matched"] for r in rows.values()) else "AXIOM_MISMATCH",
        "seed": seed,
        "examples_per_variant": 2 * len(inputs),
        "mixed_examples_per_variant": len(inputs),
        "candidates": rows,
    }
