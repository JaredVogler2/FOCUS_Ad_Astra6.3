"""Stage 30 synthetic inventory shape, stream replay and same-line shortage propagation."""

from collections import Counter, defaultdict
from dataclasses import replace
from datetime import date
from fractions import Fraction

import pytest

from focus.calendar import site_timezone
from focus.clock import FixedClock
from focus.codec import canonical_bytes
from focus.config import load_settings
from focus.data.acquisition import AcquireRequest, Dependencies, begin_or_replay, capture_all
from focus.data.datasets import FixtureDatasetReader
from focus.data.fixture_store import FixtureStore
from focus.data.fullscale_fixture import FleetSpec, build_fleet, build_production_fixture
from focus.data.registry import REGISTRY
from focus.data.scale_fixture import FixtureSources
from focus.data.snapshot_builder import AdmissionContext, admit
from focus.data.snapshot_store import Snapshots
from focus.data.source_store import Sources
from focus.data.sourcetime import TimezonePolicy
from focus.policy import load_policy_set


def test_stream_owner_inventory_and_shared_rosters():
    sources = build_production_fixture(50)
    spec = sources.spec
    assert isinstance(sources, FixtureSources) and sources.synthetic
    assert tuple(sources.aircraft) == tuple(range(1201, 1251))
    assert spec.jobs_per_line == 7500 and spec.open_per_line == 5400
    assert spec.utilization == Fraction(9, 10)
    jobs = Counter()
    for row in sources.iter_rows("master_task_list"):
        jobs[row["LINE_NUMBER"], row["IS_REWORK"], row["SHOP_ORDER_STATUS"]] += 1
    assert sum(jobs.values()) == 375_000
    for line in sources.aircraft:
        assert jobs[line, False, "AVAILABLE"] == 4500
        assert jobs[line, True, "AVAILABLE"] == 900
        assert jobs[line, True, "COMPLETE"] == 2100

    counts = Counter()
    unresolved = 0
    for row in sources.iter_rows("etracs_active"):
        counts[row["LINE_NUMBER"]] += 1
        unresolved += row["ETRAC_ECD"] is None
    assert sum(counts.values()) == 54_000 and len(counts) == 40 and unresolved == 10
    assert counts == sources.affected

    incoming, outgoing = Counter(), Counter()
    for row in sources.iter_rows("pnet_dag"):
        assert row["PRED_MINOR_MODEL"] == row["SUC_MINOR_MODEL"]
        assert row["RELATIONSHIP_TYPE"] == "FINISH <= START"
        incoming[row["SUCCESSOR_SOI"]] += 1
        outgoing[row["PREDECESSOR_SOI"]] += 1
    assert set(incoming.values()) == set(outgoing.values()) == {2, 3, 4, 5}
    # The large datasets remain replayable even after full iteration.
    assert "master_task_list" in sources.datasets
    assert next(sources.iter_rows("master_task_list"))["RECORD_KEY"] == 1
    assert "master_task_list" in sources.datasets.generators

    roster = list(sources.iter_rows("shift_roster"))
    sizes = Counter((row["TEAM"], row["SHIFT_NUMBER"]) for row in roster)
    assert len(sizes) == 31 * 3
    assert len({row["PERSON_KEY"] for row in roster}) == len(roster)
    for shift in (1, 2, 3):
        assert all(10 < sizes[team, shift] <= 30 for team in spec.teams)
        assert sizes["QA", shift] > 4
    holdings = defaultdict(set)
    early = total = 0
    for row in sources.iter_rows("mechanic_certs"):
        holdings[row["BEMS_ID"]].add(row["CERT_CODE"])
        early += row["CERT_EXP_DATE"] < "2026/11/09"
        total += 1
    assert early == (total + 10) // 20
    assert set(map(len, holdings.values())) == {1, 2, 3}
    for team in spec.teams:
        requirements = {op.codes for op in sources.operations if op.team == team}
        assert requirements == {("A",), ("A", "B"), ("A", "B", "C")}
        for shift in (1, 2, 3):
            eligible = sum(
                set("ABC") <= holdings[r["PERSON_KEY"]]
                for r in roster
                if (r["TEAM"], r["SHIFT_NUMBER"]) == (team, shift)
            )
            assert 3 <= eligible < sizes[team, shift]


def test_lab_team_counts_do_not_change_the_default_source_shape():
    for aircraft, teams in ((3, 6), (10, 12), (25, 15)):
        spec = FleetSpec(aircraft=aircraft, team_count=teams)
        assert len(spec.teams) == teams
    with pytest.raises(ValueError):
        FleetSpec(team_count=True)


def test_control_is_the_same_workload_with_constrained_shared_mechanics():
    sources = build_production_fixture(5)
    control = build_fleet(replace(sources.spec, staffing="control"))
    assert sources.aircraft == control.aircraft
    assert sources.operations == control.operations
    assert sources.affected == control.affected
    assert control.members_per_shift["QA"] == sources.members_per_shift["QA"]
    for team in sources.spec.teams:
        assert control.members_per_shift[team] == 10 < sources.members_per_shift[team]


def test_reference_mode_keeps_distinct_stress_shape_and_exact_rates_only():
    sources = build_fleet(FleetSpec(aircraft=1, mode="reference"))
    assert Counter(r["RELATIONSHIP_TYPE"] for r in sources.iter_rows("pnet_dag")) == {
        "FINISH <= START": 21560,
        "START <= START": 440,
    }
    windows = list(sources.iter_rows("cs_windows"))
    assert [r["CONTROL_STATION"] for r in windows] == list(range(740, 745))
    for r in windows:
        assert (date.fromisoformat(r["CS_OP_UNLOAD"]) - date.fromisoformat(r["CS_OP_LOAD"])).days == 6
    terms = {(r["CustomerCode"], r["MinorModel"]) for r in sources.iter_rows("econ_term")}
    assert set(sources.aircraft.values()) <= terms


def _read_and_admit(fleet, directory):
    cfg = load_settings({})
    policies = load_policy_set(cfg)
    clock = FixedClock(fleet.cutoff)
    reader = FixtureDatasetReader(scope_key=cfg.scope_key, clock=clock)
    fleet.write(directory / "fixtures/inputs/study_5")
    store = FixtureStore(directory / "journal")
    sources = Sources(store, clock=clock)
    deps = Dependencies(replace(cfg, app_root=directory), policies, sources, Snapshots(store))
    req = AcquireRequest("fixture", cfg.scope_key, fleet.cutoff, "production-shape", scenario="study_5")
    handle = begin_or_replay(req, fleet.cutoff, sources, deps=deps)
    zone = site_timezone(policies.planning)
    tz = TimezonePolicy.from_settings(cfg.source_timezone_map_json, zone, zone)
    captures = capture_all(handle, reader, REGISTRY, None, tz)
    assert all(c.status in ("ROWS", "CERTIFIED_EMPTY") and not c.errors for c in captures.values())
    assert not captures["attendance_shift"].rows
    return admit(
        AdmissionContext(
            handle.run, captures, policies.planning, policies, cfg, tz, fleet.cutoff, handle.run.mode
        )
    )


def test_shared_kit_disrupts_multiple_lines_while_unknown_and_dependencies_stay_local(tmp_path):
    """A late kit has a fleet effect. Removing an independent unknown recovers its line alone."""
    spec = FleetSpec(aircraft=5, baseline_tasks=32, rework_tasks=20, horizon_days=30)
    fleet = build_fleet(spec)
    initial = _read_and_admit(fleet, tmp_path / "initial")
    assert initial.reconciliation.ok and len(initial.census.by_id) == 260
    terms = {
        (r["CustomerCode"], r["MinorModel"]): Fraction(r["DailyRate"]) * 100
        for r in fleet.iter_rows("econ_term")
    }
    for line, economics in initial.sections["economics"].items():
        key = fleet.aircraft[line]
        assert economics.status == "KNOWN"
        assert economics.cs744_unload == date.fromisoformat(
            next(
                row["CS_OP_UNLOAD"]
                for row in fleet.iter_rows("cs_windows")
                if row["LINE_NUMBER"] == line and row["CONTROL_STATION"] == 744
            )
        )
        if key in terms:
            assert economics.daily_rate_cents == terms[key]
        else:
            assert key in {("QR", 10), ("TK", 10)} and "MODEL_RATE_ESTIMATE" in economics.reasons
    assert initial.gaps_summary["MODEL_RATE_ESTIMATE"] > 0
    kits = defaultdict(list)
    for row in fleet.iter_rows("etracs_active"):
        job = initial.census.job_index[row["LINE_NUMBER"], row["USED_ON"]]
        assert initial.book.unschedulable(job) or initial.book.executable_only_any(job)
        if row["REASON_CODE"] == "LATE_KIT":
            kits[row["ITEM_NUMBER"]].append(row)
    assert any(len({row["LINE_NUMBER"] for row in kit}) == 4 for kit in kits.values())
    assert all(len({row["ETRAC_ECD"] for row in kit}) == 1 for kit in kits.values())

    def blocked(cut):
        return {line for (line, _), job in cut.census.job_index.items() if cut.book.unschedulable(job)}

    def waiting(cut):
        return {
            line for (line, _), job in cut.census.job_index.items() if cut.book.executable_only_any(job)
        }

    assert blocked(initial) == {1201}
    assert waiting(initial) == {1201, 1202, 1203, 1204}
    assert initial.gaps_summary["PART_RELEASE_UNKNOWN"] == 1
    assert initial.gaps_summary["PREDECESSOR_NOT_SCHEDULABLE"] > 0
    assert initial.gaps_summary["PREDECESSOR_NOT_EXECUTABLE"] > 0
    undated = next(row for row in fleet.datasets["etracs_active"]["rows"] if not row["ETRAC_ECD"])
    undated["ETRAC_ECD"] = "2026-10-30"
    revised = _read_and_admit(fleet, tmp_path / "dated")
    assert not blocked(revised) and waiting(revised) == waiting(initial)
    for (line, _), job in initial.census.job_index.items():
        if line != 1201:
            assert revised.book.reasons(job) == initial.book.reasons(job)


def test_stream_is_byte_identical_to_small_compatibility_documents(tmp_path):
    spec = FleetSpec(aircraft=2, baseline_tasks=16, rework_tasks=6, horizon_days=30)
    fleet = build_fleet(spec)
    replica = build_fleet(spec)
    fleet.write(tmp_path)
    for name in fleet.datasets:
        original = (tmp_path / f"{name}.json").read_bytes()
        assert original == canonical_bytes(replica.datasets[name])
        assert bool(replica.datasets[name]["rows"]) != fleet.receipt(name)["certified_empty"]
        for row in fleet.iter_rows(name):
            assert set(row) == set(fleet.columns(name))
    for line in fleet.aircraft:
        days = [
            r
            for r in fleet.iter_rows("cday_op_plan")
            if r["LINE_NUMBER"] == line and r["POSITION"] is not None
        ]
        assert all(r["DAY_STATUS"] == "WORKING" for r in days)
        assert Counter(r["POSITION"] for r in days) == {str(i): 4 for i in range(4)}
        windows = [r for r in fleet.iter_rows("cs_windows") if r["LINE_NUMBER"] == line]
        assert [r["CONTROL_STATION"] for r in windows] == [700, 9901, 9902, 9903, 744]
        assert windows[-1]["CS_OP_UNLOAD"] == windows[-2]["CS_OP_UNLOAD"]
    assert build_fleet(replace(spec, seed=27)).aircraft != fleet.aircraft
    assert build_fleet(replace(spec, late_part_percent=0)).receipt("etracs_active")["certified_empty"]


@pytest.mark.parametrize(
    "invalid",
    [
        {"aircraft": True},
        {"aircraft": 0},
        {"baseline_tasks": 3},
        {"rework_tasks": -1},
        {"staffing": "custom"},
        {"mode": "live"},
        {"late_part_percent": 101},
        {"utilization": 0.9},
        {"first_line": 999999},
        {"open_rework_percent": -1},
    ],
)
def test_invalid_spec(invalid):
    with pytest.raises(ValueError):
        FleetSpec(**invalid)
