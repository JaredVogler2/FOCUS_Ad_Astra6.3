"""Synthetic repair distributions and CS722 position evidence across release cuts."""

from collections import Counter
from dataclasses import replace
from datetime import date, timedelta

import pytest

from focus.codec import canonical_bytes
from focus.data.fullscale_fixture import FleetSpec, build_fleet
from focus.data.registry import REGISTRY
from focus.sim.runner import _fleet_profile, _identity
from focus.simulation.production_workload import WorkloadProfile, build_workload
from tests.unit.test_fullscale_fixture import _read_and_admit

# Equal counts catch accidental use of the repair split for baseline. Uneven repairs
# shift the four-day cohort offsets so stale offsets also affect order and kit visibility.
SPEC = FleetSpec(
    aircraft=1,
    baseline_tasks=32,
    rework_tasks=32,
    rework_weights=(0, 3, 22, 7),
    cs722_profile=True,
    release_lead_days=0,
    late_part_percent=100,
    etrac_dates="complete",
    horizon_days=45,
)


def test_legacy_experiments_retain_default_fingerprints_and_station_labels():
    for network, digest in [
        ("interwoven", "9ae331557d65a4a5cbc755bfc3e7a344e9ba03d3f3f3aad3f1b381ea81264100"),
        ("stress", "fc91d99ecffbc775171debb89107306ac7b39c6dec52c54d8cba3338ddc0af63"),
    ]:
        profile = WorkloadProfile(32, 32, network=network)
        assert "rework_weights" not in profile.parameters()
        assert build_workload({1201: 9}, profile).measure()["sha256"] == digest
    assert FleetSpec().stations == (700, 9901, 9902, 9903)
    assert FleetSpec(mode="reference").stations == (740, 741, 742, 743)
    assert _identity(_fleet_profile(FleetSpec())) == (
        "8528a33df6298e56cc840b12cbfd63aad96e1cd382c4f530dc801f4ec5fb1b2a"
    )
    nonuniform = WorkloadProfile(12, 4, position_weights=(4, 3, 2, 1))
    assert nonuniform.rework_split() == nonuniform.split(4) == (1, 1, 1, 1)


@pytest.mark.parametrize(
    "count,weights,expected",
    [
        (0, (0, 0, 3, 7), (0, 0, 0, 0)),
        (1, (0, 0, 3, 7), (0, 0, 0, 1)),
        (7, (0, 0, 1, 1), (0, 0, 4, 3)),
        (7, (1, 1, 5, 3), (1, 1, 3, 2)),
        (3000, (3, 7, 35, 55), (90, 210, 1050, 1650)),
    ],
)
def test_exact_repair_counts_and_ties_are_per_aircraft(count, weights, expected):
    profile = WorkloadProfile(32, count, rework_weights=weights)
    assert profile.rework_split() == expected
    work = build_workload({1201: 9, 1202: 9}, profile)
    for line in work.models:
        jobs = list(work.iter_jobs(line))
        parents = {job.key: job for job in jobs if not job.rework}
        repairs = [job for job in jobs if job.rework]
        amounts = Counter(job.position for job in repairs)
        assert tuple(amounts[i] for i in range(4)) == expected
        assert len(repairs) == count
        assert all(parents[job.parent_key].position == job.position for job in repairs)


def test_position_label_and_rework_distribution_are_independent():
    old = replace(SPEC, rework_weights=None, cs722_profile=None)
    named = replace(old, cs722_profile=True)
    weighted = replace(old, rework_weights=SPEC.rework_weights)
    assert named.profile.rework_split() == (8, 8, 8, 8)
    assert named.profile.station_hints == ("700", "9901", "722", "9903")
    assert weighted.stations == old.stations
    assert weighted.profile.rework_split() == SPEC.profile.rework_split() == (0, 3, 22, 7)
    assert SPEC.profile.parameters()["rework_weights"] == SPEC.rework_weights
    assert len({_identity(_fleet_profile(s)) for s in (old, named, weighted, SPEC)}) == 4
    original = build_workload({1201: 9}, old.profile)
    current = build_workload({1201: 9}, SPEC.profile)
    assert original.templates == current.templates
    assert list(original.iter_edges(1201)) == list(current.iter_edges(1201))
    for before, after in zip(original.iter_jobs(), current.iter_jobs(), strict=True):
        assert (before.key, before.open) == (after.key, after.open)
        if not before.rework:
            assert before == after


def _fact(name, row):
    clock = REGISTRY[name].row_clock_column
    return name, canonical_bytes({k: v for k, v in row.items() if k != clock})


def test_cohort_offsets_match_ordered_station_loads_and_all_linked_arrivals():
    fleet = build_fleet(SPEC)
    windows = list(fleet.iter_rows("cs_windows"))
    assert [r["CONTROL_STATION"] for r in windows] == [700, 9901, 722, 9903, 744]
    assert [r["CS_OP_LOAD"] for r in windows] == [
        "2026-10-26",
        "2026-10-30",
        "2026-11-05",
        "2026-11-11",
        "2026-11-16",
    ]
    linked = tuple(fleet.datasets.generators)

    def source(cut):
        return Counter(_fact(name, row) for name in linked for row in cut.iter_rows(name))

    seen = source(fleet)
    previous = fleet.cut_date
    assert fleet.inventory_summary()["rework_jobs"] == 0
    for days, expected in [
        (4, (0, 1, 0, 0)),  # CS9901 opens Friday.
        (6, (0, 1, 0, 0)),  # No weekend writes during the daylight saving transition.
        (9, (0, 3, 0, 0)),
        (10, (0, 3, 6, 0)),  # CS722 follows CS9901 even with a lower numeric code.
        (15, (0, 3, 22, 0)),
        (21, (0, 3, 22, 7)),
    ]:
        cut = build_fleet(SPEC, cutoff=fleet.cutoff + timedelta(days=days))
        delta = Counter(_fact(n, row) for n, row in fleet.iter_arrivals(previous, cut.cut_date))
        assert not seen & delta
        seen.update(delta)
        assert seen == source(cut)
        stations = cut.inventory_summary()["lines"][0]["stations"]
        assert tuple(row["rework_jobs"] for row in stations) == expected
        orders = {r["SHOP_ORDER_IDENTIFIER"]: r for r in cut.iter_rows("master_task_list")}
        parts = {r["USED_ON"]: r for r in cut.iter_rows("etracs_active")}
        assert orders.keys() == parts.keys()
        for key, order in orders.items():
            assert parts[key]["RECORD_ID"] == order["RECORD_KEY"]
            assert parts[key]["ETRAC_ECD"]
            if order["IS_REWORK"]:
                parent = orders[order["PARENT_SOI"]]
                assert order["CURRENT_CONTROL_STATION"] == parent["CURRENT_CONTROL_STATION"]
        previous = cut.cut_date
    assert {r["RECORD_KEY"] for r in orders.values()} == set(range(1, 65))


def test_admission_resolves_cs722_and_preserves_separate_delivery_gate(tmp_path):
    fleet = build_fleet(replace(SPEC, release_lead_days=30, late_part_percent=20))
    later = build_fleet(fleet.spec, cutoff=fleet.cutoff + timedelta(days=10))
    report = _read_and_admit(later, tmp_path)
    assert report.reconciliation.ok
    facts = report.sections["cs_facts"].cs_facts
    assert facts[1201, "9901"].cs_op_load == date(2026, 10, 30)
    assert facts[1201, "722"].cs_op_load == date(2026, 11, 5)
    assert facts[1201, "722"].load_ref_pos == "2"
    assert facts[1201, "744"].is_due_station and not facts[1201, "722"].is_due_station
    assert report.sections["economics"][1201].cs744_unload == date(2026, 11, 16)
    assert len(report.census.by_id) == 32 + 3 + 6


@pytest.mark.parametrize("bad", [(0, 0, 0, 0), (0, 0, 1), (0, -1, 2, 5), (True, 2, 3, 4), [1, 2, 3, 4]])
def test_invalid_weights_are_rejected_at_construction(bad):
    for profile in (FleetSpec, WorkloadProfile):
        with pytest.raises(ValueError, match="INVALID_REWORK_WEIGHTS"):
            profile(rework_weights=bad)


@pytest.mark.parametrize("bad", [False, 0, 1, "true", 722])
def test_station_override_requires_explicit_true(bad):
    with pytest.raises(ValueError, match="INVALID_FLEET_SPEC"):
        FleetSpec(cs722_profile=bad)


def test_reference_profile_is_fixed():
    with pytest.raises(ValueError, match="INVALID_FLEET_SPEC"):
        FleetSpec(mode="reference", cs722_profile=True)
    with pytest.raises(ValueError, match="INVALID_FLEET_SPEC"):
        FleetSpec(mode="reference", rework_weights=(1, 1, 5, 5))


def test_floor_runner_accepts_the_cs722_scenario(tmp_path, monkeypatch, capsys):
    from focus.sim import runner

    def capture(db, *, fleet, **kwargs):
        assert db == tmp_path / "fleet.db"
        assert fleet.stations == (700, 9901, 722, 9903)
        assert fleet.profile.split(4500) == (1125,) * 4
        assert fleet.profile.rework_split() == (300, 300, 1200, 1200)
        assert fleet.release_lead_days == 30 and fleet.etrac_dates == "complete"
        return {"repeatable": True}

    monkeypatch.setattr(runner, "simulate", capture)
    runner.main(
        [
            "--db",
            str(tmp_path / "fleet.db"),
            "--release-lead-days",
            "30",
            "--cs722",
            "--rework-weights",
            "1",
            "1",
            "4",
            "4",
            "--complete-etrac",
        ]
    )
    assert capsys.readouterr().out.strip() == '{"repeatable":true}'


@pytest.mark.parametrize(
    "options",
    [
        ["--rework-weights", "0", "0", "0", "0"],
        ["--rework-weights", "0", "0", "-1", "2"],
        ["--mode", "reference", "--cs722"],
        ["--mode", "reference", "--complete-etrac"],
        ["--mode", "reference", "--rework-weights", "1", "1", "4", "4"],
    ],
)
def test_invalid_floor_scenarios_leave_no_database(tmp_path, options):
    from focus.sim import runner

    path = tmp_path / "unused.db"
    with pytest.raises(SystemExit) as error:
        runner.main(["--db", str(path), *options])
    assert error.value.code == 2
    assert not path.exists()
