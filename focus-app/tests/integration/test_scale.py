"""Whole-census template input, replay, schedule and budget checks.

The default suite schedules both purposes at 51. FOCUS_BENCHMARK=1 includes
100, 150 and 300. Use the benchmark CLI for isolated-process RSS receipts.
"""

import os
import re
from collections import Counter
from datetime import UTC, datetime
from decimal import Decimal
from fractions import Fraction
from hashlib import sha256

import pytest

from focus.cli import _run
from focus.codec import canonical_bytes, strict_loads
from focus.data.registry import REGISTRY
from focus.data.scale_fixture import SEED, build_scale_fixture
from focus.engine.model import EngineContext
from focus.simulation.scheduler_benchmark import load_cut
from focus.timebase import to_minute

_SIZES = (51, 100, 150, 300) if os.environ.get("FOCUS_BENCHMARK") == "1" else (51,)


def test_seed_controls_complete_synthetic_source_documents():
    original = build_scale_fixture(5)
    assert original.synthetic and original.seed == SEED and original.size == 5
    assert original.cutoff == datetime(2026, 10, 26, 9, 40, tzinfo=UTC)
    assert original == build_scale_fixture(5, SEED)
    assert original.datasets["flow_budget"] != build_scale_fixture(5, SEED + 1).datasets["flow_budget"]
    assert {name for name, spec in REGISTRY.items() if spec.required} <= original.datasets.keys()
    for name, doc in original.datasets.items():
        assert doc["receipt"]["dataset"] == name
        assert doc["receipt"]["certified_empty"] is (not doc["rows"])
        assert all(set(row) == set(doc["columns"]) for row in doc["rows"])


@pytest.mark.parametrize("sizes", ("", "5,5", "5,,50", "5,0", "-51", "51.0", "50;51", "51/100"))
def test_benchmark_rejects_malformed_or_duplicate_sizes_before_writing(tmp_path, sizes):
    out = tmp_path / "reports"
    result = _run("benchmark", ["--suite", "template", "--sizes", sizes, "--out", str(out)])
    assert result == {"status": "invalid", "code": "INVALID_ARGUMENTS"}
    assert not out.exists()


def test_benchmark_denies_web_role_before_starting_worker(tmp_path, monkeypatch):
    monkeypatch.setenv("FOCUS_ROLE", "web")
    out = tmp_path / "reports"
    result = _run("benchmark", ["--suite", "template", "--sizes", "51", "--out", str(out)])
    assert result == {"status": "unavailable", "code": "APP_ROLE_REQUIRED"}
    assert not out.exists()


@pytest.mark.parametrize("size", (5, 50, 51, 100, 150, 300))
def test_template_fleet_shape(size):
    rows = {k: v["rows"] for k, v in build_scale_fixture(size).datasets.items()}
    jobs = rows["master_task_list"]
    lines = set(range(1301, 1301 + size))
    assert Counter(j["LINE_NUMBER"] for j in jobs) == dict.fromkeys(lines, 14)
    assert len(rows["pnet_dag"]) == size * 16
    assert len(rows["buyoff_plan"]) == size * 14
    assert sum(j["FINAL_QUALITY_INSP"] for j in rows["buyoff_plan"]) == size * 3
    expected = (size * 12 + 50) // 100
    assert len(rows["neo_graph_rework"]) == max(1, expected)
    shortages = rows["etracs_active"]
    assert len(shortages) == max(3, expected)
    assert {bool(r["ETRAC_ECD"]) for r in shortages} == {False, True}
    support = {j["LINE_NUMBER"] for j in jobs if j["TEAM"] == "TST"}
    assert len(support) == max(1, size // 10)
    expected = {(line, f"FX-{line}-J{op}") for line in support for op in ("04", "09")}
    holds = rows["inspection_holds"]
    assert Counter((r["LINE_NUMBER"], r["SOI"]) for r in holds) == dict.fromkeys(expected, 2)
    assert sum(h["INSPECTOR_MINUTES"] for h in holds) == len(expected) * 45
    widths = Counter(Counter(r["SOI_ID"] for r in rows["soi_cert_requirements"]).values())
    assert set(widths) == {1, 2, 3}
    assert sum(widths.values()) == len(jobs)
    for count, percent in enumerate((60, 25, 15), start=1):
        assert abs(widths[count] * 100 - percent * len(jobs)) <= 100
    roster = rows["shift_roster"]
    assert len({r["PERSON_KEY"] for r in roster}) == len(roster)
    production = Counter((r["TEAM"], r["SHIFT_NUMBER"]) for r in roster if r["ROLE"] == "MECHANIC")
    assert production == {
        (team, shift): max(8, (size + 7) // 8)
        for team in ("PROD-A", "PROD-B", "PROD-C", "PROD-D")
        for shift in (1, 2, 3)
    }


def test_50_aircraft_admission_replays_whole_inventory_with_roster_and_rates(tmp_path):
    snap = load_cut(tmp_path, 50)
    assert len(snap.dispositions) == 700
    assert snap.counts["BlockedJobs"] == 56  # HOLD + missing standards + two undated shortages
    assert snap.counts["AdmittedJobs"] == 644
    for job, source in snap.census.by_id.items():
        if source.key.line in (1349, 1350):
            assert snap.dispositions[job] == "BLOCKED"
            expected = "STATUS_ON_HOLD" if source.key.line == 1349 else "STANDARD_MISSING"
            assert expected in {r.partition(":")[0] for r in snap.dispositions.reasons(job)}
    graph = snap.sections["graph"].topology
    assert not graph.cycles
    assert graph.counts["template_rows"] == 800
    assert len(graph.rework_links) == 6
    assert len(graph.edges) == 806 and all(e.hard and e.type == "FS" for e in graph.edges)
    assert Counter(r.status for r in snap.sections["parts"].releases) == {
        "UNKNOWN": 2,
        "CONFIRMED": 2,
        "CONDITIONAL": 2,
    }
    assert Counter(p.kind for p in snap.sections["phases"]) == {
        "WORK": 720,
        "IP_QA": 20,
        "FINAL_QA": 147,
        "RELEASE": 700,
    }

    ctx = EngineContext.from_snapshot(snap)
    assert not snap.sections["workforce"].attendance
    assert snap.gaps_summary["ATTENDANCE_FEED_EMPTY"] == 1
    shift = ctx.shifts["DEMO:2026-10-26:S1"]
    assert shift.start - to_minute(snap.cutoff) == 20
    for team, count in (("PROD-A", 8), ("PROD-B", 8), ("PROD-C", 8), ("PROD-D", 8), ("QA", 4)):
        pool = ctx.pool_for(team, shift)
        assert len(ctx.pool_members(pool.id)) == pool.cap_denominator_n["EXECUTABLE"] == count
        assert 0 < pool.activation_cap["EXECUTABLE"] < count
    tst = ctx.pool_for("TST", shift)
    assert not ctx.pool_members(tst.id)
    assert tst.synthetic and tst.cap_denominator_n["FORECAST"] > 0
    # The rarest bundle is feasible, with just two simultaneous holders per team.
    triple = next(
        r
        for p in ctx.open_phases
        for r in p.role_demands
        if r.team == "PROD-A" and len(r.bundle.groups) == 3 and r.count == 2
    )
    start = shift.regular_windows[0][0]
    members = ctx.pool_members(ctx.pool_for(triple.team, shift).id)
    assert sum(ctx.qualifies(m, triple.bundle, start, start + 30) for m in members) == triple.count

    (late,) = [j for j, f in snap.job_facts.items() if f.earliest]
    line = snap.census.by_id[late].key.line
    (fallback,) = [s for s in ctx.line_shifts(line) if s.dst_adjusted]
    assert fallback.open_minutes == fallback.nominal_regular + 60
    floor = to_minute(datetime(2026, 11, 1, 4, 30, tzinfo=UTC))
    assert ctx.job_floor(late)[0] == floor == fallback.start + 90
    rates = snap.sections["economics"]
    assert rates[line].due_minute == to_minute(datetime(2026, 10, 29, 4, tzinfo=UTC))
    estimates = Counter()
    for e in rates.values():
        assert e.status == "KNOWN" and e.authority == "ASSUMED"
        if e.customer_code in ("QR", "TK") and e.minor_model == 10:
            assert "MODEL_RATE_ESTIMATE" in e.reasons
            assert "n=11" in e.rate_source_reference
            assert e.daily_rate_cents == Fraction(70874150, 11)
            estimates[e.customer_code] += 1
        else:
            assert "MODEL_RATE_ESTIMATE" not in e.reasons
    assert estimates == {"QR": 9, "TK": 1}


@pytest.fixture(scope="module", params=_SIZES)
def result(request, tmp_path_factory):
    out = tmp_path_factory.mktemp("benchmark")
    size = request.param
    with pytest.MonkeyPatch.context() as patch:
        patch.setenv("FOCUS_ROLE", "app")
        reply = _run(
            "benchmark",
            ["--suite", "template", "--sizes", str(size), "--solver", "off", "--out", str(out)],
        )
    assert reply["status"] == "ok" and reply["synthetic"], reply
    (report,) = reply["reports"]
    (target,) = out.glob("*.json")
    raw = target.read_bytes()
    assert report == {
        "aircraft": size,
        "passed": True,
        "file": str(target),
        "sha256": sha256(raw).hexdigest(),
    }
    run = strict_loads(raw)
    assert canonical_bytes(run) == raw
    return size, run


@pytest.mark.benchmark
def test_a70_benchmark_51_100_150_300(result):
    size, run = result
    assert run["passed"] and run["synthetic"] and run["schema_version"] == 1
    assert run["config"]["solver"] == "off" and run["config"]["planning"] == "full"
    assert run["commit"] and run["hardware"]["vcpu"] and run["hardware"]["python"]
    assert run["policy_id"] and run["policy"] and run["source_sha"]
    assert run["acquisition_stages_ms"]["acquire_admit"] > 0
    assert run["acquisition_stages_ms"]["rebuild_and_verify"] > 0
    assert run["aircraft"] == size
    assert run["jobs"] == 14 * size
    assert run["phases"] > run["jobs"] * 2
    assert run["peak_rss_kib"] > 0 and run["acquire_ms"] > 0
    assert set(run["purposes"]) == {"EXECUTABLE", "FORECAST"}
    for purpose, plan in run["purposes"].items():
        assert plan["valid"] and plan["violations"] == plan["required_skips"] == 0, purpose
        assert plan["coverage_nonzero"] and plan["inventory_complete"]
        assert not plan["global_optimality_proven"]
        assert plan["final_validation_ms"] > 0 and plan["assembly_ms"] > 0
        assert plan["duties"]["TRAVEL"] and plan["phases_assigned"]["FINAL_QA"]
        assert plan["named_crew"] > 0
        assert (plan["virtual_crew"] > 0) == (purpose == "FORECAST")
        assert plan["solver"]["status"] == "DISABLED"
        assert sum(plan["disposition_counts"].values()) == run["jobs"]
        assert plan["objective"]["rate_known"] == size
        assert plan["objective"]["cost_known"] > 0
        assert plan["objective"]["finish_unknown"] >= 2
        reasons = plan["objective"]["unplanned_open_jobs_by_reason"]
        assert reasons["STATUS_ON_HOLD"] == reasons["STANDARD_MISSING"] == 14
        assert plan["dispositions"] == run["jobs"]
        assert plan["assignments"] > 0 and plan["elapsed_ms"] > 0
        assert len(plan["deliveries"]) == size
        assert any((r["delay_minutes"] or 0) > 0 for r in plan["deliveries"])
        for row in plan["deliveries"]:
            if row["state"] == "UNKNOWN":
                assert row["first_unplaced"] and row["penalty_cents"] is None
                continue
            delay = max(0, row["finish_minute"] - row["due_minute"])
            assert delay == row["delay_minutes"]
            rate, penalty = row["daily_rate_cents"], row["penalty_cents"]
            assert Fraction(rate["num"] * delay, rate["den"] * 1440) == Fraction(
                penalty["num"], penalty["den"]
            )
        assert re.fullmatch("[0-9a-f]{64}", plan["decision_digest"])
        assert len(plan["coverage"]) == 15
        assert plan["checks"]["E_COMMITMENT"] == 0
        assert plan["coverage"]["E_COMMITMENT"]["status"] == "VACUOUS"
        assert plan["coverage"]["E_COMMITMENT"]["reason"]
        for check in [
            *(f"V{i}" for i in range(1, 10)),
            "E_INVENTORY",
            "E_LINEAGE",
            "E_CS",
            "E_CAPABILITY",
            "E_ECONOMICS",
        ]:
            assert plan["checks"][check] > 0, (purpose, check)
    assert (
        run["purposes"]["EXECUTABLE"]["decision_digest"]
        != run["purposes"]["FORECAST"]["decision_digest"]
    )


@pytest.mark.benchmark
def test_a96_receipt_reports_search_split(result):
    _, run = result
    for receipt in run["purposes"].values():
        first, search = receipt["first_pass_ms"], receipt["search_ms"]
        assert first > 0 and search >= 0
        assert receipt["search_share"] == format(Decimal(search) / (first + search), ".6f")
        limit = 1000 * receipt["budget_seconds"] * Fraction(receipt["first_pass_budget_share"])
        assert ("FIRST_PASS_OVER_BUDGET" in receipt["warnings"]) == (first > limit)
