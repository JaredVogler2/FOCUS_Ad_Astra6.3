"""Build and embed small, dated Stage 22 aggregates from synthetic fixture history."""

from __future__ import annotations

import argparse
import json
import re
import sys
from collections import Counter
from datetime import date, datetime
from fractions import Fraction
from itertools import islice
from pathlib import Path

HERE = Path(__file__).resolve().parent
ROOT = HERE.parents[2]
ARCHIVES = ROOT / "evidence/22"
HTML = HERE / "index.html"
TEAMS = {"PROD-A", "PROD-B", "PROD-C", "PROD-D", "QA", "TST"}
FILES = {6: "dashboard-six.json", 50: "dashboard-fleet.json"}
MARKER = b'<script type="application/json" id="results-data">'
FIELDS = ("b0", "b", "e", "d", "cp", "u", "uc", "o")
MINUTES = (*FIELDS, "added", "missed", "pending", "unknown", "unexplained")
COUNTS = ("pending_claims", "units", "credited_units")
RESULT = {*MINUTES, *COUNTS, "score", "status", "reasons"}
TEAM_ROW = {*RESULT, "team", "revision", "stand_in", "as_of", "causes"}
WEIGHTS = ("attainment_percent", "adherence_percent", "sequence_percent")
CAUSES = {
    "LATE_PART",
    "CROSS_TEAM_PREDECESSOR",
    "SAME_TEAM_PREDECESSOR",
    "CAPACITY_SHORTAGE",
    "SKILL_SHORTAGE",
    "DURATION_OVERRUN",
    "REWORK_INJECTION",
    "PLAN_CHURN",
}
DIAGNOSTICS = (
    "WINDOW_OPEN",
    "OOS_CLASSIFICATION_UNKNOWN",
    "OFFPLAN_EFFORT_UNKNOWN",
    "OFFPLAN_OOS_CLASSIFICATION_UNKNOWN",
    "NO_OBLIGATION_PLAN",
    "NO_PLAN",
    "ALL_EXCUSED",
    "UNKNOWN_DISPOSITION",
    "NO_REASON_ON_RECORD",
    "COVERAGE",
    "MIXED_POLICY",
    "SHIFTS_NOT_SCORED",
    "COMPONENT_UNKNOWN",
    "OFFPLAN_CREDIT_UNKNOWN",
)


def _check(test, code):
    if not test:
        raise ValueError(code)


def _number(value):
    """Keep exact fractions, including non-integral minutes. A null stays unknown."""
    if value is None:
        return None
    return value.numerator if value.denominator == 1 else str(value)


def _result(data):
    reasons = sorted({name for name in DIAGNOSTICS if any(r.startswith(name) for r in data["reasons"])})
    _check(data["status"] in ("demonstration", "neutral", "unknown"), "UNSUPPORTED_SCORE_POLICY")
    _check((data["score"] is not None) == (data["status"] == "demonstration"), "WITHHELD_RESULT")
    return {
        "status": data["status"],
        "score": str(data["score"]) if data["score"] is not None else None,
        "reasons": reasons,
        **{k: _number(data["components"][k]) for k in FIELDS},
    }


def _units(data, evaluation):
    from focus.codec import canonical_bytes, decode_canonical
    from focus.contracts.events import UnitFact
    from focus.performance.disruption import TAXONOMY

    active = data["claims"]
    _check(all(c["cause"] in TAXONOMY for c in active), "UNKNOWN_CLAIM_TYPE")
    units = tuple(decode_canonical(canonical_bytes(u), UnitFact) for u in data["unit_facts"])
    _check(len({u.unit_id for u in units}) == len(units), "DUPLICATE_UNIT")
    counts, minutes = Counter(), Counter()
    for u in units:
        outcome = "EXCUSED" if u.approved or u.status == "DONE_BEFORE_SHIFT" else u.status
        counts[outcome] += 1
        minutes[outcome] += u.standard_person_minutes
        if u.is_added:
            minutes["ADDED"] += u.standard_person_minutes
        if u.status == "MISSED" and "NO_REASON_ON_RECORD" in u.reasons:
            minutes["UNEXPLAINED"] += u.standard_person_minutes
    c = evaluation.components
    _check(
        c.B0 + minutes["ADDED"] == c.B
        and c.D == c.B - c.E
        and minutes["EARNED"] == c.Cp
        and minutes["EXCUSED"] == c.E
        and c.D == c.Cp + minutes["MISSED"] + minutes["PENDING"] + minutes["UNKNOWN"],
        "INCOMPLETE_DENOMINATOR",
    )
    pending = data["pending_claims"]
    _check(type(pending) is int and 0 <= pending <= len(active), "CLAIM_COUNT_MISMATCH")
    return {
        "units": len(units),
        "credited_units": counts["EARNED"],
        "pending_claims": pending,
        "causes": dict(sorted(Counter(c["cause"] for c in active).items())),
        **{
            k.lower(): _number(minutes[k])
            for k in ("ADDED", "MISSED", "PENDING", "UNKNOWN", "UNEXPLAINED")
        },
    }


def _cohort(services, rows):
    from focus.performance import history, rollup

    summary = rollup.summarize(rows, services.policies.grading)
    result = _result(summary["official"])
    teams = []
    for row in rows:
        e = row.evaluation
        _check(
            e.policy_status == "DEMONSTRATION"
            and e.policy_sha == services.policies.grading.semantic_sha,
            "WRONG_POLICY",
        )
        _check(
            row.team in TEAMS and history.canonical(services, row.team, row.shift_id) == e,
            "WRONG_TEAM_OR_REVISION",
        )
        evidence = history.evidence(services, e)
        _check(evidence is not None, "EXPIRED_DETAILS")
        teams.append(
            {
                "team": row.team,
                "revision": e.revision,
                "stand_in": row.shift.plan_finalized_after_shift_start,
                "as_of": e.knowledge_time_utc.isoformat().replace("+00:00", "Z"),
                **_result(rollup.result_data(e)),
                **_units(evidence, e),
            }
        )
    shift = rows[0].shift
    _check(len(teams) == summary["team_shifts"], "INCOMPLETE_ROLLUP")
    return {
        "day": shift.production_day.isoformat(),
        "shift": shift.shift_number,
        "teams": teams,
        "unscored": summary["unscored"],
        "result": {
            **result,
            **{
                key: _number(sum((Fraction(t[key]) for t in teams), Fraction()))
                for key in ("added", "missed", "pending", "unknown", "unexplained")
            },
            **{
                key: sum(t[key] for t in teams) for key in ("pending_claims", "units", "credited_units")
            },
        },
    }


def export(services, aircraft: int) -> dict:
    """Offline fixture-only export. No credentials, names, raw notes, job or person IDs."""
    from focus.codec import strict_loads
    from focus.data.fixture_store import FixtureStore
    from focus.performance import history, score

    cfg = services.settings
    store = services.repositories.plans.store
    _check(
        cfg.mode == "fixture"
        and cfg.role == "evaluator"
        and isinstance(store, FixtureStore)
        and cfg.scope_key == "SITE=DEMO;PROGRAM=787"
        and aircraft in FILES,
        "SYNTHETIC_DEMO_REQUIRED",
    )
    policy = services.policies.grading
    _check(score.policy_status(policy) == "DEMONSTRATION", "SYNTHETIC_DEMO_REQUIRED")
    rows = tuple(islice(history.iter_rows(services), 121))
    _check(0 < len(rows) <= 120, "UNEXPECTED_ARCHIVE_SIZE")
    state = store.get("publication:" + cfg.scope_key)
    groups = {}
    runs = set()
    for row in rows:
        pid = row.shift.plan_of_record_id
        _check(pid in state["plans"], "PLAN_REQUIRED")
        stage = state["stages"][state["plans"][pid]["stage_id"]]
        _check(stage["namespace"] == "FIXTURE" and stage["purpose"] == "EXECUTABLE", "WRONG_SOURCE")
        runs.add(stage["source"])
        groups.setdefault((row.shift.production_day, row.shift.shift_number), []).append(row)
    for rid in runs:
        source = services.repositories.sources.read_run(rid)
        _check(
            source.scope == cfg.scope_key and source.mode == "FIXTURE" and source.status == "COMPLETE",
            "WRONG_SOURCE",
        )
        manifest = strict_loads(services.repositories.sources.read_evidence(rid).manifest)
        _check(manifest["census"]["lines"] == aircraft, "AIRCRAFT_MISMATCH")
    return {
        "synthetic": True,
        "aircraft": aircraft,
        "policy": "DEMONSTRATION",
        "attainment_percent": _number(score.attainment_weight(policy) * 100),
        "adherence_percent": _number(score.adherence_weight(policy) * 100),
        "sequence_percent": _number(score.oos_rate(policy) * 100),
        "cohorts": [_cohort(services, groups[k]) for k in sorted(groups)],
    }


def _quantity(value):
    if type(value) is int:
        return 0 <= value < 2**53
    return (
        isinstance(value, str)
        and bool(re.fullmatch(r"[1-9]\d{0,15}/[1-9]\d{0,15}", value, re.ASCII))
        and _number(Fraction(value)) == value
    )


def _validate(cohort):
    """Check the original export and every archived copy before embedding."""
    _check(
        set(cohort) == {"day", "shift", "teams", "unscored", "result"}
        and date.fromisoformat(cohort["day"]).isoformat() == cohort["day"]
        and type(cohort["shift"]) is int
        and cohort["shift"] in (1, 2, 3)
        and type(cohort["unscored"]) is int,
        "INVALID_COHORT",
    )
    teams = cohort["teams"]
    _check(
        0 < len({r["team"] for r in teams}) == len(teams) and all(r["team"] in TEAMS for r in teams),
        "INVALID_TEAMS",
    )
    for row in teams:
        _check(
            set(row) == TEAM_ROW
            and type(row["stand_in"]) in (bool, type(None))
            and type(row["revision"]) is int
            and row["revision"] >= 1
            and datetime.fromisoformat(row["as_of"]).isoformat().replace("+00:00", "Z") == row["as_of"]
            and row["as_of"].endswith("Z")
            and row["causes"].keys() <= CAUSES
            and all(type(n) is int and n > 0 for n in row["causes"].values())
            and sum(row["causes"].values()) >= row["pending_claims"],
            "INVALID_TEAM_DATA",
        )
    total = cohort["result"]
    _check(set(total) == RESULT, "INVALID_TOTAL_FIELDS")
    for key in (*MINUTES, *COUNTS):
        values = [r[key] for r in teams]
        value = None if None in values else _number(sum(map(Fraction, values), Fraction()))
        _check(total[key] == value, "INVALID_TOTAL_" + key)
    _check(cohort["unscored"] == sum(t["status"] == "unknown" for t in teams), "INCOMPLETE_COVERAGE")
    if cohort["unscored"]:
        _check(total["status"] == "unknown" and total["score"] is None, "INCOMPLETE_ROLLUP")
    for row in (total, *teams):
        _check(
            all(_quantity(row[k]) or (k in ("u", "uc", "o") and row[k] is None) for k in MINUTES)
            and all(type(row[k]) is int and _quantity(row[k]) for k in COUNTS)
            and row["credited_units"] <= row["units"]
            and Fraction(row["unexplained"]) <= Fraction(row["missed"]),
            "INVALID_MINUTES_OR_COUNTS",
        )
        score = row["score"]
        _check(
            row["status"] in {"unknown", "demonstration", "neutral"}
            and (score is None) == (row["status"] != "demonstration")
            and (
                score is None
                or (
                    re.fullmatch(r"(100\.0|[0-9]{1,2}\.[0-9])", score)
                    and None not in (row["u"], row["uc"], row["o"])
                )
            )
            and set(row["reasons"]).issubset(DIAGNOSTICS),
            "INVALID_STATUS",
        )
        _check(
            Fraction(row["b0"]) + Fraction(row["added"]) == Fraction(row["b"])
            and Fraction(row["b"]) - Fraction(row["e"]) == Fraction(row["d"])
            and sum(Fraction(row[k]) for k in ("cp", "pending", "missed", "unknown"))
            == Fraction(row["d"]),
            "INVALID_DENOMINATOR",
        )


def archives():
    items = []
    for aircraft, file in FILES.items():
        item = json.loads((ARCHIVES / file).read_text())
        _check(
            set(item) == {"synthetic", "policy", "aircraft", "cohorts", *WEIGHTS}
            and item["synthetic"] is True
            and item["policy"] == "DEMONSTRATION"
            and item["aircraft"] == aircraft
            and all(_quantity(item[k]) and Fraction(item[k]) <= 100 for k in WEIGHTS)
            and Fraction(item["attainment_percent"]) + Fraction(item["adherence_percent"]) == 100
            and 0 < sum(len(c["teams"]) for c in item["cohorts"]) <= 120,
            "WRONG_ARCHIVE",
        )
        dates = [(c["day"], c["shift"]) for c in item["cohorts"]]
        _check(dates == sorted(set(dates)), "INVALID_DATE_ORDER")
        for cohort in item["cohorts"]:
            _validate(cohort)
        items.append(item)
    return items


def embed(*, check=False):
    current = HTML.read_bytes()
    _check(current.count(MARKER) == 1, "DASHBOARD_MARKER_MISSING")
    prefix, body = current.split(MARKER)
    _, suffix = body.split(b"</script>", 1)
    data = json.dumps(archives(), allow_nan=False, separators=(",", ":"))
    safe = data.replace("<", r"\u003c").replace(">", r"\u003e").replace("&", r"\u0026")
    result = prefix + MARKER + safe.encode("ascii") + b"</script>" + suffix
    if check:
        _check(result == current, "STALE_DASHBOARD")
    elif result != current:
        _check(HTML.read_bytes() == current, "DASHBOARD_CHANGED")
        HTML.write_bytes(result)


def main():
    parser = argparse.ArgumentParser(description=__doc__)
    action = parser.add_mutually_exclusive_group(required=True)
    action.add_argument("--runtime", type=Path)
    action.add_argument("--embed", action="store_true")
    action.add_argument("--check", action="store_true")
    parser.add_argument("--aircraft", choices=FILES, type=int)
    parser.add_argument("--out", type=Path)
    args = parser.parse_args()
    if not args.runtime:
        return embed(check=args.check)
    if args.aircraft is None or not args.out:
        parser.error("Export needs --aircraft and --out")
    sys.path.insert(0, str(ROOT))
    from focus.config import load_settings
    from focus.runtime import build_services

    services = build_services(
        load_settings(
            {
                "FOCUS_RUNTIME_DIR": str(args.runtime.resolve(strict=True)),
                "FOCUS_ROLE": "evaluator",
                "FOCUS_MODE": "fixture",
            }
        )
    )
    data = export(services, args.aircraft)
    for cohort in data["cohorts"]:
        _validate(cohort)
    args.out.parent.mkdir(exist_ok=True, parents=True)
    args.out.write_text(json.dumps(data, allow_nan=False, indent=2) + "\n")


if __name__ == "__main__":
    main()
