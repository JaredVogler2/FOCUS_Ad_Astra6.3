"""Use the fixed synthetic profile only. Every negative probe runs against a separate copy."""

import argparse
import hashlib
import sqlite3
from contextlib import closing
from pathlib import Path
from shutil import copyfile

from focus.codec import canonical_bytes, strict_loads
from focus.simulation.benchmark_receipts import provenance
from tests.simulation_fixtures import simulate_pair
from tools.scoring_lab.calibration import simulation_report

FAILURES = (
    "delete from plan_validation",
    "update plan_run set required_skips=1",
    "update plan_run set violations=1",
    "update sim_shift set plan_status='INVALID'",
    "delete from perf_team_shift where rowid=1",
    "update plan_run set valid=0",
)


def sha(path):
    with path.open("rb") as f:
        return hashlib.file_digest(f, "sha256").hexdigest()


def verify(folder):
    from tools.scoring_lab.report import LABEL, plain

    origin = provenance()
    if origin["dirty"]:
        raise ValueError("CLEAN_SOURCES_REQUIRED")
    folder.mkdir()
    a, b = simulate_pair(folder)
    digests = list(map(sha, (a, b)))
    base = strict_loads(Path(__file__).with_name("control-82bfd92.json").read_bytes())
    result = plain(simulation_report(a))
    if result != plain(simulation_report(b)) or result != {k: base[k] for k in result}:
        raise ValueError("CHANGED_MEASUREMENTS")
    if (
        base.keys() != result.keys() | origin.keys() | {"source", "label"}
        or base["label"] != LABEL
        or base["source"] != "sim"
    ):
        raise ValueError("MISSING_FIELDS")
    blocked = []
    for k, statement in enumerate(FAILURES):
        path = copyfile(a, folder / f"copy-{k}.db")
        with closing(sqlite3.connect(path)) as con:
            count = con.execute(statement).rowcount
            con.commit()
        before = sha(path)
        try:
            simulation_report(path)
        except ValueError as exc:
            if str(exc) != "UNVALIDATED_SIMULATION":
                raise
            blocked.append({"sql": statement, "changed": count, "error": str(exc)})
        else:
            raise ValueError("INCORRECT_ADMISSION")
        if before != sha(path) or count < 1:
            raise ValueError("INCORRECT_TEST")
    if len(set(digests)) != 1 or digests != list(map(sha, (a, b))):
        raise ValueError("SIMULATION_CHANGED")
    return {**origin, "synthetic": True, "database_sha": digests, "blocked": blocked, "data": result}


if __name__ == "__main__":
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("folder", type=Path)
    args = parser.parse_args()
    report = verify(args.folder)
    with (args.folder / "verified.json").open("xb") as out:
        out.write(canonical_bytes(report))
