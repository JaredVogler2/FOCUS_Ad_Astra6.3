"""Check streamed CND collections against the existing strict logical reader."""

from hashlib import sha256

import pytest

from focus.codec import CodecError, canonical_bytes, strict_loads
from focus.data import dense_snapshot as dense
from focus.validation import decode
from focus.validation.decode import CandidateDecodeError, PlanBatches, decode_candidate_object
from tests.unit import test_validation_coverage

demo = test_validation_coverage.demo


@pytest.fixture(scope="module")
def candidates(request):
    _, _, run, plan, _ = request.getfixturevalue("demo")
    return run.retained[0][0], plan


def _wire(raw):
    return (
        dense.START
        + dense._pack(raw, 0)
        + (
            b'],"raw_bytes":%d,"raw_sha256":"%s","schema_version":2}'
            % (len(raw), sha256(raw).hexdigest().encode())
        )
    )


def _parse(data, prefix=()):
    return dense.document(dense.encode(data), keep=set(), batch=PlanBatches(prefix))


def test_nested_and_unsigned_preserve_each_canonical_row_without_redecoding(candidates, monkeypatch):
    monkeypatch.setattr(dense, "_BATCH", 2)
    monkeypatch.setattr(dense, "_BLOCK", 1021)
    monkeypatch.setattr(dense, "_READ", 47)
    original = decode._read

    def guard(value, spec):
        if any(spec is expected for expected in decode._BATCH_SPECS.values()):
            pytest.fail("Re-decoded a checked array or receipt map")
        return original(value, spec)

    for candidate in candidates:
        raw = canonical_bytes(candidate)
        wire = strict_loads(raw)
        unsigned = {k: v for k, v in wire.items() if k not in candidate.__hash_exclude__}
        assert sha256(canonical_bytes(unsigned)).hexdigest() == candidate.sha
        outer = {"plan": wire, "purpose": candidate.purpose, "unchanged": [{"x": 3}]}
        nested = _parse(outer, ("plan",))
        parsed = _parse(unsigned)

        # All four large collections have gone through the closed schema by now.
        # Construction of the top-level object may still check its opaque fields.
        with monkeypatch.context() as patch:
            patch.setattr(decode, "_read", guard)
            logical = decode._object(parsed, decode._UNSIGNED)
            assert canonical_bytes(logical) == canonical_bytes(unsigned)
            typed = decode_candidate_object(nested["plan"], candidate_id=candidate.id)
            assert canonical_bytes(typed) == raw
            assert canonical_bytes({**nested, "plan": typed}) == canonical_bytes(outer)
        with pytest.raises(CandidateDecodeError) as consumed:
            decode_candidate_object(nested["plan"])
        assert consumed.value.reason == "TYPE_MISMATCH"


def test_empty_and_repeated_groups_are_closed_one_time_only():
    reader = PlanBatches()
    for path in reader.paths:
        group = {} if path[0] == "receipt" else []
        reader(path, group)
        checked = reader.finish_collection(path, group)
        spec = decode._BATCH_SPECS[path]
        result = decode._object({path[-1]: checked}, {path[-1]: spec})
        assert canonical_bytes(result[path[-1]]) == canonical_bytes(group)
        with pytest.raises(CandidateDecodeError):
            reader(path, group)
        with pytest.raises(CandidateDecodeError):
            reader.finish_collection(path, group)
    with pytest.raises(ValueError, match="INVALID_PLAN_PREFIX"):
        PlanBatches(("receipt",))
    fresh = PlanBatches()
    with pytest.raises(CandidateDecodeError):
        fresh.finish_collection(("duties",), [])
    with pytest.raises(CandidateDecodeError):
        fresh(("unknown",), [])


@pytest.mark.parametrize("prefix", [(), ("plan",)])
def test_wrong_array_or_mapping_even_when_empty(prefix):
    reader = PlanBatches(prefix)
    for path in reader.paths:
        bad = [] if "receipt" in path else {}
        with pytest.raises(CandidateDecodeError) as exc:
            reader(path, bad)
        assert exc.value.reason == "TYPE_MISMATCH"


@pytest.mark.parametrize(
    "first,second",
    [
        ("assignments", "duties"),
        ("dispositions", "commitment_results"),
        ("assignment_commitments", "commitment_outcomes"),
    ],
)
def test_typed_sections_cannot_be_substituted(candidates, first, second):
    wire = strict_loads(canonical_bytes(candidates[1]))
    parsed = _parse(wire)
    target = parsed if first in parsed else parsed["receipt"]
    target[first], target[second] = target[second], target[first]
    with pytest.raises(CandidateDecodeError) as exc:
        decode_candidate_object(parsed)
    assert exc.value.reason == "TYPE_MISMATCH"


def test_commitments_and_receipt_maps_preserve_order_and_duplicate_rules(monkeypatch):
    monkeypatch.setattr(dense, "_BATCH", 2)
    results = [
        {
            "phase": "phase",
            "job": "job",
            "incumbent_assignment_id": str(i),
            "day_offset": i,
            "outcome": "EXACT",
            "attempt1": "OK",
            "attempt2": "",
            "reason": "defended",
            "new_assignment_id": None,
        }
        for i in range(7)
    ]
    mapping = {f"{i:04}": "EXACT" for i in range(11)}
    data = {"commitment_results": results, "receipt": {"commitment_outcomes": mapping}}
    parsed = _parse(data)
    receipt = {"commitment_outcomes": decode._FINAL["commitment_outcomes"]}
    typed = decode._object(
        parsed, {"commitment_results": decode._FULL["commitment_results"], "receipt": receipt}
    )
    assert canonical_bytes(typed) == canonical_bytes(data)
    assert tuple(typed["receipt"]["commitment_outcomes"]) == tuple(mapping)
    with pytest.raises(TypeError):
        typed["receipt"]["commitment_outcomes"]["0001"] = "changed"
    for key in ("0001", "0000"):
        invalid = canonical_bytes(data).replace(b'"0002":', b'"' + key.encode() + b'":', 1)
        with pytest.raises(CodecError):
            dense.document(_wire(invalid), keep=set(), batch=PlanBatches())
    results[-1]["day_offset"] = True
    with pytest.raises(CandidateDecodeError) as exc:
        _parse(data)
    assert exc.value.reason == "TYPE_MISMATCH"


@pytest.mark.parametrize(
    "field,edit",
    [
        ("assignments", lambda a: a.update(segment=True)),
        ("assignments", lambda a: a.update(segment=0)),
        ("assignments", lambda a: a.update(start=a["start"].replace("Z", "+00:00"))),
        ("assignments", lambda a: a["crew"].append(a["crew"][0])),
        ("assignments", lambda a: a["crew"][0].update(extra="untrusted")),
        ("duties", lambda d: d.update(regular_minutes=-1)),
        ("duties", lambda d: d.pop("shift_id")),
        ("dispositions", lambda d: d.update(deferred=[["x", "y", "z"]])),
        ("dispositions", lambda d: d.update(release_minute=True)),
        ("dispositions", lambda d: d.update(extra=None)),
    ],
)
def test_invalid_last_row_preserves_specific_reason(candidates, monkeypatch, field, edit):
    monkeypatch.setattr(dense, "_BATCH", 1)
    wire = strict_loads(canonical_bytes(candidates[1]))
    assert len(wire[field]) > 1
    edit(wire[field][-1])
    with pytest.raises(CandidateDecodeError) as original:
        decode_candidate_object(wire)
    with pytest.raises(CandidateDecodeError) as batched:
        _parse({"plan": wire}, ("plan",))
    assert original.value.reason == batched.value.reason
    assert original.value.code == batched.value.code == "ARTIFACT_UNDECODABLE"


def test_changed_crew_still_available_for_stale_hash_diagnostic(candidates):
    wire = strict_loads(canonical_bytes(candidates[1]))
    first = wire["assignments"][0]["crew"][0]
    first["role"] += "-changed"
    parsed = _parse({"plan": wire}, ("plan",))["plan"]
    with pytest.raises(CandidateDecodeError, match="PLAN_HASH_MISMATCH"):
        decode_candidate_object(parsed)
    assert canonical_bytes(decode.candidate_crews(parsed)) == canonical_bytes(
        decode.candidate_crews(wire)
    )


def test_reject_alternative_spelling_inside_a_late_batch(candidates, monkeypatch):
    monkeypatch.setattr(dense, "_BATCH", 1)
    raw = canonical_bytes(candidates[1])
    left, key, right = raw.rpartition(b'"shift_id"')
    assert key
    malformed = left + b'"shift\\u005fid"' + right
    assert strict_loads(malformed) == strict_loads(raw)
    with pytest.raises(CodecError):
        dense.document(_wire(malformed), keep=set(), batch=PlanBatches())
