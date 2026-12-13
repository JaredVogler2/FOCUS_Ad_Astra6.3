"""One-shift SQL test vectors for fleet assignment, never publishable or live.

Each aircraft has a single 30-minute job followed by a final inspection.
Only the five listed starts and a fixed roster of disjoint crews with dedicated tools are offered.
No solver from this test is imported into FOCUS.
"""

import argparse
import json
from collections import Counter
from datetime import date, timedelta
from fractions import Fraction
from pathlib import Path

from focus.data.sql import encode_payload
from focus.money import cents_from_decimal_string, format_usd
from focus.policy import load_policy
from focus.timebase import local_to_utc, next_local_midnight, to_minute
from tools.economics_seed import CUSTOMERS, MODELS, RATES, parse_customers, parse_rates

from .assignment_checks import check
from .projections import EVIDENCE_ROOT

# These starts leave room for the two mechanics and one inspector to transfer
# before each subsequent duty without using protected time. See shift-fixture-v1.
STARTS = (15, 75, 215, 345, 405)
MIX = (("AC", 8), ("BA", 10), ("UA", 9), ("NH", 9), ("SQ", 10), ("JL", 9))


def rate_table():
    prices = {
        (r["operator"], MODELS[r["minor_model"]]): r["daily_rate"]
        for r in parse_rates(RATES.read_bytes())
    }
    return {
        (row["customer_code"], model): prices.get((row["operator"], model))
        for row in parse_customers(CUSTOMERS.read_bytes())
        for model in MODELS.values()
    }


def fixture(case):
    """Final-work stress test. Synthetic cases are separate from manufacturing_demo."""
    count = {"pair": 2, "fleet": 50, "disruption": 50}[case]
    policy = load_policy(EVIDENCE_ROOT, "rebuild-v1")
    start = to_minute(
        local_to_utc(
            date(2026, 10, 26), policy.map("shift.start_local")["1"], policy.str("shift.timezone")
        )
    )
    jobs, people, crews = [], [], []
    for n in range(count):
        customer, model = MIX[n % len(MIX)]
        jobs.append(
            {
                "line": 1401 + n,
                "customer": customer,
                "model": model,
                # A mix of already-late and on-time orders. No charge on the due day.
                "unload": "2026-10-24" if n % 5 == 4 else "2026-10-23",
                "skill": "B" if n % 5 == 3 else "A",
                "received": case != "disruption" or n not in (7, 26),
                "ready": start + (215 if n % 9 == 6 else 0),
            }
        )
    # A whole team is on the roster. Some members must remain in reserve.
    # Each crew has its own tool. No person or tool belongs to two crews.
    for n in range(2 if count == 2 else 12):
        m1, m2, inspector = [str(9100001 + 3 * n + j) for j in range(3)]
        crews.append({"mechanics": [m1, m2], "inspector": inspector, "tool": f"TOOL-{n + 1:02d}"})
        for person in (m1, m2, inspector):
            qa = person == inspector
            valid = start + 510
            skills = {"QA": valid} if qa else {"A": valid}
            if not qa and n % 3 == 0:
                skills["B"] = valid
            if case == "disruption" and n == 3 and person == m2:
                skills["B"] = start + 90  # Validity ends during the second work slot.
            people.append(
                {
                    "id": person,
                    "team": "QA-1" if qa else "PROD-A",
                    "present": not (case == "disruption" and n == 0 and qa),
                    "certs": skills,
                }
            )
    return {
        "synthetic": True,
        "case": case,
        "policy": policy.policy_id,
        "shift_start": start,
        "cutoff": start - policy.int("pipeline.cut_lead_before_shift_minutes"),
        "jobs": jobs,
        "people": people,
        "crews": crews,
    }


def match(costs):
    """Rectangular minimum-cost assignment with integer costs and forbidden edges.

    Successive augmenting paths with row and column potentials (Hungarian method).
    Return the assigned column for each row. Ties use the original stable order.
    """
    if not costs:
        return []
    n, m = len(costs), len(costs[0])
    if n > m or any(len(row) != m for row in costs):
        raise ValueError("Invalid slot matrix")
    u, v, owner = [0] * (n + 1), [0] * (m + 1), [0] * (m + 1)
    for i in range(1, n + 1):
        owner[0] = i
        via, seen, distance = [0] * (m + 1), set(), [None] * (m + 1)
        col = 0
        while owner[col]:
            seen.add(col)
            row = owner[col]
            step = None
            for j, cost in enumerate(costs[row - 1], 1):
                if j in seen:
                    continue
                if cost is not None:
                    d = cost - u[row] - v[j]
                    if distance[j] is None or d < distance[j]:
                        distance[j], via[j] = d, col
                if distance[j] is not None and (step is None or distance[j] < step):
                    step, nxt = distance[j], j
            if step is None:
                raise ValueError("No complete matching")
            for j in range(m + 1):
                if j in seen:
                    u[owner[j]] += step
                    v[j] -= step
                elif distance[j] is not None:
                    distance[j] -= step
            col = nxt
        while col:
            owner[col] = owner[via[col]]
            col = via[col]
    result = [None] * n
    for j, i in enumerate(owner[1:]):
        if i:
            result[i - 1] = j
    return result


def _slots(source, policy):
    roster = {p["id"]: p for p in source["people"] if p["present"] is True}
    available = Counter(p["team"] for p in roster.values())

    def cap(team):
        return (
            available[team]
            * policy.int("activation.fraction_numerator")
            // policy.int("activation.fraction_denominator")
        )

    # The fixed template priority is part of this fixture. Replacement crews can
    # enter when a primary is absent. The full engine must search crew mixes too.
    limit = min(cap("PROD-A") // 2, cap("QA-1"))
    ready = sorted(
        (c for c in source["crews"] if all(p in roster for p in [*c["mechanics"], c["inspector"]])),
        key=lambda c: c["tool"],
    )[:limit]
    qa = policy.int("qa.final_minutes")
    for offset in STARTS:
        start = source["shift_start"] + offset
        for crew in ready:
            if roster[crew["inspector"]]["certs"].get("QA", 0) < start + 30 + qa:
                continue
            skills = [
                {s for s, end in roster[p]["certs"].items() if end >= start + 30}
                for p in crew["mechanics"]
            ]
            yield start, start + 30 + qa, crew, set.intersection(*skills)


def _terms(job, rates, policy):
    day = date.fromisoformat(job["unload"]) + timedelta(days=policy.int("due.grace_days"))
    due = to_minute(next_local_midnight(day, policy.str("shift.timezone")))
    price = rates.get((job["customer"], job["model"]))
    return due, None if price is None else cents_from_decimal_string(price)


def _amount(terms, finish):
    due, rate = terms
    return None if rate is None or finish is None else rate * max(0, finish - due) / 1440


def _render(source, jobs, terms, slots, costs, assigned, policy):
    used = Counter()
    rows = []
    incurred = total = Fraction()
    for job, term, possible, j in zip(jobs, terms, costs, assigned, strict=True):
        if j < len(slots):
            start, finish, crew, _ = slots[j]
            used.update([*crew["mechanics"], crew["inspector"]])
            reason = None
        else:
            start = finish = None
            crew = {"mechanics": [], "inspector": None, "tool": None}
            reason = "CAPACITY" if any(v is not None for v in possible) else "NO_QUALIFIED_SLOT"
            if not job["received"]:
                reason = "PART_NOT_RECEIVED"
        penalty = _amount(term, finish)
        if penalty is not None:
            total += penalty
            incurred += _amount(term, source["cutoff"])
        rows.append(
            {
                "line": job["line"],
                "due": term[0],
                "start": start,
                "finish": finish,
                **crew,
                "reason": reason,
                "penalty_cents": str(penalty) if penalty is not None else None,
            }
        )
    known = sum(row["penalty_cents"] is not None for row in rows)
    reasons = Counter(row["reason"] for row in rows)
    return {
        "synthetic": True,
        "source_sha256": encode_payload(source).content_sha,
        "assigned": reasons[None],
        "deferred": reasons["CAPACITY"],
        "blocked": len(rows) - reasons[None] - reasons["CAPACITY"],
        "known": known,
        "unknown": len(rows) - known,
        "travel_minutes": sum(n - 1 for n in used.values())
        * policy.int("travel.changed_aircraft_minutes"),
        "controllable_cents": str(total - incurred),
        "unavoidable_cents": str(incurred),
        "rows": rows,
    }


def calculate(source, rates):
    policy = load_policy(EVIDENCE_ROOT, "rebuild-v1")
    if source["synthetic"] is not True or source["policy"] != policy.policy_id:
        raise ValueError("Disposable test vector required")
    jobs = sorted(source["jobs"], key=lambda j: j["line"])
    slots = list(_slots(source, policy))
    terms = [_terms(job, rates, policy) for job in jobs]
    # Maximize feasible coverage first for this test baseline, then earliest aggregate
    # start. A dummy column is more expensive than every actual start combined.
    costs = [
        [
            start - source["shift_start"]
            if job["received"] and job["ready"] <= start and job["skill"] in skills
            else None
            for start, _, _, skills in slots
        ]
        for job in jobs
    ]
    idle = (1 + max(STARTS)) * len(jobs)
    neutral = match([row + [idle] * len(jobs) for row in costs])
    seed = _render(source, jobs, terms, slots, costs, neutral, policy)
    check(source, rates, seed)

    # Reprice permutations of the same covered work and exactly the same occupied
    # slots. No savings by dropping a costly line, replacing an unknown or moving a hold.
    # Daily terms have at most 4 decimal places in dollars. Scaling by 144000 gives
    # exact integral costs even for one minute at a fractional-cent daily rate.
    priced = [i for i, j in enumerate(neutral) if j < len(slots) and terms[i][1] is not None]
    pool = sorted(neutral[i] for i in priced)
    values = [
        [None if costs[i][j] is None else int(_amount(terms[i], slots[j][1]) * 144000) for j in pool]
        for i in priced
    ]
    choice = neutral.copy()
    for i, k in zip(priced, match(values), strict=True):
        choice[i] = pool[k]
    selected = _render(source, jobs, terms, slots, costs, choice, policy)
    check(source, rates, selected)
    delta = Fraction(seed["controllable_cents"]) - Fraction(selected["controllable_cents"])
    result = selected if delta > 0 else seed
    if delta < 0:
        raise RuntimeError("Economic matching regressed")
    return {
        **result,
        "neutral_controllable_cents": seed["controllable_cents"],
        "difference_cents": str(delta),
        "neutral_rows": seed["rows"],
    }


def run(case, sql=False):
    source, rates = fixture(case), rate_table()
    result = calculate(source, rates)
    check(source, rates, result)
    report = {
        "case": case,
        "publishable": False,
        "purpose": "SCENARIO",
        "scope": "single remaining job per aircraft, fixed crews and starts, synthetic shift",
        "result": result,
        "source": source,
    }
    if sql:
        from .assignment_sql import exercise

        observed = exercise(source, rates, calculate)
        if observed["result"] != result:
            raise RuntimeError("Offline and SQL choices disagree")
        check(source, rates, observed["result"])
        report["sql"] = observed["sql"]
    report["candidate_sha256"] = encode_payload(result).content_sha
    report["known_controllable_usd"] = format_usd(Fraction(result["controllable_cents"]))
    report["neutral_known_controllable_usd"] = format_usd(
        Fraction(result["neutral_controllable_cents"])
    )
    report["modeled_reduction_usd"] = format_usd(Fraction(result["difference_cents"]))
    return report


def main():
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("--case", choices=("pair", "fleet", "disruption"), default="pair")
    parser.add_argument("--sql", action="store_true", help="Only the disposable rehearsal database")
    parser.add_argument("--output", type=Path, help="Create a new full JSON evidence file")
    args = parser.parse_args()
    report = run(args.case, args.sql)
    if args.output:
        with args.output.open("x", encoding="utf-8") as out:
            json.dump(report, out, indent=2, sort_keys=True)
            out.write("\n")
    print(
        json.dumps(
            {k: v for k, v in report.items() if k not in ("source", "result")}
            | {
                k: v
                for k, v in report["result"].items()
                if k in ("assigned", "blocked", "deferred", "unknown", "known")
            },
            sort_keys=True,
        )
    )


if __name__ == "__main__":
    main()
