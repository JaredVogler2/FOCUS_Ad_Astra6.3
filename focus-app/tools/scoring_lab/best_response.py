"""Weekly effort and recovery never enter the grade. Only complete strategy sets can gate."""

from collections import defaultdict
from itertools import product

from tools.scoring_lab.archetypes import CHOICE, SKIP
from tools.scoring_lab.stats import bootstrap, mean


def idle_threshold(ideal, idle, gamma=0, kappa=0):
    effort = ideal["effort"] - idle["effort"] + gamma * (ideal["hard"] - idle["hard"])
    if effort <= 0:
        return None
    return (ideal["score"] - idle["score"] + kappa * (ideal["xp"] - idle["xp"])) / effort


def responses(data, recognition):
    """Compare matched weekly payoffs. A strategy is tied if its interval contains zero."""
    groups = defaultdict(dict)
    for r in data:
        if (
            r["arm"] not in ("TB0", *CHOICE)
            or not r["designated"]
            or not r["available"]
            or r["score"] is None
        ):
            continue
        item = {
            "score": r["score"],
            "effort": r["worked"] / r["available"],
            "hard": r["hard"] / r["available"],
            "xp": r["xp"],
        }
        groups[r["tercile"], r["arm"]][r["pair"], r["team"], r["week"]] = item
    for tercile in sorted({key[0] for key in groups}):
        arms = {arm: v for (i, arm), v in groups.items() if i == tercile}
        if not {"TB0", "TB1"} <= arms.keys():
            continue
        common = sorted(set.intersection(*(set(v) for v in arms.values())))
        if not common:
            continue
        summaries = {
            a: {key: mean(rows[i][key] for i in common) for key in ("score", "effort", "hard", "xp")}
            for a, rows in arms.items()
        }
        for gamma, kappa in product((0, 0.5), (0, 0.05) if recognition != "none" else (0,)):
            threshold = idle_threshold(summaries["TB0"], summaries["TB1"], gamma, kappa)
            for cost in (0, 5, 10, 20):
                values = {
                    arm: [
                        r["score"] - cost * (r["effort"] + gamma * r["hard"]) + kappa * r["xp"]
                        for r in (rows[i] for i in common)
                    ]
                    for arm, rows in arms.items()
                }
                best = max(values, key=lambda arm: mean(values[arm]))
                ties = []
                for arm, points in values.items():
                    gap = bootstrap(
                        [x - y for x, y in zip(points, values[best], strict=True)],
                        clusters=[i[0] for i in common],
                    )
                    if gap["upper"] is None or gap["upper"] >= 0:
                        ties.append(arm)
                complete = set(arms) == {"TB0", *CHOICE} and len(common) >= 10
                yield {
                    "tercile": tercile,
                    "lambda": cost,
                    "gamma": gamma,
                    "kappa": kappa,
                    "team_weeks": len(common),
                    "exploratory": not complete,
                    "idle_threshold": threshold,
                    "best": best,
                    "tied": sorted(ties),
                    "ic_skip": not SKIP.intersection(ties),
                    "ic_idle": "TB0" in ties,
                    "payoff": {a: mean(v) for a, v in values.items()},
                }


def equilibrium_specs(rows, *, seeds=(20261101, 20261102, 20261103)):
    """Group identical EX3b behavior profiles while retaining every supported case."""
    fields = ("candidate", "environment", "lambda", "gamma", "kappa")
    groups = defaultdict(dict)
    for row in rows:
        if not row["exploratory"]:
            case = tuple(row[f] for f in fields)
            groups[case][row["tercile"]] = row["best"]
    profiles = defaultdict(list)
    for case, best in sorted(groups.items()):
        if best.keys() != {0, 1, 2} or set(best.values()) == {"TB0"}:
            continue
        profiles[tuple(best[i] for i in range(3))].append(dict(zip(fields, case, strict=True)))
    for profile, cases in sorted(profiles.items()):
        yield {
            "id": "ex3b_equilibrium",
            "fleets": ["fleet10a"],
            "floor": ["nominal"],
            "days": 14,
            "seeds": list(seeds),
            "assignment": "best_response",
            "archetypes": list(profile),
            "cases": cases,
        }
