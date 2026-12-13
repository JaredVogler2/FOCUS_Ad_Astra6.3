"""A source arrival and a station start are independent events."""

from copy import deepcopy

import pytest

from focus.codec import canonical_bytes, strict_loads
from focus.data.scale_fixture import CUTOFF
from focus.simulation import benchmark, release_window
from focus.simulation.benchmark_receipts import validate_receipt


def test_upper_inventory_is_separate_from_loaded_and_visible():
    report = release_window.expected(50)
    assert report["visible_baseline"] == 189_000
    assert report["visible_rework"] == 25_697
    assert report["station_loaded"] == 72_947
    assert report["awaiting_station_load"] == 141_750
    assert report["visible_jobs"] == report["station_loaded"] + report["awaiting_station_load"]
    assert (
        report["visible_jobs"] + report["unreleased_baseline"] + report["unwritten_rework"] == 375_000
    )
    assert report["lines"][-1]["stations"][0] == [700, "2026-11-25", 1125, 0]
    assert report["lines"][-1]["stations"][1][2:] == [0, 0]
    assert report["lines"][0]["stations"][-1] == [9903, "2026-10-26", 1125, 188]


def test_release_coverage_cannot_pass_for_different_cuts_or_stress_volume():
    doc = {
        "fleet": "staggered_1",
        "cutoff": CUTOFF,
        "fleet_counts": {"aircraft": 1, "all_jobs": 4688, "open_jobs": 4688},
        "release_window": release_window.expected(1),
        "purposes": {"EXECUTABLE": {"deliveries": [{"line": 1201}]}},
    }
    release_window.validate_window(strict_loads(canonical_bytes(doc)))
    for key, value in (
        ("cutoff", "2026-10-27T09:40:00Z"),
        ("fleet", "production_1"),
        ("fleet_counts", {"aircraft": 1, "all_jobs": 7500, "open_jobs": 5400}),
        ("release_window", dict(doc["release_window"], visible_jobs=7500)),
        ("purposes", {"EXECUTABLE": {"deliveries": [{"line": 1202}]}}),
    ):
        with pytest.raises(ValueError, match="BENCHMARK_INVALID"):
            release_window.validate_window(doc | {key: value})


def test_staggered_cannot_be_used_as_a_label_for_template_or_stress(small_measurement):
    doc = deepcopy(small_measurement)
    doc["release_window"] = release_window.expected(5)
    for suite in ("staggered", "production", "template"):
        with pytest.raises(ValueError, match="BENCHMARK_INVALID"):
            validate_receipt(doc | {"suite": suite})


def test_smaller_inventory_cannot_pass_source_reconciliation(monkeypatch, tmp_path):
    from focus.data import fullscale_fixture as fleet

    def reduced(n, seed):
        return fleet.build_fleet(
            fleet.FleetSpec(
                aircraft=n,
                seed=seed,
                baseline_tasks=32,
                rework_tasks=16,
                release_lead_days=30,
            )
        )

    monkeypatch.setattr(fleet, "build_staggered_fixture", reduced)
    with pytest.raises(ValueError, match="PRODUCTION_REPLAY_MISMATCH"):
        benchmark.load_production_cut(tmp_path, 2, 2601027, timings={}, staggered=True)


def test_pipeline_staggered_requires_separate_explicit_request(tmp_path, monkeypatch):
    from types import SimpleNamespace

    from focus.simulation import benchmark_pipeline

    observed = []

    def launch(argv, **kwargs):
        observed.append(strict_loads(kwargs["input"])["workload"])
        return SimpleNamespace(returncode=-9, stdout=b"")

    monkeypatch.setattr(benchmark_pipeline, "subprocess", SimpleNamespace(run=launch))
    monkeypatch.setenv("FOCUS_ROLE", "app")
    args = ["--suite", "pipeline", "--sizes", "5", "--out", str(tmp_path)]
    for profile in ([], ["--workload", "staggered"]):
        response = benchmark.benchmark(args + profile)
        assert response["reason"] == "BENCHMARK_SIGNAL_9"
    assert observed == ["production", "staggered"]
    receipt = strict_loads((tmp_path / "5/python.failure.json").read_bytes())
    assert receipt["workload"] == "staggered"


def test_staggered_sql_only_accepts_verified_source_and_matching_cut():
    from focus.data.fullscale_fixture import build_staggered_fixture

    fixture = build_staggered_fixture(1)
    release = release_window.verify_source(fixture)
    with pytest.raises(ValueError, match="RELEASE_CENSUS_MISMATCH"):
        release_window.verify_source(build_staggered_fixture(1, lead_days=0))
    doc = {
        "suite": "pipeline",
        "fleet": "staggered_1",
        "fleet_counts": {"aircraft": 1, "all_jobs": 4688, "open_jobs": 4688},
        "release_window": release,
        "samples": [{"window": {"data_cut_utc": CUTOFF}} for _ in range(3)],
    }
    release_window.validate_window(doc)
    doc["samples"][1]["window"]["data_cut_utc"] = "2026-10-27T09:40:00Z"
    with pytest.raises(ValueError, match="BENCHMARK_INVALID"):
        release_window.validate_window(doc)


def test_archived_production_pipeline_engine_fingerprint():
    from pathlib import Path

    from focus.simulation.benchmark_receipts import compare, read_receipt

    path = Path(__file__).resolve().parents[2] / "evidence/30/pipeline-1/1/python.json"
    archive = read_receipt(path)
    assert compare(archive, archive)["status"] == "ok"
    with pytest.raises(ValueError, match="BENCHMARK_INVALID"):
        validate_receipt(archive | {"fleet": "staggered_1"})
    with pytest.raises(ValueError, match="BENCHMARK_INVALID"):
        validate_receipt(
            archive | {"fleet": "staggered_1", "release_window": release_window.expected(1)}
        )


@pytest.mark.parametrize("suite", ["production", "template", "staggered"])
def test_workload_can_only_select_a_pipeline_source(suite, tmp_path):
    args = ["--suite", suite, "--sizes", "5", "--out", str(tmp_path)]
    with pytest.raises(benchmark.InvalidArguments):
        benchmark._args(args + ["--workload", "staggered"])


def test_staggered_release_report_distinguishes_loaded_from_visible():
    from pathlib import Path

    from focus.simulation.benchmark_receipts import _report, read_receipt

    path = Path(__file__).resolve().parents[2] / "evidence/30/staggered/1/python.json"
    archived = read_receipt(path)
    report = _report(archived)
    assert "4,688 jobs were known" in report
    assert "1,313 had reached" in report and "3,375 awaited load" in report
    for field in ("station_loaded", "awaiting_station_load", "visible_rework"):
        changed = deepcopy(archived)
        changed["release_window"][field] += 1
        with pytest.raises(ValueError, match="BENCHMARK_INVALID"):
            validate_receipt(changed)


def test_published_staggered_pipeline_identifies_its_workload_and_both_plans():
    from pathlib import Path

    from focus.simulation.benchmark_receipts import compare, read_receipt

    archive = Path(__file__).resolve().parents[2] / "evidence/30"
    published = read_receipt(archive / "staggered/pipeline/1/python.json")
    fixture = read_receipt(archive / "staggered/1/python.json")
    stress = read_receipt(archive / "pipeline-1/1/python.json")
    assert published["release_window"] == fixture["release_window"]
    assert compare(published, published)["status"] == "ok"
    assert compare(published, stress)["code"] == "CONFIG_MISMATCH"
    for sample in published["samples"]:
        for purpose, plan in fixture["purposes"].items():
            result = sample["receipts"]["schedule_" + purpose.lower()]
            assert result["decision_digest"] == plan["decision_digest"]
            assert result["dispositions"] == plan["disposition_counts"]
    for variant in ("production_1", "staggered_2", "other"):
        with pytest.raises(ValueError, match="BENCHMARK_INVALID"):
            validate_receipt(published | {"fleet": variant})
    changed = deepcopy(published)
    changed["release_window"]["lines"][0]["stations"][0][1] = "2026-10-27"
    with pytest.raises(ValueError, match="BENCHMARK_INVALID"):
        validate_receipt(changed)
