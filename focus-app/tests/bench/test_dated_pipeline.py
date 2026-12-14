"""Dated eTRAC SQL scenario, with the persistence boundary replaced for offline checks."""

from contextlib import nullcontext
from copy import deepcopy
from pathlib import Path

import pytest

from focus.commands import InvalidArguments
from focus.config import load_settings
from focus.data.fullscale_fixture import build_staggered_fixture
from focus.data.registry import REGISTRY
from focus.data.scale_fixture import CUTOFF, SEED
from focus.policy import load_policy_set
from focus.simulation import benchmark, benchmark_pipeline, release_window
from focus.simulation.benchmark_receipts import read_receipt, validate_receipt
from tools import benchmark_replica, benchmark_sql, load_source_replica

_ARCHIVE = Path(__file__).resolve().parents[2] / "evidence/30/staggered/pipeline/1/python.json"


@pytest.fixture(scope="module")
def archive():
    return read_receipt(_ARCHIVE)


@pytest.mark.parametrize(
    ("workload", "size", "jobs", "seed"),
    [("dated", 1, 4688, 101), ("dated-demo", 50, 3040, SEED), ("dated-722-demo", 50, 2897, SEED)],
)
def test_dated_replica_selected_once_for_all_three_isolated_samples(
    tmp_path, monkeypatch, workload, size, jobs, seed
):
    scopes, calls = [], []
    policies = load_policy_set(load_settings({}))
    replica = benchmark_replica

    def load(target, scenario, *, fixture):
        assert fixture.spec.etrac_dates == "complete" and fixture.spec.seed == seed
        _, rows = load_source_replica._source(fixture, None, REGISTRY["etracs_active"])
        dates = [row["ETRAC_ECD"] for row in rows]
        assert dates and all(dates)
        if workload.endswith("-demo"):
            assert (
                len(dates) == (405 if workload == "dated-722-demo" else 485)
                and fixture.spec.horizon_days == 90
            )
            assert fixture.spec.baseline_tasks == 64 and fixture.spec.rework_tasks == 40
        calls.append(fixture.size)
        return {"master_task_list": jobs, "econ_aircraft_mapping": size, "etracs_active": len(dates)}

    def cycle(current, rules, stores, cut, empty, *, runtime_limit, progress, options):
        assert progress.state["replica_released_jobs"] == jobs
        scopes.append(current.scope_key)
        return {
            "total_ms": 10,
            "peak_rss_mb": {},
            "window": {},
            "engineering": {},
            "decision_digest": "a" * 64,
        }

    monkeypatch.setattr(replica, "_target", lambda: None)
    monkeypatch.setattr(replica, "load", load)
    monkeypatch.setattr(replica, "SqlConnectionFactory", lambda _: None)
    monkeypatch.setattr(replica, "SqlStore", lambda _: None)
    monkeypatch.setattr(replica, "_rates", lambda *_: None)
    monkeypatch.setattr(replica, "_logins", lambda *_: nullcontext({}))
    monkeypatch.setattr(benchmark_sql, "execute", cycle)
    result = benchmark_sql.measure(
        {
            "workload": workload,
            "size": size,
            "seed": seed,
            "solver": "off",
            "max_moves": 0,
            "budget_seconds": None,
            "runtime_limit": 60,
            "policy": {p.policy_key: p.semantic_sha for p in (policies.planning, policies.grading)},
            "progress": str(tmp_path / "progress.json"),
        }
    )
    assert calls == [size]
    assert result["release_window"] == release_window.expected(
        size, dated=True, demo=workload.endswith("-demo"), cs722=workload == "dated-722-demo"
    )
    prefix = scopes[0].rsplit(":", 1)[0]
    assert f":{workload}-{size}-{seed}:" in prefix
    assert scopes == [f"{prefix}:{i}" for i in range(3)]


@pytest.mark.parametrize(
    ("value", "reason"),
    [(None, "ETRAC_DATE_REQUIRED"), ("2026-02-30", "SOURCE_ROW_INVALID")],
)
def test_dated_loader_rejects_bad_dates_while_streaming(value, reason, monkeypatch):
    fixture = build_staggered_fixture(1, etrac_dates="complete")
    spec = REGISTRY["etracs_active"]
    row = next(fixture.iter_rows(spec.name))

    def rows(name):
        assert name == spec.name
        yield row
        yield dict(row, ETRAC_ECD=value)
        pytest.fail("Attempted to continue after invalid receipt date")

    monkeypatch.setattr(fixture, "iter_rows", rows)
    _, items = load_source_replica._source(fixture, None, spec)
    with pytest.raises(ValueError, match=reason):
        load_source_replica._insert_rows(None, "[test]", spec, items, None)


def test_truncated_dated_source_fails_before_seeding():
    rows = [{"ETRAC_ECD": "2026-11-11"}]
    for expected in (0, 2):
        with pytest.raises(ValueError, match="RELEASE_ETRAC_MISMATCH"):
            list(load_source_replica._dated_shortages(rows, expected))
    # Other synthetic fixtures may explicitly set the shortage rate to zero.
    assert list(load_source_replica._dated_shortages([], 0)) == []


def _shortages(archive):
    return archive["samples"][0]["receipts"]["acquire_admit"]["datasets"]["etracs_active"]


def test_dated_profile_cannot_be_obtained_by_renaming_archived_pipeline(archive):
    # This single-line archive happens to have dates on every shortage already.
    # It still cannot stand in for a separately timed run of the dated workload.
    for sample in archive["samples"]:
        benchmark_pipeline._check_dated(sample, _shortages(archive))
    renamed = archive | {"fleet": "dated_1", "release_window": release_window.expected(1, dated=True)}
    with pytest.raises(ValueError, match="BENCHMARK_INVALID"):
        validate_receipt(renamed)


@pytest.mark.parametrize("sample", [0, 1, 2])
@pytest.mark.parametrize(
    "failure", ["shortage", "different", "missing", "forecast", "dispatch", "finish"]
)
def test_every_dated_sample_requires_full_forecast_and_separate_execution(archive, sample, failure):
    doc = deepcopy(archive["samples"][sample])
    receipts = doc["receipts"]
    if failure == "shortage":
        receipts["acquire_admit"]["datasets"]["etracs_active"]["rows"] = 0
    if failure == "different":
        receipts["acquire_admit"]["datasets"]["etracs_active"]["rows"] -= 1
    if failure == "missing":
        receipts["acquire_admit"]["readiness_gaps"]["PART_RELEASE_UNKNOWN"] = 1
    if failure == "forecast":
        receipts["schedule_forecast"]["dispositions"] = {"CONDITIONAL": 4687, "BLOCKED": 1}
    if failure == "dispatch":
        receipts["schedule_executable"]["dispositions"]["CONDITIONAL"] = 1
    if failure == "finish":
        receipts["schedule_forecast"]["objective"]["finish_unknown"] = 1
    with pytest.raises(ValueError, match="BENCHMARK_INVALID"):
        benchmark_pipeline._check_dated(doc, _shortages(archive))


def test_demo_uses_the_released_cut_and_cannot_replace_a_dense_trial():
    window = release_window.expected(50, dated=True, demo=True)
    assert window["volume"] == "REDUCED_DEMO"
    assert window["visible_baseline"] == 2688 and window["visible_rework"] == 352
    assert window["station_loaded"] == 1024 and window["awaiting_station_load"] == 2016
    assert window["lifetime_stress_jobs"] == 5200
    assert window["lines"][0]["stations"][-1] == [9903, "2026-10-26", 16, 3]
    assert window["lines"][-1]["stations"][0] == [700, "2026-11-25", 16, 0]
    doc = {
        "suite": "pipeline",
        "fleet": "dated-demo_50",
        "seed": SEED,
        "fleet_counts": {"aircraft": 50, "all_jobs": 3040, "open_jobs": 3040},
        "release_window": window,
        "samples": [{"window": {"data_cut_utc": CUTOFF}} for _ in range(3)],
    }
    release_window.validate_window(doc)
    full = release_window.expected(50, dated=True)
    assert full["visible_jobs"] == 214697 and full["lifetime_stress_jobs"] == 375000
    for changes in (
        {"fleet": "dated_50"},
        {"fleet": "staggered_50"},
        {"suite": "dated"},
        {"seed": SEED + 1},
        {"release_window": full},
        {"release_window": window | {"volume": "FULL"}},
        {"fleet_counts": doc["fleet_counts"] | {"all_jobs": 3039}},
    ):
        with pytest.raises(ValueError, match="BENCHMARK_INVALID"):
            release_window.validate_window(doc | changes)


@pytest.mark.parametrize("profile", ["dated-demo", "dated-722", "dated-722-demo"])
def test_demo_profile_is_sql_only_and_requires_the_fixed_50_aircraft_cut(tmp_path, profile):
    def args(suite, size="50", *other):
        return benchmark._args(
            [
                "--suite",
                suite,
                "--workload",
                profile,
                "--sizes",
                size,
                "--out",
                str(tmp_path),
                *other,
            ]
        )

    assert args("pipeline").sizes == [50]
    for bad in (
        ("template",),
        ("dated",),
        ("staggered",),
        ("production",),
        ("pipeline", "5"),
        ("pipeline", "5,50"),
        ("pipeline", "50", "--seed", "101"),
    ):
        with pytest.raises(InvalidArguments):
            args(*bad)
    assert not list(tmp_path.iterdir())


@pytest.mark.parametrize(
    ("demo", "total", "written", "loaded"), [(False, 204675, 15675, 62925), (True, 2897, 209, 881)]
)
def test_cs722_windows_preserve_position_2_and_rework_distribution(demo, total, written, loaded):
    window = release_window.expected(50, dated=True, demo=demo, cs722=True)
    assert (window["visible_jobs"], window["visible_rework"], window["station_loaded"]) == (
        total,
        written,
        loaded,
    )
    assert all([s[0] for s in r["stations"]] == [700, 9901, 722, 9903] for r in window["lines"])
    assert window["lifetime_stress_jobs"] == (5200 if demo else 375000)
    doc = {
        "suite": "pipeline",
        "fleet": "dated-722-demo_50" if demo else "dated-722_50",
        "seed": SEED,
        "fleet_counts": {"aircraft": 50, "open_jobs": total, "all_jobs": total},
        "samples": [{"window": {"data_cut_utc": CUTOFF}}] * 3,
        "release_window": window,
    }
    release_window.validate_window(doc)
    changed = deepcopy(window)
    changed["lines"][12]["stations"][2][0] = 9902
    for bad in (
        {"fleet": "dated-demo_50"},
        {"fleet": "dated_50"},
        {"release_window": changed},
        {"seed": SEED + 1},
        {"release_window": window | {"assumed_rework_weights": [1, 1, 1, 1]}},
    ):
        with pytest.raises(ValueError, match="BENCHMARK_INVALID"):
            release_window.validate_window(doc | bad)


def test_checked_transport_requires_acknowledgement_of_every_source_batch():
    sample = {
        "snapshot_storage": {"uploaded_bytes": (1 << 20) + 1},
        "table_inserts": {
            "acquire_admit": [
                {"batches": 2, "rows": 101, "json_bytes": 4000},
                {"batches": 1, "rows": 14, "json_bytes": 70},
            ]
        },
        "binary_source": {
            "inserts": 3,
            "rows": 115,
            "batch_bytes": 4070,
            "blocks": 2,
            "upload_bytes": (1 << 20) + 1,
        },
    }
    benchmark_pipeline._check_binary_source(sample)
    for key in sample["binary_source"]:
        altered = deepcopy(sample)
        altered["binary_source"][key] -= 1
        with pytest.raises(ValueError, match="BENCHMARK_INVALID"):
            benchmark_pipeline._check_binary_source(altered)
