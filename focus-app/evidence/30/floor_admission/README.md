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
