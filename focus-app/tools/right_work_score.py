"""Read-only synthetic team-shift what-ifs for DEC-33 and SP-B3. No grading authority."""

from __future__ import annotations

import argparse
import sys
from collections import Counter
from fractions import Fraction
from pathlib import Path

if __name__ == "__main__":
    sys.path.insert(0, str(Path(__file__).resolve().parents[1]))

from focus.codec import canonical_bytes
from focus.performance import score as canonical
from tools.scoring_lab.candidates import UNKNOWN, Environment, ExtendedComponents, candidate, score
from tools.scoring_lab.stored import dates, read_store


def proposal_status(policy):
    """Read the registered DEC-33 status for comparisons and their previews."""
    return policy.str("score.right_work_proposal")


def right_work(c, policy, *, variant, rho=None, w_m=None, flat_tiers=False):
    """A pure comparison on one shift or a group already pooled by exact components."""
    if variant == "dec33" and w_m is None:
        choice = candidate("SC4", rho if rho is not None else Fraction(3, 10))
    elif variant == "must-only" and rho is None and not flat_tiers:
        choice = candidate("SC2", w_m if w_m is not None else Fraction(3, 10))
    else:
        raise ValueError("INVALID_VARIANT_OPTIONS")
    return score(c, choice, Environment(policy, flat_tiers=flat_tiers))


def _pooled(records, policy, unavailable, **options):
    """Recompute once from pooled quantities, including pooled shortfall and relief."""
    members = [r.stored.evaluation for r in records]
    c = canonical.pooled(e.components for e in members)
    status, baseline, _, _ = canonical.status_and_score(c, policy, canonical.period_reasons(members))
    if unavailable or status == "unknown":
        shadow = UNKNOWN
    else:
        tiers = {"D_tier": Counter(), "Cp_tier": Counter(), "O_tier": Counter()}
        for r in records:
            for key, totals in tiers.items():
                totals.update(getattr(r.values, key))
        shortfall = max(Fraction(), tiers["D_tier"]["MUST"] - tiers["Cp_tier"]["MUST"])
        values = ExtendedComponents.from_components(c, S_M=shortfall, **tiers)
        shadow = right_work(values, policy, **options)
    return {
        "baseline_status": status,
        "baseline": baseline,
        "shadow_status": shadow.status,
        "shadow": shadow.rounded,
    }


def compare(records, policy, *, variant, rho=None, w_m=None, flat_tiers=False):
    records = tuple(records)
    if not records:
        raise ValueError("NO_STORED_EVALUATIONS")
    proposal = proposal_status(policy)
    counts = Counter()
    changes = []
    unavailable = 0
    unknown_tier = Fraction()
    for record in records:
        e = record.stored.evaluation
        c = record.values
        unknown_tier += c.tier_unknown_spm
        if variant == "dec33" and not flat_tiers and not record.charge_tiers_known:
            result = UNKNOWN
            unavailable += 1
        else:
            result = right_work(c, policy, variant=variant, rho=rho, w_m=w_m, flat_tiers=flat_tiers)
        if (e.status, e.score) == (result.status, result.rounded):
            counts["same_display_and_status"] += 1
        if e.score is not None and result.rounded is not None:
            changes.append(result.rounded - e.score)
            counts["grade_changes"] += int(canonical.grade_for(result.rounded, policy) != e.grade)
        counts["team_shifts"] += 1
        counts[result.status] += 1
    return {
        "analysis": "Shadow comparison only. No stored change.",
        "policy_proposal": proposal,
        "variant": variant,
        "rate": rho if rho is not None else w_m if w_m is not None else Fraction(3, 10),
        "flat_tiers": flat_tiers,
        "team_shifts": counts["team_shifts"],
        "pooled": _pooled(
            records, policy, unavailable, variant=variant, rho=rho, w_m=w_m, flat_tiers=flat_tiers
        ),
        "comparable": len(changes),
        "unknown": counts["unknown"],
        "neutral": counts["neutral"],
        "same_display_and_status": counts["same_display_and_status"],
        "changes": {
            "lower": sum(x < 0 for x in changes),
            "higher": sum(x > 0 for x in changes),
            "grade_changes": counts["grade_changes"],
            "min_points": min(changes, default=None),
            "max_points": max(changes, default=None),
        },
        "tier_unknown_spm": unknown_tier,
        "unresolved_charge_allocations": unavailable,
        "precision": "Exact D-27 components, permanent job splits at stored display precision.",
    }


def main(argv=None):
    parser = argparse.ArgumentParser(description=__doc__, allow_abbrev=False)
    dates(parser)
    parser.add_argument("--variant", required=True, choices=("dec33", "must-only"))
    parser.add_argument(
        "--rho",
        type=Fraction,
        metavar="{0.30,0.50,0.60,0.80}",
        choices=(Fraction(3, 10), Fraction(1, 2), Fraction(3, 5), Fraction(4, 5)),
    )
    parser.add_argument(
        "--w-m",
        metavar="{0.30,0.40,0.50,0.60,0.80}",
        type=Fraction,
        choices=(Fraction(3, 10), Fraction(2, 5), Fraction(1, 2), Fraction(3, 5), Fraction(4, 5)),
    )
    parser.add_argument("--flat-tiers", action="store_true", help="Use equal tier weights for DEC-33")
    args = parser.parse_args(argv)
    try:
        rows, policy = read_store(args.start, args.end)
        report = compare(
            rows, policy, variant=args.variant, rho=args.rho, w_m=args.w_m, flat_tiers=args.flat_tiers
        )
    except ValueError as exc:
        parser.error(str(exc))
    print(canonical_bytes(report).decode())
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
