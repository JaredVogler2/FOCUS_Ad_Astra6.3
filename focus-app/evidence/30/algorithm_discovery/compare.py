"""Independent arithmetic and acceptance gates on complete paired offline receipts."""

from fractions import Fraction
from statistics import median

from focus.codec import canonical_bytes, decode_canonical
from focus.economics.types import ObjectiveKey
from focus.engine.max.optimizer.comparator import better, improved_level

from .sources import require


def clock(noise, pairs):
    """No rounding in the verdict. Pairs are (control ns, challenger ns) in either order."""
    require(len(noise) == 3 and len(pairs) == 5, "INCOMPLETE_PAIRS")
    for pair in (*noise, *pairs):
        require(len(pair) == 2 and all(type(v) is int and v > 0 for v in pair), "INVALID_CLOCK")
    tolerance = median(Fraction(abs(a - b), max(a, b)) for a, b in noise)
    control, trial = (median(column) for column in zip(*pairs, strict=True))
    wins = sum(a > b for a, b in pairs)
    change = Fraction(control - trial, control)
    return {
        "control_ns": control,
        "trial_ns": trial,
        "saved_ns": control - trial,
        "speedup": str(Fraction(control, trial)),
        "noise": str(tolerance),
        "wins": wins,
        "worst_regression_ns": max(0, max(b - a for a, b in pairs)),
        "pass": control > trial and wins >= 3 and change > tolerance,
    }


def _cents(value):
    if value is None:
        return None
    if type(value) is int:
        return Fraction(value)
    require(
        type(value) is dict
        and set(value) == {"num", "den"}
        and type(value["num"]) is type(value["den"]) is int
        and value["den"] > 0,
        "INEXACT_PRICE",
    )
    return Fraction(value["num"], value["den"])


def _key(summary):
    key = decode_canonical(canonical_bytes(summary["key"]), ObjectiveKey)
    require(
        key.unknown == set(summary["costs"]["unknown_lines"])
        and dict(key.fields)["controllable_known_cents"]
        == _cents(summary["costs"]["controllable_known_cents"]),
        "KEY_MISMATCH",
    )
    return key


def deliveries(summary, cutoff):
    costs = {}
    known = set()
    conditional = set()
    controllable = Fraction()
    unavoidable = Fraction()
    for outcome in summary["aircraft"]:
        line = outcome["line"]
        finish = outcome["completion"]["finish_minute"]
        state = outcome["completion"]["state"]
        charge = outcome["cost"]
        rate = _cents(charge["daily_rate_cents"])
        due = charge["due_minute"]
        amount = _cents(charge["penalty_cents"])
        require(
            line == outcome["completion"]["line"] == charge["line"] and line not in costs,
            "LINE_CHANGED",
        )
        if charge["status"] in {"UNKNOWN", "UNSUPPORTED"}:
            require(
                bool(charge["reason"])
                and amount is None
                and charge["delay_minutes"] is None
                and charge["controllable_cents"] is None
                and charge["unavoidable_cents"] is None
                and (due is None or rate is None or finish is None),
                "INVENTED_PRICE",
            )
        else:
            require(rate is not None and due is not None, "MISSING_TERMS")
            fixed = max(0, cutoff - due) * rate / 1440
            if state == "NO_OPEN_WORK":
                require(
                    charge["status"] == "KNOWN" and charge["delay_minutes"] is None and amount == fixed,
                    "EMPTY_PRICE",
                )
            else:
                require(
                    state == charge["status"]
                    and state in {"CONDITIONAL", "KNOWN"}
                    and finish is not None
                    and finish >= cutoff,
                    "STATUS_MISMATCH",
                )
                late = max(0, finish - due)
                require(
                    late == charge["delay_minutes"] and amount == late * rate / 1440, "PRICE_MISMATCH"
                )
            active = _cents(charge["controllable_cents"])
            require(
                active is not None
                and fixed == _cents(charge["unavoidable_cents"])
                and active + fixed == amount,
                "COMPONENT_MISMATCH",
            )
            controllable += active
            unavoidable += fixed
            (conditional if state == "CONDITIONAL" else known).add(line)
        costs[line] = (state, finish, due, rate, amount)
    totals = summary["costs"]
    require(
        known == set(totals["known_lines"])
        and set(costs) - known - conditional == set(totals["unknown_lines"])
        and conditional == set(totals["conditional_lines"])
        and controllable == _cents(totals["controllable_known_cents"])
        and unavoidable == _cents(totals["unavoidable_known_cents"]),
        "FLEET_COST_MISMATCH",
    )
    return costs


def compare(a, b, cutoff):
    """Veto lost protections and lost priceability even before ranking a trial."""
    prior, next_key = _key(a), _key(b)
    base, trial = deliveries(a, cutoff), deliveries(b, cutoff)
    require(
        base.keys() == trial.keys() and a["prior"] == b["prior"] and a["mode"] == b["mode"],
        "CASE_CHANGED",
    )
    require(a["first_passes"][0] == b["first_passes"][0], "DIFFERENT_SEED")
    level = improved_level(next_key, prior)
    incumbent = prior.commitment_outcomes
    new = next_key.commitment_outcomes
    protected = incumbent.keys() == new.keys() and all(
        (state != "KEPT" or new[k] == "KEPT")
        and (state != "CREW_CHANGED" or new[k] in {"KEPT", "CREW_CHANGED"})
        for k, state in incumbent.items()
    )
    comparable = next_key.unknown == prior.unknown and all(
        base[k][0] == trial[k][0]
        and base[k][2:4] == trial[k][2:4]
        and (base[k][4] is None) == (trial[k][4] is None)
        for k in base
    )
    affected = []
    for k in sorted(base):
        left, right = base[k], trial[k]
        if left == right:
            continue
        require(left[2:4] == right[2:4], "TERMS_CHANGED")
        affected.append(
            {
                "line": k,
                "finish_change_minutes": right[1] - left[1]
                if left[1] is not None and right[1] is not None
                else None,
                "penalty_change_cents": str(right[4] - left[4])
                if right[4] is not None and left[4] is not None
                else None,
            }
        )
    net = (
        (
            _cents(b["costs"]["controllable_known_cents"])
            - _cents(a["costs"]["controllable_known_cents"])
        )
        if comparable
        else None
    )
    win = better(next_key, prior)
    reverse = better(prior, next_key)
    eligible = protected and comparable and net <= 0 and (win or level in {None, "signature"})
    return {
        "protected": protected,
        "comparable": comparable,
        "difference": level,
        "better": win,
        "control_better": reverse,
        "unchanged_decision": a["digest"] == b["digest"],
        "controllable_change_cents": str(net) if net is not None else None,
        "lines_changed": affected,
        "no_worse": eligible,
        "keep": "control" if not (eligible and win and level != "signature") else "trial_for_review",
    }
