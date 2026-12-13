"""A benchmark number without its scope, lineage and measurements fails closed."""

from copy import deepcopy
from pathlib import Path

import pytest

from focus.codec import strict_loads
from focus.simulation import benchmark
from focus.simulation.benchmark_receipts import validate_receipt


def test_every_benchmark_receipt_is_complete(small_measurement):
    doc = small_measurement
    validate_receipt(doc)
    assert doc["hardware"]["packages"] and len(doc["policy_ids"]) == 2
    assert doc["experiment"]["mode"] == "RESEARCH_OVERRIDE"
    assert doc["experiment"]["overrides"] == {"max_moves": 1, "max_repairs": 0}
    for key in (
        "commit",
        "config",
        "hardware",
        "seed",
        "fleet_counts",
        "policy",
        "engine",
        "decision_digest",
        "validity",
        "synthetic",
    ):
        damaged = doc.copy()
        del damaged[key]
        with pytest.raises(ValueError, match="BENCHMARK_INVALID"):
            validate_receipt(damaged)
    for endpoint, value in (
        ("commit", "unknown"),
        ("experiment.revision_sha", "0" * 64),
        ("config.max_moves", True),
        ("validity.valid", False),
        ("validity.violations", 1),
        ("validity.required_skips", 1),
        ("validity.inventory_complete", False),
        ("global_optimality_proven", True),
        ("engine.used", "native"),
        ("purposes.FORECAST.dispositions", 1),
        ("purposes.EXECUTABLE.coverage", {}),
        ("purposes.FORECAST.checks.V3", 0),
        ("purposes.EXECUTABLE.search.search_share", "1.10"),
        ("purposes.EXECUTABLE.search.flags", ["FIRST_PASS_OVER_BUDGET"]),
        ("peak_rss_mb.signer", 0),
        ("hardware.packages_sha", "n/a"),
        ("hardware.packages", {}),
        ("purposes.FORECAST.validation_id", None),
        ("purposes.EXECUTABLE.named_crew", 0),
        ("purposes.EXECUTABLE.virtual_crew", 5),
        ("purposes.FORECAST.deliveries", []),
        ("purposes.EXECUTABLE.objective.unplanned_open_jobs_by_reason.STATUS_ON_HOLD", 0),
        ("suite", "production"),
        ("fleet_counts.all_jobs", 0),
        ("stages_ms.final_validation", None),
    ):
        damaged = deepcopy(doc)
        cur = damaged
        *path, field = endpoint.split(".")
        for name in path:
            cur = cur[name]
        cur[field] = value
        with pytest.raises(ValueError, match="BENCHMARK_INVALID"):
            validate_receipt(damaged)


def test_incomplete_scheduler_measurements_never_count_as_pipeline(small_measurement):
    with pytest.raises(ValueError, match="BENCHMARK_INVALID"):
        validate_receipt({**small_measurement, "suite": "pipeline"})


@pytest.mark.parametrize("failure", ["timeout", "killed"])
def test_isolated_failure_yields_only_failure_receipt(tmp_path, monkeypatch, failure):
    monkeypatch.setenv("FOCUS_ROLE", "app")

    def interrupted(request, tmpdir, runtime_limit, observe):
        observe(124)
        if failure == "timeout":
            raise ValueError("BENCHMARK_TIMEOUT")
        return -9, b""

    monkeypatch.setattr(benchmark, "_child", interrupted)
    response = benchmark.benchmark(
        [
            "--suite",
            "production",
            "--sizes",
            "50",
            "--engine",
            "python",
            "--runtime-limit",
            "1",
            "--out",
            str(tmp_path),
        ]
    )
    assert response["status"] == "invalid" and response["code"] == "BENCHMARK_INVALID"
    [item] = response["reports"]
    filename = Path(item["file"])
    assert filename.name == "python.failure.json" and not (filename.parent / "python.json").exists()
    record = strict_loads(filename.read_bytes())
    assert not record["passed"] and record["synthetic"] and record["commit"] and record["hardware"]
    assert record["reason"] == ("BENCHMARK_TIMEOUT" if failure == "timeout" else "BENCHMARK_SIGNAL_9")
    assert record["peak_rss_mb"]["scheduler"] == 124
    assert record["validity"] is None and record["stages_ms"]["first_pass"] is None
    with pytest.raises(ValueError, match="BENCHMARK_INVALID"):
        validate_receipt(record)


def test_invalid_plan_drops_no_coverage_or_partial_pass(tmp_path, monkeypatch, small_measurement):
    monkeypatch.setenv("FOCUS_ROLE", "app")
    broken = deepcopy(small_measurement)
    broken["purposes"]["FORECAST"]["required_skips"] = 1
    monkeypatch.setattr(benchmark, "_isolated", lambda *args: broken)
    response = benchmark.benchmark(
        ["--suite", "template", "--sizes", "5", "--engine", "python", "--out", str(tmp_path)]
    )
    assert response["status"] == "invalid" and response["code"] == "BENCHMARK_INVALID"
    assert all(not report["passed"] for report in response["reports"])


def test_engine_disagreement_fails_instead_of_overwriting_baseline(
    small_measurement, tmp_path, monkeypatch
):
    monkeypatch.setenv("FOCUS_ROLE", "app")

    def two_plans(args, size):
        doc = deepcopy(small_measurement)
        if args.engine == "native":
            doc["config"]["engine_requested"] = "native"
            doc["engine"] = benchmark.resolve_engine("native")
            for plan in doc["purposes"].values():
                plan["engine"] = doc["engine"]
            doc["purposes"]["FORECAST"]["decision_digest"] = "0" * 64
        return doc

    monkeypatch.setattr(benchmark, "_isolated", two_plans)
    reply = benchmark.benchmark(
        [
            "--suite",
            "template",
            "--sizes",
            "5",
            "--engine",
            "both",
            "--solver",
            "off",
            "--max-moves",
            "1",
            "--max-repairs",
            "0",
            "--out",
            str(tmp_path),
        ]
    )
    assert reply["status"] == "invalid" and reply["reason"] == "PARITY_FAILURE"
    assert (tmp_path / "5/python.json").is_file()
    assert (tmp_path / "5/native.failure.json").is_file()
    assert not (tmp_path / "5/native.json").exists()


def test_reduced_production_diagnostic_replays_but_cannot_pass_as_full_volume(tmp_path, monkeypatch):
    from focus.data import fullscale_fixture as fleet

    def reduced(n, seed):
        return fleet.build_fleet(
            fleet.FleetSpec(
                aircraft=n,
                seed=seed,
                baseline_tasks=48,
                rework_tasks=30,
                horizon_days=30,
            )
        )

    monkeypatch.setattr(fleet, "build_production_fixture", reduced)
    measured = {}
    stages = []

    def checkpoint(**details):
        stages.append(details["stage"])
        for key, info in details.items():
            if isinstance(info, dict):
                measured.setdefault(key, {}).update(info)

    with pytest.raises(ValueError, match="BENCHMARK_INVALID"):
        benchmark.run_size(2, suite="production", max_moves=0, max_repairs=0, progress=checkpoint)
    assert stages[:12] == [
        "fixture_setup",
        "capture",
        "readback",
        "admission",
        "snapshot",
        "projection_rows",
        "complete",
        "store_snapshot",
        "verify",
        "promote",
        "replay",
        "replay_verified",
    ]
    assert all(measured["stages_ms"][k] >= 0 for k in stages[1:9])
    assert measured["fleet_counts"]["open_jobs"] == 114
    assert measured["fleet_counts"]["all_jobs"] == 156
    assert set(measured["purposes"]) == {"EXECUTABLE", "FORECAST"}
    assert all(p["valid"] and p["inventory_complete"] for p in measured["purposes"].values())


@pytest.mark.parametrize("suite", ["template", "production", "pipeline"])
def test_other_roles_never_start_benchmark(suite, tmp_path, monkeypatch):
    from focus.config import ROLES

    def unexpected(*args):
        pytest.fail("A non-app role attempted to start a benchmark")

    monkeypatch.setattr(benchmark, "_measure", unexpected)
    for role in ROLES:
        if role == "app":
            continue
        monkeypatch.setenv("FOCUS_ROLE", role)
        response = benchmark.benchmark(
            ["--suite", suite, "--sizes", "5", "--engine", "python", "--out", str(tmp_path)]
        )
        assert response == {"status": "unavailable", "code": "APP_ROLE_REQUIRED"}
    assert not list(tmp_path.iterdir())


def test_sql_child_has_explicit_environment_and_credentials_only_in_pipe(tmp_path, monkeypatch):
    probe = tmp_path / "benchmark_child_probe.py"
    probe.write_text(
        "import json, os, sys\n"
        "body = json.load(sys.stdin)\n"
        "print(json.dumps([os.environ['FOCUS_ROLE'], os.environ['TMPDIR'],"
        " 'PARENT_LOGIN' in os.environ, body['password'] in os.environ.values(),"
        " body['password'] in sys.argv]))\n",
        encoding="utf-8",
    )
    monkeypatch.setenv("PARENT_LOGIN", "installer-only")
    code, raw = benchmark._child(
        {"password": "synthetic-child-only"},
        tmp_path,
        10,
        lambda _: None,
        module="benchmark_child_probe",
        env={"PYTHONPATH": str(tmp_path), "FOCUS_ROLE": "source"},
    )
    assert code == 0
    assert strict_loads(raw) == ["source", str(tmp_path), False, False, False]
