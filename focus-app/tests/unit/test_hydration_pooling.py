"""In-stream pooling must match wire validation and retain individual evidence."""

from __future__ import annotations

from typing import Literal

import pytest

from focus.codec import CodecError, _convert, canonical_bytes, strict_loads
from focus.data.qualifications import CensusState
from focus.data.sql import SqlError
from focus.data.staging_snapshot import _BATCH_SCHEMA, _StagerBatches
from focus.data.typed_batches import batch_readers
from tests.unit import test_snapshot_replay

admitted = test_snapshot_replay.admitted


@pytest.fixture(scope="module")
def document(request):
    return strict_loads(request.getfixturevalue("admitted")[2].payload.raw)


def test_each_collection_matches_reference_without_prepass_or_mutation(document, monkeypatch):
    def forbid(*args):
        pytest.fail("unexpected second walk")

    batches = _StagerBatches()
    monkeypatch.setattr(batches, "share", forbid)
    for path, schema in _BATCH_SCHEMA.items():
        source = document
        for part in path:
            source = source[part]
        wire = canonical_bytes(source)
        batch = strict_loads(wire)
        expected = _convert(batch, schema, True)
        batches(path, batch)
        finished = batches.finish_collection(path, type(batch)())
        actual = tuple(finished) if path[0] == "census" else batches._take(path[-1])
        assert not batches.values and not batches.labels and not batches.windows and not batches.counts
        assert type(actual) is type(expected) and actual == expected
        assert canonical_bytes(actual) == wire == canonical_bytes(batch)


def test_job_and_phase_identity_pooling_survives_collections(document):
    batches = _StagerBatches()
    jobs = document["census"]["jobs"]
    phases = document["sections"]["quality"]["phases"]
    phases = strict_loads(canonical_bytes(phases))
    by_id = {row["job_id"]: row for row in jobs}
    raw = phases[0]
    assert raw["job"] is not by_id[raw["job"]]["job_id"]
    path = ("census", "jobs")
    batches(path, jobs)
    batches.finish_collection(path, [])
    batches(("sections", "quality", "phases"), phases)
    phase = batches.values["phases"][0]
    assert phase.job is by_id[raw["job"]]["job_id"]
    assert phase.job is not raw["job"]  # retain original JSON object
    assert phase.id is batches.identities[phase.id]
    assert not _StagerBatches().identities


class Text(str):
    pass


class Number(int):
    pass


@pytest.mark.parametrize(
    "schema, valid, invalid",
    [
        (int | str | None, [1, "1", 0, None, -1], [True, False, 1.0, Text("1"), Number(1), {}]),
        (Literal["A", "B"], ["A", "B"], ["a", "a ", Text("A"), None, 0, False]),
        (CensusState, ["required", "unknown"], [CensusState.REQUIRED, Text("required"), "REQUIRED", 1]),
    ],
)
def test_exact_revision_literal_and_enum_inputs(schema, valid, invalid):
    reader = batch_readers({"x": schema})["x"]
    for value in valid:
        converted = reader(value)
        expected = _convert(value, schema, True)
        assert type(converted) is type(expected) and converted == expected
    for value in invalid:
        with pytest.raises(CodecError) as original:
            _convert(value, schema, True)
        with pytest.raises(type(original.value)) as revised:
            reader(value)
        assert revised.value.code == original.value.code


def test_evidence_and_counts_remain_exact_even_when_header_fields_recur():
    path = ("sections", "quality", "inspections", "triggers")
    reader = _StagerBatches()
    evidence = {
        "dataset_id": "DS-" + "1" * 64,
        "ordinal": 0,
        "revision": None,
        "query_sha": "2" * 64,
        "schema_sha": "3" * 64,
        "content_sha": "4" * 64,
        "source_clock": "2026-10-26T09:40:00Z",
        "source_timezone": "UTC",
        "source_run_id": "RUN-" + "5" * 64,
    }
    row = {
        "job_id": "A",
        "has_buyoff_row": True,
        "final_required": False,
        "ip_required": False,
        "ip_hold_status": None,
        "other_buyoffs": [],
        "ip_holds": [],
        "raw_counts": {"left": 0, "right": None},
        "evidence": [evidence],
    }
    reader(path, {"A": row})
    second = strict_loads(
        canonical_bytes(dict(row, job_id="B", evidence=[dict(evidence, ordinal=1, revision="0")]))
    )
    reader(path, {"B": second})
    first, other = reader.values["triggers"].values()
    assert first.raw_counts is other.raw_counts
    assert first.evidence[0].ordinal == 0 and first.evidence[0].revision is None
    assert other.evidence[0].ordinal == 1 and other.evidence[0].revision == "0"
    assert first.evidence[0].content_sha is other.evidence[0].content_sha
    row["raw_counts"]["left"] = 1
    assert first.raw_counts["left"] == 0
    for bad in [
        dict(evidence, ordinal=True),
        dict(evidence, revision=False),
        dict(evidence, content_sha="short"),
        dict(evidence, source_clock="2026-10-26T09:40:00"),
    ]:
        with pytest.raises(ValueError):
            reader(path, {"C": dict(second, job_id="C", evidence=[bad])})
    with pytest.raises(SqlError):
        reader(path, {"B": second})
    assert list(reader.values["triggers"]) == ["A", "B"]
