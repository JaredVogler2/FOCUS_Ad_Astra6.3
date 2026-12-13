"""Measured guard thresholds and first baseline creation."""

from copy import deepcopy
from pathlib import Path
from subprocess import run
from sys import executable

from focus.codec import canonical_bytes, strict_loads
from focus.simulation.benchmark_receipts import compare, write_receipt


def _stage(doc, value):
    doc["stages_ms"]["load"] = value
    doc["purposes"]["EXECUTABLE"]["stages_ms"]["load"] = value


def _digest(doc):
    changed = "0" * 64
    doc["decision_digest"] = changed
    doc["purposes"]["EXECUTABLE"]["decision_digest"] = changed


def test_threshold_and_digest_guard(small_measurement):
    base = deepcopy(small_measurement)
    assert base["search"]["repeatable"]
    _stage(base, 100)
    base["peak_rss_mb"]["scheduler"] = 100
    after = deepcopy(base)
    _stage(after, 125)
    after["peak_rss_mb"]["scheduler"] = 120
    assert compare(base, after)["status"] == "ok"
    _stage(after, 130)
    after["peak_rss_mb"]["scheduler"] = 121
    _digest(after)
    guard = compare(base, after)
    assert guard["code"] == "REGRESSION"
    assert {diff["metric"] for diff in guard["differences"]} == {
        "stages_ms.load",
        "peak_rss_mb.scheduler",
        "decision_digest",
    }
    other = deepcopy(base)
    other["hardware"]["vcpu"] += 1
    assert compare(base, other)["code"] == "HARDWARE_MISMATCH"
    other = deepcopy(base)
    other["seed"] += 1
    assert compare(base, other)["code"] == "CONFIG_MISMATCH"
    other = deepcopy(base)
    other["purposes"]["FORECAST"]["decision_digest"] = "0" * 64
    assert compare(base, other)["differences"][0]["metric"] == "FORECAST.decision_digest"


def test_cli_creates_baseline_once_and_reports_regressed_metric(tmp_path, small_measurement):
    root = Path(__file__).resolve().parents[2]
    cli = [executable, str(root / "tools" / "benchmark.py")]
    source = tmp_path / "5" / "python.json"
    target = tmp_path / "baseline.json"
    write_receipt(small_measurement, source)
    create = [
        *cli,
        "baseline",
        "--from",
        str(source.parent),
        "--out",
        str(target),
        "--reason",
        "Initial synthetic check",
    ]
    assert run(create, check=False, capture_output=True).returncode == 0
    original = target.read_bytes()
    assert strict_loads(original)["baseline_reason"] == "Initial synthetic check"
    assert run(create, check=False, capture_output=True).returncode == 2
    assert target.read_bytes() == original
    changed = deepcopy(small_measurement)
    _digest(changed)
    source.write_bytes(canonical_bytes(changed))
    check = run(
        [*cli, "compare", "--baseline", str(target), "--run", str(source)],
        check=False,
        capture_output=True,
    )
    assert check.returncode == 1
    report = strict_loads(check.stdout)
    assert report["code"] == "REGRESSION" and report["synthetic"]
    assert report["differences"][0]["metric"] == "decision_digest"
