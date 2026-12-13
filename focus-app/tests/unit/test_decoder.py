"""Admitted synthetic cuts and exact-search oracles for the named decoder."""

from dataclasses import replace
from datetime import UTC, datetime
from random import Random
from shutil import copytree
from unittest.mock import patch

import pytest

from focus.clock import FixedClock
from focus.codec import canonical_bytes, strict_loads
from focus.config import load_settings
from focus.data.acquisition import AcquireRequest, Dependencies, acquire_admit
from focus.data.fixture_store import FixtureStore
from focus.data.scale_fixture import build_scale_fixture
from focus.data.snapshot_builder import rebuild_from_run
from focus.data.snapshot_store import Snapshots
from focus.data.source_store import Sources
from focus.engine.max.optimizer.greedy import Decoder, DecodeResult, DefendedTask
from focus.engine.max.optimizer.neighborhoods import PriorityState
from focus.engine.max.optimizer.orchestrator import MaxOptimizer
from focus.engine.max.optimizer.slots import Bounds, SlotSearch
from focus.engine.model import EngineContext
from focus.engine.projections import project_candidate
from focus.ids import digest_id
from focus.policy import load_policy_set
from focus.timebase import to_minute
from focus.validation.plan import validate
from tests.integration.test_economic_steering import steering_context
from tests.unit.test_engine_context import S1, _edge, _phase, _variant, snapshot

__all__ = ["snapshot"]


def _small_source(jobs):
    """Trim source rows before admission so the requested conflicts stand alone."""
    fixture = build_scale_fixture(5)
    rows = {k: doc["rows"] for k, doc in fixture.datasets.items()}
    lines = {int(j.split("-")[1]) for j in jobs}
    for name, field in (
        ("flow_budget", "JOB_NUMBER"),
        ("master_task_list", "SHOP_ORDER_IDENTIFIER"),
        ("soi_cert_requirements", "SOI_ID"),
        ("buyoff_plan", "SHOP_ORDER_IDENTIFIER"),
    ):
        rows[name][:] = [row for row in rows[name] if row[field] in jobs]
    for name in ("scope_receipt", "cs_windows", "cday_op_plan"):
        rows[name][:] = [row for row in rows[name] if row["LINE_NUMBER"] in lines | {None}]
    for name in (
        "pnet_dag",
        "etracs_active",
        "part_events",
        "neo_graph_rework",
        "rework_classification",
        "inspection_holds",
        "attendance_shift",
    ):
        rows[name].clear()
    return fixture, rows


def _admit(root, fixture, *, wait=False):
    cfg = load_settings({})
    if wait:
        copytree(cfg.app_root / "fixtures/policies", root / "fixtures/policies")
        path = root / "fixtures/policies/rebuild-v1.json"
        doc = strict_loads(path.read_bytes())
        doc["values"]["qa.crew_during_ip"]["value"] = "WAIT"
        doc["revision"] += 1
        path.write_bytes(canonical_bytes(doc))
        cfg = replace(cfg, app_root=root)
    policies = load_policy_set(cfg)
    request = AcquireRequest("fixture", cfg.scope_key, fixture.cutoff, "tiny", scenario="tiny")
    for document in fixture.datasets.values():
        document["receipt"]["certified_empty"] = not document["rows"]
    fixture.write(root / "fixtures/inputs/tiny")
    store = FixtureStore(root / "journal")
    sources = Sources(store, clock=FixedClock(fixture.cutoff))
    deps = Dependencies(replace(cfg, app_root=root), policies, sources, Snapshots(store))
    result = acquire_admit(request, deps)
    assert result.head_moved, result
    cut = rebuild_from_run(
        result.run_id, sources, deps.policy, request.code_ref, settings=cfg, policy_set=policies
    )
    assert cut.id == result.snapshot_id
    return EngineContext.build(cut, cut.policy)


def _decode(ctx, **kwargs):
    return Decoder(ctx, PriorityState().priority(ctx), **kwargs).run()


def _check(ctx, decoded):
    evaluation = MaxOptimizer(ctx, max_moves=0).evaluate(decoded)
    plan = project_candidate(ctx, evaluation, receipt={})
    return validate(ctx.snapshot, ctx.policy, plan, kind="PATH")


@pytest.fixture(scope="module")
def small(tmp_path_factory):
    return steering_context(tmp_path_factory.mktemp("decoder")).snapshot


def test_a26_in_progress_keeps_incoming_edge(snapshot):
    ctx = EngineContext.build(snapshot, snapshot.policy)
    earlier = _phase(ctx, 1304, "PRE4")
    release = ctx.job_phases[earlier.job][-1]
    continuation = _phase(ctx, 1304, "ROOT4")
    assert ctx.jobs[continuation.job].status == "IN WORK"
    assert continuation.elapsed_minutes == 60
    assert ctx.job_floor(earlier.job)[0] == to_minute(datetime(2026, 10, 28, 4, tzinfo=UTC))
    assert release.id in {e.pred for e in ctx.preds[continuation.id]}
    for priority in (
        PriorityState().priority(ctx),
        PriorityState({continuation.job: -1}).priority(ctx),
        PriorityState().priority(ctx, {continuation.id: 1000000}),
    ):
        d = Decoder(ctx, priority).run()
        assert d.placements[continuation.id].start >= d.placements[release.id].end
        check = _check(ctx, d)
        assert check.valid and check.check_counts["V2"] and not check.required_skips, check.violations


def test_predecessor_unplaced_propagates(small):
    ctx = EngineContext.from_snapshot(small)
    a, b = (_phase(ctx, 1301, name) for name in ("A1", "A2"))
    ctx._placeability[a.job] = replace(
        ctx.placeability(a.job),
        placeable=False,
        reasons=("DURATION_UNAVAILABLE: no positive standard",),
    )
    d = _decode(ctx)
    assert d.deferred[b.id].startswith(
        f"PREDECESSOR_UNPLACED: {ctx.job_chain[a.job][-1]} (DURATION_UNAVAILABLE"
    )
    assert set(d.placements).isdisjoint((*ctx.job_chain[a.job], *ctx.job_chain[b.job]))


def test_cycle_never_resolved_by_deletion(small):
    ctx = EngineContext.from_snapshot(small)
    a, b, c = (_phase(ctx, line, name) for line, name in ((1301, "A1"), (1301, "A2"), (1302, "B1")))
    graph = small.sections["graph"]
    cycle = _edge(a, b, "FS"), _edge(b, c, "FS"), _edge(c, a, "FS")
    ctx = EngineContext.from_snapshot(_variant(small, graph=replace(graph, edges=graph.edges + cycle)))
    d = _decode(ctx)
    assert not d.placements
    for edge in cycle:
        assert edge in ctx.preds[edge.succ]
        assert d.deferred[edge.succ].startswith("PREDECESSOR_CYCLE_OR_UNRESOLVED")


@pytest.mark.parametrize("mode", ["REQUIRED_OVERLAP", "NO_OVERLAP", "SAME_START"])
def test_concurrency_is_a_readiness_dependency_and_a_time_bound(small, mode):
    # B is the first choice in the priority key but must wait for A to be
    # assigned. Only one person can do both jobs, so overlap is impossible.
    ctx = EngineContext.from_snapshot(small)
    a, b = _phase(ctx, 1301, "A1"), _phase(ctx, 1302, "B1")
    kind = "NONCONCURRENT" if mode == "NO_OVERLAP" else "CONCURRENT"
    partner = _edge(a, b, kind, 99, mode=mode)
    graph = small.sections["graph"]
    ctx = EngineContext.from_snapshot(
        _variant(small, graph=replace(graph, edges=graph.edges + (partner,)))
    )
    d = Decoder(ctx, PriorityState({b.job: -1}).priority(ctx)).run()
    assert next(iter(d.placements)) == a.id
    if mode == "NO_OVERLAP":
        assert d.placements[b.id].start == d.placements[a.id].end + ctx.travel.changed_aircraft_minutes
    else:
        assert b.id not in d.placements and d.deferred[b.id] == "CONCURRENCY_UNMET"


@pytest.mark.parametrize("mode", ["REQUIRED_OVERLAP", "SAME_START"])
def test_two_separate_crews_meet_hard_concurrency(snapshot, mode):
    ctx = EngineContext.from_snapshot(snapshot)
    a, b = _phase(ctx, 1301, "A1"), _phase(ctx, 1303, "PU3")
    graph = snapshot.sections["graph"]
    partner = _edge(a, b, "CONCURRENT", mode=mode)
    ctx = EngineContext.from_snapshot(
        _variant(snapshot, graph=replace(graph, edges=graph.edges + (partner,)))
    )
    d = Decoder(ctx, PriorityState({b.job: -2, a.job: -1}).priority(ctx)).run()
    first, second = d.placements[a.id], d.placements[b.id]
    assert first.start == second.start < first.end
    assert set(first.crew).isdisjoint(second.crew)
    receipt = _check(ctx, d)
    assert receipt.valid and not receipt.required_skips, receipt.violations


@pytest.mark.parametrize(("kind", "lag"), [("SS", 43), ("FS", -15), ("SF", 130), ("FF", -10)])
def test_signed_predecessor_bounds(small, kind, lag):
    ctx = EngineContext.from_snapshot(small)
    a, b = _phase(ctx, 1301, "A1"), _phase(ctx, 1302, "B1")
    graph = small.sections["graph"]
    ctx = EngineContext.from_snapshot(
        _variant(small, graph=replace(graph, edges=graph.edges + (_edge(a, b, kind, lag),)))
    )
    decoder = Decoder(ctx, PriorityState().priority(ctx))
    decoded = decoder.run()
    bounds, _ = decoder._bounds(b, set())
    pred = decoded.placements[a.id]
    expected = (pred.start if kind[0] == "S" else pred.end) + lag
    assert (bounds.start if kind[1] == "S" else bounds.end) == expected


def test_forecast_labels_virtual_support_and_executable_excludes_it(snapshot):
    actual = EngineContext.from_snapshot(snapshot)
    forecast = EngineContext.from_snapshot(snapshot, "FORECAST")
    support = _phase(actual, 1306, "TST6A")
    child = _phase(actual, 1305, "CHILD5")
    follow = _phase(actual, 1305, "NEXT5")
    executable = _decode(actual)
    assert support.id in executable.deferred and support.id not in executable.placements
    assert "PART_NOT_RECEIVED" in executable.deferred[child.id]
    assert "PREDECESSOR_UNPLACED" in executable.deferred[follow.id]
    d = _decode(forecast)
    virtual = d.placements[support.id]
    assert virtual.conditional and "VIRTUAL_SUPPORT_POOL" in virtual.notes
    (floor,) = d.milestones.values()
    for ident in (child.id, follow.id):
        placed = d.placements[ident]
        assert placed.start >= floor and "DATE_ONLY_ECD_FLOOR" in placed.notes
    for context, decoded in ((actual, executable), (forecast, d)):
        assert (
            set(decoded.placements) | set(decoded.deferred) | set(decoded.satisfied)
            == context.phases.keys()
        )
        check = _check(context, decoded)
        assert check.valid and check.check_counts["V9"] and not check.required_skips, check.violations


def test_negative_lag_cannot_undo_an_inherited_part_floor(snapshot):
    original = EngineContext.from_snapshot(snapshot, "FORECAST")
    follow = _phase(original, 1305, "NEXT5")
    (edge,) = original.preds[follow.id]
    graph = snapshot.sections["graph"]
    lead = _edge(original.phases[edge.pred], follow, "FS", -10000)
    edges = tuple(lead if e == edge else e for e in graph.edges)
    ctx = EngineContext.from_snapshot(_variant(snapshot, graph=replace(graph, edges=edges)), "FORECAST")
    d = _decode(ctx)
    (floor,) = d.milestones.values()
    assert ctx.job_floor(follow.job)[0] < floor
    assert d.placements[edge.pred].end + lead.lag_minutes < floor
    assert d.placements[follow.id].start >= floor
    receipt = _check(ctx, d)
    assert receipt.valid and receipt.check_counts["V9"] and not receipt.required_skips, (
        receipt.violations
    )


def _task(p, start, crew, shift=S1):
    return DefendedTask(p.id, digest_id("ASG", ("incumbent", p.id)), shift, start, crew, 0)


def test_a38_cap_breach_rejected_on_every_mutation_path(tmp_path):
    # Nine distinct one-person qualifications and a tenth roster member.
    # At most eight may work in the shift. Reordering changes who must wait.
    jobs = [f"FX-1301-J{i:02}" for i in range(1, 10)]
    fixture, rows = _small_source(jobs)
    people = [f"CAP-{i}" for i in range(10)]
    for name, column in (("shift_roster", "PERSON_KEY"), ("person_team_map", "BEMS_ID")):
        template = rows[name][0]
        rows[name][:] = [dict(template, **{column: k}) for k in people]
    rows["mechanic_certs"][:] = [
        dict(rows["mechanic_certs"][0], BEMS_ID=person, CERT_CODE=f"CAP{i}")
        for i, person in enumerate(people)
    ]
    rows["soi_cert_requirements"][:] = [
        dict(rows["soi_cert_requirements"][0], SOI_ID=job, CERT_CODE=f"CAP{i}")
        for i, job in enumerate(jobs)
    ]
    for r in rows["master_task_list"]:
        r.update(TEAM="PROD-A", IS_REWORK=False, PARENT_SOI=None)
    for r in rows["buyoff_plan"]:
        r.update(FINAL_QUALITY_INSP=0, IN_PROCESS_QUALITY_INSP=0)
    for r in rows["flow_budget"]:
        r.update(TOTAL_MECHANICS=1, CRITICAL_FLOW_MINUTES=30, TOTAL_LABOR_MINUTES=30)
    ctx = _admit(tmp_path, fixture)
    pool = ctx.pool_for("PROD-A", S1)
    assert len(ctx.pool_members(pool.id)) == 10 and ctx.pool_caps[pool.id] == 8
    primary = _decode(ctx)
    first = ctx.shifts[S1].regular_windows[0][0]
    pending = next(p for p in primary.placements.values() if p.kind == "WORK" and p.shift_id != S1)
    task = _task(ctx.phases[pending.phase_id], first, pending.crew)
    for d in (
        primary,
        Decoder(ctx, PriorityState({pending.job: -1}).priority(ctx)).run(),
        Decoder(ctx, PriorityState().priority(ctx, {pending.phase_id: 500})).run(),
        _decode(ctx, hints={task.phase_id: task}),
        _decode(ctx, defended={task.phase_id: task}),
    ):
        assert len(d.ledger.active(pool.id)) == 8
        assert len([p for p in d.placements.values() if p.shift_id == S1]) == 8
        assert not d.deferred
        assert _check(ctx, d).valid
    # Simulate a corrupt search path by granting an extra activation only
    # to that decoder's ledger. The independent check reads the cut itself.
    ledger = ctx.new_ledger()
    ledger.pool_caps = {**ledger.pool_caps, pool.id: 9}
    with patch.object(ctx, "new_ledger", return_value=ledger):
        forged = _decode(ctx)
    assert len(forged.ledger.active(pool.id)) == 9
    check = _check(ctx, forged)
    assert not check.valid and ("V8", "ACTIVATION_CAP") in {(v.check, v.code) for v in check.violations}


def test_defense_requeue_attempts_and_hints(small):
    ctx = EngineContext.from_snapshot(small)
    a, b = _phase(ctx, 1301, "A1"), _phase(ctx, 1302, "B1")
    d = _decode(ctx)
    crew = d.placements[a.id].crew
    first = ctx.shifts[S1].regular_windows[0][0]
    exact = _task(a, first, crew)
    alternate = replace(exact, crew=("absent",))
    for task, expected in ((exact, "KEPT"), (alternate, "CREW_CHANGED")):
        d = _decode(ctx, defended={a.id: task})
        (row,) = d.commitment_results
        assert row.outcome == expected and row.new_assignment_id == d.placements[a.id].assignment_id
        assert (d.placements[a.id].start, d.placements[a.id].crew) == (first, crew)
        assert (
            (row.attempt1, row.attempt2) == ("OK", "NOT_TRIED")
            if expected == "KEPT"
            else (row.attempt1.startswith("NOT_POOL_MEMBER") and row.attempt2 == "OK")
        )
    # The same one-person crew cannot keep both simultaneous obligations.
    contested = _task(b, first, crew)
    d = _decode(ctx, defended={a.id: exact, b.id: contested})
    kept, moved = d.commitment_results
    assert kept.outcome == "KEPT" and moved.outcome == "MOVED"
    assert moved.attempt1.startswith("PERSON_OVERLAP") and moved.attempt2.startswith("CREW_UNAVAILABLE")
    assert moved.reason == f"MOVED: {d.placements[b.id].start - first:+d} minutes"
    d = _decode(
        ctx, hints={a.id: replace(exact, start=first + 40), b.id: replace(contested, crew=("absent",))}
    )
    assert d.kept + d.rehomed == 2
    d = _decode(ctx, hints={a.id: replace(exact, start=first + 40)})
    assert d.kept == 1 and d.placements[a.id].start == first + 40
    unsafe = _decode(ctx, defended={a.id: replace(exact, shift_id="missing")})
    assert unsafe.commitment_results[0].outcome == "UNSAFE"
    assert a.id not in unsafe.placements and unsafe.deferred[a.id] == "CALENDAR_CHANGED"


def _tiny_search(ctx, p, shift, bounds, prepare):
    results = []
    for exhaustive in (True, False):
        d = DecodeResult(ctx.new_ledger())
        prepare(d.ledger)
        search = SlotSearch(ctx, d, exhaustive)
        search._shifts[p.line] = (shift,)
        booking, reason = search.find(p, bounds, digest_id("ASG", (ctx.snapshot.id, p.id, 1)))
        results.append((booking, reason, d.ledger.all_items()))
    assert results[0] == results[1]
    return results[0]


def test_ss02_only_midnight_hour_before_revocation(tmp_path):
    fixture, rows = _small_source(["FX-1301-J01"])
    fixture.cutoff = datetime(2026, 10, 27, 2, 40, tzinfo=UTC)
    stamp = fixture.cutoff.isoformat().replace("+00:00", "Z")
    for document in fixture.datasets.values():
        receipt = document["receipt"]
        receipt["captured_at_utc"] = stamp
        if "covered_through_utc" in receipt:
            receipt["covered_through_utc"] = stamp
    people = ("FX-A3-001", "FX-A3-002")
    for name, field in (("shift_roster", "PERSON_KEY"), ("person_team_map", "BEMS_ID")):
        rows[name][:] = [r for r in rows[name] if r[field] in people]
    rows["mechanic_certs"][:] = [
        dict(rows["mechanic_certs"][0], BEMS_ID=people[0], LAST_CERT_DATE="2026/10/27")
    ]
    rows["soi_cert_requirements"][:] = [rows["soi_cert_requirements"][0]]
    rows["holding_events"].append(
        {
            "BEMS_ID": people[0],
            "CERT_CODE": "BASE",
            "EFFECTIVE_AT_UTC": "2026-10-27T05:00:00Z",
            "EVENT": "REVOKED",
            "EVIDENCE_REF": "test-revocation",
            "HOLDING_EVENT_KEY": "ev1",
            "IS_VOIDED": False,
            "OBSERVED_AT_UTC": "2026-10-26T09:35:00Z",
            "SOURCE_REVISION": "1",
        }
    )
    rows["flow_budget"][0].update(TOTAL_MECHANICS=1, CRITICAL_FLOW_MINUTES=60, TOTAL_LABOR_MINUTES=60)
    ctx = _admit(tmp_path, fixture)
    shift = ctx.shifts["DEMO:2026-10-26:S3"]
    p = next(p for p in ctx.phases.values() if p.kind == "WORK")
    midnight = to_minute(datetime(2026, 10, 27, 4, tzinfo=UTC))
    assert shift.start == midnight - 60
    assert ctx.cutoff_minute == shift.start - 20
    pool = ctx.pool_for(p.role_demands[0].team, shift)
    assert len(ctx.pool_members(pool.id)) == 2 and ctx.pool_caps[pool.id] == 1
    for first in (shift.start, midnight + 1):
        answer, reason, _ = _tiny_search(
            ctx, p, shift, Bounds(first, first, None, None), lambda ledger: None
        )
        if first == shift.start:
            assert answer and answer.segments == ((midnight, midnight + 60, False),)
            assert answer.crew == _decode(ctx).placements[p.id].crew
        else:
            assert answer is None and reason.startswith("NO_FEASIBLE_PLACEMENT: CREW_UNQUALIFIED")


def test_ss02_contiguous_transfer_after_protected_break(small):
    ctx = EngineContext.from_snapshot(small)
    p = _phase(ctx, 1301, "A2")
    shift = ctx.shifts[S1]
    s = shift.start
    choice = _decode(ctx).placements[p.id]

    def prepare(ledger):
        ledger.book("prior", choice.crew, 1302, S1, choice.pool_id, ((s + 15, s + 175, False),))

    placed, _, items = _tiny_search(ctx, p, shift, Bounds(s, s, None, None), prepare)
    assert placed.crew == choice.crew and placed.segments[0][0] == s + 215
    assert [(i.start - s, i.end - s) for i in items if i.kind == "TRAVEL"] == [(200, 215)]


def test_ss02_accelerated_matches_every_minute_on_fixed_ledgers(small):
    ctx = EngineContext.from_snapshot(small)
    p = _phase(ctx, 1301, "A2")
    shift = ctx.shifts[S1]
    s = shift.start
    choice = _decode(ctx).placements[p.id]
    rng = Random(20515)
    for _ in range(50):
        begin = rng.randrange(15, 130)
        end = begin + rng.randrange(10, 50)
        line = rng.choice((1301, 1302))

        def prepare(ledger, line=line, begin=begin, end=end):
            ledger.book("first", choice.crew, line, S1, choice.pool_id, ((s + begin, s + end, False),))
            ledger.book("final", choice.crew, 1302, S1, choice.pool_id, ((s + 360, s + 440, False),))

        bounds = Bounds(
            s + rng.randrange(16, 200),
            s + rng.randrange(220, 400),
            s + 400,
            s + rng.randrange(300, 496),
        )
        _tiny_search(ctx, p, shift, bounds, prepare)
