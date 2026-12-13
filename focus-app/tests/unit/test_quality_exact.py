"""Admission hot paths still enforce the unoptimized native and wire contracts."""

from dataclasses import dataclass, replace
from datetime import UTC, datetime, timedelta, timezone
from hashlib import sha256

import pytest

from focus import codec, ids
from focus.contracts.runs import Edge, RequirementBundle, RoleDemand
from focus.data.fullscale_fixture import FleetSpec, build_fleet
from tests.unit.test_fullscale_fixture import _read_and_admit


def _ungrouped_validation(self):
    """Original native constructor path, including type errors and normalization."""
    for name, hint in codec._hints(type(self)).items():
        value = codec._convert(getattr(self, name), hint, False)
        object.__setattr__(self, name, value)


def _admit_sample(path):
    spec = FleetSpec(aircraft=2, baseline_tasks=64, rework_tasks=20, horizon_days=30)
    admitted = _read_and_admit(build_fleet(spec), path)
    assert admitted.reconciliation.ok
    sections = admitted.sections
    return codec.canonical_bytes(
        (
            sections["phases"],
            sections["phase_index"],
            sections["graph"].edges,
            sections["role_demands"],
            sections["inspections"],
            admitted.gaps_summary,
            tuple(admitted.book.job_gaps()),
        )
    )


def test_quality_receipts_match_independent_uncached_conversion(tmp_path, monkeypatch):
    tested = _admit_sample(tmp_path / "optimized")
    monkeypatch.setattr(codec.Record, "__post_init__", _ungrouped_validation)
    monkeypatch.setattr(
        ids, "_edge_id", lambda parts: "EDG-" + sha256(codec.canonical_bytes(parts)).hexdigest()
    )
    assert tested == _admit_sample(tmp_path / "reference")


_PRED, _SUCC = "PHS-" + "a" * 64, "PHS-" + "b" * 64


def _parts(lag):
    return _PRED, _SUCC, "FS", lag, "SOURCE_PNET"


def test_edge_digest_reuse_only_for_exact_immutable_values(monkeypatch):
    ids._edge_id.cache_clear()
    for lag in (1, 1, True, -(2**100), 2**100, ["x"]):
        parts = _parts(lag)
        assert ids.digest_id("EDG", parts) == "EDG-" + sha256(codec.canonical_bytes(parts)).hexdigest()
    info = ids._edge_id.cache_info()
    assert (info.currsize, info.hits) == (1, 1)
    with pytest.raises(codec.FloatNotAllowed):
        ids.digest_id("EDG", _parts(1.0))
    for lag in range(info.maxsize + 1):
        ids.digest_id("EDG", _parts(lag))
    assert ids._edge_id.cache_info().currsize == info.maxsize <= 8
    original = ids.digest_id("EDG", _parts(1))
    monkeypatch.setattr(ids, "content_sha256", lambda _: "0" * 64)
    assert ids.digest_id("EDG", _parts(1)) == "EDG-" + "0" * 64 != original


def test_warm_edge_revalidates_the_actual_record_contents():
    key = ids.digest_id("EDG", _parts(1))
    edge = Edge(key, _PRED, _SUCC, "FS", 1, True, "TEMPLATE", "SOURCE_PNET", None, None, None, None, ())
    object.__setattr__(edge, "lag_minutes", 2)
    with pytest.raises(ValueError, match="INVALID_EDGE_IDENTITY"):
        edge.__post_init__()
    object.__setattr__(edge, "lag_minutes", True)
    with pytest.raises(codec.CodecError, match="TYPE_MISMATCH"):
        edge.__post_init__()


_BUNDLE = RequirementBundle((("A", "B"), ("C",)), "MECHANIC", 2, "required", ())
_DEMAND = RoleDemand("TEAM", "MECHANIC", 2, _BUNDLE)


class _LikeText(str):
    pass


@dataclass
class _Mutable:
    code: str


@dataclass(frozen=True)
class _Holder(codec.Record):
    demands: tuple[RoleDemand, ...]
    crew: tuple[tuple[int, ...], ...]
    clocks: tuple[datetime, ...]
    digest: tuple[int, str]
    unsupported: _Mutable | None = None


@pytest.mark.parametrize(
    "changes",
    [
        {"demands": [_DEMAND]},
        {"demands": (_DEMAND, _BUNDLE)},
        {"demands": (_DEMAND, float("nan"))},
        {"crew": ((1,), (2, False))},
        {"crew": ((1,), [2, 3])},
        {"crew": ((1,), (2, 3.0))},
        {"clocks": (datetime(2026, 10, 5),)},
        {"digest": (2, 3)},
        {"digest": (2, "checked", 3)},
        {"unsupported": _Mutable("x")},
    ],
)
def test_mismatch_errors_match_full_conversion_after_warmup(changes, monkeypatch):
    local = datetime(2026, 10, 5, tzinfo=timezone(timedelta(hours=4)))
    value = _Holder((_DEMAND,), ((1,), (2, 3)), (local,), (2, "checked"))
    assert value.clocks[0].tzinfo is UTC
    with pytest.raises(codec.CodecError) as optimized:
        replace(value, **changes)
    monkeypatch.setattr(codec.Record, "__post_init__", _ungrouped_validation)
    with pytest.raises(codec.CodecError) as reference:
        replace(value, **changes)
    assert reference.value.code == optimized.value.code


def test_check_nested_members_in_every_group_and_role_bundle():
    with pytest.raises(codec.CodecError, match="TYPE_MISMATCH"):
        replace(_BUNDLE, groups=(("A", "B"), (_LikeText("C"),)))
    with pytest.raises(codec.CodecError, match="TYPE_MISMATCH"):
        replace(_DEMAND, bundle=_DEMAND)
