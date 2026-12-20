"""Synthetic capacity stress. Use the shipped optimizer and preserve every attempted arm."""

import json
import os
import sqlite3
import sys
from collections import Counter
from contextlib import closing
from datetime import date
from hashlib import file_digest, sha256
from pathlib import Path
from time import monotonic_ns
from unittest.mock import patch

from focus.calendar import ShiftPolicy
from focus.codec import canonical_bytes, content_sha256, strict_loads
from focus.data.fullscale_fixture import FleetSpec, build_fleet
from focus.sim.runner import simulate
from focus.simulation.benchmark_receipts import peak_rss_mb, provenance
from focus.validation.plan import REQUIRED_CHECKS, VALIDATOR_VERSION
from tools.scoring_lab.audit import _inventory
from tools.scoring_lab.facts import control_policies
from tools.scoring_lab.history import PlanHistory, require

CASES = {"reference": "demand", "overload": "control"}
SEED = 2601027
CREW_SOURCES = {"shift_roster", "mechanic_certs", "attendance_shift", "person_team_map"}


def design(label):
    return FleetSpec(
        aircraft=50,
        seed=SEED,
        team_count=1,
        baseline_tasks=16,
        rework_tasks=108,
        open_rework_percent=100,
        staffing=CASES[label],
        horizon_days=28,
        late_part_percent=0,
        cs722_profile=True,
    )


def _source(fixture, name):
    digest = sha256()
    n = 0
    for row in fixture.iter_rows(name):
        digest.update(canonical_bytes(row) + b"\n")
        n += 1
    return {"rows": n, "sha256": digest.hexdigest()}


def paired_fixture(spec):
    """Downsize the synthetic feed, preserving certification expiry of every retained person."""
    fixture = build_fleet(spec)
    if spec.staffing == "control":
        reference = build_fleet(design("reference"))
        roster = {r["PERSON_KEY"] for r in fixture.iter_rows("shift_roster")}
        keep = [row for row in reference.iter_rows("mechanic_certs") if row["BEMS_ID"] in roster]
        require(
            [(r["BEMS_ID"], r["CERT_CODE"]) for r in keep]
            == [(r["BEMS_ID"], r["CERT_CODE"]) for r in fixture.iter_rows("mechanic_certs")]
        )
        fixture.datasets["mechanic_certs"]["rows"] = keep
        for source in CREW_SOURCES:
            column = "PERSON_KEY" if source == "shift_roster" else "BEMS_ID"
            require(
                list(fixture.iter_rows(source))
                == [row for row in reference.iter_rows(source) if row[column] in roster]
            )
    return fixture


def inventory(spec):
    fixture = paired_fixture(spec)
    (team,) = spec.teams
    jobs = {
        (r["LINE_NUMBER"], r["SHOP_ORDER_IDENTIFIER"]): r["IS_REWORK"]
        for r in fixture.iter_rows("master_task_list")
        if r["TEAM"] == team and r["SHOP_ORDER_STATUS"] == "AVAILABLE"
    }
    minutes = Counter()
    seen = set()
    for r in fixture.iter_rows("flow_budget"):
        key = r["LINE_NUMBER"], r["JOB_NUMBER"]
        require(key in jobs and key not in seen)
        seen.add(key)
        require(r["TOTAL_MECHANICS"] * r["CRITICAL_FLOW_MINUTES"] == r["TOTAL_LABOR_MINUTES"])
        minutes["rework" if jobs[key] else "baseline"] += r["TOTAL_LABOR_MINUTES"]
    require(seen == jobs.keys() and len(jobs) == 6200 and sum(jobs.values()) == 5400)
    shifts = Counter(r["SHIFT_NUMBER"] for r in fixture.iter_rows("shift_roster") if r["TEAM"] == team)
    require(set(shifts) == {1, 2, 3} and set(shifts.values()) == {fixture.members_per_shift[team]})
    days = sorted({r["CALENDAR_DATE"] for r in fixture.iter_rows("cday_op_plan")})
    require(
        len(days)
        == spec.horizon_days
        == (date.fromisoformat(days[-1]) - date.fromisoformat(days[0])).days + 1
    )
    policy = control_policies().planning
    clock = ShiftPolicy.from_policy(policy)
    # Optimistic ceiling even on weekends, using every person on every day
    # with no protected starts, losses to qualifications or activation limits.
    ceiling = len(days) * sum(
        n * (clock.regular_minutes[s] + clock.maximum_ot_minutes) for s, n in shifts.items()
    )
    return {
        "sources": {name: _source(fixture, name) for name in fixture.datasets},
        "crew": fixture.members_per_shift,
        "day_range": [days[0], days[-1]],
        "all_open": len(jobs),
        "open_rework": sum(jobs.values()),
        "production_spm": minutes,
        "production_upper_bound": ceiling,
        "planning_policy": policy.policy_id,
        "planning_sha": policy.semantic_sha,
    }


def compare(base, stress):
    a, b = base["sources"], stress["sources"]
    require(a.keys() == b.keys())
    changed = {k for k in a if a[k] != b[k]}
    require(changed == CREW_SOURCES)
    require(
        base["planning_sha"] == stress["planning_sha"]
        and base["production_spm"] == stress["production_spm"]
    )
    require(sum(base["production_spm"].values()) < base["production_upper_bound"])
    require(stress["production_spm"]["rework"] > stress["production_upper_bound"])
    return sorted(changed)


def _plans(db, spec, receipt):
    (run,) = db.execute("SELECT * FROM sim_run")
    require(run["run_id"] == receipt["run_id"] and run["status"] == receipt["status"])
    require(json.loads(run["profile"]) == receipt["profile"] and run["synthetic"] == 1)
    policy = control_policies().planning
    history = PlanHistory(db, run, policy, spec)
    shifts = list(db.execute("SELECT * FROM sim_shift ORDER BY rowid"))
    require(len(shifts) == 3 and all(s["plan_status"] == "ACCEPTED" for s in shifts))
    checked, prior = [], {}
    for shift in shifts:
        plans = list(
            db.execute(
                """SELECT r.*,v.repeatable,v.policy_sha,v.snapshot_sha,v.validator_version,v.coverage
              FROM plan_run r JOIN plan_validation v USING(plan_id,validation_id)
              WHERE shift_id=? ORDER BY purpose""",
                (shift["shift_id"],),
            )
        )
        require([p["purpose"] for p in plans] == ["EXECUTABLE", "FORECAST"])
        for plan in plans:
            purpose = plan["purpose"]
            require(
                plan["valid"] == 1
                and plan["violations"] == plan["required_skips"] == 0
                and plan["policy_sha"] == policy.semantic_sha
                and plan["validator_version"] == VALIDATOR_VERSION
                and plan["incumbent_id"] == prior.get(purpose)
                and plan["finalized_at"] == shift["start"]
                and plan["mode"] == ("FULL_SOLVE" if shift["shift_number"] == 1 else "REPAIR")
            )
            prior[purpose] = plan["plan_id"]
            require(
                plan["validation_id"]
                == "SIM-FINAL-"
                + content_sha256(
                    (
                        "FINAL",
                        plan["snapshot_sha"],
                        plan["policy_sha"],
                        plan["validator_version"],
                        plan["decision_digest"],
                        plan["coverage"],
                        (),
                        0,
                        True,
                    )
                )
            )
            coverage = strict_loads(plan["coverage"])
            require(set(coverage) == set(REQUIRED_CHECKS))
            for item in coverage.values():
                require(
                    item["required"] is True
                    and (
                        item["items"] > 0
                        and item["status"] == "CHECKED"
                        or item["items"] == 0
                        and item["status"] == "VACUOUS"
                        and item["reason"].strip()
                    )
                )
            _inventory(db, plan, coverage, spec)
            history.check(db, plan, shift, coverage)
            key = (plan["plan_id"],)
            jobs = dict(
                db.execute(
                    "SELECT disposition,count(*) FROM plan_job WHERE plan_id=? GROUP BY disposition",
                    key,
                )
            )
            reasons = Counter(
                r[0].split(":", 1)[0]
                for r in db.execute(
                    "SELECT reason FROM plan_job WHERE plan_id=? AND disposition='DEFERRED'", key
                )
            )
            protected = dict(
                db.execute(
                    "SELECT outcome,count(*) FROM plan_commitment WHERE plan_id=? GROUP BY outcome", key
                )
            )
            unknown = db.execute(
                "SELECT count(*) FROM plan_aircraft WHERE plan_id=? AND finish IS NULL", key
            ).fetchone()[0]
            require(not unknown or plan["late_cost_cents"] is None)
            if shift["shift_number"] == 1:
                require(sum(jobs.values()) == 6200 and not jobs.get("VERIFIED_COMPLETE"))
            checked.append(
                {
                    **dict(plan),
                    "coverage": coverage,
                    "jobs": jobs,
                    "deferrals": reasons,
                    "commitments": protected,
                    "unknown_finishes": unknown,
                }
            )
    require(receipt["decision_digests"] == [r["decision_digest"] for r in checked])
    return checked


def _save(path, value):
    with path.open("x") as f:
        json.dump(value, f, indent=2, sort_keys=True, allow_nan=False)
        f.write("\n")


def _actual_roster(db, expected):
    for name in sorted(CREW_SOURCES - {"attendance_shift"}):
        digest = sha256()
        n = 0
        for (payload,) in db.execute(f"SELECT payload FROM src_{name} ORDER BY rowid"):
            digest.update(payload + b"\n")
            n += 1
        require(expected[name] == {"rows": n, "sha256": digest.hexdigest()})


def trial(out, label):
    source = provenance()
    require(not source["dirty"])
    spec = design(label)
    root = out / label
    root.mkdir(mode=0o700)
    measured = inventory(spec)
    declaration = {
        "synthetic": True,
        "case": label,
        "hash_seed": os.environ.get("PYTHONHASHSEED"),
        "purpose": "Capacity stress, excluded from speed and scoring comparisons",
        "source": source,
        "input": measured,
    }
    if label == "overload":
        prior = json.loads((out / "reference" / "checked.json").read_bytes())
        require(prior["source"] == source and prior["hash_seed"] == declaration["hash_seed"])
        declaration["changed_sources"] = compare(prior["input"], measured)
    _save(root / "input.json", declaration)
    db_file = root / "fleet.db"
    start = monotonic_ns()
    # Only the synthetic source factory changes. Admission, repair, the
    # search limits, independent validation and floor feedback run as shipped.
    with patch("focus.sim.runner.build_fleet", paired_fixture):
        result = simulate(
            db_file, days=1, fleet=spec, seed=SEED, twin_pair_id="SYNTHETIC-CAPACITY-PAIR"
        )
    elapsed = monotonic_ns() - start
    _save(root / "receipt.json", result)
    require(
        result["status"] in {"COMPLETE", "NONREPEATABLE"}
        and result["invalid_plans"] == 0
        and result["profile"]["max_moves"] is result["profile"]["max_repairs"] is None
        and "budget_seconds" not in result["profile"]
    )
    with closing(sqlite3.connect(db_file.resolve().as_uri() + "?mode=ro", uri=True)) as db:
        db.row_factory = sqlite3.Row
        db.execute("PRAGMA query_only=ON")
        db.execute("PRAGMA trusted_schema=OFF")
        db.execute("BEGIN")
        _actual_roster(db, measured["sources"])
        plans = _plans(db, spec, result)
    with db_file.open("rb") as f:
        database = file_digest(f, "sha256").hexdigest()
    _save(
        root / "checked.json",
        {
            **declaration,
            "elapsed_ms": elapsed // 1_000_000,
            "peak_rss_mib": peak_rss_mb(),
            "database_sha256": database,
            "receipt": result,
            "plans": plans,
        },
    )
    print(
        label,
        result["status"],
        [(p["mode"], p["stop_reason"], p["jobs"].get("DEFERRED", 0)) for p in plans],
        flush=True,
    )


if __name__ == "__main__":
    directory, label = sys.argv[1:]
    trial(Path(directory), label)
