"""Compare two synthetic, reduced-inventory histories without exporting any work or identity rows."""

import json
import re
import sqlite3
import sys
from collections import Counter
from contextlib import closing
from fractions import Fraction as F
from hashlib import file_digest, sha256
from pathlib import Path

from focus.codec import canonical_bytes
from focus.performance.score import NEUTRAL, formula, oos_rate
from focus.simulation.benchmark_receipts import provenance
from tools.scoring_lab.calibration import simulation_report
from tools.scoring_lab.facts import read_sim, simulation_policy

PURPOSES = ("EXECUTABLE", "FORECAST")


def require(ok):
    if not ok:
        raise ValueError("FLOOR_REPLAY_MISMATCH")


def sha(path):
    with path.open("rb") as file:
        return file_digest(file, "sha256").hexdigest()


def _tables(db):
    tables = {}
    for (name,) in db.execute("SELECT name FROM sqlite_schema WHERE type='table' ORDER BY name"):
        require(re.fullmatch(r"(?:sim|plan|method|perf|exec|src)_[a-z0-9_]+", name))
        schema = list(db.execute(f'PRAGMA table_info("{name}")'))
        keys = [r[0] + 1 for r in sorted(schema, key=lambda r: r[5]) if r[5]]
        ordering = ",".join(map(str, keys)) or "rowid"
        digest = sha256(canonical_bytes([tuple(r) for r in schema]))
        total = 0
        for row in db.execute(f'SELECT * FROM "{name}" ORDER BY {ordering}'):
            digest.update(
                json.dumps(
                    tuple(row),
                    default=lambda b: {"blob": b.hex()},
                    separators=(",", ":"),
                    allow_nan=False,
                ).encode()
                + b"\n"
            )
            total += 1
        tables[name] = {"rows": total, "sha256": digest.hexdigest()}
    return tables


def _scores(path, policy):
    """Independently sum the measured components. Only the canonical formula gives a score."""
    results = Counter()
    for row in read_sim(path, calibration=True):
        b = sum((u.spm for u in row.units), F())
        e = sum((u.spm for u in row.units if u.relieved), F())
        cp = sum((u.spm for u in row.units if u.status == "EARNED"), F())
        o = oos_rate(policy) * sum(u.spm for u in row.units if u.oos_charged)
        u = sum((extra.spm for extra in row.offplan), F())
        uc = sum((extra.spm for extra in row.offplan if extra.oos_by_choice is False), F())
        require(row.stored == {"B0": b, "B": b, "E": e, "D": b - e, "Cp": cp, "U": u, "Uc": uc, "O": o})
        expected = formula(b, e, cp, uc, o, policy)
        require(
            (row.stored_status, row.stored_score)
            == (("neutral", None) if expected is NEUTRAL else ("demonstration", expected.score))
        )
        results[row.stored_status] += 1
    return results


def _history(db, receipt):
    shifts = list(db.execute("SELECT * FROM sim_shift ORDER BY start"))
    require(len(shifts) == 42)
    results = []
    prior, digests = {}, []
    baseline = rework = 0
    for shift, observation in zip(shifts, receipt["release_window"], strict=True):
        baseline += observation["released_baseline"]
        rework += observation["released_rework"] + observation["new_floor_rework"]
        require(
            shift["shift_id"] == observation["shift_id"]
            and shift["production_day"] == observation["local_cut_date"]
            and baseline == observation["source_baseline"]
            and rework == observation["source_rework"]
            and baseline + rework == observation["source_jobs"]
        )
        plans = list(
            db.execute(
                """SELECT p.*,v.repeatable,v.coverage,v.policy_sha FROM plan_run p
                 JOIN plan_validation v USING(plan_id,validation_id) WHERE shift_id=? ORDER BY purpose""",
                (shift["shift_id"],),
            )
        )
        require([p["purpose"] for p in plans] == list(PURPOSES))
        row = {
            "shift": shift["shift_id"],
            "source_upserts": shift["source_upserts"],
            "source_removals": shift["source_removals"],
        }
        for p in plans:
            purpose = p["purpose"]
            require(
                p["valid"] == p["repeatable"] == 1
                and p["required_skips"] == p["violations"] == 0
                and p["incumbent_id"] == prior.get(purpose)
                and p["policy_sha"] == receipt["planning_policy_sha"]
                and p["mode"] == ("FULL_SOLVE" if shift["shift_number"] == 1 else "REPAIR")
                and p["stop_reason"] == ("MOVE_LIMIT" if shift["shift_number"] == 1 else "REPAIR")
            )
            prior[purpose] = p["plan_id"]
            digests.append(p["decision_digest"])
            key = (p["plan_id"],)
            dispositions = Counter(
                dict(
                    db.execute(
                        "SELECT disposition,count(*) FROM plan_job WHERE plan_id=? GROUP BY disposition",
                        key,
                    )
                )
            )
            deliveries = list(db.execute("SELECT * FROM plan_aircraft WHERE plan_id=?", key))
            require(
                dispositions.total() == observation["census_jobs"]
                and dispositions.total() - dispositions["VERIFIED_COMPLETE"]
                == observation["source_open"]
                and len(deliveries) == observation["active_aircraft"]
                and (purpose == "FORECAST" or not dispositions["CONDITIONAL"])
            )
            known = [d for d in deliveries if d["late_cost_cents"] is not None]
            unknown = len(deliveries) - len(known)
            require(
                (p["late_cost_cents"] is None)
                == (p["controllable_late_cost_cents"] is None)
                == bool(unknown)
            )
            row[purpose] = {
                "mode": p["mode"],
                "assignments": p["assignments"],
                "dispositions": dispositions,
                "priced": len(known),
                "unknown": unknown,
                "late": sum((d["late_minutes"] or 0) > 0 for d in known),
                "priced_penalty_cents": str(sum((F(d["late_cost_cents"]) for d in known), F())),
                "fleet_penalty_cents": p["late_cost_cents"],
                "commitments": dict(
                    db.execute(
                        "SELECT outcome,count(*) FROM plan_commitment WHERE plan_id=? GROUP BY outcome",
                        key,
                    )
                ),
            }
        results.append(row)
    require(digests == receipt["decision_digests"])
    return results


def verify(root):
    path = root / "fleet.db"
    receipt = json.loads((root / "receipt.json").read_bytes())
    calibration = json.loads((root / "summary.log").read_bytes())
    original = sha(path)
    require(
        receipt["synthetic"] is calibration["synthetic"] is True
        and not calibration["dirty"]
        and receipt["status"] == "COMPLETE"
        and receipt["repeatable"] is True
        and receipt["invalid_plans"] == 0
        and receipt["profile"]["max_moves"] == receipt["profile"]["max_repairs"] == 0
        and receipt["days"] == 14
        and receipt["aircraft"] == 50
        and receipt["shifts"] == 42
        and receipt["shift_times"] == "SIMULATED"
        and receipt["profile"]["fleet"]["cs722_profile"] is True
        and receipt["policy_sha"] == calibration["grading_policy_sha"]
        and not any(Path(str(path) + s).exists() for s in ("-wal", "-journal"))
    )
    with closing(sqlite3.connect(path.resolve().as_uri() + "?mode=ro", uri=True)) as db:
        db.row_factory = sqlite3.Row
        db.execute("PRAGMA trusted_schema=OFF")
        db.execute("PRAGMA query_only=ON")
        db.execute("BEGIN")
        require(db.execute("PRAGMA integrity_check").fetchone()[0] == "ok")
        (run,) = db.execute("SELECT * FROM sim_run")
        require(run["run_id"] == receipt["run_id"] and json.loads(run["profile"]) == receipt["profile"])
        shifts = _history(db, receipt)
        tables = _tables(db)
        events = {
            "outcomes": dict(db.execute("SELECT status,count(*) FROM exec_work GROUP BY status")),
            "supply": dict(db.execute("SELECT kind,count(*) FROM exec_supply GROUP BY kind")),
            "defects": dict(db.execute("SELECT kind,count(*) FROM exec_defect GROUP BY kind")),
            "approved": dict(
                db.execute("SELECT cause,count(*) FROM perf_claim WHERE approved=1 GROUP BY cause")
            ),
            "distinct_jobs": db.execute("SELECT count(DISTINCT job) FROM plan_job").fetchone()[0],
            "offplan": db.execute("SELECT count(*) FROM exec_work WHERE offplan=1").fetchone()[0],
        }
    grades = _scores(path, simulation_policy(run["policy_sha"]))
    computed = json.loads(canonical_bytes(simulation_report(path)))
    require(
        original == sha(path)
        and all(calibration[k] == v for k, v in computed.items())
        and grades == calibration["status"]
        and grades.total() == calibration["team_shifts"] == tables["perf_team_shift"]["rows"]
    )
    return {
        "database_sha256": original,
        "receipt": receipt,
        "calibration": calibration,
        "tables": tables,
        "events": events,
        "shifts": shifts,
    }


def replay(first, second):
    a, b = verify(first), verify(second)
    identifiers = [item.pop("database_sha256") for item in (a, b)]
    require(a == b)
    return {
        "synthetic": True,
        "hash_seeds": [1, 2136],
        "database_sha256": identifiers,
        "verifier": provenance(),
        **a,
    }


if __name__ == "__main__":
    first, second = map(Path, sys.argv[1:])
    print(json.dumps(replay(first, second), indent=2, sort_keys=True))
