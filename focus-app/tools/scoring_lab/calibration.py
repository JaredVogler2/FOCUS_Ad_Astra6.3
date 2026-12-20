"""Read-only calibration descriptions from a complete synthetic simulation."""

from collections import Counter, defaultdict
from datetime import timedelta
from fractions import Fraction as F

from focus.performance import score as canonical
from tools.scoring_lab.candidates import SC0, candidate, score
from tools.scoring_lab.components import extended, pool
from tools.scoring_lab.facts import read_sim, simulation_policy


def simulation_report(path, *, lead=20, key=None, blind=False):
    return _aggregate(read_sim(path, calibration=True), lead, key, blind)


def _aggregate(records, lead, key, blind):
    from tools.calibrate_scores import WS, _bands, blinded_sample, spread

    weekly = defaultdict(list)
    shifts = defaultdict(list)
    scores = []
    statuses = Counter()
    sensitivity = defaultdict(list)
    swap = must = done_before = obligation = credited = expected = F()
    stale = known = 0
    rows = 0
    for row in records:
        rows += 1
        if row.planned_cut_lead != lead:
            raise ValueError("CUT_LEAD_MISMATCH")
        policy = simulation_policy(row.policy_sha)
        c = extended(row, policy)
        weekly[row.team, row.production_day - timedelta(days=row.production_day.weekday())].append(c)
        shifts[str(row.shift_number)].append(c)
        statuses[row.stored_status] += 1
        scores.append(row.stored_score)
        if row.late_plan is not None:
            known += 1
            stale += row.late_plan
        if not c.reasons:
            swap += min(c.Uc, c.Q)
            must += min(c.Uc, c.Q_M)
            credited += c.Uc
            expected += c.D
            done_before += sum(u.spm for u in row.units if u.status == "DONE_BEFORE_SHIFT")
            obligation += c.B
        if not blind:
            for w in WS:
                sensitivity[w].append(score(c, candidate("SC1", w), policy).rounded)
    if not rows:
        raise ValueError("NO_MEASURABLE_TEAM_SHIFTS")
    weeks = {k: score(pool(v), SC0, policy).rounded for k, v in weekly.items()}
    if blind:
        if not key:
            raise ValueError("PRIVATE_KEY_REQUIRED")
        return blinded_sample(weeks, key, policy)
    return {
        "synthetic": True,
        "grading_policy_id": policy.policy_id,
        "grading_policy_sha": policy.semantic_sha,
        "analysis": "Simulation sensitivity only. Choosing bands requires a blinded pilot.",
        "cut_lead_minutes": lead,
        "team_shifts": rows,
        "status": dict(statuses),
        "spread": spread(scores),
        "weekly": {"team_weeks": len(weeks), "spread": spread(weeks.values())},
        "band_sets": {
            name: _bands(weeks, policy, bands, None, None)
            for name, bands in {"current": None, "starting_tolerances": (98, 95, 90, 80)}.items()
        },
        "by_shift_number": {
            n: {"team_shifts": len(v), "value": score(pool(v), SC0, policy).rounded}
            for n, v in shifts.items()
        },
        "weight_grid": [
            {"weight": canonical.round_half_up(w, 1), "spread": spread(sensitivity[w])} for w in WS
        ],
        "swap_watch": {
            "possible_swap": swap,
            "possible_swap_MUST": must,
            "share_of_Uc": swap / credited if credited else None,
            "share_of_D": swap / expected if expected else None,
        },
        "stale_plans": {"late": stale, "with_plan": known, "share": F(stale, known) if known else None},
        "done_before_shift_share": done_before / obligation if obligation else None,
    }
