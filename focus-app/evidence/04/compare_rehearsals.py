"""Compare deterministic experiment outputs across runners. Exclude timings and credentials."""

import argparse
import json
from pathlib import Path

from .projections import KEYS


def compare(offline, database):
    if (
        offline["scope"] != "synthetic generation only"
        or database["scope"] != "synthetic SQL projections"
    ):
        raise ValueError("Expected one offline and one SQL rehearsal")
    for key in ("schema", "spec", "snapshot_id"):
        if offline[key] != database[key]:
            raise ValueError(f"Incompatible {key}")
    if database["rows_after_rollback"] != 0:
        raise ValueError("SQL cleanup incomplete")
    for receipt in (offline, database):
        if set(receipt["tables"]) != set(KEYS):
            raise ValueError("Missing or unexpected projection")
    total = 0
    for table in KEYS:
        left, right = (r["tables"][table] for r in (offline, database))
        for key in ("columns", "rows", "digest"):
            if left[key] != right[key]:
                raise ValueError(f"{table} {key} mismatch")
        if left["rows"] < 1 or right["verified_rows"] != left["rows"]:
            raise ValueError(f"{table} incomplete readback")
        total += left["rows"]
    return {"matching_tables": len(KEYS), "matching_projection_rows": total}


if __name__ == "__main__":
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("offline", type=Path)
    parser.add_argument("sql", type=Path)
    args = parser.parse_args()
    print(json.dumps(compare(json.loads(args.offline.read_bytes()), json.loads(args.sql.read_bytes()))))
