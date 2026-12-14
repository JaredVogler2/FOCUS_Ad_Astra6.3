"""Reconcile measured inputs, samples and digests against the earlier plan exercise."""

from hashlib import sha256
from importlib import import_module
from pathlib import Path
from statistics import median

from focus.codec import strict_loads

HERE = Path(__file__).resolve().parent
trial = import_module("evidence.30.incumbent_decode.compare")


def test_strict_incumbent_archive_covers_matching_plans_and_timing_pairs():
    archive = strict_loads((HERE / "receipt.json").read_bytes())
    previous = strict_loads((HERE.parent / "plan_decode/receipt.json").read_bytes())
    assert archive["driver_sha"] == sha256((HERE / "compare.py").read_bytes()).hexdigest()
    assert archive["synthetic"] and archive["snapshot"] == previous["snapshot"]
    assert archive["fleet"]["all_jobs"] == archive["fleet"]["open_jobs"] == 860
    assert archive["engine"] == "python" and not archive["max_moves"] and not archive["solver_enabled"]
    assert archive["plans"].keys() == {"EXECUTABLE", "FORECAST"}
    proofs, wires = set(), set()
    for purpose, plan in archive["plans"].items():
        other = previous["plans"][purpose]
        for key in ("assignments", "duties", "jobs", "decision_digest"):
            assert plan[key] == other[key]
        plain, framed = plan["samples"]
        assert not plain["framed"] and framed["framed"]
        assert plain["bytes"] > framed["bytes"] > 0
        assert plain["incumbent_bytes"] == framed["incumbent_bytes"] > 0
        assert len(bytes.fromhex(plain["incumbent_sha"])) == 32
        assert plain["incumbent_sha"] == framed["incumbent_sha"]
        for sample in plan["samples"]:
            assert sample["required_skips"] == sample["violations"] == 0
            assert len(bytes.fromhex(sample["wire_sha"])) == 32
            assert sample["validation_id"].startswith("VAL-")
            proofs.add(sample["validation_id"])
            wires.add(sample["wire_sha"])
            for field, repeat in (("incumbent", 3), ("whole_document", 1)):
                result = sample[field]
                assert result["reads_per_sample"] == repeat
                for key in trial.READERS:
                    for clock in ("cpu_ns", "elapsed_ns"):
                        times = result[key][clock]
                        assert len(times) == trial.PAIRS
                        assert all(type(t) is int and t > 0 for t in times)
                        assert result[key]["median_" + clock] == int(median(times))
    assert len(proofs) == len(wires) == 4
