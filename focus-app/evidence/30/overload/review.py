"""Re-read each capacity history without allowing writes. Return counts and reason codes only."""

import json
import sqlite3
import sys
from collections import Counter
from contextlib import closing
from hashlib import file_digest
from pathlib import Path

from focus.codec import content_sha256
from tools.scoring_lab.history import require

from .study import CASES, _plans, compare, design


def check_arm(folder, label):
    path = folder / label / "fleet.db"
    doc = json.loads((path.parent / "checked.json").read_bytes())
    with path.open("rb") as f:
        require(doc["database_sha256"] == file_digest(f, "sha256").hexdigest())
    with closing(sqlite3.connect(path.resolve().as_uri() + "?mode=ro", uri=True)) as db:
        db.row_factory = sqlite3.Row
        db.execute("PRAGMA query_only=ON")
        db.execute("PRAGMA trusted_schema=OFF")
        db.execute("BEGIN")
        require(db.execute("PRAGMA integrity_check").fetchone()[0] == "ok")
        require(doc["plans"] == _plans(db, design(label), doc["receipt"]))
        require(
            not db.execute(
                "SELECT 1 FROM plan_aircraft WHERE finish IS NOT NULL OR late_minutes IS NOT NULL OR late_cost_cents IS NOT NULL OR reason IS NOT 'COMPLETION_UNKNOWN'"
            ).fetchone()
        )
        work = Counter()
        for row in db.execute("""
          SELECT e.shift_id,e.status,e.offplan,a.phase_id=e.phase_id AS matched
          FROM exec_work e LEFT JOIN plan_run p ON p.shift_id=e.shift_id AND p.purpose='EXECUTABLE'
          LEFT JOIN plan_assignment a ON a.plan_id=p.plan_id AND a.assignment_id=e.assignment_id
        """):
            require(
                row["offplan"] == 0 and row["matched"] == 1 and row["status"] in ("EARNED", "MISSED")
            )
            work[row["status"]] += 1
        require(work.total() == db.execute("SELECT count(*) FROM exec_work").fetchone()[0] > 0)
        overrides = Counter()
        for row in db.execute("""
          SELECT c.outcome,c.reason,c.assignment_id,a.assignment_id AS prior
          FROM plan_commitment c JOIN plan_run p USING(plan_id)
          LEFT JOIN plan_assignment a ON a.plan_id=p.incumbent_id AND a.assignment_id=c.prior_assignment_id
        """):
            require(row["prior"])
            if row["outcome"] == "UNSAFE":
                require(row["assignment_id"] is None)
                reason = row["reason"].partition(": PHS-")[0]
                require(
                    reason in {"FLOOR_AFTER_COMMITTED_START", "SAFETY_OVERRIDE: PREDECESSOR_UNPLACED"}
                )
                overrides[reason] += 1
        require(overrides.total() == sum(p["commitments"].get("UNSAFE", 0) for p in doc["plans"]))
        cuts = []
        prior = set()
        for plan, forecast in zip(doc["plans"][::2], doc["plans"][1::2], strict=True):
            blocked, jobs = Counter(), set()
            for p in (plan, forecast):
                current = set()
                for job, disp, reason in db.execute(
                    "SELECT job,disposition,reason FROM plan_job WHERE plan_id=?", (p["plan_id"],)
                ):
                    require(job not in current)
                    current.add(job)
                    if disp == "BLOCKED":
                        blocked[p["purpose"] + "/" + reason.partition(":")[0]] += 1
                require((not jobs or current == jobs) and prior <= current)
                jobs = current
            cuts.append(
                {
                    "id": plan["shift_id"],
                    "jobs_sha": content_sha256(sorted(jobs)),
                    "census": len(jobs),
                    "added": len(jobs - prior),
                    "blocked": blocked,
                }
            )
            prior = jobs
    with path.open("rb") as f:
        require(doc["database_sha256"] == file_digest(f, "sha256").hexdigest())
    return {
        "database_sha256": doc["database_sha256"],
        "cuts": cuts,
        "execution": work,
        "unsafe": overrides,
    }


def review(root):
    inputs = [json.loads((root / label / "checked.json").read_bytes())["input"] for label in CASES]
    compare(*inputs)
    result = {label: check_arm(root, label) for label in CASES}
    require(result["reference"]["cuts"][0] == result["overload"]["cuts"][0])
    return {"synthetic": True, "arms": result}


if __name__ == "__main__":
    print(json.dumps(review(Path(sys.argv[1])), sort_keys=True, indent=2))
