"""Reconcile each reader trial with the same decisions and independent receipts."""

from hashlib import sha256
from importlib import import_module
from pathlib import Path
from statistics import median

import pytest

from focus.codec import strict_loads

HERE = Path(__file__).resolve().parent
trial = import_module("evidence.30.publication_frame.compare")


@pytest.mark.parametrize("filename", ["shared.json", "receipt.json"])
def test_complete_publication_archive(filename):
    current = strict_loads((HERE / filename).read_bytes())
    reference = strict_loads((HERE.parent / "incumbent_decode/receipt.json").read_bytes())
    assert current["driver_sha"] == sha256((HERE / "compare.py").read_bytes()).hexdigest()
    assert current["synthetic"] and current["snapshot"] == reference["snapshot"]
    assert current["fleet"] == reference["fleet"]
    assert current["native_protocol"] == 3 and current["batch"] == 256
    assert current["engine"] == "python" and not current["max_moves"] and not current["solver_enabled"]
    assert current["plans"].keys() == {"EXECUTABLE", "FORECAST"}
    ids = set()
    for purpose, plan in current["plans"].items():
        previous = reference["plans"][purpose]
        for key in ("assignments", "duties", "decision_digest"):
            assert plan[key] == previous[key]
        assert plan["candidate"].startswith("CND-") and len(bytes.fromhex(plan["candidate"][4:])) == 32
        assert plan["logical_bytes"] > plan["wire_bytes"] > plan["candidate_bytes"] > 0
        assert plan["required_skips"] == plan["violations"] == 0
        assert len(bytes.fromhex(plan["wire_sha"])) == 32
        assert plan["validation_ids"].keys() == {"FINAL", "DETACHED", "READBACK"}
        for proof in plan["validation_ids"].values():
            assert proof.startswith("VAL-") and len(bytes.fromhex(proof[4:])) == 32
            ids.add(proof)
        calls = plan["native"]["calls"]
        assert calls["encode"] > 0 and calls["restore"] > 0
        assert calls["python_encode"] == calls["python_restore"] == 0
        for mode in ("python", "native"):
            for part in ("candidate", "publication"):
                result = plan[mode][part]
                for label in trial.ARMS:
                    for key in ("cpu_ns", "elapsed_ns"):
                        times = result[label][key]
                        assert len(times) == trial.PAIRS and all(
                            type(t) is int and t > 0 for t in times
                        )
                        assert result[label]["median_" + key] == int(median(times))
    assert len(ids) == 6


def test_authenticated_parser_comparison():
    parse = strict_loads((HERE / "parse.json").read_bytes())
    full = strict_loads((HERE / "receipt.json").read_bytes())
    assert parse["driver_sha"] == sha256((HERE / "parse.py").read_bytes()).hexdigest()
    assert parse["synthetic"] and parse["snapshot"] == full["snapshot"]
    assert parse["fleet"] == full["fleet"]
    assert parse["plans"].keys() == full["plans"].keys()
    for purpose, plan in parse["plans"].items():
        assert plan["candidate"] == full["plans"][purpose]["candidate"]
        assert len(bytes.fromhex(plan["logical_sha"])) == len(bytes.fromhex(plan["wire_sha"])) == 32
        for label in trial.ARMS:
            for key in ("cpu_ns", "elapsed_ns"):
                sample = plan["samples"][label]
                assert len(sample[key]) == trial.PAIRS
                assert all(type(n) is int and n > 0 for n in sample[key])
                assert sample["median_" + key] == int(median(sample[key]))
