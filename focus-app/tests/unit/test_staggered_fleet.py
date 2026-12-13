"""Synthetic release windows, carryover and the source-level inventory contract."""

from collections import Counter
from dataclasses import replace
from datetime import UTC, date, datetime, timedelta
from hashlib import sha256

import pytest

from focus.data.fullscale_fixture import FleetSpec, build_fleet, build_staggered_fixture
from focus.data.registry import REGISTRY
from focus.data.scale_fixture import CUTOFF
from tests.unit.test_fullscale_fixture import _read_and_admit


@pytest.mark.parametrize(
    ("mode", "expected"),
    [
        ("owner", "bad3497e8a991bfc18a771e85fabf47072ac307ef70438f79b7d9cd52dd6f48f"),
        ("reference", "70546de802cf1fe1ab3daa43826ad24b9184dec995960b8ef49501023652a4cd"),
    ],
)
def test_existing_stress_sources_unchanged(tmp_path, mode, expected):
    """Pinned before adding release windows. All filenames, receipts, columns and row bytes."""
    spec = FleetSpec(aircraft=3, baseline_tasks=40, rework_tasks=24, horizon_days=65, mode=mode)
    fleet = build_fleet(spec)
    fleet.write(tmp_path)
    digest = sha256()
    for path in sorted(tmp_path.glob("*.json")):
        digest.update(path.name.encode())
        digest.update(path.read_bytes())
    assert digest.hexdigest() == expected
    totals = fleet.inventory_summary()
    assert totals["all_jobs"] == spec.aircraft * spec.jobs_per_line
    assert totals["open_jobs"] == spec.aircraft * spec.open_per_line


def test_full_owner_inventory_visible_at_cut_is_a_subset_with_open_work_on_every_line():
    fleet = build_staggered_fixture(50)
    summary = fleet.inventory_summary()
    assert summary["visible_aircraft"] == len(summary["lines"]) == 50
    assert summary["all_jobs"] == summary["open_jobs"] == 214_697
    assert summary["baseline_jobs"] == 189_000 and summary["rework_jobs"] == 25_697
    assert len(fleet.affected) == 40 and sum(fleet.affected.values()) == 34_394
    assert "master_task_list" in fleet.datasets.generators
    day = date(2026, 10, 26)
    for i, line in enumerate(summary["lines"]):
        assert line["line"] == 1201 + i
        assert [row["station"] for row in line["stations"]] == [700, 9901, 9902, 9903]
        for position, row in enumerate(line["stations"]):
            start = -12 + 34 * i // 49 + 4 * position
            week, weekday = divmod(start, 5)
            when = day + timedelta(weeks=week, days=weekday)
            assert row["load_date"] == when.isoformat()
            assert row["baseline_jobs"] == (1125 if (when - day).days <= 30 else 0)
            assert row["rework_jobs"] == sum(
                size for j, size in enumerate((188, 188, 187, 187)) if start + j <= 0
            )
            assert row["all_jobs"] == row["open_jobs"] == row["baseline_jobs"] + row["rework_jobs"]
    assert max(row["CALENDAR_DATE"] for row in fleet.iter_rows("cday_op_plan")) == "2027-02-22"


def test_solo_and_configurable_lead_keep_calendar_roster_and_master_templates():
    fleet = build_staggered_fixture(1)
    summary = fleet.inventory_summary()
    assert fleet.starts[1201][0] == fleet.cut_date == date(2026, 10, 26)
    assert summary["baseline_jobs"] == 4500 and summary["rework_jobs"] == 188
    short = build_staggered_fixture(1, lead_days=0)
    assert short.inventory_summary()["all_jobs"] == 1125 + 188
    assert short.starts == fleet.starts
    full = build_fleet(replace(fleet.spec, release_lead_days=None))
    assert short.members_per_shift == fleet.members_per_shift == full.members_per_shift
    for name in ("shift_roster", "mechanic_certs", "pnet_dag"):
        for a, b, c in zip(
            short.iter_rows(name), fleet.iter_rows(name), full.iter_rows(name), strict=True
        ):
            assert a == b == c


def test_complete_etrac_source_preserves_every_kit_and_only_reveals_withheld_dates():
    spec = FleetSpec(aircraft=10, baseline_tasks=32, rework_tasks=16, release_lead_days=30)
    original = build_fleet(spec)
    complete = build_fleet(replace(spec, etrac_dates="complete"))
    assert original.affected == complete.affected
    assert original.inventory_summary() == complete.inventory_summary()
    changed = []
    for before, after in zip(
        original.iter_rows("etracs_active"), complete.iter_rows("etracs_active"), strict=True
    ):
        assert date.fromisoformat(after["ETRAC_ECD"])
        if before["ETRAC_ECD"] is None:
            assert after["REASON_CODE"] == "LATE_PART"
            assert before == dict(after, ETRAC_ECD=None)
            changed.append(after["ITEM_NUMBER"])
        else:
            assert before == after
    assert "SINGLE-1201-2" in changed
    assert not list(complete.iter_rows("part_events"))
    # Later source arrivals keep the same dates and never fabricate receipts.
    later = build_fleet(complete.spec, cutoff=CUTOFF + timedelta(days=52))
    visible = {r["RECORD_ID"]: r["ETRAC_ECD"] for r in complete.iter_rows("etracs_active")}
    for name, row in complete.iter_arrivals(complete.cut_date, later.cut_date):
        if name == "etracs_active":
            assert row["RECORD_ID"] not in visible
            visible[row["RECORD_ID"]] = row["ETRAC_ECD"]
    assert visible and all(visible.values())
    assert visible == {r["RECORD_ID"]: r["ETRAC_ECD"] for r in later.iter_rows("etracs_active")}


@pytest.mark.parametrize("bad", (True, False, "fallback", "COMPLETE", 1))
def test_complete_etrac_is_an_explicit_owner_experiment_only(bad):
    with pytest.raises(ValueError, match="INVALID_FLEET_SPEC"):
        build_staggered_fixture(5, etrac_dates=bad)


def test_reference_experiment_keeps_undated_controls():
    with pytest.raises(ValueError, match="INVALID_FLEET_SPEC"):
        FleetSpec(mode="reference", etrac_dates="complete")


def test_calendar_days_and_midnight_at_site_after_fall_back():
    # Last CS700 load Nov 25, released 23 calendar days earlier at Nov 2 midnight EST.
    spec = FleetSpec(aircraft=2, baseline_tasks=19, rework_tasks=11, release_lead_days=23)
    midnight = datetime(2026, 11, 2, 5, tzinfo=UTC)
    before = build_fleet(spec, cutoff=midnight - timedelta(seconds=1))
    after = build_fleet(spec, cutoff=midnight)
    assert before.cut_date == date(2026, 11, 1) and after.cut_date == date(2026, 11, 2)
    assert before.starts == after.starts
    assert before.inventory_summary()["lines"][1]["all_jobs"] == 0
    later = after.inventory_summary()["lines"][1]
    assert later["all_jobs"] == later["baseline_jobs"] == 5
    assert later["rework_jobs"] == 0


def _master(fleet):
    rows = {}
    for row in fleet.iter_rows("master_task_list"):
        assert row["SHOP_ORDER_STATUS"] == "AVAILABLE"
        assert row["ACT_START"] is row["ACT_COMP"] is None
        key = row["LINE_NUMBER"], row["SHOP_ORDER_IDENTIFIER"]
        assert key not in rows
        rows[key] = row
    assert len({r["RECORD_KEY"] for r in rows.values()}) == len(rows)
    return rows


def _unchanged(fleet, name):
    """Compare source content apart from the clock of the new pull."""
    clock = REGISTRY[name].row_clock_column
    return [tuple((k, v) for k, v in row.items() if k != clock) for row in fleet.iter_rows(name)]


def _assert_links(fleet, master):
    def keys(name, column):
        return {(r["LINE_NUMBER"], r[column]) for r in fleet.iter_rows(name)}

    repairs = {identity for identity, row in master.items() if row["IS_REWORK"]}
    assert keys("flow_budget", "JOB_NUMBER") == master.keys()
    assert keys("buyoff_plan", "SHOP_ORDER_IDENTIFIER") == master.keys()
    assert keys("soi_cert_requirements", "SOI_ID") == master.keys()
    buyoffs = {
        (row["LINE_NUMBER"], row["SHOP_ORDER_IDENTIFIER"]): row["IN_PROCESS_QUALITY_INSP"]
        for row in fleet.iter_rows("buyoff_plan")
        if row["IN_PROCESS_QUALITY_INSP"]
    }
    assert Counter((r["LINE_NUMBER"], r["SOI"]) for r in fleet.iter_rows("inspection_holds")) == buyoffs
    for name, parent in (("neo_graph_rework", "PARENT_SOI"), ("rework_classification", "ROOT_SOI")):
        assert keys(name, "CHILD_SOI") == repairs
        for r in fleet.iter_rows(name):
            line = r["LINE_NUMBER"]
            child = master[line, r["CHILD_SOI"]]
            assert child["PARENT_SOI"] == r[parent]
            root = master[line, r[parent]]
            assert not root["IS_REWORK"]
            assert root["CURRENT_CONTROL_STATION"] == child["CURRENT_CONTROL_STATION"]
            if name == "neo_graph_rework":
                assert r["CHILD_STATUS"] == child["SHOP_ORDER_STATUS"]
    shortages = list(fleet.iter_rows("etracs_active"))
    assert Counter(row["LINE_NUMBER"] for row in shortages) == fleet.affected
    for row in shortages:
        key = row["LINE_NUMBER"], row["USED_ON"]
        assert row["RECORD_ID"] == master[key]["RECORD_KEY"]
    if fleet.spec.late_part_percent == 100:
        assert keys("etracs_active", "USED_ON") == master.keys()
        assert len(shortages) == len(master)


@pytest.mark.parametrize("late", (20, 100))
def test_successive_pulls_only_reveal_written_work_and_its_records(late):
    spec = FleetSpec(
        aircraft=5, baseline_tasks=53, rework_tasks=31, release_lead_days=30, late_part_percent=late
    )
    now = build_fleet(spec)
    future = build_fleet(spec, cutoff=datetime(2026, 12, 17, 10, 40, tzinfo=UTC))
    assert now.starts == future.starts and now.aircraft == future.aircraft
    for name in ("cs_windows", "cday_op_plan", "shift_roster", "mechanic_certs", "pnet_dag"):
        assert _unchanged(now, name) == _unchanged(future, name)
    early, later = _master(now), _master(future)
    assert early.keys() < later.keys()
    assert len(later) == spec.jobs_per_line * spec.aircraft
    for key, row in early.items():
        assert row["RECORD_KEY"] == later[key]["RECORD_KEY"]
        assert row["PARENT_SOI"] == later[key]["PARENT_SOI"]
    _assert_links(now, early)
    _assert_links(future, later)
    assert set(_unchanged(now, "etracs_active")) < set(_unchanged(future, "etracs_active"))


def test_no_unwritten_repairs_over_weekend_and_empty_receipts():
    spec = FleetSpec(aircraft=1, baseline_tasks=16, rework_tasks=32, release_lead_days=0)
    # The first station starts Monday, the next Friday. Weekend writes wait for Monday.
    counts = []
    for day in (-1, 0, 1, 2, 3, 4, 5, 6, 7):
        fleet = build_fleet(spec, cutoff=CUTOFF + timedelta(days=day))
        counts.append(fleet.inventory_summary()["rework_jobs"])
        for name in ("neo_graph_rework", "rework_classification"):
            assert fleet.receipt(name)["certified_empty"] == (day < 0)
    assert counts == [0, 2, 4, 6, 8, 10, 10, 10, 12]


@pytest.mark.parametrize("cutoff", (CUTOFF, datetime(2026, 11, 2, 10, 40, tzinfo=UTC)))
def test_admission_reconciles_every_visible_job_at_separate_cuts(tmp_path, cutoff):
    spec = FleetSpec(
        aircraft=3, baseline_tasks=32, rework_tasks=20, release_lead_days=30, horizon_days=65
    )
    fleet = build_fleet(spec, cutoff=cutoff)
    report = _read_and_admit(fleet, tmp_path)
    assert report.reconciliation.ok
    admitted = {(job.key.line, job.key.native_id) for job in report.census.by_id.values()}
    assert admitted == _master(fleet).keys()
    assert len(report.census.by_id) == fleet.inventory_summary()["all_jobs"]
    assert not any("STALE" in gap or "INVALID" in gap for gap in report.gaps_summary)


@pytest.mark.parametrize("lead", [True, -1, 30.0, "30", None])
def test_explicit_stagger_requires_nonnegative_whole_day_lead(lead):
    with pytest.raises(ValueError):
        build_staggered_fixture(1, lead_days=lead)


def test_reference_mode_and_stress_cut_are_fixed():
    with pytest.raises(ValueError):
        FleetSpec(mode="reference", release_lead_days=30)
    with pytest.raises(ValueError, match="CUTOFF_REQUIRES"):
        build_fleet(FleetSpec(), cutoff=CUTOFF + timedelta(days=1))
    with pytest.raises(ValueError, match="INSUFFICIENT"):
        build_staggered_fixture(2, cutoff=CUTOFF + timedelta(days=120))


@pytest.mark.parametrize("n", [0, 1, 3, 31, 55])
def test_generated_jobs_match_reference_without_building_hidden_orders(monkeypatch, n):
    from focus.simulation import production_workload

    spec = FleetSpec(aircraft=5, baseline_tasks=53, rework_tasks=n, release_lead_days=22)
    fleet = build_fleet(spec)
    task = production_workload.Task
    built = []

    def observe(*args):
        built.append(args[2])
        return task(*args)

    monkeypatch.setattr(production_workload, "Task", observe)
    for line in fleet.aircraft:
        all_jobs = list(enumerate(fleet.workload.iter_jobs(line)))
        for days in (0, 1, 2, 3, 4, 7, 30, 70):
            gates = fleet._release_windows(fleet.cut_date + timedelta(days=days))
            for only_repairs in (True, False):
                built.clear()
                observed = list(
                    fleet.workload.iter_released_jobs(line, gates[line], repairs_only=only_repairs)
                )
                expected = [
                    (i, job)
                    for i, job in all_jobs
                    if (not only_repairs or job.rework) and fleet._visible(i, job, gates)
                ]
                assert observed == expected
                assert built == [t.native_id for _, t in expected]
