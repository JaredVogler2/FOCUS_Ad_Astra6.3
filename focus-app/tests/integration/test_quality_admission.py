"""Only sourced QA holds can enter a frozen plan. Check before and after serialization."""

from dataclasses import replace
from datetime import timedelta

import pytest

from focus.calendar import site_timezone
from focus.clock import FIXTURE_CLOCK
from focus.codec import canonical_bytes, strict_loads
from focus.config import load_settings
from focus.data.acquisition import AcquireRequest, Dependencies, acquire_admit, readback
from focus.data.fixture_store import FixtureStore
from focus.data.snapshot_builder import AdmissionContext, admit, build_snapshot, rebuild_from_run
from focus.data.snapshot_store import Snapshots
from focus.data.source_store import Sources
from focus.data.sourcetime import TimezonePolicy
from focus.policy import load_policy_set


@pytest.fixture(scope="module")
def receipt(tmp_path_factory):
    cfg = load_settings({})
    store = FixtureStore(tmp_path_factory.mktemp("quality"))
    repo = Sources(store, clock=FIXTURE_CLOCK)
    deps = Dependencies(cfg, load_policy_set(cfg), repo, Snapshots(store))
    cut = FIXTURE_CLOCK.now() - timedelta(minutes=20)
    req = AcquireRequest("fixture", cfg.scope_key, cut, "phase-admission")
    result = acquire_admit(req, deps)
    assert result.outcome == "PROMOTED", result
    run = repo.read_run(result.run_id)
    zones = {d.name: d.source_timezone for d in run.datasets if d.source_timezone}
    tz = TimezonePolicy.from_settings(zones, site_timezone(deps.policy))
    ctx = AdmissionContext(
        run, readback(run, repo), deps.policy, deps.policy_set, cfg, tz, cut, run.mode
    )
    return ctx, deps, result


def test_replay_reuses_complete_phase_evidence_and_exact_job_orders(receipt):
    ctx, deps, result = receipt
    evidence = deps.repo.read_evidence(result.run_id)
    rebuilt = rebuild_from_run(
        result.run_id, deps.repo, ctx.policy, evidence.code_ref, settings=ctx.settings
    )
    assert rebuilt.id == result.snapshot_id
    assert deps.snapshots.get(result.snapshot_id).payload.raw == rebuilt.payload.raw
    saved = strict_loads(rebuilt.payload.raw)["sections"]
    quality = saved["quality"]
    phases = quality["phases"]
    assert "phases" not in saved
    assert {p["id"]: p["role_demands"] for p in phases} == quality["role_demands"]
    assert {p["job"] for p in phases} == set(rebuilt.census.by_id)
    assert len({p["job"] for p in phases if p["kind"] == "RELEASE"}) == 19
    assert [e["id"] for e in saved["graph"]["edges"] if e["hard"]] == saved["graph"]["hard_edges"]
    root = rebuilt.census.job_index[1303, "DEMO-1303-ROOT3"]
    trigger = quality["inspections"]["triggers"][root]
    assert trigger["ip_hold_status"] == "SOURCED"
    assert [h["evidence"] for h in trigger["ip_holds"]] == ["FIXTURE-OP-0040", "FIXTURE-OP-0080"]
    refs = trigger["evidence"]
    assert len(refs) >= 3 and {r["source_run_id"] for r in refs} == {result.run_id}
    ids = {d.name: d.id for d in ctx.run.datasets}
    assert {ids["buyoff_plan"], ids["inspection_holds"]} <= {r["dataset_id"] for r in refs}
    assert canonical_bytes(rebuilt.sections["inspections"].triggers[root]) == canonical_bytes(trigger)


def test_revision_five_keeps_job_only_semantics(receipt):
    ctx, _, _ = receipt
    prior = build_snapshot(admit(replace(ctx, admission_revision=5)))
    current = build_snapshot(admit(ctx))
    doc = strict_loads(prior.payload.raw)["sections"]
    assert "quality" not in doc and not doc["graph"]["edges"]
    assert dict(prior.dispositions) == dict(current.dispositions)
    assert "phases" not in prior.sections and "phases" in current.sections
    assert prior.id != current.id


def test_unapproved_hold_source_rejects_in_process_work_even_if_test_rows_present(receipt):
    ctx, _, _ = receipt
    # Use the same synthetic receipts in memory, changing only the planning rules.
    trial = replace(ctx, run=replace(ctx.run, mode="LIVE"), mode="LIVE")
    result = admit(trial)
    job = result.census.job_index[1303, "DEMO-1303-ROOT3"]
    assert "OD-03" in result.gaps_summary
    assert result.sections["inspections"].triggers[job].ip_hold_status == "UNKNOWN_LOCATION"
    assert any(reason.startswith("IP_HOLD_UNKNOWN_LOCATION") for reason in result.book.reasons(job))
    assert result.book.unschedulable(job)
    assert not any(p.kind == "IP_QA" for p in result.sections["phases"] if p.job == job)


def test_missing_hold_blocks_dependants_before_sealing(receipt):
    ctx, _, _ = receipt
    # Controlled source mutation before admission, with no new snapshot or head.
    capture = ctx.captures["buyoff_plan"]
    rows = tuple(
        {**r, "IN_PROCESS_QUALITY_INSP": 1} if r["SHOP_ORDER_IDENTIFIER"] == "DEMO-1304-PRE4" else r
        for r in capture.rows
    )
    result = admit(
        replace(ctx, captures={**ctx.captures, capture.dataset: replace(capture, rows=rows)})
    )
    pred = result.census.job_index[1304, "DEMO-1304-PRE4"]
    succ = result.census.job_index[1304, "DEMO-1304-ROOT4"]
    assert result.book.unschedulable(pred) and result.book.unschedulable(succ)
    assert "PREDECESSOR_NOT_SCHEDULABLE: 1304/DEMO-1304-PRE4" in result.book.reasons(succ)
    assert result.sections["inspections"].triggers[pred].ip_hold_status == "UNKNOWN_LOCATION"
    assert not any(p.kind == "IP_QA" and p.job == pred for p in result.sections["phases"])


def test_missing_buyoff_row_is_visible_and_never_invented(receipt):
    ctx, _, _ = receipt
    capture = ctx.captures["buyoff_plan"]
    rows = tuple(r for r in capture.rows if r["LINE_NUMBER"] != 1304)
    result = admit(
        replace(ctx, captures={**ctx.captures, capture.dataset: replace(capture, rows=rows)})
    )
    job = result.census.job_index[1304, "DEMO-1304-ROOT4"]
    assert result.gaps_summary["BUYOFF_ROW_MISSING"] == 1
    assert not result.book.unschedulable(job)
    assert [p.kind for p in result.sections["phases"] if p.job == job] == ["WORK", "RELEASE"]
    assert result.sections["inspections"].triggers[job].ip_hold_status is None
