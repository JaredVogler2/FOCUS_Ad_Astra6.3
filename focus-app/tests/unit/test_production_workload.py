"""D-37 synthetic task identity, lineage, working dates and inventory volume."""

from collections import Counter
from dataclasses import replace
from datetime import date, timedelta
from itertools import pairwise

import pytest

from focus.calendar import CalendarService, ShiftPolicy, admit_line_calendars
from focus.config import load_settings
from focus.contracts.runs import EvidenceRef
from focus.data.datasets import CaptureResult
from focus.data.graph import build_topology
from focus.data.readiness import DispositionBook
from focus.data.registry import REGISTRY
from focus.data.scope import ScopeConfig, build_census
from focus.data.source_values import canonical_row
from focus.ids import NativeKeyAltered, digest_id
from focus.policy import load_policy_set
from focus.simulation.production_workload import WorkloadProfile, build_workload, position_targets

SMALL = WorkloadProfile(baseline_tasks=12, rework_tasks=4, open_rework_percent=100, network="stress")


@pytest.fixture(scope="module")
def policy():
    return load_policy_set(load_settings({})).planning


@pytest.mark.parametrize(
    ("baseline", "repair", "open_percent", "total", "opened"),
    [
        (4000, 2500, 30, 325000, 237500),
        (4500, 3000, 30, 375000, 270000),
        (4500, 3000, 100, 375000, 375000),
    ],
)
def test_full_50_aircraft_counts_are_measured_from_all_jobs(
    baseline, repair, open_percent, total, opened
):
    fleet = build_workload(
        {line: (8, 9, 10)[line % 3] for line in range(1201, 1251)},
        WorkloadProfile(baseline, repair, open_rework_percent=open_percent, network="stress"),
    )
    data = fleet.measure()
    assert data["aircraft"] == 50 and data["synthetic"]
    assert data["baseline_tasks"] == baseline * 50
    assert data["rework_tasks"] == repair * 50
    assert data["template_tasks"] == baseline * 3
    assert data["template_edges"] == 66000 and data["aircraft_edges"] == 1100000
    assert data["jobs"] == total and data["open_jobs"] == opened
    assert data["open_rework"] == opened - 50 * baseline
    assert data["baseline_by_position"] == (baseline * 50 // 4,) * 4
    assert data["rework_by_position"] == (repair * 50 // 4,) * 4
    for model in (8, 9, 10):
        assert Counter(e.relationship for e in fleet.iter_network(model)) == {"FS": 21560, "SS": 440}
        for template in fleet.templates[model]:
            pred = {p.ordinal for p in template.predecessors}
            assert len(pred) == len(template.predecessors)
            assert all(0 < ordinal < template.ordinal for ordinal in pred)
    keys = set()
    for task in fleet.iter_jobs(1201):
        assert task.key not in keys
        keys.add(task.key)
        if task.rework:
            assert task.parent_key in keys and task.parent_key.line == task.line
        else:
            assert task.parent_key is None
    assert len(keys) == baseline + repair


def test_common_baseline_never_shares_aircraft_state_or_rework_ids():
    mapping = {3807: 9, 1205: 9, 3201: 10}
    fleet = build_workload(mapping, SMALL)
    mapping.clear()
    a, b, c = (tuple(fleet.iter_jobs(line)) for line in (3807, 1205, 3201))
    assert [j.position for j in a if j.rework] == [0, 1, 2, 3]
    for x, y, z in zip(a, b, c, strict=True):
        assert x.key != y.key and x.key.id != y.key.id and x.model == y.model == 9
        assert x.template.model != z.template.model
        if x.rework:
            assert x.native_id != y.native_id and x.parent_soi == x.template.native_id
            assert x.parent_key != y.parent_key
        else:
            assert x.template is y.template and x.native_id == y.native_id
    assert len({j.key for j in fleet.iter_jobs()}) == 48
    assert len({j.native_id for j in fleet.iter_jobs() if j.rework}) == 12
    assert len({j.native_id for j in fleet.iter_jobs() if not j.rework}) == 24
    with pytest.raises(KeyError):
        next(fleet.iter_jobs(1234))


def test_seed_membership_and_status_changes_are_reproducible():
    mapping = {k: 9 for k in range(1201, 1254)}
    fleet = build_workload(mapping, SMALL)
    assert fleet.measure()["aircraft"] == 53
    reverse = build_workload(dict(reversed(mapping.items())), SMALL)
    assert fleet.measure() == reverse.measure()
    assert (
        fleet.measure()["sha256"] != build_workload(mapping, replace(SMALL, seed=1)).measure()["sha256"]
    )
    assert list(fleet.iter_jobs(1222)) == list(build_workload({1222: 9}, SMALL).iter_jobs())
    partial = build_workload(mapping, replace(SMALL, open_rework_percent=50))
    assert partial.measure()["open_rework"] == 106
    for before, after in zip(fleet.iter_jobs(), partial.iter_jobs(), strict=True):
        assert (before.key, before.parent_key) == (after.key, after.parent_key)


def test_existing_census_and_topology_resolve_shared_pnet_and_line_specific_releases(policy):
    fleet = build_workload({1301: 8, 1302: 8, 1303: 10}, replace(SMALL, open_rework_percent=50))
    pnet = tuple(fleet.iter_pnet_rows())
    repairs = tuple(fleet.iter_rework_rows())
    for dataset, rows in (("pnet_dag", pnet), ("neo_graph_rework", repairs)):
        for row in rows:
            _, errors = canonical_row(REGISTRY[dataset], row)
            assert not errors
    jobs = tuple(
        {
            "LINE_NUMBER": v.line,
            "SHOP_ORDER_IDENTIFIER": v.native_id,
            "SHOP_ORDER_STATUS": "AVAILABLE" if v.open else "COMPLETE",
            "TEAM": "PROD-B",
            "MINOR_MODEL_IDENT": str(v.model),
            "PARENT_SOI": v.parent_soi,
            "IS_REWORK": v.rework,
        }
        for v in fleet.iter_jobs()
    )
    census = build_census(
        CaptureResult("master_task_list", "ROWS", jobs), ScopeConfig("DEMO", "787"), policy
    )
    assert set(census.by_id) == {j.key.id for j in fleet.iter_jobs()}
    classes = tuple(
        {
            "LINE_NUMBER": j.line,
            "CHILD_SOI": j.native_id,
            "ROOT_SOI": j.parent_soi,
            "REWORK_CLASS": "NC",
            "DEFECT_ORIGIN_TEAM": "PROD-A",
            "EVIDENCE_REF": j.native_id,
        }
        for j in fleet.iter_jobs()
        if j.rework
    )
    run = digest_id("RUN", ("synthetic", "D-37"))

    def ref(name, ordinal, revision=None):
        return EvidenceRef(
            digest_id("DS", (run, name)),
            ordinal,
            revision,
            "0" * 64,
            "1" * 64,
            "2" * 64,
            None,
            None,
            run,
        )

    graph = build_topology(
        census,
        policy,
        "FIXTURE",
        pnet,
        repairs,
        classes,
        DispositionBook(census),
        {},
        run,
        evidence=ref,
    )
    assert not graph.cycles and not graph.diagnostics
    assert len(graph.rework_links) == 12 and graph.counts["rework_edges"] == 6
    assert len(census.verified_complete) == 6
    expected = {
        (e.predecessor.id, e.successor.id, e.relationship)
        for line in fleet.models
        for e in fleet.iter_edges(line)
    }
    expected.update((t.key.id, t.parent_key.id, "FS") for t in fleet.iter_jobs() if t.rework and t.open)
    assert {(e.pred_job, e.succ_job, e.type) for e in graph.edges} == expected
    assert len(graph.edges) == len(expected) == 66


def _calendar(policy, *, missing=None, conflict=None):
    first = date(2026, 10, 24)
    rows = []
    for line in (1201, 1202):
        for i in range(28):
            day = first + timedelta(days=i)
            if day == missing and line == 1201:
                continue
            # Saturday is working for only one line. Monday the 2nd is a shutdown.
            status = "WORKING"
            if day == date(2026, 11, 2):
                status = "NONWORKING"
            elif day.weekday() >= 5 and (line != 1201 or day != first):
                status = "WEEKEND"
            row = {
                "LINE_NUMBER": line,
                "CALENDAR_DATE": day,
                "LOAD_ID": 1,
                "IS_ACTIVE": True,
                "DAY_STATUS": status,
            }
            rows.append(row)
            if day == conflict and line == 1201:
                rows.append(dict(row, DAY_STATUS="NONWORKING"))
    return CalendarService(
        admit_line_calendars(rows, policy, (1201, 1202)), ShiftPolicy.from_policy(policy), "DEMO"
    )


def test_four_sequential_positions_use_only_the_lines_admitted_working_dates(policy):
    service = _calendar(policy)
    day = date(2026, 10, 24)
    a = position_targets(service, 1201, day)
    b = position_targets(service, 1202, day)
    assert tuple(t.station_hint for t in a) == ("700", None, None, None)
    assert [t.position for t in a] == [0, 1, 2, 3]
    assert (a[0].first_day, a[0].last_day) == (day, date(2026, 10, 28))
    assert (b[0].first_day, b[0].last_day) == (date(2026, 10, 26), date(2026, 10, 29))
    assert b[1].workdays == (
        date(2026, 10, 30),
        date(2026, 11, 3),
        date(2026, 11, 4),
        date(2026, 11, 5),
    )
    assert a[-1].last_day == date(2026, 11, 16)
    assert b[-1].last_day == date(2026, 11, 17)
    for targets in (a, b):
        assert all(len(t.workdays) == 4 for t in targets)
        assert all(t.last_day < u.first_day for t, u in pairwise(targets))
        assert all(service.day_status(t.line, d) == "WORKING" for t in targets for d in t.workdays)


def test_targets_never_bridge_a_calendar_hole_or_extend_dates(policy):
    day = date(2026, 10, 24)
    for kwargs in ({"missing": date(2026, 10, 25)}, {"conflict": date(2026, 10, 28)}):
        service = _calendar(policy, **kwargs)
        with pytest.raises(ValueError, match="CALENDAR_DATE_UNKNOWN"):
            position_targets(service, 1201, day)
        assert len(position_targets(service, 1202, day)) == 4
    with pytest.raises(ValueError, match="CALENDAR_NOT_ADMITTED"):
        position_targets(service, 9999, day)
    with pytest.raises(ValueError, match="CALENDAR_OUT_OF_BOUNDS"):
        position_targets(service, 1202, date(2026, 11, 15))


def test_distribution_station_hints_and_dwell_are_independent_synthetic_parameters(policy):
    profile = replace(
        SMALL, workdays_per_position=2, position_weights=(4, 3, 2, 1), station_hints=(None,) * 4
    )
    fleet = build_workload({1201: 9}, profile)
    assert profile.split(profile.baseline_tasks) == (5, 4, 2, 1)
    assert [r.position for r in fleet.iter_jobs() if r.rework] == [0, 1, 2, 3]
    targets = position_targets(_calendar(policy), 1201, date(2026, 10, 24), profile)
    assert len(targets) == 4 and all(len(t.workdays) == 2 and t.station_hint is None for t in targets)


@pytest.mark.parametrize(
    "kwargs",
    [
        {"baseline_tasks": 3},
        {"rework_tasks": -1},
        {"workdays_per_position": 0},
        {"open_rework_percent": 101},
        {"position_weights": (2, 2, 1)},
        {"position_weights": (1, 0, 2, 3)},
        {"seed": False},
        {"network": "unknown"},
    ],
)
def test_invalid_workload_parameters_fail(kwargs):
    with pytest.raises(ValueError):
        WorkloadProfile(**kwargs)


def test_invalid_input_keys_are_not_truncated_or_upgraded():
    with pytest.raises(ValueError, match="EMPTY_WORKLOAD"):
        build_workload({}, SMALL)
    with pytest.raises(ValueError, match="INVALID_MINOR_MODEL"):
        build_workload({1201: "9"}, SMALL)
    with pytest.raises(NativeKeyAltered):
        build_workload({1201: 9}, SMALL, site="S" * 33)
    with pytest.raises(NativeKeyAltered):
        build_workload({2**31: 9}, SMALL)


@pytest.mark.parametrize("size", [4, 5, 12, 72, 4000, 4207, 4500])
def test_baseline_mixes_two_to_five_local_predecessors_and_successors(size):
    profile = WorkloadProfile(baseline_tasks=size, rework_tasks=0)
    fleet = build_workload({1: 8, 2: 8, 3: 9, 4: 10}, profile)
    for model, tasks in fleet.templates.items():
        before = Counter()
        after = Counter()
        cross_positions = 0
        for edge in fleet.iter_network(model):
            a, b = edge.predecessor, edge.successor
            assert a.model == model == b.model and a.ordinal < b.ordinal
            assert edge.relationship == "FS"
            before[b.ordinal] += 1
            after[a.ordinal] += 1
            cross_positions += a.position != b.position
        assert cross_positions > 0
        for job in tasks:
            i = job.ordinal
            assert before[i] == len({p.ordinal for p in job.predecessors})
            assert before[i] in (0, 2, 3, 4, 5) and after[i] in (0, 2, 3, 4, 5)
            assert before[i] or after[i]
        if size >= 4000:
            assert set(before.values()) == set(after.values()) == {2, 3, 4, 5}
            assert any(
                job.ordinal - pred.ordinal > 3 * 65 for job in tasks for pred in job.predecessors
            )
    assert all(e.predecessor.line == e.successor.line == 2 for e in fleet.iter_edges(2))
    other = build_workload({2: 8}, profile)
    assert fleet.templates[8] == other.templates[8]
