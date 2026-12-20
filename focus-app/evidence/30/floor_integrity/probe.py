"""Test corrupt copies of an existing, synthetic standalone study."""

import argparse
import json
import sqlite3
from contextlib import closing
from hashlib import file_digest
from pathlib import Path
from shutil import copyfile

from focus.simulation.benchmark_receipts import provenance
from tools.scoring_lab.calibration import simulation_report

DAMAGE = {
    "all_execution_missing": "DELETE FROM exec_work",
    "execution_status": "UPDATE exec_work SET status='MISSED' WHERE status='EARNED'",
    "execution_identity": "UPDATE exec_work SET assignment_id='unrelated' WHERE rowid=1",
    "extra_execution": "INSERT INTO exec_work SELECT shift_id,team,phase_id,'other',line,start,end,crew,status,cause,oos,offplan,worked_minutes FROM exec_work WHERE rowid=1",
    "all_reviews_missing": "DELETE FROM perf_claim",
    "unreviewed_relief": "UPDATE perf_claim SET approved=0 WHERE approved=1",
    "unbound_evidence": "UPDATE perf_claim SET evidence_ref='unbound' WHERE approved=1",
    "missing_commitments": "DELETE FROM plan_commitment",
    "unrelated_prior": "UPDATE plan_commitment SET prior_assignment_id='other' WHERE (plan_id,prior_assignment_id)=(SELECT plan_id,prior_assignment_id FROM plan_commitment ORDER BY 1,2 LIMIT 1)",
    "wrong_commitment_day": "UPDATE plan_commitment SET day_offset=day_offset+1",
    "changed_penalty": "UPDATE plan_aircraft SET late_cost_cents='1/1' WHERE rowid=1",
    "changed_finish": "UPDATE plan_aircraft SET finish='2029-01-01T00:00:00Z' WHERE rowid=1",
    "fabricated_total": "UPDATE plan_run SET late_cost_cents='1/1' WHERE rowid=1",
    "missing_reason": "UPDATE plan_job SET reason='' WHERE disposition IN ('BLOCKED','DEFERRED')",
}


def sha(path):
    with path.open("rb") as stream:
        return file_digest(stream, "sha256").hexdigest()


def probe(path, folder):
    source = provenance()
    if source["dirty"]:
        raise ValueError("CLEAN_SOURCES_REQUIRED")
    original = sha(path)
    folder.mkdir(mode=0o700)
    control = simulation_report(path)
    results = []
    for case, sql in DAMAGE.items():
        copy = copyfile(path, folder / (case + ".db"))
        with closing(sqlite3.connect(copy)) as db, db:
            n = db.execute(sql).rowcount
        if not n:
            raise ValueError("UNCHANGED_PROBE", case)
        before = sha(copy)
        try:
            candidate = simulation_report(copy)
        except ValueError as exc:
            result = str(exc)
            if result != "UNVALIDATED_SIMULATION":
                raise
        else:
            result = "ADMITTED_UNCHANGED" if candidate == control else "ADMITTED_CHANGED"
        if before != sha(copy):
            raise ValueError("MODIFIED_INPUT")
        results.append({"case": case, "changed": n, "sha": before, "outcome": result})
    if sha(path) != original:
        raise ValueError("CHANGED_CONTROL")
    return {
        **source,
        "synthetic": True,
        "control_sha": original,
        "team_shifts": control["team_shifts"],
        "results": results,
    }


if __name__ == "__main__":
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("database", type=Path)
    parser.add_argument("out", type=Path)
    args = parser.parse_args()
    print(json.dumps(probe(args.database, args.out), sort_keys=True, indent=2))
