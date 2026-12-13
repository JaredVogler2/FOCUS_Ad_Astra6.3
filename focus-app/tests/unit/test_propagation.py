"""A232. Dependency effects reach a deterministic fixed point across hard partner links."""

from collections import defaultdict
from dataclasses import replace
from random import Random

import pytest

from focus.calendar import site_timezone
from focus.clock import FIXTURE_CLOCK
from focus.config import load_settings
from focus.data import datasets
from focus.data.acquisition import AcquireRequest, Dependencies, acquire_admit, readback
from focus.data.datasets import REGISTRY, CaptureResult, FixtureDatasetReader
from focus.data.fixture_store import FixtureStore
from focus.data.graph import Topology, propagate
from focus.data.graph_admission import INPUTS
from focus.data.readiness import DispositionBook
from focus.data.scope import ScopeConfig, build_census
from focus.data.snapshot_builder import AdmissionContext, admit, build_snapshot
from focus.data.snapshot_store import Snapshots
from focus.data.source_store import Sources
from focus.data.sourcetime import TimezonePolicy
from focus.policy import load_policy_set


@pytest.fixture(scope="module")
def policies():
    return load_policy_set(load_settings({}))


def _inventory(policies, count=10):
    rows = tuple(
        {
            "LINE_NUMBER": 1,
            "SHOP_ORDER_IDENTIFIER": str(i),
            "SHOP_ORDER_STATUS": "COMPLETE" if i == 0 else "AVAILABLE",
            "TEAM": "A",
        }
        for i in range(count)
    )
    census = build_census(
        CaptureResult("master_task_list", "ROWS", rows), ScopeConfig("DEMO", "787"), policies.planning
    )
    return census, tuple(census.job_index[1, str(i)] for i in range(count))


def _topology(ids, arcs, partners):
    def lookup(edges):
        preds = defaultdict(set)
        for a, b in edges:
            preds[ids[b]].add(ids[a])
        return {j: frozenset(p) for j, p in preds.items()}

    return Topology((), (), lookup(arcs), lookup(partners), {}, (), ids, (), {})


def _apply(topo, book):
    return propagate(topo, book, book.census.verified_complete, book.census.label)


def _report(book):
    return {
        job: (
            book[job],
            book.reasons(job),
            book.reasons(job, "executable_only"),
            book.reasons(job, "conditional"),
        )
        for job in book
    }


def test_hard_partners_and_predecessors_propagate_both_flags_without_touching_anchors(policies):
    census, ids = _inventory(policies)
    topo = _topology(ids, [(1, 2), (9, 0), (0, 3), (5, 6)], [(7, 1), (9, 7), (6, 5), (8, 5)])
    book = DispositionBook(census)
    book.add(ids[9], "BLOCKED", "PART_RELEASE_UNKNOWN")
    book.flag_executable_only(ids[8], "PART_NOT_RECEIVED")
    book.flag_conditional(ids[8], "PART_CONDITIONAL")
    assert _apply(topo, book) is book
    for i in [1, 2, 7]:
        assert book.final(ids[i]) == "BLOCKED"
    assert book.reasons(ids[1]) == ("PREDECESSOR_NOT_SCHEDULABLE: 1/7",)
    assert book.final(ids[0]) == "VERIFIED_COMPLETE" and not book.reasons(ids[0])
    for i in [3, 4, 5, 6]:
        assert book.final(ids[i]) == "ADMITTED"
        assert book.executable_only_any(ids[i]) == (i >= 5)
        assert book.conditional_any(ids[i]) == (i >= 5)
    before = _report(book)
    assert _report(_apply(topo, book)) == before


def _dense(topo, book):
    """Slow direct R11.21 reference, with no reverse index or queue."""
    changed = True
    while changed:
        changed = False
        for job in topo.order:
            if job in book.census.verified_complete:
                continue
            preds = topo.hard_preds.get(job, frozenset()) | topo.partners.get(job, frozenset())
            for pred in sorted(preds - book.census.verified_complete, key=book.census.label):
                label = book.census.label(pred)
                if book.unschedulable(pred):
                    changed |= book.add(job, "BLOCKED", f"PREDECESSOR_NOT_SCHEDULABLE: {label}")
                elif book.executable_only_any(pred):
                    changed |= book.flag_executable_only(job, f"PREDECESSOR_NOT_EXECUTABLE: {label}")
                if book.conditional_any(pred):
                    changed |= book.flag_conditional(
                        job, f"PREDECESSOR_CONDITIONAL: predecessor {label} is conditional"
                    )
    return book


def test_sparse_worklist_agrees_with_full_ordered_passes(policies):
    rng = Random(908776)
    census, ids = _inventory(policies, 35)
    for _ in range(25):
        arcs = [tuple(sorted(rng.sample(range(len(ids)), 2))) for _ in range(30)]
        partners = [tuple(rng.sample(range(len(ids)), 2)) for _ in range(40)]
        topo = _topology(ids, arcs, partners)
        slow, fast = DispositionBook(census), DispositionBook(census)
        for b in (slow, fast):
            b.add(ids[1], "EXCLUDED", "SCOPE_EXCLUDED")
            b.add(ids[4], "QUARANTINED", "CYCLE")
            b.add(ids[10], "BLOCKED", "REQUIREMENTS_UNKNOWN")
            b.flag_executable_only(ids[3], "PART_NOT_RECEIVED")
            b.flag_conditional(ids[3], "PART_CONDITIONAL")
            b.flag_conditional(ids[21], "OTHER_CONDITIONAL")
        assert _report(_apply(topo, fast)) == _report(_dense(topo, slow))


def test_long_reverse_partner_chain_and_non_ascii_gap_labels(policies):
    census, ids = _inventory(policies, 2000)
    topo = _topology(ids, [], [(i, i - 1) for i in range(2, len(ids))])
    book = DispositionBook(census)
    book.flag_conditional(ids[-1], "PART_CONDITIONAL")
    propagate(topo, book, census.verified_complete, lambda j: "1/東京" + j)
    assert book.conditional_any(ids[1])
    assert sum(g.code == "PREDECESSOR_CONDITIONAL" for g in book.job_gaps()) == len(ids) - 2


def test_propagation_order_independent(tmp_path, monkeypatch, policies):
    """Twenty shuffles before ordinal assignment must produce the same snapshot bytes."""
    rng = Random(50232)
    cfg = load_settings({})
    reader = FixtureDatasetReader(scope_key=cfg.scope_key, clock=FIXTURE_CLOCK)
    read = datasets.read_fixture

    def shuffled(directory, spec):
        receipt, rows = read(directory, spec)
        if spec.name == "pnet_dag":
            rows.extend(
                [
                    dict(rows[0], IS_HARD="N"),
                    dict(
                        rows[0],
                        PREDECESSOR_SOI="DEMO-1301-A2",
                        SUCCESSOR_SOI="DEMO-1301-FGI",
                        RELATIONSHIP_TYPE="CONCURRENT",
                    ),
                ]
            )
        if spec.name == "master_task_list":
            for r in rows:
                if r["SHOP_ORDER_IDENTIFIER"] == "DEMO-1301-A1":
                    r["SHOP_ORDER_STATUS"] = "ON HOLD"
        rng.shuffle(rows)
        return receipt, rows

    monkeypatch.setattr(datasets, "read_fixture", shuffled)
    store = FixtureStore(tmp_path / "cut")
    repo = Sources(store, clock=FIXTURE_CLOCK)
    deps = Dependencies(cfg, policies, repo, Snapshots(store), reader=reader)
    request = AcquireRequest("fixture", cfg.scope_key, FIXTURE_CLOCK.now(), "graph-232")
    result = acquire_admit(request, deps)
    assert result.outcome == "PROMOTED"
    run = repo.read_run(result.run_id)
    captures = readback(run, repo)
    zones = {d.name: d.source_timezone for d in run.datasets if d.source_timezone}
    tz = TimezonePolicy.from_settings(zones, site_timezone(policies.planning))
    ctx = AdmissionContext(
        run, captures, policies.planning, policies, cfg, tz, run.cutoff, run.mode, admission_revision=5
    )
    expected = build_snapshot(admit(ctx))
    census = expected.census
    job = census.job_index[1301, "DEMO-1301-FGI"]
    assert expected.dispositions.final(job) == "BLOCKED"
    assert "PREDECESSOR_NOT_SCHEDULABLE: 1301/DEMO-1301-A2" in expected.dispositions.reasons(job)
    following = census.job_index[1305, "DEMO-1305-NEXT5"]
    assert expected.dispositions.conditional_any(following)
    assert expected.dispositions.executable_only_any(following)
    assert expected.gaps_summary["EDGE_HARDNESS_DUPLICATE"] == 1
    directory = cfg.app_root / "fixtures" / "inputs" / "manufacturing_demo"
    for _ in range(20):
        recaptured = {
            name: reader.capture(REGISTRY[name], directory, run.cutoff)
            for name in ("master_task_list", *INPUTS)
        }
        actual = build_snapshot(admit(replace(ctx, captures={**captures, **recaptured})))
        assert _report(actual.dispositions) == _report(expected.dispositions)
        assert actual.payload.raw == expected.payload.raw
        assert actual.id == expected.id
