"""Replay summary checks on the strict candidate decode benchmark."""

from hashlib import sha256
from importlib import import_module
from pathlib import Path
from statistics import median

from focus.codec import strict_loads

HERE = Path(__file__).resolve().parent
trial = import_module("evidence.30.plan_decode.compare")


def test_plan_decode_samples_cover_both_representations_and_purposes():
    doc = strict_loads((HERE / "receipt.json").read_bytes())
    assert doc["driver_sha"] == sha256((HERE / "compare.py").read_bytes()).hexdigest()
    assert doc["synthetic"] and doc["base"] == trial.BASE
    assert doc["previous_sha"] == trial.CONTROL != doc["current_sha"]
    counts = {"EXECUTABLE": (693, 1057), "FORECAST": (1164, 1734)}
    assert doc["plans"].keys() == counts.keys()
    seen = set()
    for purpose, plan in doc["plans"].items():
        assert plan["jobs"] == 860 and (plan["assignments"], plan["duties"]) == counts[purpose]
        assert len(bytes.fromhex(plan["decision_digest"])) == 32
        plain, framed = plan["samples"]
        assert not plain["framed"] and framed["framed"] and 0 < framed["size"] < plain["size"]
        for row in (plain, framed):
            assert len(bytes.fromhex(row["sha"])) == 32
            seen.add(row["sha"])
            for reader in ("previous", "current"):
                for clock in ("cpu_ns", "wall_ns"):
                    times = row[reader][clock]
                    assert len(times) == 6 and all(type(t) is int and t > 0 for t in times)
                    assert int(median(times)) == row[reader]["median_" + clock]
    assert len(seen) == 4
