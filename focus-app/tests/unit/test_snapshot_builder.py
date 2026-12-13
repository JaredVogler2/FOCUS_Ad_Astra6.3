"""Stored-capture admission, deterministic evidence and immutable snapshot identity."""

from dataclasses import FrozenInstanceError, dataclass, replace
from datetime import UTC, datetime
from hashlib import sha256

import pytest

from focus.codec import canonical_bytes, strict_loads
from focus.config import load_settings
from focus.contracts.runs import SourceRun
from focus.data import snapshot_builder
from focus.data.datasets import CaptureResult
from focus.data.snapshot_builder import (
    AdmissionContext,
    AdmissionError,
    StepResult,
    admit,
    build_snapshot,
    register_step,
)
from focus.data.sourcetime import TimezonePolicy
from focus.ids import digest_id
from focus.policy import load_policy_set

CUT = datetime(2026, 10, 26, 10, tzinfo=UTC)


def row(soi, status="AVAILABLE", line=1, **kw):
    return {
        "SHOP_ORDER_IDENTIFIER": soi,
        "SHOP_ORDER_STATUS": status,
        "LINE_NUMBER": line,
        "TEAM": "TEAM-1",
        "LOAD_TIMESTAMP": "2026-10-26T05:00:00",
        **kw,
    }


def capture(name, rows, **kwargs):
    payload = b"".join(canonical_bytes(row) + b"\n" for row in rows)
    return CaptureResult(
        name,
        "ROWS",
        tuple(rows),
        content_sha=sha256(payload).hexdigest(),
        captured_at_utc=CUT,
        **kwargs,
    )


@pytest.fixture
def context():
    cfg = load_settings({})
    policies = load_policy_set(cfg)
    run = SourceRun(
        digest_id("RUN", (cfg.scope_key, "test")),
        cfg.scope_key,
        "test",
        "FIXTURE",
        "CAPTURING",
        CUT,
        CUT,
        None,
        (),
        None,
    )
    master = capture(
        "master_task_list",
        [
            row("B", "COMPLETE", ACT_COMP="2026-10-26T05:02:08", CUSTOMER_CODE="XX"),
            row("A", "PREVIEW", FIRST_AVAILABLE="2026-10-26T05:30:22", SHOP_ORDER_DESCRIPTION="op"),
            row("B", line=2, IS_REWORK=True),
            row("A ", line=1, TEAM=None),
        ],
    )
    tz = TimezonePolicy.from_settings(None, "America/New_York", "America/New_York")
    return AdmissionContext(
        run, {master.dataset: master}, policies.planning, policies, cfg, tz, CUT, run.mode
    )


def test_snapshot_deterministic_and_immutable(context):
    context.captures["cs_windows"] = CaptureResult("cs_windows", "CERTIFIED_EMPTY", captured_at_utc=CUT)
    first = build_snapshot(admit(context, steps=()))
    sealed = replace(context.run, status="COMPLETE", capture_end=CUT, manifest_sha="a" * 64)
    again = build_snapshot(
        admit(replace(context, run=sealed, captures=dict(reversed(context.captures.items()))), steps=())
    )
    assert first.id == again.id == "SNP-" + sha256(first.payload.raw).hexdigest()
    assert (
        first.payload.raw == again.payload.raw
        and first.payload.payload_gzip == again.payload.payload_gzip
    )
    assert first.gaps == again.gaps
    doc = strict_loads(first.payload.raw)
    assert doc["sections"] == {} and doc["schema_version"] == 1
    assert doc["cutoff_utc"] == "2026-10-26T10:00:00Z" and canonical_bytes(doc) == first.payload.raw
    assert [(j["line"], j["soi"]) for j in doc["census"]["jobs"]] == [
        (1, "A"),
        (1, "A "),
        (1, "B"),
        (2, "B"),
    ]
    assert doc["census"]["jobs"][0]["executable_only"] == ["STATUS_FORECAST_ONLY"]
    assert first.counts == {
        "CensusAircraft": 2,
        "CensusJobs": 4,
        "AdmittedJobs": 3,
        "BlockedJobs": 1,
        "QuarantinedJobs": 0,
        "ExcludedJobs": 0,
    }
    assert first.customer_by_line == {1: "XX"}
    a = first.job_facts[first.census.job_index[1, "A"]]
    b = first.job_facts[first.census.job_index[1, "B"]]
    assert a.ordinals == (1,) and a.description == "op"
    assert a.earliest == datetime(2026, 10, 26, 9, 31, tzinfo=UTC)
    assert b.actual_complete == datetime(2026, 10, 26, 9, 2, 8, tzinfo=UTC)
    with pytest.raises(FrozenInstanceError):
        first.payload.raw = b"{}"
    with pytest.raises(TypeError):
        first.counts["CensusJobs"] = 0
    with pytest.raises(TypeError):
        first.dispositions["job"] = "BLOCKED"
    for name, c in context.captures.items():
        assert doc["datasets"][name] == {
            "dataset_id": digest_id("DS", (context.run.id, name)),
            "content_sha": c.content_sha,
            "status": c.status,
        }


def test_missing_optional_dataset_shrinks_nothing(context):
    before = admit(context, steps=())
    run = replace(context.run, mode="LIVE")
    context.captures["rework_classification"] = CaptureResult("rework_classification", "NOT_PROBED")
    after = admit(replace(context, run=run, mode=run.mode), steps=())
    assert before.census.rows == after.census.rows == 4 and before.book == after.book
    assert after.gaps_summary["DATASET_NOT_PROBED"] == after.gaps_summary["OD-08"] == 1
    assert not any(g.code == "REWORK_CLASS_UNKNOWN" for g in after.gaps)


def test_duplicate_source_evidence_preserves_every_ordinal_without_facts(context):
    master = capture(
        "master_task_list",
        [row("X", TEAM="wrong"), row("Y"), row("X", "COMPLETE", ACT_COMP="2026-10-26T05:40:00")],
    )
    snapshot = build_snapshot(admit(replace(context, captures={master.dataset: master}), steps=()))
    ident = snapshot.census.job_index[1, "X"]
    facts = snapshot.job_facts[ident]
    assert facts.ordinals == (0, 2) and facts.actual_complete is facts.description is None
    assert snapshot.dispositions[ident] == "QUARANTINED"
    assert snapshot.gaps_summary == {"DUPLICATE_SOURCE_KEY": 1}


def test_malformed_economic_value_preserves_inventory(context):
    context.captures["econ_term"] = capture(
        "econ_term",
        [{"DailyRate": "12,5"}],
        errors=({"dataset": "econ_term", "code": "BAD_DECIMAL", "column": "DailyRate", "ordinal": 0},),
    )
    result = admit(context, steps=())
    assert result.reconciliation.ok and result.census.rows == 4
    (gap,) = [g for g in result.gaps if g.code == "SOURCE_ROW_INVALID"]
    assert gap.dataset == "econ_term" and "DailyRate" in gap.detail and "ordinal 0" in gap.detail


def test_missing_zone_withholds_affected_jobs(context):
    tz = TimezonePolicy.from_settings(None, "America/New_York")
    result = admit(replace(context, tz=tz), steps=())
    assert result.gaps_summary["SOURCE_TIMEZONE_POLICY_MISSING"] == 1
    assert result.book.final(result.census.job_index[1, "A"]) == "QUARANTINED"
    assert result.book.final(result.census.job_index[1, "B"]) == "VERIFIED_COMPLETE"
    assert result.book.final(result.census.job_index[2, "B"]) == "ADMITTED"


@dataclass
class Step:
    name: str
    order: int
    sections: dict
    requires: tuple[str, ...] = ()

    def apply(self, ctx):
        if self.name == "quality":
            assert ctx.sections["graph"] == {"stage": "before"}
            ctx.book.add(ctx.census.job_index[2, "B"], "BLOCKED", "STANDARD_MISSING")
        return StepResult(self.sections)


def test_registered_step_dependency_and_section_ownership(context, monkeypatch):
    monkeypatch.setattr(snapshot_builder, "REGISTERED_STEPS", {})
    parts = Step("graph_parts", 12, {"graph": {"stage": "before"}, "parts": []})
    quality = Step("quality", 13, {"quality": {}, "graph": {"stage": "after"}}, ("graph_parts",))
    register_step(quality)
    with pytest.raises(AdmissionError, match="ADMISSION_DEPENDENCY_MISSING"):
        admit(context)
    register_step(parts)
    with pytest.raises(AdmissionError, match="DUPLICATE_ADMISSION_STEP"):
        register_step(parts)
    result = admit(context)
    assert result.reconciliation.ok and result.reconciliation.counts["BLOCKED"] == 2
    assert result.gaps_summary["STANDARD_MISSING"] == 1
    assert result.sections["graph"]["stage"] == "after" and result.sections["parts"] == ()
    quality.sections["graph"]["stage"] = "mutated"
    assert result.sections["graph"]["stage"] == "after"
    with pytest.raises(TypeError):
        result.sections["graph"]["stage"] = "mutated"
    with pytest.raises(AdmissionError, match="DUPLICATE_SNAPSHOT_SECTION"):
        admit(context, steps=(parts, Step("other", 14, {"parts": []})))


def test_rejects_cross_dataset_and_cross_cut_evidence(context):
    with pytest.raises(AdmissionError, match="SOURCE_RUN_MISMATCH"):
        admit(replace(context, cutoff=CUT.replace(hour=11)))
    context.captures["cs_windows"] = context.captures["master_task_list"]
    with pytest.raises(AdmissionError, match="DATASET_READBACK_INVALID"):
        build_snapshot(admit(context, steps=()))


def test_rebuild_uses_sealed_captures_and_fails_closed_on_code_or_manifest_drift(tmp_path, monkeypatch):
    from focus.clock import FIXTURE_CLOCK
    from focus.data.acquisition import AcquireRequest, Dependencies, acquire_admit
    from focus.data.datasets import FixtureDatasetReader
    from focus.data.fixture_store import FixtureStore
    from focus.data.snapshot_builder import rebuild_from_run
    from focus.data.snapshot_store import Snapshots
    from focus.data.source_store import Sources

    cfg = load_settings({})
    store = FixtureStore(tmp_path)
    policies = load_policy_set(cfg)
    repo = Sources(store, clock=FIXTURE_CLOCK)
    deps = Dependencies(cfg, policies, repo, Snapshots(store))
    req = AcquireRequest("FIXTURE", cfg.scope_key, CUT, "rebuild")
    result = acquire_admit(req, deps)
    assert result.status == "COMPLETE"

    def forbid_source_read(*args):
        pytest.fail("Replay must never read a producer")

    monkeypatch.setattr(FixtureDatasetReader, "capture", forbid_source_read)
    rebuilt = rebuild_from_run(
        result.run_id, repo, deps.policy, req.code_ref, settings=cfg, policy_set=policies
    )
    assert rebuilt.id == result.snapshot_id
    assert rebuilt.payload.raw == deps.snapshots.get(result.snapshot_id).payload.raw
    assert rebuilt.gaps == tuple(repo.read_gaps(result.run_id))
    with pytest.raises(AdmissionError, match="SNAPSHOT_REBUILD_MISMATCH"):
        rebuild_from_run(result.run_id, repo, deps.policy, "changed")
    evidence = repo.read_evidence(result.run_id)
    monkeypatch.setattr(repo, "read_evidence", lambda _: replace(evidence, manifest=b"{}"))
    with pytest.raises(AdmissionError, match="SNAPSHOT_REBUILD_MISMATCH"):
        rebuild_from_run(result.run_id, repo, deps.policy, req.code_ref)


def test_admission_pins_both_plan_heads_and_preserves_old_payloads(context):
    references = {"EXECUTABLE": digest_id("PLN", "first"), "FORECAST": None}
    cut = replace(context, incumbent_references=references)
    snap = build_snapshot(admit(cut))
    assert snap.sections["incumbent"] == references
    assert strict_loads(snap.payload.raw)["sections"]["incumbent"] == references
    with pytest.raises(TypeError):
        snap.sections["incumbent"]["EXECUTABLE"] = None
    old = build_snapshot(admit(replace(cut, admission_revision=8)))
    references["FORECAST"] = digest_id("PLN", "second")
    assert snap.sections["incumbent"]["FORECAST"] is None
    assert build_snapshot(admit(cut)).id != snap.id
    assert "incumbent" not in old.sections
    assert old.payload.raw == build_snapshot(admit(replace(cut, admission_revision=8))).payload.raw


@pytest.mark.parametrize(
    "references",
    [
        None,
        {"EXECUTABLE": None},
        {"EXECUTABLE": digest_id("CND", "candidate"), "FORECAST": None},
        {"EXECUTABLE": None, "FORECAST": None, "DISPATCH": None},
    ],
)
def test_cannot_restore_invalid_or_missing_head_references(context, references):
    with pytest.raises(AdmissionError, match="INCUMBENT_REFERENCES_INVALID"):
        snapshot_builder.restore_admission_inputs(
            context, {"admission_revision": 9, "incumbent": references}
        )
