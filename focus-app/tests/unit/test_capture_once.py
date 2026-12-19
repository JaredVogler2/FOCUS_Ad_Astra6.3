"""The opt-in fixture writer may reuse bytes only for the capture that produced them."""

import gzip
from dataclasses import replace
from hashlib import sha256
from pathlib import Path
from types import SimpleNamespace
from unittest.mock import Mock

import pytest

from focus.clock import FIXTURE_CLOCK
from focus.codec import canonical_bytes, strict_loads
from focus.config import load_settings
from focus.data import capture_journal, capture_once
from focus.data.acquisition import AcquireRequest, Dependencies, acquire_admit
from focus.data.datasets import REGISTRY, FixtureDatasetReader
from focus.data.fixture_store import FixtureStore
from focus.data.snapshot_store import Snapshots
from focus.data.source_store import Sources
from focus.data.sourcetime import TimezonePolicy
from focus.ids import digest_id
from focus.policy import load_policy_set

_CUT = FIXTURE_CLOCK.now()
_SPEC = REGISTRY["master_task_list"]
_INPUT = Path("fixtures/inputs/manufacturing_demo")


def _cut(directory):
    cfg = load_settings({})
    store = FixtureStore(directory)
    sources = Sources(store, clock=FIXTURE_CLOCK)
    deps = Dependencies(cfg, load_policy_set(cfg), sources, Snapshots(store))
    request = AcquireRequest("fixture", cfg.scope_key, _CUT, "capture-once")
    result = acquire_admit(request, deps)
    assert result.outcome == "PROMOTED"
    run = sources.read_run(result.run_id)
    journal = capture_journal.read_journal(run, sources)
    replay = deps.snapshots.replay_verified(
        run.id, sources, request.code_ref, settings=cfg, policies=deps.policy_set
    )
    assert replay.id == result.snapshot_id
    return replay.payload.raw, journal, sources.read_datasets(run.id)


def test_replayed_snapshot_and_every_compressed_capture_are_identical(tmp_path):
    control = _cut(tmp_path / "ordinary")
    with capture_once.trial() as trial:
        measured = _cut(tmp_path / "prepared")
    assert measured == control
    eligible = [c for c in control[1].captures.values() if c.rows and c.dataset != "team_inference"]
    assert trial.receipt() == {"datasets": len(eligible), "rows": sum(len(c.rows) for c in eligible)}
    assert capture_once.current.get() is None and trial.pending is None


def test_exact_rows_single_use_and_nested_rejection_evidence(tmp_path):
    file = _INPUT / "master_task_list.json"
    doc = strict_loads(file.read_bytes())
    doc["rows"] = [
        dict(doc["rows"][0], IS_REWORK={"unsupported": [True, 0, None]}),
        dict(doc["rows"][0], SHOP_ORDER_DESCRIPTION="comma, newline\n and 🛫"),
        doc["rows"][0],
    ]
    (tmp_path / file.name).write_bytes(canonical_bytes(doc))
    reader = FixtureDatasetReader()
    with capture_once.trial() as trial:
        capture = reader.capture(_SPEC, tmp_path, _CUT)
        assert len(capture.errors) == 1 and len(capture.rows) == 3
        data = trial.take(capture)
        assert data == capture_journal._encode(capture)
        assert sha256(gzip.decompress(data)).hexdigest() == capture.content_sha
        assert trial.take(capture) is None
        other = reader.capture(_SPEC, tmp_path, _CUT)
        assert trial.take(replace(other, rows=other.rows[::-1])) is None
        assert trial.take(other) is None
        assert trial.receipt() == {"datasets": 1, "rows": 3}


@pytest.mark.parametrize(
    "mode,fixture,replace_capture",
    [("LIVE", True, False), ("FIXTURE", False, False), ("FIXTURE", True, True)],
)
def test_fallback_reencodes_replacements_and_non_fixture_writes(
    tmp_path, monkeypatch, mode, fixture, replace_capture
):
    repo = SimpleNamespace(store=FixtureStore(tmp_path) if fixture else object(), put_dataset=Mock())
    run = SimpleNamespace(id=digest_id("RUN", "test"), mode=mode, cutoff=_CUT)
    policy = load_policy_set(load_settings({})).planning
    tz = TimezonePolicy.from_settings(None, "America/New_York", "America/New_York")
    encode = Mock(wraps=capture_journal._encode)
    monkeypatch.setattr(capture_journal, "_encode", encode)
    with capture_once.trial() as trial:
        capture = FixtureDatasetReader().capture(_SPEC, _INPUT, _CUT)
        if replace_capture:
            capture = replace(capture, receipt={**capture.receipt, "changed": True})
        capture_journal.persist(repo, run, capture, policy, tz)
    encode.assert_called_once_with(capture)
    assert trial.receipt() == {"datasets": 0, "rows": 0}
    assert trial.pending is None
