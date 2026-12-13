"""Fixture gap writes preserve every field, repeated occurrence and codec rejection."""

from dataclasses import dataclass, replace

import pytest

from focus.codec import CodecError, canonical_bytes
from focus.data import source_store as sources
from focus.data.fixture_store import FixtureStore
from focus.data.source_store import ReadinessGap as Gap
from focus.data.sql import SqlError
from focus.ids import digest_id


def test_detached_rows_match_full_codec_including_optional_fields_and_unicode(monkeypatch):
    gap = Gap("CODE", "JOB", "CONDITIONAL", 'A "quoted" detail\tand\nline')
    low = replace(gap, dataset="table", decision_ref="P1", line=-(2**31), entity_key="101-1")
    high = replace(gap, line=2**31 - 1, entity_key="z")
    translated = replace(gap, detail="Écart ⚙", entity_key="✈")
    gaps = [gap, low, high, gap, translated]
    encoded = sources._json(gaps)
    called = []
    full = sources._json

    def seen(value):
        called.append(value)
        return full(value)

    monkeypatch.setattr(sources, "_json", seen)
    rows = sources._fixture_gaps(gaps)
    assert rows == encoded and canonical_bytes(rows) == canonical_bytes(gaps)
    assert called == [translated]
    assert sources._fixture_gaps([]) == []
    rows[0]["code"] = "changed"
    assert rows[3]["code"] == gap.code == "CODE"


def test_other_row_types_keep_all_fields_and_rejection_paths():
    @dataclass(frozen=True)
    class Extended(Gap):
        extra: str = "additional"

    gap = Gap("CODE", "JOB", "INFO", "Sample")
    items = [gap, Extended("OTHER", "JOB", "INFO", "Sample")]
    assert sources._fixture_gaps(items) == sources._json(items)
    assert sources._fixture_gaps(items)[1]["extra"] == "additional"
    for invalid, code in (
        ({"invalid": 1.5}, "FLOAT_NOT_ALLOWED"),
        ({"k": "\ud800"}, "INVALID_UNICODE"),
    ):
        with pytest.raises(CodecError, match=code):
            sources._fixture_gaps([gap, invalid])


def test_failed_write_does_not_move_head_or_lose_resume_protection(tmp_path):
    store = FixtureStore(tmp_path)
    run_id = digest_id("RUN", ("synthetic", "resume"))
    slot = "source:" + run_id
    with store.transaction(slot) as state:
        state.update(run={"status": "CAPTURING", "scope": "synthetic"}, gaps=[])
    repo = sources.Sources(store)
    gap = Gap("CODE", "JOB", "CONDITIONAL", "Check tooling")
    first = store.revision_id(slot)
    malformed = replace(gap)
    object.__setattr__(malformed, "detail", "\ud800")
    with pytest.raises(CodecError, match="INVALID_UNICODE"):
        repo.put_gaps(run_id, [gap, malformed])
    assert store.revision_id(slot) == first and not repo.read_gaps(run_id)
    repo.put_gaps(run_id, [gap, gap])
    second = store.revision_id(slot)
    assert second != first and repo.read_gaps(run_id) == [gap, gap]
    repo.put_gaps(run_id, [gap, gap])
    assert store.revision_id(slot) == second
    with pytest.raises(SqlError, match="CAPTURE_RESUME_MISMATCH"):
        repo.put_gaps(run_id, [gap, replace(gap, detail="changed")])
    assert store.revision_id(slot) == second
