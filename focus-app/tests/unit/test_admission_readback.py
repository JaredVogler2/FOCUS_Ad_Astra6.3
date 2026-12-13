"""The private acquisition and replay paths own one outer journal mapping only."""

from dataclasses import FrozenInstanceError, replace
from datetime import timedelta
from weakref import ref

import pytest

from focus.clock import FIXTURE_CLOCK
from focus.codec import canonical_bytes, strict_loads
from focus.config import load_settings
from focus.data import acquisition, snapshot_builder
from focus.data.datasets import CaptureResult
from focus.data.fixture_store import FixtureStore
from focus.data.freshness import capture_skew_minutes
from focus.data.snapshot_builder import (
    AdmissionContext,
    AdmissionError,
    StepResult,
    _admit_readback,
    _OwnedReadback,
    admit,
    build_snapshot,
    rebuild_from_run,
    restore_admission_inputs,
)
from focus.data.snapshot_store import Snapshots
from focus.data.source_store import Sources
from focus.data.sourcetime import TimezonePolicy
from focus.policy import load_policy_set


@pytest.fixture(scope="module")
def trial(tmp_path_factory):
    cfg = load_settings({})
    policies = load_policy_set(cfg)
    store = FixtureStore(tmp_path_factory.mktemp("readback"))
    repo = Sources(store, clock=FIXTURE_CLOCK)
    request = acquisition.AcquireRequest("fixture", cfg.scope_key, FIXTURE_CLOCK.now(), "row-release")
    timing = {}
    stages = {}
    refs = {}
    original = acquisition.read_journal

    class Row(dict):
        pass

    def tracked(*args):
        journal = original(*args)
        refs.clear()
        for name, capture in journal.captures.items():
            rows = tuple(Row(r) for r in capture.rows)
            refs[name] = tuple(ref(r) for r in rows)
            journal.captures[name] = replace(capture, rows=rows)
        return journal

    def observed(step, ms):
        assert type(ms) is int and ms >= 0
        stages[step] = {name for name, values in refs.items() if any(r() is not None for r in values)}

    deps = acquisition.Dependencies(
        cfg,
        policies,
        repo,
        Snapshots(store),
        timing_callback=lambda k, ms: timing.update({k: ms}),
        admission_observer=observed,
    )
    with pytest.MonkeyPatch.context() as patch:
        patch.setattr(acquisition, "read_journal", tracked)
        outcome = acquisition.acquire_admit(request, deps)
        assert outcome.head_moved
        run = repo.read_run(outcome.run_id)
        admission = stages.copy()
        stages.clear()
        snapshot = rebuild_from_run(
            run.id,
            repo,
            deps.policy,
            request.code_ref,
            settings=cfg,
            policy_set=policies,
            admission_observer=observed,
        )
        assert stages == admission
    evidence = strict_loads(repo.read_evidence(run.id).manifest)
    assert timing == outcome.timings_ms
    assert evidence["timings_ms"] == {
        k: timing[k] for k in ("capture", "readback", "admission", "snapshot", "projection_rows")
    }
    assert snapshot.payload == deps.snapshots.get(outcome.snapshot_id).payload
    journal = original(run, repo)
    assert canonical_bytes(journal.entries) == canonical_bytes(evidence["datasets"])
    assert evidence["max_capture_skew_minutes"] == str(capture_skew_minutes(journal.captures))
    zones = {d.name: d.source_timezone for d in run.datasets if d.source_timezone is not None}
    tz = TimezonePolicy.from_settings(zones, "America/New_York")
    ctx = AdmissionContext(run, journal.captures, deps.policy, policies, cfg, tz, run.cutoff, run.mode)
    restore_admission_inputs(ctx, evidence)
    return ctx, snapshot, stages, journal, deps


def test_only_last_consumers_release_rows_in_both_workers(trial):
    ctx, _, stages, _, _ = trial
    assert list(stages) == [
        "census",
        "freshness",
        "master_facts",
        "workforce",
        "qualifications",
        "durations",
        "calendars_cs",
        "pools",
        "graph_parts",
        "quality",
        "economics",
        "incumbent",
        "reconcile",
    ]
    captured = {name for name, capture in ctx.captures.items() if capture.rows}
    assert captured == stages["census"] == stages["freshness"]
    assert not stages["reconcile"]
    for step, names in (
        ("master_facts", {"master_task_list"}),
        ("workforce", {"shift_roster"}),
        ("qualifications", {"soi_cert_requirements", "mechanic_certs"}),
        ("durations", {"flow_budget"}),
        ("calendars_cs", {"cs_windows", "cday_op_plan"}),
        ("graph_parts", {"pnet_dag", "neo_graph_rework", "rework_classification"}),
        ("quality", {"buyoff_plan"}),
    ):
        before = stages[list(stages)[list(stages).index(step) - 1]]
        assert names & captured
        assert names & captured <= before - stages[step]


def test_public_and_private_snapshot_facts_are_identical_and_reusable(trial):
    ctx, expected, _, journal, _ = trial
    first = admit(ctx)
    copy = _OwnedReadback(ctx.captures)
    released = _admit_readback(replace(ctx, captures=copy))
    copy.clear()  # Even the private owner cannot rewrite the returned receipt mapping.
    assert first.gaps == released.gaps == expected.gaps
    assert first.reconciliation == released.reconciliation
    assert build_snapshot(first).payload == build_snapshot(released).payload == expected.payload
    for name, original in journal.captures.items():
        assert ctx.captures[name] is first.ctx.captures[name] is original
        assert type(original) is CaptureResult
        receipt = released.ctx.captures[name]
        assert receipt.count == len(original.rows)
        assert receipt.content_sha == original.content_sha
        with pytest.raises(AdmissionError, match="ADMISSION_DEPENDENCY_MISSING"):
            _ = receipt.rows
        with pytest.raises(FrozenInstanceError):
            receipt.count = 0
    assert build_snapshot(admit(ctx)).payload == expected.payload
    with pytest.raises(TypeError):
        _admit_readback(ctx)


@pytest.mark.parametrize("problem", ["count", "source_sha", "dataset", "missing"])
def test_release_does_not_mask_lineage_mismatch(trial, problem):
    ctx, _, _, _, _ = trial
    captures = _OwnedReadback(ctx.captures)
    master = captures["master_task_list"]
    if problem == "count":
        captures["master_task_list"] = replace(master, rows=master.rows[:-1])
    elif problem == "source_sha":
        captures["master_task_list"] = replace(master, content_sha="0" * 64)
    elif problem == "dataset":
        captures["master_task_list"] = replace(master, dataset="bad")
    else:
        captures.pop("people_directory")
    cut = _admit_readback(replace(ctx, captures=captures))
    with pytest.raises(
        AdmissionError, match="DATASET_(HASH_MISMATCH|READBACK_MISSING|READBACK_INVALID)"
    ):
        build_snapshot(cut)


def test_conversion_counts_and_skew_survive_last_use(trial):
    ctx, _, _, journal, deps = trial
    captures = _OwnedReadback(ctx.captures)
    captures["master_task_list"] = replace(
        captures["master_task_list"],
        captured_at_utc=ctx.cutoff - timedelta(minutes=6),
        conversions={"master_task_list": {"SHIFT_FORWARD": 2}},
    )
    source = replace(journal, captures=dict(captures))
    owned = replace(journal, captures=captures)
    handle = acquisition.RunHandle(ctx.run, False, deps, "manufacturing_demo", tz=ctx.tz)
    ordinary = admit(replace(ctx, captures=source.captures))
    released = _admit_readback(replace(ctx, captures=captures))
    reference = acquisition._manifest_header(handle, None, source, ordinary, build_snapshot(ordinary))
    actual = acquisition._manifest_header(handle, None, owned, released, build_snapshot(released))
    assert reference == actual
    with pytest.raises(TypeError):
        released.ctx.captures["master_task_list"].conversions["master_task_list"]["SHIFT_FORWARD"] = 99
    assert actual[0] >= 6 and actual[1]["conversions"]["master_task_list"]["SHIFT_FORWARD"] >= 2


def test_extensions_and_earlier_admission_revisions_keep_their_original_records(trial, monkeypatch):
    ctx, _, _, _, _ = trial

    class Extension:
        name = "consumer"
        order = 17
        requires = ()

        def apply(self, context):
            assert context.captures == ctx.captures
            return StepResult({"consumer": len(context.captures["master_task_list"].rows)})

    old = _admit_readback(replace(ctx, admission_revision=9, captures=_OwnedReadback(ctx.captures)))
    assert old.ctx.captures == ctx.captures
    explicit = admit(ctx, steps=(Extension(),))
    assert explicit.sections["consumer"] == len(ctx.captures["master_task_list"].rows)
    monkeypatch.setattr(snapshot_builder, "REGISTERED_STEPS", {"consumer": Extension()})
    registered = _admit_readback(replace(ctx, captures=_OwnedReadback(ctx.captures)))
    assert registered.ctx.captures == ctx.captures
    assert registered.sections["consumer"] == explicit.sections["consumer"]
