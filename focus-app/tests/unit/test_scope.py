"""Stage 05, all-WIP inventory and one disposition per source key."""

from dataclasses import replace
from datetime import datetime
from pathlib import Path

import pytest

from focus.config import load_settings
from focus.data.datasets import REGISTRY, CaptureResult, FixtureDatasetReader
from focus.data.scope import (
    CensusError,
    CensusUnavailable,
    ScopeConfig,
    StatusClass,
    build_census,
    classify_status,
    read_scope_receipt,
    reconcile,
    wip_lines,
)
from focus.ids import IdCollisionError, JobKey
from focus.policy import load_policy

ROOT = Path(__file__).resolve().parents[2]
DEFAULT = ScopeConfig("DEMO", "787")


@pytest.fixture(scope="module")
def policy():
    return load_policy(ROOT, "rebuild-v1")


def _capture(rows, status="ROWS", errors=()):
    return CaptureResult("master_task_list", status, tuple(rows), errors=errors)


def _row(line, soi="A2", status="AVAILABLE", **extra):
    return {
        "LINE_NUMBER": line,
        "SHOP_ORDER_IDENTIFIER": soi,
        "SHOP_ORDER_STATUS": status,
        "TEAM": "TEAM-1",
        **extra,
    }


def _job(census, line, soi="A2"):
    return census.by_id[census.job_index[line, soi]]


def test_manufacturing_demo_census_matches_cut(policy):
    reader = FixtureDatasetReader()
    scenario = ROOT / "fixtures" / "inputs" / "manufacturing_demo"
    cut = datetime.fromisoformat("2026-10-26T10:00:00Z")
    receipt = reader.capture(REGISTRY["scope_receipt"], scenario, cut)
    scope, gaps = read_scope_receipt(receipt, load_settings({}))
    master = reader.capture(REGISTRY["master_task_list"], scenario, cut)
    c = build_census(master, scope, policy)
    assert not gaps and c.lines == tuple(range(1301, 1307))
    assert len(c.jobs) == c.rows == 19 and not c.duplicate_rows
    assert len(c.verified_complete) == 1 and reconcile(c, c.dispositions).ok


def test_census_all_wip_no_cap(policy):
    rows = [_row(line) for line in range(1, 51)]
    rows.append(_row(51, status="ON HOLD"))
    census = build_census(_capture(rows), DEFAULT, policy)
    assert census.lines == tuple(range(1, 52))
    assert census.rows == len(census.jobs) == 51
    assert _job(census, 51).reasons == ("STATUS_ON_HOLD",)
    result = reconcile(census, census.dispositions)
    assert result.ok and result.counts == {"ADMITTED": 50, "BLOCKED": 1}
    for name, value in (
        ("scope.fixed_line_cap", 50),
        ("scope.default_basis", "ONLY_MAPPED"),
        ("scope.all_wip", False),
    ):
        values = {**policy.values, name: replace(policy.raw(name), value=value)}
        with pytest.raises(CensusError, match="SCOPE_LINE_CAP_FORBIDDEN"):
            build_census(_capture(rows), DEFAULT, replace(policy, values=values))


def test_census_follows_the_cut(policy):
    first = [_row(line) for line in range(1, 51)]
    second = [
        _row(1, status="COMPLETE"),
        _row(2, status="COMPLETE"),
        *first[2:],
        _row(51),
        _row(52),
        _row(53),
    ]
    assert build_census(_capture(first), DEFAULT, policy).lines == tuple(range(1, 51))
    assert build_census(_capture(second), DEFAULT, policy).lines == tuple(range(3, 54))


def test_wip_filter_is_byte_exact(policy):
    rows = [_row(1, status="Complete"), _row(2, status="COMPLETE ")]
    rows.extend(_row(line, "anchor", "COMPLETE") for line in (1, 2, 3))
    assert wip_lines(iter(rows)) == {1, 2}
    census = build_census(_capture(rows), DEFAULT, policy)
    assert census.rows == 4 and len(census.verified_complete) == 2
    for n in (1, 2):
        assert _job(census, n).reasons == ("UNKNOWN_STATUS",)
        assert _job(census, n).disposition == "QUARANTINED"
        assert _job(census, n, "anchor").disposition == "VERIFIED_COMPLETE"


def test_lossless_identity_and_same_line_ancestors(policy):
    rows = [
        _row(1301),
        _row(1302),
        _row(1301, "A2 ", PARENT_SOI="A2"),
        _row(1302, "a2", PARENT_SOI="A2 "),
        _row(1301, "π"),
    ]
    census = build_census(_capture(rows), DEFAULT, policy)
    assert len(census.jobs) == len(census.job_index) == len(census.by_id) == 5
    for key, job in census.jobs.items():
        assert census.job_id(key) == key.transport_id == job.job_id
        assert census.job_index[job.key_bytes] == job.job_id
        assert job.key_bytes == (key.line, key.native_id.encode())
    one, two, child, other = (
        _job(census, r["LINE_NUMBER"], r["SHOP_ORDER_IDENTIFIER"]).job_id for r in rows[:4]
    )
    assert census.label(child) == "1301/A2 "
    assert census.parent_of[child] == one and census.parent_of[other] is None
    assert census.carriers_by_soi()["A2"] == [(1301, one), (1302, two)]
    assert census.job_index[1301, "π"] == census.job_index[1301, "π".encode()]


def test_collision_is_fatal(policy, monkeypatch):
    monkeypatch.setattr(JobKey, "transport_id", property(lambda key: "JOB-" + "a" * 64))
    with pytest.raises(IdCollisionError):
        build_census(_capture([_row(1), _row(2)]), DEFAULT, policy)


def test_duplicate_master_key_quarantined_without_values(policy):
    rows = [
        _row(
            1303, "ROOT3", TEAM="one", MINOR_MODEL_IDENT="wrong", FIRST_AVAILABLE="2026-01-01T09:00:00"
        ),
        _row(1303, "ROOT3", "COMPLETE", TEAM="two", FIRST_AVAILABLE="2026-01-01T10:00:00"),
        _row(1303, "child", MINOR_MODEL_IDENT="right", PARENT_SOI="ROOT3"),
    ]
    c = build_census(_capture(rows), DEFAULT, policy)
    dup = _job(c, 1303, "ROOT3")
    assert dup.row_count == 2 and dup.reasons == ("DUPLICATE_SOURCE_KEY",)
    assert dup.disposition == "QUARANTINED" and dup.status_class == StatusClass.UNKNOWN
    assert dup.ordinal is dup.team is dup.earliest is dup.status is dup.model is None
    assert not c.verified_complete and c.model_by_line[1303] == "right"
    assert c.status_counts[1303] == {"AVAILABLE": 2, "COMPLETE": 1}
    rec = reconcile(c, c.dispositions)
    assert rec.ok and rec.duplicate_rows == 1 and rec.detail["accounted_rows"] == 3


def test_status_classes_exact(policy):
    expected = policy.map("scope.status_classes")
    for text, cls in expected.items():
        assert classify_status(text, policy) == StatusClass(cls)
    assert classify_status("In Work", policy) == StatusClass.UNKNOWN
    rows = [_row(1, status, status) for status in (*expected, "In Work")]
    rows.append(_row(1, "no team", TEAM=None))
    c = build_census(_capture(rows), DEFAULT, policy)
    assert _job(c, 1, "FAILPREVIEW").reasons == ("STATUS_SOURCE_FAILED",)
    assert _job(c, 1, "UNRELEASED").reasons == ("STATUS_UNRELEASED",)
    assert _job(c, 1, "no team").reasons == ("TEAM_UNKNOWN",)
    assert _job(c, 1, "PREVIEW").executable_only == ("STATUS_FORECAST_ONLY",)
    assert _job(c, 1, "FORECASTED").disposition == "ADMITTED"
    assert _job(c, 1, "In Work").reasons == ("UNKNOWN_STATUS",)
    assert c.status_counts[1]["AVAILABLE"] == 2
    assert c.status_counts[1]["IN WORK"] == c.status_counts[1]["In Work"] == 1
    assert c.gaps[0].effect == "INFO"


def test_scope_receipt_exclude_only_narrowing(policy):
    cfg = load_settings({})
    assert read_scope_receipt(None, cfg) == (DEFAULT, [])
    scope, gaps = read_scope_receipt(
        _capture(
            [
                {"LINE_NUMBER": None, "SITE": "OTHER", "PROGRAM": "new", "SCOPE_BASIS": "LABEL"},
                {"LINE_NUMBER": 1306, "ADMISSION": "EXCLUDE", "REASON": "out of scope"},
                {"LINE_NUMBER": 1305, "ADMISSION": "MAYBE"},
                {"LINE_NUMBER": 1304, "ADMISSION": "EXCLUDE "},
                {"LINE_NUMBER": 1303, "ADMISSION": "ADMIT"},
                {"LINE_NUMBER": 1302, "ADMISSION": None},
                {"LINE_NUMBER": 1400, "ADMISSION": "EXCLUDE"},
            ]
        ),
        cfg,
    )
    assert (scope.site, scope.program, scope.basis) == ("OTHER", "new", "LABEL")
    assert [(g.code, g.effect) for g in gaps] == [("SCOPE_ADMISSION_UNKNOWN", "INFO")] * 2
    c = build_census(
        _capture([*(_row(n) for n in range(1302, 1307)), _row(1306, "anchor", "COMPLETE")]),
        scope,
        policy,
    )
    assert c.excluded == {1306: "out of scope"}
    assert _job(c, 1306).disposition == "EXCLUDED" and _job(c, 1306).reasons == (
        "SCOPE_EXCLUDED: out of scope",
    )
    assert _job(c, 1306, "anchor").disposition == "VERIFIED_COMPLETE"
    assert c.gaps[0].line == 1400 and c.gaps[0].effect == "INFO"
    assert reconcile(c, c.dispositions).counts == {"ADMITTED": 4, "EXCLUDED": 1, "VERIFIED_COMPLETE": 1}
    assert _job(c, 1306).key.site == "OTHER"
    assert scope.excluded[1400] == "explicit scope receipt"


def test_ambiguous_or_invalid_receipt_cannot_narrow():
    cfg = load_settings({})
    rows = [
        {"LINE_NUMBER": 1, "ADMISSION": "EXCLUDE"},
        {"LINE_NUMBER": 1, "ADMISSION": "ADMIT"},
        {"LINE_NUMBER": False, "ADMISSION": "EXCLUDE"},
        {"LINE_NUMBER": 2, "ADMISSION": "EXCLUDE"},
    ]
    scope, gaps = read_scope_receipt(_capture(rows, errors=({"ordinal": 3},)), cfg)
    assert not scope.excluded and all(g.effect == "INFO" for g in gaps)
    scope, gaps = read_scope_receipt(_capture([], "NOT_PROBED"), replace(cfg, mode="live"))
    assert scope == DEFAULT and gaps[0].code == "DATASET_NOT_PROBED"


@pytest.mark.parametrize(
    "line,soi", [(True, "A"), ("1", "A"), (2**31, "A"), (1, None), (1, " "), (1, 12)]
)
def test_malformed_required_key_stops_census(policy, line, soi):
    with pytest.raises(CensusError, match="SOURCE_VALUE_INVALID") as err:
        build_census(_capture([_row(line, soi)]), DEFAULT, policy)
    assert err.value.detail["ordinal"] == 0


def test_malformed_non_key_never_becomes_usable(policy):
    rows = [_row(1, FIRST_AVAILABLE="n/a"), _row(2, IS_REWORK="0"), _row(3)]
    errors = (
        {"ordinal": 0, "column": "FIRST_AVAILABLE", "code": "BAD_SOURCE_DATETIME"},
        {"ordinal": 1, "column": "IS_REWORK", "code": "BAD_BOOLEAN"},
    )
    c = build_census(_capture(rows, errors=errors), DEFAULT, policy)
    assert _job(c, 1).earliest is None and _job(c, 1).reasons == ("BAD_SOURCE_DATETIME",)
    assert _job(c, 2).is_rework is None and _job(c, 2).reasons == ("BAD_BOOLEAN",)
    assert reconcile(c, c.dispositions).counts == {"QUARANTINED": 2, "ADMITTED": 1}


def test_census_unavailable_is_distinct_from_certified_empty(policy):
    for status in ("ROWS", "NOT_PROBED", "EMPTY_UNCERTIFIED", "FAILED"):
        with pytest.raises(CensusUnavailable, match="CENSUS_UNAVAILABLE"):
            build_census(_capture([], status), DEFAULT, policy)
    c = build_census(_capture([], "CERTIFIED_EMPTY"), DEFAULT, policy)
    assert c.rows == 0 and not c.lines and reconcile(c, {}).ok


def test_reconciliation_invariant(policy):
    c = build_census(_capture([_row(1), _row(1), _row(1), _row(2)]), DEFAULT, policy)
    assert c.duplicate_rows == 2
    one, two = tuple(c.jobs.values())
    pairs = [(one.key, one.disposition), (two.job_id, two.disposition)]
    assert reconcile(c, pairs).ok
    missing = reconcile(c, pairs[:1])
    assert not missing.ok and missing.detail["missing"] == [two.job_id]
    assert not reconcile(c, [*pairs, pairs[0]]).ok
    assert not reconcile(c, [*pairs, ("unrelated", "BLOCKED")]).ok
    assert not reconcile(c, {one.key: "QUARANTINED", two.key: "bogus"}).ok
    assert not reconcile(replace(c, rows=c.rows + 1), pairs).ok


def test_census_375k_plus_rows_preserves_full_fleet(policy):
    rows = (
        _row(line, f"JOB-{n}", "COMPLETE" if n < 3000 else "AVAILABLE")
        for line in range(50)
        for n in range(7501)
    )
    c = build_census(_capture(rows), DEFAULT, policy)
    assert c.rows == len(c.job_index) == 375050 and len(c.lines) == 50
    assert len(c.verified_complete) == 150000
    rec = reconcile(c, ((k, j.disposition) for k, j in c.jobs.items()))
    assert rec.ok and rec.counts == {"VERIFIED_COMPLETE": 150000, "ADMITTED": 225050}
