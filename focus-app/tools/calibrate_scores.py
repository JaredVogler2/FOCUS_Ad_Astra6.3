"""Read-only calibration of stored synthetic scores. No policy changes or ranking."""

from __future__ import annotations

import argparse
import hmac
import sqlite3
import sys
from collections import Counter, defaultdict
from datetime import timedelta
from fractions import Fraction
from pathlib import Path

if __name__ == "__main__":
    sys.path.insert(0, str(Path(__file__).resolve().parents[1]))

from focus.codec import canonical_bytes, strict_loads
from focus.performance import score as canonical
from focus.performance.diagnostics import pooled_diagnostics, swap_watch
from tools.scoring_lab.candidates import candidate, score
from tools.scoring_lab.stored import dates, read_store

# Private callers can also use the canonical swap_watch on raw unit facts.
__all__ = ["blinded_sample", "report", "supervisor_check", "swap_watch"]
WS = tuple(Fraction(i, 10) for i in range(5, 11))
BANDS = {"starting_tolerances": (98, 95, 90, 80)}
LETTERS = ("A", "B", "C", "D", "F")


def _ratio(n, d):
    return Fraction(n, d) if d else None


def spread(values):
    """Only describe available scores. Never replace a missing member with zero."""
    data = sorted(v for v in values if v is not None)
    return {
        "count": len(data),
        "lowest": data[0] if data else None,
        "highest": data[-1] if data else None,
        "range": data[-1] - data[0] if data else None,
        "at_cap": sum(v == 100 for v in data),
    }


def _grade(number, policy, bands=None):
    if number is None:
        return None
    if bands is None:
        return canonical.grade_for(number, policy)
    return next((grade for grade, minimum in zip(LETTERS, bands) if number >= minimum), "F")


def _pooled(records, policy):
    members = [r.stored.evaluation for r in records]
    c = canonical.pooled(e.components for e in members)
    status, value, grade, _ = canonical.status_and_score(c, policy, canonical.period_reasons(members))
    return {"status": status, "value": value, "grade": grade, "team_shifts": len(members)}


def by_shift_number(records, policy):
    groups = defaultdict(list)
    for r in records:
        groups[str(r.stored.shift.shift_number)].append(r)
    return {key: _pooled(rows, policy) for key, rows in sorted(groups.items())}


def weekly(records, policy):
    """Each team is pooled separately from the stored production day, including overnight work."""
    groups = defaultdict(list)
    for r in records:
        day = r.stored.shift.production_day
        groups[r.stored.team, day - timedelta(days=day.weekday())].append(r)
    return {k: _pooled(rows, policy)["value"] for k, rows in groups.items()}


def flips(weeks, policy, bands=None):
    compared = changed = 0
    for (team, day), number in weeks.items():
        previous = weeks.get((team, day - timedelta(weeks=1)))
        if number is not None and previous is not None:
            compared += 1
            changed += _grade(number, policy, bands) != _grade(previous, policy, bands)
    return {"changes": changed, "consecutive_pairs": compared, "share": _ratio(changed, compared)}


def stale_plans(records):
    known = [
        r.stored.shift.plan_finalized_after_shift_start
        for r in records
        if r.stored.shift.plan_finalized_after_shift_start is not None
    ]
    return {"with_plan": len(known), "late": sum(known), "share": _ratio(sum(known), len(known))}


def supervisor_check(grades):
    """Agreement on paired, independently blinded team-week grades."""
    within = total = exact = 0
    distribution = Counter()
    for stored, supervisor in grades:
        if stored not in LETTERS or supervisor not in LETTERS:
            raise ValueError("INVALID_GRADE")
        total += 1
        distribution[supervisor] += 1
        within += abs(LETTERS.index(stored) - LETTERS.index(supervisor)) <= 1
        exact += stored == supervisor
    return {
        "paired": total,
        "within_one": _ratio(within, total),
        "exact": _ratio(exact, total),
        "supervisor_counts": dict(distribution),
        "sample_size_met": total >= 150 and all(distribution[k] >= 20 for k in LETTERS),
    }


def _blinded(weeks, key):
    if len(key) < 16:
        raise ValueError("PRIVATE_KEY_TOO_SHORT")
    for identity, number in weeks.items():
        if number is not None:
            yield hmac.digest(key, canonical_bytes(identity), "sha256").hex(), number


def blinded_sample(weeks, key, policy, *, per_grade=30):
    """Stratify privately, then mix. No names, scores or strata leave this function."""
    if type(per_grade) is not int or per_grade < 1:
        raise ValueError("INVALID_SAMPLE_SIZE")
    groups = Counter()
    sample = []
    for token, value in sorted(_blinded(weeks, key)):
        band = canonical.grade_for(value, policy)
        if groups[band] < per_grade:
            groups[band] += 1
            sample.append(token)
    return {
        "team_week_tokens": sample,
        "question": "Did the team execute the plan apart from causes outside its control?",
        "response_choices": LETTERS,
    }


def _bands(weeks, policy, bands, ratings, key):
    grades = Counter(_grade(value, policy, bands) for value in weeks.values() if value is not None)
    labels = (
        ()
        if ratings is None
        else ((_grade(n, policy, bands), ratings[t]) for t, n in _blinded(weeks, key) if t in ratings)
    )
    paired = supervisor_check(labels)
    if ratings is not None and paired["paired"] != len(ratings):
        raise ValueError("RATING_SAMPLE_MISMATCH")
    return {"grades": dict(grades), "flips": flips(weeks, policy, bands), "supervisors": paired}


def _grid(records, policy):
    for weight in WS:
        probe = candidate("SC1", weight)
        numbers = []
        changes = 0
        for r in records:
            value = score(r.values, probe, policy).rounded
            if value is not None:
                numbers.append(value)
                changes += canonical.grade_for(value, policy) != r.stored.evaluation.grade
        yield {
            "weight": canonical.round_half_up(weight, 1),
            "spread": spread(numbers),
            "grade_changes": changes,
            "share": _ratio(changes, len(numbers)),
        }


def report(records, policy, *, ratings=None, key=None):
    records = tuple(records)
    if ratings is not None and (not key or not isinstance(ratings, dict)):
        raise ValueError("RATINGS_REQUIRE_PRIVATE_KEY")
    weeks = weekly(records, policy)
    watch = pooled_diagnostics(r.stored for r in records)["swap"]
    monitored = (
        None
        if watch is None
        else {
            "possible_swap": watch.possible_swap,
            "possible_swap_MUST": watch.possible_swap_MUST,
            "share_of_Uc": watch.swap_share_of_unplanned,
            "share_of_D": watch.swap_share_of_expected,
            "teams_flagged": len(watch.flags_by_team),
            "flags": watch.flags,
        }
    )
    return {
        "analysis": "Synthetic sensitivity only. Band selection requires a blinded pilot. No policy changes.",
        "team_shifts": len(records),
        "status": dict(Counter(r.stored.evaluation.status for r in records)),
        "spread": spread(r.stored.evaluation.score for r in records),
        "by_shift_number": by_shift_number(records, policy),
        "weekly": {"team_weeks": len(weeks), "spread": spread(weeks.values())},
        "band_sets": {
            name: _bands(weeks, policy, bands, ratings, key)
            for name, bands in {"current": None, **BANDS}.items()
        },
        "weight_grid": list(_grid(records, policy)),
        "swap_watch": monitored,
        "stale_plans": stale_plans(records),
        "done_before_shift_share": _ratio(
            sum(r.early for r in records), sum(r.values.B for r in records)
        ),
    }


def main(argv=None):
    root = argparse.ArgumentParser(description=__doc__, allow_abbrev=False)
    modes = root.add_subparsers(dest="source", required=True)
    store = modes.add_parser("store", allow_abbrev=False)
    dates(store)
    sim = modes.add_parser("sim", allow_abbrev=False)
    sim.add_argument("db", type=Path)
    for sub in (sim, store):
        sub.add_argument("--out", type=Path)
        sub.add_argument("--lead", type=int, default=20)
    sim.add_argument("--blind-sample", action="store_true")
    sim.add_argument("--blind-key-file", type=Path)
    mode = store.add_mutually_exclusive_group()
    mode.add_argument(
        "--blind-sample", action="store_true", help="Output only blinded team-week tokens"
    )
    mode.add_argument(
        "--ratings", type=Path, help="Private JSON object mapping sample token to supervisor grade"
    )
    store.add_argument("--blind-key-file", type=Path, help="Private sampling key of at least 16 bytes")
    args = root.parse_args(argv)
    try:
        key = args.blind_key_file.read_bytes() if args.blind_key_file else None
        if (getattr(args, "ratings", None) or args.blind_sample) and not key:
            root.error("PRIVATE_KEY_REQUIRED")
        if args.lead != 20:
            root.error("CUT_LEAD_MISMATCH")
        if args.source == "sim":
            from tools.scoring_lab.calibration import simulation_report

            data = simulation_report(args.db, key=key, lead=args.lead, blind=args.blind_sample)
        else:
            rows, policy = read_store(args.start, args.end)
        if args.source == "store" and args.blind_sample:
            data = blinded_sample(weekly(rows, policy), key, policy)
        elif args.source == "store":
            ratings = strict_loads(args.ratings.read_bytes()) if args.ratings else None
            if args.ratings and not isinstance(ratings, dict):
                root.error("INVALID_RATINGS")
            data = {
                **report(rows, policy, ratings=ratings, key=key),
                "synthetic": True,
                "cut_lead_minutes": args.lead,
            }
        if args.out:
            from tools.scoring_lab.report import write

            if not args.blind_sample:
                from focus.simulation.benchmark_receipts import provenance
                from tools.scoring_lab.facts import grading

                source_policy = grading() if args.source == "sim" else policy
                data.update(
                    source=args.source,
                    grading_policy_sha=source_policy.semantic_sha,
                    grading_policy_id=source_policy.policy_id,
                    **provenance(),
                )
                if args.source == "store":
                    data.update(from_day=args.start, to_day=args.end)
            write(
                args.out / ("supervisor_sample.json" if args.blind_sample else "calibration.json"), data
            )
    except (OSError, sqlite3.Error):
        root.error("PRIVATE_INPUT_UNREADABLE")
    except ValueError as exc:
        root.error(str(exc))
    print(canonical_bytes(data).decode())
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
