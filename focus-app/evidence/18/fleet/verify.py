"""Compare two runs of each synthetic case with each other and the stage 17 reference."""

import json
import sys
from pathlib import Path

HERE = Path(__file__).resolve().parent
REFERENCE = HERE.parents[1] / "17" / "fleet"
CHECKS = {
    *(f"V{i}" for i in range(1, 10)),
    "E_INVENTORY",
    "E_LINEAGE",
    "E_CAPABILITY",
    "E_COMMITMENT",
    "E_ECONOMICS",
    "E_CS",
}


def read(folder, stem):
    return json.loads((folder / f"{stem}.json").read_bytes())


def stable(record, *, include_coverage=True):
    """Timing changes affect candidate and receipt IDs. Compare all other recorded fields."""
    result = dict(record)
    for key in ("full", "repair"):
        cut = result[key] = dict(record[key])
        for field in ("candidate", "validation_id", "timings_ms", "first_pass_ms", "search_ms"):
            del cut[field]
        if not include_coverage:
            del cut["coverage"]
        cut["stages"] = [{k: v for k, v in s.items() if k != "ms"} for s in cut["stages"]]
    return result


def verify(record):
    prior = record["prior_assignment_count"]
    assert prior == 1416 == record["full"]["scheduling"]["assignments"]
    for key, expected in (("full", 0), ("repair", prior)):
        cut = record[key]
        assert not (cut["violations"] or cut["required_skips"] or cut["crew_overlaps"])
        assert cut["aircraft_with_assignments"] == 50
        assert sum(cut["scheduling"]["dispositions"].values()) == 800
        assert cut["commitments"]["assignments_considered"] == expected
        assert sum(cut["commitments"]["outcomes"].values()) == expected
        checks = cut["coverage"]
        assert checks.keys() == CHECKS and checks["E_COMMITMENT"]["items"] == expected
        for name, item in checks.items():
            empty = name == "E_COMMITMENT" and not expected
            assert item["required"] and item["status"] == ("VACUOUS" if empty else "CHECKED")
            assert (item["items"] == 0) == empty
    return [record[key]["timings_ms"]["cut_through_final_validation"] for key in ("full", "repair")]


def main(folder):
    for case in ("inspector", "mechanic", "contingency"):
        first = read(folder, case)
        second = read(folder, case + "_repeat")
        timings = verify(first), verify(second)
        assert stable(first) == stable(second), case
        assert stable(first, include_coverage=False) == stable(
            read(REFERENCE, case), include_coverage=False
        ), case
        print(case, "full and repair times in ms", *timings)
    print("All 12 cuts passed. Scheduling decisions match the repeats and stage 17.")


if __name__ == "__main__":
    main(Path(sys.argv[1]) if len(sys.argv) > 1 else HERE)
