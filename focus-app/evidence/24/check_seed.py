"""Verify weekly canonical reads on a constrained Gridiron SQL principal.

Run from the app directory with an active venv. Keep lines starting with
S24SEED for the reproducible aggregate evidence. No identity values are emitted.

bash evidence/24/seed.sh --week-1 evidence.24.check_seed \
    --week-5 evidence.24.check_seed --before-correction evidence.24.check_seed \
    -- python -m evidence.24.check_seed
"""

import json
import os
from collections import Counter
from datetime import UTC, datetime
from hashlib import sha256
from uuid import uuid4

from focus.codec import strict_loads
from focus.data.gridiron_inputs import FixtureInputs, SqlInputs
from focus.data.sql import SqlConnectionFactory, SqlError
from focus.data.sql_store import SqlStore
from tools.build_gridiron_demo import FIXTURE
from tools.gridiron_seed import _Bound, disposable_settings


def compare_views(sql, scope, stage):
    folder = FIXTURE / "demo_history"
    league = strict_loads((FIXTURE / "demo_league.json").read_bytes())
    corrected = stage == "corrected"
    through = {"1": 1, "5": 5, "original": 12, "corrected": 12}[stage]
    fixture = FixtureInputs.from_directory(scope, folder, corrected=corrected, inject_mismatch=False)
    totals = Counter()

    def equal(name, a, b):
        if a != b:
            raise ValueError("SEED_MISMATCH_" + name)
        totals[name] += len(a) if isinstance(a, tuple) else int(a is not None)

    def team_authority(reader):
        return tuple(sorted(reader.team_authority(scope, through), key=lambda r: r.person_id))

    def crew(reader, evals):
        return tuple(
            sorted(reader.crew_rows(scope, evals), key=lambda r: (r.assignment_id, r.person_id))
        )

    equal("team_authority", team_authority(sql), team_authority(fixture))
    if through == 12:
        equal("coverage", sql.defect_feed_coverage(scope), fixture.defect_feed_coverage(scope))
        equal("watermark", sql.evaluate_watermark(scope), fixture.evaluate_watermark(scope))
        interval = (datetime(2026, 1, 1, tzinfo=UTC), datetime(2027, 1, 1, tzinfo=UTC))
        equal("defects", sql.defect_origins(scope, *interval), fixture.defect_origins(scope, *interval))
    else:
        equal("coverage", sql.defect_feed_coverage(scope), None)
        equal("watermark", sql.evaluate_watermark(scope), None)
    teams = tuple(f["focus_team"] for f in league["franchises"])
    revisions = Counter()
    for week in range(33, 33 + through):
        label = f"2026-W{week}"
        shifts = sql.team_shifts(scope, teams, label)
        equal("team_shifts", shifts, fixture.team_shifts(scope, teams, label))
        revisions.update(s.revision for s in shifts)
        evals = tuple(s.evaluation_id for s in shifts)
        ids = tuple(s.goal_id for s in shifts if s.goal_id)
        equal("jobs", sql.job_outcomes(scope, evals), fixture.job_outcomes(scope, evals))
        equal("goals", sql.goals_of_record(scope, evals), fixture.goals_of_record(scope, evals))
        equal("units", sql.goal_units(scope, ids), fixture.goal_units(scope, ids))
        equal("crew", crew(sql, evals), crew(fixture, evals))
    if revisions[2] != int(corrected):
        raise ValueError("SEED_REVISION_MISMATCH")
    return {
        "stage": stage,
        "through_week": through,
        "current_revisions": revisions,
        "equal_rows": totals,
        "manifest_sha256": sha256((folder / "manifest.json").read_bytes()).hexdigest(),
        "reader_role": "focus_gridiron_worker",
        "steel_negative_control": False,
        "source": "disposable SQL Server 2022 and synthetic demo history",
    }


def main():
    stage = os.environ["FOCUS_GRIDIRON_SEED_STAGE"]
    cfg = disposable_settings()
    store = SqlStore(SqlConnectionFactory(cfg))
    with store.transaction() as cur:
        cur.execute("SELECT DB_NAME(), USER_NAME(), ORIGINAL_LOGIN()")
        if cur.fetchone() != ("FOCUS_VERIFY", "dbo", "sa"):
            raise SqlError("DISPOSABLE_REPLICA_REQUIRED")
        user = "seed_check_" + uuid4().hex
        cur.execute(
            f"CREATE USER [{user}] WITHOUT LOGIN; ALTER ROLE focus_gridiron_worker ADD MEMBER [{user}]"
        )
        cur.execute(f"EXECUTE AS USER = '{user}'")
        cur.execute(
            "SELECT IS_ROLEMEMBER('focus_gridiron_worker'),IS_MEMBER('db_owner'),HAS_PERMS_BY_NAME('focus.TeamShiftPerformance','OBJECT','SELECT')"
        )
        row = cur.fetchone()
        if row[:2] != (1, 0) or row[2]:
            raise SqlError("GRIDIRON_ROLE_REQUIRED")
        output = compare_views(SqlInputs(cfg.scope_key, _Bound(store, cur)), cfg.scope_key, stage)
        cur.execute("REVERT")
        cur.execute(f"DROP USER [{user}]")
    print("S24SEED", json.dumps(output, sort_keys=True))


if __name__ == "__main__":
    main()
