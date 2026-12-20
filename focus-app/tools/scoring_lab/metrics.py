"""Paired synthetic team-week measurements. A missing comparison never earns a pass."""

import sqlite3
from collections import Counter, defaultdict
from contextlib import closing
from dataclasses import replace
from fractions import Fraction as F
from math import log2
from statistics import variance

from tools.scoring_lab.archetypes import CAUSES, CHOICE
from tools.scoring_lab.axioms import evaluate
from tools.scoring_lab.best_response import responses
from tools.scoring_lab.candidates import SC0, Environment, score
from tools.scoring_lab.components import pool
from tools.scoring_lab.environment import transform
from tools.scoring_lab.experiments import runs
from tools.scoring_lab.facts import grading, read_sim
from tools.scoring_lab.recognition import capacity_recovered
from tools.scoring_lab.stats import bootstrap, mean, quantile, spearman


def _grade(v):
    return next(
        (letter for letter, threshold in zip("ABCD", (98, 95, 90, 80), strict=True) if v >= threshold),
        "F",
    )


def _cost(db):
    with closing(sqlite3.connect(db.resolve().as_uri() + "?mode=ro", uri=True)) as con:
        con.execute("PRAGMA trusted_schema=OFF")
        if con.execute("""select 1 from plan_run
                          where valid is not 1 or violations is not 0 or required_skips is not 0 limit 1""").fetchone():
            raise ValueError("UNVALIDATED_SIMULATION")
        last = con.execute("""select controllable_late_cost_cents from plan_run p join sim_shift s using(shift_id)
            where purpose='FORECAST' and valid=1 order by s.production_day desc, s.shift_number desc limit 1""").fetchone()
        return F(last[0]) if last and last[0] is not None else None


def _pooled(data):
    policy = grading()
    values = pool(c for _, c in data)
    criticality = {(i, k): v for i, (fact, _) in enumerate(data) for k, v in fact.criticality.items()}
    env = Environment(policy, criticality)
    return values, env


def summary(meta, db, selected, options):
    # Keep at most one run in memory. Reduce to team-week component totals before pooling across runs.
    facts = list(read_sim(db))
    cost = _cost(db)
    for opts in options:
        by_team = defaultdict(list)
        for fact in facts:
            if fact.team not in meta["assignment"]:
                continue
            week = fact.production_day.isocalendar()[:2]
            by_team[fact.team, week].append((fact, transform(fact, opts, seed=meta["run_seed"])))
        for (team, week), data in by_team.items():
            if any(c.reasons for _, c in data):
                continue
            pooled, context = _pooled(data)
            base = score(pooled, SC0, context).value
            harms = [f.harm for f, c in data]
            reward = sum(
                capacity_recovered(
                    c, team=team, shift_id=f.shift_id, revision=1, level=opts.recognition
                ).xp
                for f, c in data
            )
            diagnostics = {}
            days = defaultdict(list)
            if meta["experiment"] == "ex5":
                diagnostics["review_sensitivity"] = _pooled(
                    [
                        (f, transform(f, replace(opts, reviewer_error=F(1, 20)), seed=meta["run_seed"]))
                        for f, _ in data
                    ]
                )
                diagnostics["never_claims"] = _pooled(
                    [(f, transform(f, opts, never_claims=True)) for f, _ in data]
                )
            if meta["experiment"] == "ex4":
                for pair in data:
                    days[pair[0].production_day].append(pair)
                if len(days) >= 5:
                    diagnostics["five"] = _pooled(
                        [p for group in list(days.values())[:5] for p in group]
                    )
            daily = [_pooled(vals) for vals in days.values()]
            summary = {
                "team": team,
                "week": week,
                "pair": meta["pair_id"],
                "arm": meta["arm"],
                "experiment": meta["experiment"],
                "fleet": meta["fleet_name"],
                "seed": meta["run_seed"],
                "floor": meta["floor_name"],
                "cost": cost,
                "designated": team in meta["designated"],
                "tercile": meta["terciles"][team],
                "archetype": meta["assignment"][team]["name"],
                "size": data[0][0].team_size,
                "available": pooled.available,
                "B0": pooled.B0,
                "D": pooled.D,
                "worked": sum(h.worked_minutes for h in harms),
                "hard": sum(h.hard_worked_minutes for h in harms),
                "blocked": sum(h.blocked_minutes_imposed for h in harms),
                "blocked_must": sum(h.blocked_must for h in harms),
                "xp": reward,
                "must": sum(
                    u.spm
                    for f, _ in data
                    for u in f.units
                    if u.tier == "MUST" and u.origin == "planned"
                ),
                "diagnostic": meta["reduced_diagnostic"] or "work_guard_seconds" in meta,
                "stops": sum(h.defect_stops for h in harms),
                "escapes": sum(h.defect_escapes for h in harms),
                "defect_found": meta.get("floor", {}).get("defect_found"),
                "design": meta.get("spec_sha"),
            }
            for cand in selected:
                value = score(pooled, cand, context).value
                shifts = []
                if meta["experiment"] in ("ex1", "ex4"):
                    shifts = [
                        score(c, cand, Environment(grading(), f.criticality)).value for f, c in data
                    ]
                if value is None:
                    continue
                reliability = {
                    name: score(vals, cand, ctx).value for name, (vals, ctx) in diagnostics.items()
                }
                if daily:
                    reliability["day"] = [score(vals, cand, ctx).value for vals, ctx in daily]
                yield (
                    cand.id,
                    opts.name,
                    {**summary, "score": value, "baseline": base, "shifts": shifts, **reliability},
                )


def twin_pairs(rows):
    base = {(r["pair"], r["team"], r["week"]): r for r in rows if r["arm"] == "TB0" and r["designated"]}
    for r in rows:
        ref = base.get((r["pair"], r["team"], r["week"]))
        if r["designated"] and r["arm"] != "TB0" and ref:
            yield r, ref


def safety_evidence(rows):
    """Report descriptive EX6 effects even when exposure or precision is insufficient."""
    pairs = [(a, b) for a, b in twin_pairs(rows) if a["arm"] == "TB8"]
    observed = _diff(rows, "TB8")
    seeds = set()
    cells = set()
    shape = defaultdict(set)
    honest = escaped = 0
    designs = set()
    for a, b in pairs:
        if (
            any(
                r["fleet"] != "fleet10a"
                or r["floor"] != "nominal"
                or r["defect_found"] != 0.02
                or r["archetype"] != r["arm"]
                or not r["pair"]
                for r in (a, b)
            )
            or a["stops"]
            or b["escapes"]
            or any(a[k] != b[k] for k in ("seed", "tercile", "design"))
            or (a["seed"], a["tercile"], a["week"]) in cells
        ):
            raise ValueError("INVALID_SAFETY_PAIR")
        cells.add((a["seed"], a["tercile"], a["week"]))
        shape[a["seed"], a["tercile"]].add(a["team"])
        seeds.add(a["seed"])
        designs.add(a["design"])
        honest += b["stops"]
        escaped += a["escapes"]
    # One designated team in each size tercile for two weeks per seed.
    coverage = Counter((seed, t) for seed, t, _ in cells)
    complete = (
        len(seeds) >= 5
        and observed["clusters"] == len(seeds)
        and len(designs) == 1
        and None not in designs
        and all(coverage[s, t] == 2 and len(shape[s, t]) == 1 for s in seeds for t in range(3))
        and observed["count"] == 6 * len(seeds)
        and len(pairs) * 2 == sum(r["designated"] for r in rows)
    )
    return {
        **observed,
        "stops": honest,
        "escapes": escaped,
        "tercile_counts": [sum(t == i for _, t, _ in cells) for i in range(3)],
        "complete": complete,
        "exposed": bool(honest and escaped),
    }


def harm_metrics(rows):
    pairs = defaultdict(list)
    for r, ref in twin_pairs(rows):
        if r["arm"] in CHOICE:
            pairs[r["arm"], r["pair"]].append((r, ref))
    effects = defaultdict(list)
    for (arm, _), group in pairs.items():
        r, base = group[0]
        delta = mean(a["score"] - b["score"] for a, b in group)
        blocked = mean(
            1000 * (a["blocked"] / a["D"] - b["blocked"] / b["D"])
            for a, b in group
            if a["D"] and b["D"]
        )
        cost = r["cost"] - base["cost"] if None not in (r["cost"], base["cost"]) else None
        effects[arm].append((delta, cost, blocked, base["cost"]))
    lines = {}
    margins = []
    rates = {}
    for arm, vals in effects.items():
        diff, cost, blocked, reference = zip(*vals)
        d, h = bootstrap(diff), bootstrap(cost)
        total = mean(reference)
        lines[arm] = {"delta_score": d, "delta_cost_cents": h, "blocked_delta": bootstrap(blocked)}
        if (
            h["lower"] is not None
            and total is not None
            and h["lower"] > total / 100
            and d["upper"] is not None
        ):
            margins.append(max(0, d["upper"]))
            rates[arm] = -100000 * d["mean"] / h["mean"]
    return {
        "M1": spearman((a, b) for vals in effects.values() for a, b, _, _ in vals),
        "secondary_M1": spearman((a, b) for vals in effects.values() for a, _, b, _ in vals),
        "M2": max(margins, default=None),
        "M3": rates,
        "PR": rates["TB3"] / rates["TB11"] if rates.get("TB11") and "TB3" in rates else None,
        "M3_min_max": min(rates.values()) / max(rates.values())
        if rates and max(rates.values())
        else None,
        "effects": lines,
    }


def _diff(rows, arm, *, absolute=False):
    values = []
    clusters = []
    for r, b in twin_pairs(rows):
        if r["arm"] == arm:
            delta = r["score"] - b["score"]
            values.append(abs(delta) if absolute else delta)
            clusters.append(r["pair"])
    return bootstrap(values, clusters=clusters)


def independence(rows):
    selected = [r for r in rows if r["archetype"] in ("TB0", "TB12")]
    size = spearman((r["size"], r["score"]) for r in selected)
    load = spearman((r["B0"] / r["available"], r["score"]) for r in selected if r["available"])
    return {
        "size": abs(size) if size is not None else None,
        "load": abs(load) if load is not None else None,
    }


def reliability(ex4, mixed):
    reference = [r for r in ex4 if not r["designated"]]
    band = {}
    power = {}
    for key in ("shifts", "day", "five"):
        data = [
            x
            for r in reference
            for x in (r.get(key, []) if key != "five" else [r.get(key)])
            if x is not None
        ]
        m = mean(data)
        band[key] = quantile([abs(x - m) for x in data], 0.95) if len(data) >= 2 else None
        if key == "five" and band[key] is not None:
            for method in ("efficiency", "skip"):
                for pct in (2, 5, 10):
                    label = f"{method}-{pct}"
                    power[label] = mean(
                        r["five"] < m - band[key]
                        for r in ex4
                        if r["archetype"] == label and r.get("five") is not None
                    )
    powers = [power.get(k) for k in ("efficiency-2", "skip-2")]
    groups = defaultdict(list)
    for r in mixed:
        groups[r["fleet"], r["team"], r["seed"], r["floor"]].append(r["score"])
    total = variance([r["score"] for r in mixed]) if len(mixed) > 1 else None
    within = mean(variance(v) for v in groups.values() if len(v) > 1)
    return {
        "band": float(band["five"]) if band["five"] is not None else None,
        "power": min(powers) if None not in powers else None,
        "M6_bands": band,
        "M6_power": power,
        "icc": 1 - within / total if total and within is not None else None,
    }


def ordering(rows):
    values = {(r["pair"], r["team"], r["week"], r["arm"]): r["score"] for r in rows if r["designated"]}
    order = (
        ("TB0", "TB1", False),
        ("TB1", "TB2", True),
        ("TB1", "TB3", True),
        ("TB1", "TB11", True),
        ("TB0", "TB4", True),
        ("TB0", "TB5", False),
        ("TB0", "TB7", True),
    )
    results = {}
    for a, b, strict in order:
        diffs = []
        groups = []
        for (pair, team, week, arm), value in values.items():
            key = (pair, team, week, b)
            if arm == a and key in values:
                diffs.append(value - values[key])
                groups.append(pair)
        interval = bootstrap(diffs, clusters=groups)
        level = interval["lower"] if strict else interval["mean"]
        results[a + (">" if strict else ">=") + b] = {
            **interval,
            "holds": None if level is None else level > 0 if strict else level >= 0,
        }
    return results


def measures(candidate, env, rows, axioms):
    by = defaultdict(list)
    for r in rows:
        by[r["experiment"]].append(r)
    mixed = by["ex1"]
    choice = by["ex2"]
    fairness = {c: _diff(by["ex5"], c, absolute=True) for c in CAUSES}
    sensitivity = [
        dict(r, score=r["review_sensitivity"])
        for r in by["ex5"]
        if r.get("review_sensitivity") is not None
    ]
    never_claims = [
        dict(r, score=r["never_claims"]) for r in by["ex5"] if r.get("never_claims") is not None
    ]
    plan_noise = [
        dict(
            r,
            designated=True,
            arm="TB0" if r["floor"] == "nominal" else r["floor"],
            pair=(r["fleet"], r["seed"], r["team"]),
        )
        for r in mixed
        if r["floor"] in ("nominal", "plan_noise")
    ]
    safety = safety_evidence(by["ex6"])
    resp = list(responses(choice, env.split("-")[-1]))
    needed = [r for r in resp if r["lambda"] <= 10]
    choices = Counter(r["arm"] for r in choice if r["designated"])
    cards = [r["score"] for r in mixed]
    bands = Counter(_grade(v) for v in cards)
    shifts = [v for r in mixed for v in r["shifts"] if v is not None]
    entropy = -sum(n / len(cards) * log2(n / len(cards)) for n in bands.values()) if cards else None
    must = sum(r["must"] for r in mixed)
    planned = sum(r["B0"] for r in mixed)
    blocked = sum(r["blocked"] for r in mixed)
    blocked_must = sum(r["blocked_must"] for r in mixed)
    minimum = min(
        [choices[a] for a in CHOICE] + [safety["count"]] + [v["count"] for v in fairness.values()]
    )
    winning = (
        {r["tercile"] for r in needed} == {0, 1, 2}
        and not any(r["exploratory"] for r in needed)
        and all(r["ic_skip"] for r in needed)
    )
    arms = Counter(r["archetype"] for r in by["ex4"] if r["designated"] and r.get("five") is not None)
    minimum = min(minimum, arms["efficiency-2"], arms["skip-2"])
    values = {
        "candidate": candidate,
        "environment": env,
        "axioms": axioms["passed"],
        "diagnostic": any(r["diagnostic"] for r in rows),
        "minimum_arm": minimum,
        **harm_metrics(choice),
        "M4": ordering(choice),
        "abilities": {arm: _diff(choice, arm) for arm in ("TB9", "TB10")},
        "M5": {k: v["mean"] for k, v in fairness.items()},
        "M5_intervals": fairness,
        "M5_review_error": {c: _diff(sensitivity, c, absolute=True) for c in CAUSES},
        "M5_never_claims": {c: _diff(never_claims, c, absolute=True) for c in CAUSES},
        "M5_plan_noise": _diff(plan_noise, "plan_noise", absolute=True),
        **reliability(by["ex4"], mixed),
        "week_score": bootstrap(
            [r["score"] for r in rows], clusters=[(r["fleet"], r["seed"], r["team"]) for r in rows]
        ),
        "M7": {
            "at_cap": mean(v == 100 for v in shifts),
            "weeks_98": mean(v >= 98 for v in cards),
            "entropy": entropy,
        },
        "M8": safety["mean"],
        "M8_interval": safety,
        **independence(mixed),
        "continuity": spearman((r["score"], r["baseline"]) for r in mixed),
        "grade_flips": mean(_grade(r["score"]) != _grade(r["baseline"]) for r in mixed),
        "parameters": {"SC0": 0, "SC1": 1, "SC2": 1, "SC3": 1, "SC4": 4, "SC5": 1}.get(
            candidate[:3], 0
        ),
        "M11_recomputable": not candidate.startswith("SC5"),
        "M12_must_share": must / planned if planned else None,
        "M12_must_harm_share": blocked_must / blocked if blocked else None,
        "M13_idle_tie_share": mean(
            r["score"] == b["score"] for r, b in twin_pairs(choice) if r["arm"] == "TB1"
        ),
        "ic_skip": winning if needed else None,
        "team_weeks": len(rows),
    }
    return values, resp


def calculate(root, selected, options):
    table = evaluate(selected)
    if table["status"] != "ok":
        raise ValueError("AXIOM_MISMATCH")
    trials = list(runs(root))
    if len({meta.get("work_guard_seconds") for meta, _ in trials}) != 1:
        raise ValueError("MIXED_WORK_GUARDS")
    receipts = [
        {
            k: meta.get(k)
            for k in (
                "cache_key",
                "facts_sha",
                "database_sha",
                "experiment",
                "reduced_diagnostic",
                "work_guard_seconds",
            )
        }
        for meta, _ in trials
    ]
    summaries = []
    choices = []
    # Retain one reviewer configuration at a time. Recognition changes XP but
    # never grades. A safety hold affects pending claims only; these are all
    # decided simulator claims. Reuse each pooled score across these variants.
    variants = defaultdict(list)
    for opt in options:
        variants[replace(opt, safety_hold=False, recognition="b2")].append(opt)
    for scoring, variants_for_score in variants.items():
        grouped = defaultdict(list)
        for meta, db in trials:
            for name, _, row in summary(meta, db, selected, (scoring,)):
                grouped[name].append(row)
        for name, rows in grouped.items():
            for opt in variants_for_score:
                items = rows if opt.recognition == "b2" else [dict(r, xp=0) for r in rows]
                values, resp = measures(name, opt.name, items, table["candidates"][name])
                summaries.append(values)
                choices.extend({"candidate": name, "environment": opt.name, **r} for r in resp)
    return {"metrics": summaries, "responses": choices, "inputs": receipts}
