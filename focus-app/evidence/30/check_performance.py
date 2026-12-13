"""Recalculate key README figures from the archived synthetic evidence, without running a solve."""

import json
from pathlib import Path
from statistics import median, quantiles

from focus.simulation.benchmark_receipts import read_receipt

HERE = Path(__file__).resolve().parent
EVIDENCE = HERE.parent


def load(name):
    return json.loads((EVIDENCE / f"{name}.json").read_text(encoding="utf-8"))


def check_replay():
    replay = load("30/staggered/50/replay")
    times = replay["stages_ms"]
    for name in ("acquisition", "stored", "admitted"):
        earlier = load(f"30/staggered/50/{name}")
        assert earlier["source_commit"] == replay["source_commit"]
        assert earlier["stages_ms"].items() <= times.items()

    window = replay["release_window"]
    cut = load("30/staggered/arrivals")["cuts"][0]
    lines = window["lines"]
    assert len({line["line"] for line in lines}) == len(lines) == cut["line_count"] == 50
    rows = [row for line in lines for row in line["stations"]]
    assert len(rows) == 200
    baseline = sum(row[2] for row in rows)
    rework = sum(row[3] for row in rows)
    reached = sum(b + r for _, date, b, r in rows if date <= window["local_cut_date"])
    assert baseline == cut["baseline"] == window["visible_baseline"]
    assert rework == cut["written_repairs"] == window["visible_rework"]
    assert reached == cut["load_reached"] == window["station_loaded"]
    assert baseline + rework - reached == cut["load_pending"] == window["awaiting_station_load"]
    jobs = replay["fleet_counts"]["all_jobs"]
    assert jobs == baseline + rework == window["visible_jobs"] == cut["visible"]
    # Storage is part of acquisition. Setup is outside the first-pull clock.
    total = times["acquire_admit"] + times["rebuild_and_verify"]
    print(f"{jobs:,} released jobs, {reached:,} at load or later")
    print(
        f"Promotion {times['acquire_admit'] / 1000:,.3f} s + replay "
        f"{times['rebuild_and_verify'] / 1000:,.3f} s = {total / 1000:,.3f} s before scheduling"
    )

    released = load("30/staggered/50/executable")
    for key in ("source_commit", "fleet_counts", "release_window", "command"):
        assert replay[key] == released[key]
    assert times.items() <= released["stages_ms"].items()
    assert released["engine"]["used"] == "native"
    assert released["acceleration"]["sweeps"]["EXECUTABLE"]["rust"] > 0
    check_executable(released)

    executable = load("30/production/50/executable")
    timeout = load("30/production/50/python.aa2143e.failure")
    assert timeout["reason"] == "BENCHMARK_TIMEOUT" and timeout["stage"] == "schedule_forecast"
    assert timeout["commit"] == executable["source_commit"]
    assert timeout["progress"]["purposes"] == executable["purposes"]
    check_executable(executable)
    print(f"Stress forecast timed out at {timeout['runtime_limit_seconds']:,} s")


def check_executable(executable):
    result = executable["purposes"]["EXECUTABLE"]
    assert result["valid"] and result["inventory_complete"]
    assert result["violations"] == result["required_skips"] == 0
    # The schedule clock for this receipt already includes input replay.
    times = executable["stages_ms"]
    assert result["stages_ms"].items() <= times.items()
    assert times["stage_readback"] is None and times["sign_accept_finalize"] is None
    total = times["acquire_admit"] + times["schedule"] + times["final_validation"]
    inputs = times["acquire_admit"] + times["rebuild_and_verify"]
    plan = times["schedule"] - times["rebuild_and_verify"]
    print(
        f"{executable['fleet_counts']['all_jobs']:,} jobs through executable validation "
        f"{total / 1000:,.3f} s ({inputs / total:.1%} input, planning after replay {plan / 1000:,.3f} s, "
        f"validation {times['final_validation'] / 1000:.3f} s)"
    )


def check_display():
    for name in ("cold", "repeat"):
        run = load(f"26/fleet/results/{name}/result")
        assert run["synthetic"] and run["recovered"] == (name == "repeat")
        elapsed = float(run["timed"]["manager"]["elapsed_seconds"])
        print(f"Reduced 50-aircraft manager display ({name}) {elapsed:.3f} s")
    for name in ("staggered/pipeline", "pipeline-1"):
        report = read_receipt(HERE / name / "1/python.json")
        assert report["synthetic"]
        assert len({s["decision_digest"] for s in report["samples"]}) == 1
        for label, sample in zip(report["sample_order"], report["samples"], strict=True):
            elapsed = float(sample["engineering"]["elapsed_seconds"])
            schedule_ms = sum(
                sample["timings"][f"schedule_{purpose}"]["wall_ms"]
                for purpose in ("executable", "forecast")
            )
            print(
                f"{report['fleet_counts']['all_jobs']:,} jobs ({label}) "
                f"{elapsed:.3f} s to display, scheduling {schedule_ms / 1000:.3f} s "
                f"({schedule_ms / 1000 / elapsed:.1%})"
            )


def check_comparisons():
    snapshot = load("30/snapshot50/checked")
    independent = load("30/snapshot50/independent")
    assert snapshot["logical_sha256"] == independent["logical_sha"]
    assert snapshot["v3_bytes"] < snapshot["limit"] < snapshot["v2_bytes"]
    for version in ("v2", "v3"):
        assert snapshot[f"{version}_bytes"] == independent["stats"][version]
    print(f"Snapshot {snapshot['v2_bytes']:,} to {snapshot['v3_bytes']:,} bytes")

    for plan in load("30/saturated/plans")["plans"]:
        assert plan["equal"]
        assert plan["record"]["required_skips"] == plan["record"]["violations"] == 0
        times = {s["sweep"]: s["elapsed_ms"] / 1000 for s in plan["samples"]}
        print(f"{plan['purpose']} {times['previous']:.3f} to {times['current']:.3f} s")

    python, native = (
        read_receipt(HERE / f"staggered/1/{engine}.json") for engine in ("python", "native")
    )
    repeat = read_receipt(HERE / "readme/python.json")
    assert python["fleet_counts"] == native["fleet_counts"] == repeat["fleet_counts"]
    for purpose in ("EXECUTABLE", "FORECAST"):
        assert repeat["purposes"][purpose]["valid"]
        assert (
            repeat["purposes"][purpose]["violations"]
            == repeat["purposes"][purpose]["required_skips"]
            == 0
        )
        assert (
            repeat["purposes"][purpose]["decision_digest"]
            == python["purposes"][purpose]["decision_digest"]
            == native["purposes"][purpose]["decision_digest"]
        )
    print(
        f"Single aircraft CLI, Python {python['elapsed_ms'] / 1000:.3f} s, "
        f"native {native['elapsed_ms'] / 1000:.3f} s, Python repeat {repeat['elapsed_ms'] / 1000:.3f} s"
    )

    before = {c["case"]: c for c in load("22/range/baseline")["cases"]}
    for case in load("22/range/results")["cases"]:
        if case["case"] not in ("quarter", "custom", "summary"):
            continue
        old = before[case["case"]]
        assert old["results"] == case["results"] and old["rows"] == case["rows"]
        print(
            f"{case['case']} {old['wall_ns'] / 1e9:.3f} to {case['wall_ns'] / 1e9:.3f} s, "
            f"peak {old['peak_kib']:,} to {case['peak_kib']:,} KiB "
            f"({1 - case['peak_kib'] / old['peak_kib']:.1%} less)"
        )
    latest = load("30/readme/range")["cases"]
    assert set(before) == {c["case"] for c in latest}
    for case in latest:
        old = before[case["case"]]
        keys = ("returned", "totals") if case["case"] == "jobs" else ("rows", "results")
        assert all(case[key] == old[key] for key in keys)
        if case["case"] == "custom":
            other = (case["wall_ns"] - case["generate_rows_ns"]) / 1e9
            print(
                f"400-day repeat {case['wall_ns'] / 1e9:.3f} s, {other:.3f} s outside generation, "
                f"peak {case['peak_kib']:,} KiB"
            )
    lab = EVIDENCE.parent / "docs/execution/dashboard/ranges/results.json"
    recorded = json.loads(lab.read_text(encoding="utf-8"))
    assert recorded["synthetic"]
    for name in ("shift", "day", "week", "position", "quarter", "custom_400"):
        query = recorded["queries"][name]
        warm = query["warm"]
        assert warm["n"] == 20 and query["reference_rows_checked"] > 0
        print(
            f"SQLite {name} median {warm['median_us'] / 1000:.3f} ms, "
            f"p95 {warm['p95_us'] / 1000:.3f} ms, peak {query['peak_process_kib']:,} KiB"
        )
    ui = load("27/check_workflows")
    assert ui["failed"] == 0
    times = [c["elapsed_ms"] for c in ui["checks"]]
    print(
        f"{len(times)} navigations, median {median(times):g} ms, "
        f"p95 {quantiles(times, n=100, method='inclusive')[94]:.0f} ms"
    )


if __name__ == "__main__":
    if not __debug__:
        raise SystemExit("Run with Python assertions enabled")
    check_replay()
    check_display()
    check_comparisons()
