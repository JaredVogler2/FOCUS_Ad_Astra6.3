"""Recalculate key README figures from the archived synthetic evidence, without running a solve."""

import json
from decimal import ROUND_HALF_UP, Decimal
from fractions import Fraction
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
    check_completed_fleet(released, replay)

    print("Dated release cut")
    dated = load("30/dated/50/executable")
    for name in ("acquisition", "admitted", "replay"):
        prior = load(f"30/dated/50/{name}")
        assert prior["source_commit"] == dated["source_commit"]
        assert prior["command"] == dated["command"]
        assert prior["stages_ms"].items() <= dated["stages_ms"].items()
    assert dated["fleet_counts"] == prior["fleet_counts"] == replay["fleet_counts"]
    assert dated["release_window"] == prior["release_window"]
    assert dated["acceleration"]["sweeps"]["EXECUTABLE"]["rust"] > 0
    check_executable(dated)
    check_completed_fleet(dated, prior, "dated")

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


def check_completed_fleet(checkpoint, replay, profile="staggered"):
    run = read_receipt(HERE / profile / "50/native.json")
    assert run["suite"] == profile
    assert run["synthetic"] and run["passed"] and not run["dirty"]
    assert run["commit"] == checkpoint["source_commit"]
    assert run["acquisition_stages_ms"] == replay["stages_ms"]
    assert run["release_window"] == replay["release_window"]
    assert run["fleet_counts"] == replay["fleet_counts"]
    assert run["decision_digest"] == checkpoint["purposes"]["EXECUTABLE"]["decision_digest"]
    times = replay["stages_ms"]
    measured = times["fixture_setup"] + times["acquire_admit"] + times["rebuild_and_verify"]
    lines = {line["line"] for line in run["release_window"]["lines"]}
    for purpose in ("EXECUTABLE", "FORECAST"):
        plan = run["purposes"][purpose]
        assert plan["inventory_complete"] and plan["valid"]
        assert plan["required_skips"] == plan["violations"] == 0
        counts = plan["disposition_counts"]
        assert sum(counts.values()) == run["fleet_counts"]["all_jobs"]
        assert sum(plan["objective"]["unplanned_open_jobs_by_reason"].values()) == counts.get(
            "BLOCKED", 0
        )
        measured += plan["elapsed_ms"]
        parts = plan["stages_ms"]
        assert (
            plan["elapsed_ms"]
            == parts["schedule"] - times["rebuild_and_verify"] + parts["final_validation"]
        )
        assert {row["line"] for row in plan["deliveries"]} == lines
        total = Fraction()
        late = minutes = known = 0
        for row in plan["deliveries"]:
            rate = row["daily_rate_cents"]
            assert rate is not None
            if row["finish_minute"] is None:
                assert row["penalty_cents"] is None and row["delay_minutes"] is None
                continue
            known += 1
            delay = max(row["finish_minute"] - row["due_minute"], 0)
            assert delay == row["delay_minutes"]
            late += delay > 0
            minutes += delay
            cost = Fraction(rate["num"], rate["den"]) * delay / 1440
            saved = row["penalty_cents"]
            assert cost == Fraction(saved["num"], saved["den"])
            total += cost
        assert known == plan["objective"]["cost_known"]
        amount = Decimal(total.numerator) / Decimal(total.denominator) / 100
        print(
            f"{purpose} {plan['elapsed_ms'] / 1000:,.3f} s, {counts}, {plan['named_crew']:,} crew, "
            f"{known} costs, {late} late by {minutes:,} min in total, subtotal ${amount:,.2f}"
        )
    assert run["elapsed_ms"] >= measured
    print(
        f"Both plans including setup {run['elapsed_ms'] / 1000:,.3f} s, "
        f"{(run['elapsed_ms'] - measured) / 1000:.3f} s outside measured steps, "
        f"peak {run['peak_rss_mb']['scheduler']:,} MiB"
    )


def check_display():
    for name in ("cold", "repeat"):
        run = load(f"26/fleet/results/{name}/result")
        assert run["synthetic"] and run["recovered"] == (name == "repeat")
        elapsed = float(run["timed"]["manager"]["elapsed_seconds"])
        print(f"Reduced 50-aircraft manager display ({name}) {elapsed:.3f} s")
    for name, engine in (
        ("staggered/pipeline/1", "python"),
        ("pipeline-1/1", "python"),
        ("dated/pipeline/1", "python"),
        ("dated/pipeline/50", "python"),
        ("dated/pipeline-repeat/50", "python"),
        ("dated/pipeline-native/50", "native"),
    ):
        report = read_receipt(HERE / name / f"{engine}.json")
        assert report["synthetic"] and report["engine"]["used"] == engine
        assert len({s["decision_digest"] for s in report["samples"]}) == 1
        if report["fleet"] == "dated-demo_50":
            reference = load("30/dated/reduced")
            for sample in report["samples"]:
                for purpose in ("executable", "forecast"):
                    plan = sample["receipts"][f"schedule_{purpose}"]
                    assert plan["decision_digest"] == reference[purpose]["decision_digest"]
                    assert plan["dispositions"] == reference[purpose]["dispositions"]
        if engine == "native":
            assert report["pipeline_revision"] == 3 and report["all_displays_on_time"]
            assert not report["dirty"] and report["runtime_limit_seconds_per_sample"] == 900
            calls = report["acceleration"]
            assert all(
                s["acceleration"] == calls and s["paired_input_reuse"] for s in report["samples"]
            )
            frames, sweeps = calls["frames"], calls["sweeps"]
            assert frames["json"] == 38495 and frames["python_json"] == 0
            assert frames["encode"] == frames["restore"] == 0
            assert sweeps["EXECUTABLE"]["rust"] == 5939 and sweeps["FORECAST"]["rust"] == 7879
            print(
                f"Each native sample used {frames['json']:,} Rust encodings and "
                f"{sweeps['EXECUTABLE']['rust']:,} executable / {sweeps['FORECAST']['rust']:,} forecast sweeps"
            )
        for label, sample in zip(report["sample_order"], report["samples"], strict=True):
            elapsed = float(sample["engineering"]["elapsed_seconds"])
            schedule_ms = sum(
                sample["timings"][f"schedule_{purpose}"]["wall_ms"]
                for purpose in ("executable", "forecast")
            )
            if report["fleet"] == "dated-demo_50":
                storage = sample["acquisition_stages_ms"]["store_snapshot"]
                (pool,) = (
                    entry
                    for entry in report["table_inserts"]
                    if entry["sample"] == sample["sample"]
                    and entry["table"] == "focus.SnapshotPoolMember"
                )
                assert pool["step"] == "acquire_admit" and pool["rows"] == 90514
                assert pool["batches"] == 10 and pool["json_bytes"] == 26479962
                assert pool["elapsed_ns"] // 1_000_000 <= storage
                print(
                    f"Snapshot storage {storage / 1000:.3f} s including "
                    f"{pool['rows']:,} pool members in {pool['elapsed_ns'] / 1e9:.3f} s"
                )
            print(
                f"{report['fleet']} at {report['commit'][:7]} "
                f"{report['fleet_counts']['all_jobs']:,} jobs ({label}) "
                f"{elapsed:.3f} s to display, scheduling {schedule_ms / 1000:.3f} s "
                f"({schedule_ms / 1000 / elapsed:.1%})"
            )
            if engine == "native":
                wall = {k: t["wall_ms"] / 1000 for k, t in sample["timings"].items()}
                validation = wall["validate_executable"] + wall["validate_forecast"]
                staging = wall["stage_readback_executable"] + wall["stage_readback_forecast"]
                print(
                    f"Query and admit {wall['acquire_admit']:.3f} s, "
                    f"validation {validation:.3f} s, staging and readback {staging:.3f} s, "
                    f"interrupted signer {wall.get('interrupted_signer', 0):.3f} s"
                )


def check_new_components():
    admission = load("30/admission_next/results")
    assert admission["facts"]["jobs"] == 4688 and admission["facts"]["gaps"] == 30733
    dense = load("30/dense_next/paired")
    assert (dense["wire_bytes"], dense["logical_bytes"]) == (6153487, 93428577)
    for mode, other in (("control", "control"), ("trial", "candidate")):
        samples = admission["samples"][mode]
        assert len(samples) == len(dense["pairs"]) == 6
        cpu = median(row["cpu_ns"] for row in samples)
        assert cpu == admission["medians"][mode]["cpu_ns"]
        read_cpu = median(pair[other]["cpu_ns"] for pair in dense["pairs"]) / 1e6
        assert round(read_cpu, 3) == dense["median_ms"][other]["cpu"]
        print(f"{mode} admission {cpu / 1e6:,.3f} ms, dense verification {read_cpu:,.3f} ms")

    candidate = load("30/candidate_next/paired")
    assert candidate["max_moves"] == 0 and candidate["solver"] is False
    assert candidate["fleet"]["all_jobs"] == 4688
    assert {test["purpose"] for test in candidate["measurements"]} == {"EXECUTABLE", "FORECAST"}
    for test in candidate["measurements"]:
        record = test["record"]
        assert record["checks"]["E_INVENTORY"] == candidate["fleet"]["all_jobs"]
        assert record["violations"] == record["required_skips"] == 0
        assert len(test["pairs"]) == 2
        savings = []
        for pair in test["pairs"]:
            trial, original = sorted(pair, key=lambda t: t["control"])
            assert trial["control"] is False and original["control"] is True
            savings.append(1 - trial["cpu_ms"] / original["cpu_ms"])
        print(f"{test['purpose']} solve CPU saving {min(savings):.1%} to {max(savings):.1%}")

    for file in ("results", "gaps"):
        run = load(f"30/ingest_next/{file}")
        assert run["synthetic"] and run["jobs"] == 4688
        times = {name: median(x["cpu_ns"] for x in v) / 1e6 for name, v in run["samples"].items()}
        print(f"Fixture input {file} {times['control']:.3f} to {times['trial']:.3f} ms")

    binding = load("30/bind_next/paired")
    batches = binding["batches"]
    assert len(batches) == 10 and sum(b["bytes"] for b in batches) == 26323035
    assert sum(binding["rows"].values()) == sum(b["rows"] for b in batches) == 42688
    assert all(b["bytes"] <= 4 * 1024 * 1024 and b["rows"] <= 10000 for b in batches)
    assert len(binding["pairs"]) == 8
    for clock in ("cpu", "wall"):
        values = []
        for method in ("mapping", "tuple"):
            ms = median(pair[method][clock + "_ns"] for pair in binding["pairs"]) / 1e6
            assert round(ms, 3) == binding["median_ms"][method][clock]
            values.append(ms)
        print(f"Bind {clock} {values[0]:,.3f} to {values[1]:,.3f} ms")

    measured = load("30/manifest_next/paired")
    assert sum(measured["rows"].values()) == 42688
    for layout in ("materialized", "paged"):
        series = measured[layout]["pairs"]
        for key in ("control", "candidate"):
            cpu = median(item[key]["cpu_ns"] for item in series) / 1e6
            assert round(cpu, 3) == measured[layout]["median_ms"][key]["cpu"]
            print(f"{layout} {key} {cpu:.3f} ms")

    encoded = load("30/encode_next/paired")
    assert encoded["synthetic"] and sum(encoded["rows"].values()) == 42688
    for label in ("inventory", "manifest"):
        operation = encoded[label]
        assert operation["calls"]["json"] > 0 and operation["calls"]["python_json"] == 0
        for key in ("python", "rust"):
            cpu = median(pair[key]["cpu_ns"] for pair in operation["samples"]) / 1e6
            assert round(cpu, 3) == operation["median_cpu_ms"][key]
            print(f"JSON {label} {key} {cpu:.3f} ms")

    for plan in load("30/receipt_next/results")["plans"]:
        for key, count in (("stage", 2), ("sign", 3)):
            series = plan[key]
            assert series["decision_and_hashes"][0] == "OK"
            assert series["previous"]["passes"] == count and series["group"]["passes"] == 1
            cpu = [
                (Decimal(str(median(series[name]["cpu_us"]))) / 1000).quantize(
                    Decimal("0.001"), rounding=ROUND_HALF_UP
                )
                for name in ("previous", "group")
            ]
            print(f"{plan['purpose']} {key} {cpu[0]:.3f} to {cpu[1]:.3f} ms")


def check_comparisons():
    for run in ("results", "repeat"):
        pages = load(f"30/storage_next/{run}")
        assert pages["synthetic"] and pages["identical_files"] and pages["pages"] == 56
        for name, variants in pages["samples"].items():
            times = {}
            for mode, samples in variants.items():
                assert len(samples) == pages["pairs"]
                times[mode] = median(row["wall_ns"] for row in samples)
                assert times[mode] == pages["summary"][name]["wall_ns"][mode]
            print(f"{name} {run}: {times['control'] / 1e6:.3f} to {times['private'] / 1e6:.3f} ms")

    for plan in load("30/solve_next/results")["plans"]:
        proof = plan["record"]
        assert plan["equal"] and proof["checks"]["E_INVENTORY"] == 15000
        assert proof["required_skips"] == proof["violations"] == 0
        wall = {s["sweep"]: s["elapsed_ms"] / 1000 for s in plan["samples"]}
        print(f"{plan['purpose']} seat masks {wall['previous']:.3f} to {wall['mask']:.3f} s")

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
    check_new_components()
    check_comparisons()
