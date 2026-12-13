"""A70. Exercise the process boundary and the real mandatory validation suite."""

from collections import Counter
from hashlib import sha256
from pathlib import Path

import pytest

from focus.cli import _run
from focus.simulation.benchmark_receipts import PURPOSES, read_receipt


def pytest_generate_tests(metafunc):
    raw = metafunc.config.getoption("--benchmark-sizes")
    try:
        sizes = [int(s) for s in raw.split(",")] if raw else []
    except ValueError:
        raise pytest.UsageError("Use comma-separated aircraft counts.") from None
    if not set(sizes) <= {51, 100, 150, 300} or len(set(sizes)) != len(sizes):
        raise pytest.UsageError("Template sizes must be distinct members of 51,100,150,300.")
    metafunc.parametrize("size", sorted({51, *sizes}))


@pytest.mark.benchmark
def test_51_aircraft_complete_and_valid(size, tmp_path, monkeypatch):
    monkeypatch.setenv("FOCUS_ROLE", "app")
    response = _run(
        "benchmark",
        [
            "--suite",
            "template",
            "--engine",
            "python",
            "--solver",
            "off",
            "--sizes",
            str(size),
            "--max-moves",
            "1",
            "--out",
            str(tmp_path),
        ],
    )
    assert response["status"] == "ok" and response["synthetic"], response
    [report] = response["reports"]
    path = Path(report["file"])
    assert path == tmp_path / str(size) / "python.json"
    assert report["sha256"] == sha256(path.read_bytes()).hexdigest()
    assert "Synthetic" in path.with_suffix(".md").read_text()
    run = read_receipt(path)
    assert run["peak_rss_mb"]["scheduler"] > 0 and run["peak_rss_mb"]["stager"] is None
    assert run["elapsed_ms"] > 0 and run["fleet_counts"]["all_jobs"] == 14 * size
    for purpose in PURPOSES:
        plan = run["purposes"][purpose]
        assert plan["valid"] and plan["violations"] == plan["required_skips"] == 0
        assert plan["inventory_complete"] and plan["dispositions"] == 14 * size
        assert all(plan["checks"][f"V{i}"] > 0 for i in range(1, 10))
        reasons = plan["objective"]["unplanned_open_jobs_by_reason"]
        assert reasons["STATUS_ON_HOLD"] == reasons["STANDARD_MISSING"] == 14
        assert Counter(r["line"] for r in plan["deliveries"]) == dict.fromkeys(
            range(1301, 1301 + size), 1
        )
        assert (plan["virtual_crew"] > 0) == (purpose == "FORECAST")
        assert plan["stages_ms"]["schedule"] > 0 and plan["stages_ms"]["final_validation"] > 0
        assert plan["stages_ms"]["stage_readback"] is None
        assert plan["solver"]["status"] == "DISABLED"
