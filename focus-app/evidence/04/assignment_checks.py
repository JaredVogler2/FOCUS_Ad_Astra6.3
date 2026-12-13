"""Reconstruct the constraints of the one-shift SQL test vector only.

This never imports the matching routine and cannot certify a production plan.
It checks feasibility and arithmetic, not optimality or the cause of capacity loss.
"""

from collections import Counter, defaultdict
from datetime import date, timedelta
from fractions import Fraction

from focus.codec import canonical_bytes, content_sha256
from focus.money import cents_from_decimal_string
from focus.policy import load_policy
from focus.timebase import local_to_utc, next_local_midnight, to_minute

from .projections import EVIDENCE_ROOT


def _require(ok, reason):
    if not ok:
        raise ValueError(reason)


def _index(rows, key, kind):
    index = {r[key]: r for r in rows}
    _require(
        len(rows) == len(index) and all(type(k) is kind for k in index), "Duplicate or invalid key"
    )
    return index


def _check(source, rates, result):
    policy = load_policy(EVIDENCE_ROOT, "rebuild-v1")
    zone = policy.str("shift.timezone")
    cut = source["shift_start"]
    cutoff = cut - policy.int("pipeline.cut_lead_before_shift_minutes")
    _require(source["cutoff"] == cutoff, "Wrong source cut")
    _require(source["synthetic"] is True and result["synthetic"] is True, "Fixture marker missing")
    _require(source["policy"] == policy.policy_id, "Wrong policy")
    _require(result["source_sha256"] == content_sha256(source), "Wrong source binding")
    expected = local_to_utc(date(2026, 10, 26), policy.map("shift.start_local")["1"], zone)
    _require(cut == to_minute(expected), "Wrong fixture shift")
    jobs = _index(source["jobs"], "line", int)
    rows = _index(result["rows"], "line", int)
    _require(jobs and jobs.keys() == rows.keys(), "Aircraft census mismatch")
    roster = _index(source["people"], "id", str)
    available = Counter(p["team"] for p in roster.values() if p["present"] is True)
    crews = {(tuple(sorted(c["mechanics"])), c["inspector"], c["tool"]) for c in source["crews"]}
    duties, tools = defaultdict(list), defaultdict(list)
    inspection = policy.int("qa.final_minutes")
    penalty_total = incurred = Fraction()
    counts = Counter()

    def book(person, team, cert, start, end):
        member = roster[person]
        _require(member["present"] is True and member["team"] == team, "Unavailable or wrong team")
        expiry = member["certs"].get(cert)
        _require(cert and type(expiry) is int and expiry >= end, "Unqualified or expired")
        duties[person].append((start, end))

    for line, row in rows.items():
        job = jobs[line]
        last_day = date.fromisoformat(job["unload"]) + timedelta(days=policy.int("due.grace_days"))
        due = to_minute(next_local_midnight(last_day, zone))
        _require(type(row["due"]) is int and row["due"] == due, "Wrong delivery deadline")
        reason, start, finish = row["reason"], row["start"], row["finish"]
        mechanics, inspector, tool = row["mechanics"], row["inspector"], row["tool"]
        _require(job["received"] is (reason != "PART_NOT_RECEIVED"), "Unconfirmed part or false hold")
        if reason is not None:
            _require(reason in {"NO_QUALIFIED_SLOT", "PART_NOT_RECEIVED", "CAPACITY"}, "Unknown reason")
            _require(
                start is None and finish is None and mechanics == [], "Unplaced work has a booking"
            )
            _require(inspector is None and tool is None, "Unplaced work consumes resources")
            counts["deferred" if reason == "CAPACITY" else "blocked"] += 1
        else:
            _require(
                type(start) is int and start - cut in (15, 75, 215, 345, 405), "Outside test slots"
            )
            _require(type(job["ready"]) is int and start >= job["ready"], "Before readiness")
            mid = start + 30
            _require(type(finish) is int and finish == mid + inspection, "Work or QA duration")
            _require(
                type(mechanics) is list and len(mechanics) == len(set(mechanics)) == 2, "Crew size"
            )
            _require(
                tool and (tuple(sorted(mechanics)), inspector, tool) in crews, "Unknown crew or tool"
            )
            for person in mechanics:
                book(person, "PROD-A", job["skill"], start, mid)
            book(inspector, "QA-1", "QA", mid, finish)
            tools[tool].append((start, mid))
            counts["assigned"] += 1

        rate = rates.get((job["customer"], job["model"]))
        if finish is None or rate is None:
            _require(row["penalty_cents"] is None, "Unknown penalty must remain unknown")
            counts["unknown"] += 1
        else:
            per_minute = cents_from_decimal_string(rate) / 1440
            total = per_minute * max(0, finish - due)
            _require(row["penalty_cents"] == str(total), "Incorrect late penalty")
            penalty_total += total
            incurred += per_minute * max(0, cutoff - due)
            counts["known"] += 1

    for team, active in Counter(roster[p]["team"] for p in duties).items():
        cap = available[team] * policy.int("activation.fraction_numerator")
        _require(active <= cap // policy.int("activation.fraction_denominator"), "Activation cap")
    for intervals in tools.values():
        end = cut
        for start, finish in sorted(intervals):
            _require(start >= end, "Tool overbooked")
            end = finish

    transfer = policy.int("travel.changed_aircraft_minutes")
    protected = policy.map("shift.protected_windows")["1"]
    travel = 0
    for intervals in duties.values():
        end = cut
        minutes = 0
        for i, (start, finish) in enumerate(sorted(intervals)):
            move = (
                transfer if i else 0
            )  # Each line has precisely one job and no worker fills both roles.
            begin = start - move
            _require(begin >= end, "Overlap or missing transfer time")
            _require(finish <= cut + policy.map("shift.wall_minutes")["1"], "Outside shift")
            for window in protected:
                left = cut + window["offset"]
                _require(finish <= left or begin >= left + window["minutes"], "Protected time")
            travel += move
            minutes += finish - begin
            end = finish
        _require(minutes <= policy.map("shift.regular_minutes")["1"], "Duty limit")

    summary = {key: counts[key] for key in ("assigned", "known", "unknown", "blocked", "deferred")}
    summary.update(
        travel_minutes=travel,
        controllable_cents=str(penalty_total - incurred),
        unavoidable_cents=str(incurred),
    )
    _require(
        canonical_bytes({k: result[k] for k in summary}) == canonical_bytes(summary), "Wrong totals"
    )


def check(source, rates, result):
    """Fail closed on a malformed or inconsistent synthetic candidate."""
    try:
        _check(source, rates, result)
        if "neutral_rows" in result:
            baseline = {
                **result,
                "rows": result["neutral_rows"],
                "controllable_cents": result["neutral_controllable_cents"],
            }
            _check(source, rates, baseline)

            def occupied(rows):
                return sorted(
                    (r["start"], tuple(r["mechanics"]), r["inspector"], r["tool"])
                    for r in rows
                    if r["start"] is not None
                )

            def withheld(rows):
                return {r["line"]: r["reason"] for r in rows if r["penalty_cents"] is None}

            _require(occupied(baseline["rows"]) == occupied(result["rows"]), "Different slots")
            _require(withheld(baseline["rows"]) == withheld(result["rows"]), "Different unknown set")
            saved = Fraction(baseline["controllable_cents"]) - Fraction(result["controllable_cents"])
            _require(saved >= 0 and result["difference_cents"] == str(saved), "False improvement")
    except (KeyError, TypeError, OverflowError, AttributeError) as exc:
        raise ValueError("Malformed assignment fixture") from exc
