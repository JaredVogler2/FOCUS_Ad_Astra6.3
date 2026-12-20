# Calibration admission

At clean `82bfd92`, [six invalid copies](before-82bfd92.txt) of a two-day synthetic study passed the standalone calibration reader. Removing every FINAL record, setting a required skip or violation, declaring the shifts or plans invalid and dropping a single team-shift each produced a report. This is a research measurement defect. The registered lab has a separate audit, and the operational grade service does not read this SQLite database. No source or evaluation was changed.

From a clean `focus-app/` with the locked test environment, use only a new temporary directory and copies. This deliberately small control uses the active demonstration policy, three aircraft and zero search moves and repairs. It tests admission and formula preservation. It cannot establish configured planning or scale.

```python
import sqlite3
from contextlib import closing
from pathlib import Path
from shutil import copyfile
from tempfile import TemporaryDirectory
from tests.simulation_fixtures import simulate_pair
from tools.scoring_lab.calibration import simulation_report

with TemporaryDirectory() as folder:
    a, b = simulate_pair(Path(folder))
    print("current", simulation_report(a)["team_shifts"])
    for i, query in enumerate((
        "delete from plan_validation", "update plan_run set required_skips=1",
        "update plan_run set violations=1", "update sim_shift set plan_status='INVALID'",
        "delete from perf_team_shift where rowid=1", "update plan_run set valid=0",
    )):
        path = Path(folder) / f"changed-{i}.db"
        copyfile(a, path)
        with closing(sqlite3.connect(path)) as db:
            assert db.execute(query).rowcount
            db.commit()
        try:
            print(query, "admitted", simulation_report(path)["team_shifts"])
        except ValueError as error:
            print(query, "blocked", error)
```

## Shared admission and recovery checks

[Standalone calibration](../../../tools/scoring_lab/facts.py) and [the registered lab](../../../tools/scoring_lab/audit.py) now reconcile measurements before use. A read transaction keeps the validated SQLite view stable through the final row. Checks cover design identity, fleet and team census, each calendar shift, purpose-specific incumbents, decision and FINAL digests, required check coverage, job and assignment counts, active aircraft and the assignments behind the credited units. The publication digest follows the ordered frozen earning-unit IDs. The earlier draft digest uses phase keys and segments. A development probe comparing the two forms rejected a valid study. Checking the actual frozen membership fixed that error.

The [standalone negative tests](../../../tests/scoring_lab/test_measurements.py) include deleted forecasts, altered finalization, changed assignments, rewritten goals and a concurrent database change. The [invalid-cut tests](../../../tests/integration/test_simulation_rejections.py) use the real simulator with injected rejection at the optimizer boundary. The synthetic shift keeps already frozen promises, records unobserved units as unknown, receives no execution score or recognition and can resume with the last accepted incumbent. A failed forecast has no current criticality or cost. The receipt identifies an invalid study and the CLI exits unsuccessfully. A first negative test expected promises on the second shift, where this fixture actually had an empty goal. The test now covers both the empty second shift and the promised work on the third.

Historical v1 controls remain separate from the [active v2 demonstration](../../../docs/execution/PERFORMANCE_GRADING.md). On the [unaltered control](control-82bfd92.json) the current grading reader matched the original 42 results, including every aggregate, status and sensitivity row. This database has six shifts, 18 scored observations and 24 neutral ones. The synthetic identifiers detect consistency errors. They do not authenticate company evidence.

Run the following at the root of a new clean `focus-app` checkout. The [verification program](verify.py) preserves the two SQLite files and all six copies locally. It requires two equal digests, exact control measurements, six rejections and byte-for-byte immutability after every read.

```sh
PYTHONHASHSEED=2136 python -m pytest -q --tb=short tests/scoring_lab tests/integration/test_fleet_simulation.py tests/integration/test_staggered_simulation.py tests/integration/test_simulation_rejections.py tests/integration/test_sim_api.py
PYTHONHASHSEED=42 python -m evidence.30.floor_admission.verify /path/to/new/private/folder
```

## Clean recheck

Both simulations at clean `6d7d71b` produced the same SQLite SHA-256, `fa00ee08b8dd1a7a078ba0552ced7450a3bc3013c668ea5806feb9e462698da8`. The [recheck](verified-6d7d71b.json) reproduced the control measurements in full, including 18 demonstration scores and 24 neutral observations. All six altered copies now fail admission with `UNVALIDATED_SIMULATION`. No input file changed during calibration. The [CI check](test_admission_report.py) compares the measurements and grading policy hashes against the two clean records. These checks cover admission of this small synthetic design. They do not settle the registered scoring study or the full-density run.
