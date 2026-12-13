"""C07 contract for the fixture-only mirror of usp_InferMechanicTeams."""

import json
from datetime import UTC, date, datetime, timedelta
from decimal import Decimal, localcontext
from hashlib import sha256
from pathlib import Path

import pytest

from focus.data.registry import REGISTRY
from focus.data.source_values import RowHasher, canonical_row
from focus.data.team_inference import (
    InferenceRow,
    canonical_readback_text,
    inference_window,
    readback_sha,
    reference_inference,
)
from focus.policy import load_policy

CUT = datetime(2026, 10, 26, tzinfo=UTC)
LOCAL = date(2026, 10, 25)
BASE = datetime(2026, 10, 1, 10, tzinfo=UTC)


def event(key, person, team, start=BASE, length=30, rev="1", **kw):
    return {
        "SOURCE_EVENT_KEY": key,
        "PERSON_KEY": str(person),
        "TEAM": team,
        "START_UTC": start,
        "END_UTC": start + timedelta(minutes=length),
        "SOURCE_REVISION": rev,
        "IS_VOIDED": False,
        "OBSERVED_AT_UTC": CUT,
    } | kw


def hr(key, dept, effective="2026-01-01", status="A"):
    return {"BEMS_ID": key, "ACCTG_DEPT_CD": dept, "EFFDT": effective, "EMPL_STAT_CD": status}


REFS = (
    {"ACCTG_DEPT_CD": "T7Q1", "PRIMARY_TEAM": " QA "},
    {"ACCTG_DEPT_CD": "T7D9", "PRIMARY_TEAM": None},
    {"ACCTG_DEPT_CD": "T7D1", "PRIMARY_TEAM": "PROD-A"},
)


def infer(observations, people=(), legacy=(), **overrides):
    options = {"cutoff": CUT, "cutoff_local_date": LOCAL, "window_days": 30, "covered_through": CUT}
    return reference_inference(observations, people, REFS, legacy, **(options | overrides))


def contract_rows():
    # §11.7. Two owner-team intervals overlap. The corrected and voided
    # events are decided before the evidence is split by team.
    a, b, c, d = "PROD-A", "PROD-B", "PROD-C", "PROD-D"
    day = timedelta(days=1)
    minute = timedelta(minutes=1)
    start = CUT - 30 * day
    morning = BASE - 120 * minute
    covered = CUT + timedelta(hours=10)  # Clock receipt in the synthetic SQL replica.
    events = [
        event("E01", 7100, a, BASE, 60),
        event("E02", 7100, a, BASE + 30 * minute, 60),
        event("E03", 7100, b, BASE + day, 60),
        event("E04", 7100, b, BASE + 2 * day),
        event("E05", 7100, b, BASE + 3 * day),
        event("E05", 7100, b, BASE + 3 * day, rev="2", IS_VOIDED=True),
        event("E06", 7200, d, morning + 4 * day, 20),
        event("E07", 7200, c, morning + 4 * day + 60 * minute, 20),
        event("E07", 7200, d, morning + 4 * day + 60 * minute, 20, rev="2"),
        event("E08", 7200, d, morning + 4 * day + 120 * minute, 20),
        event("E09", 7200, c, morning + 5 * day),
        event("E10", 7300, a, start),
        event("E11", 7300, a, CUT),
        event("E12", 7300, a, start - timedelta(seconds=1)),
        event("E13", 7400, None, morning + 6 * day, 60),
        event("E14", 7400, "   ", BASE + 6 * day, 60),
        event("E15", 7700, c, morning + 7 * day, 10),
        event("E16", 7700, b, morning + 7 * day + 60 * minute, 10),
        event("E17", 7700, a, morning + 7 * day + 120 * minute, 10),
        event("E18", 7800, a, morning + 8 * day, 45, rev="9"),
        event("E18", 7800, b, morning + 8 * day, length=45, rev="10"),
        event(
            "E18", 7800, a, morning + 8 * day, 45, rev="11", OBSERVED_AT_UTC=CUT + timedelta(hours=1)
        ),
        event("E22", 7801, b, morning + 8 * day, 15, rev="zz"),
        event("E22", 7801, a, morning + 8 * day, length=15),
        event("E19", 7900, a, morning + 9 * day, END_UTC=morning + 9 * day + timedelta(seconds=10)),
        event(
            "E20", 7901, a, morning + 9 * day, END_UTC=morning + 9 * day + timedelta(microseconds=30)
        ),
    ]
    for entry in events:
        entry["SOURCE_EVENT_KEY"] = "T07-" + entry["SOURCE_EVENT_KEY"]
        if entry["OBSERVED_AT_UTC"] == CUT:
            entry["OBSERVED_AT_UTC"] = CUT - timedelta(hours=12)
    people = [
        hr(7100, "T7D1"),
        hr(7400, "T7D9"),
        hr(7500, "T7Q1"),
        hr(7600, "T7D9"),
        hr(7602, "T7Q1", "2026-10-01"),
        hr(7602, "T7D1", "2026-10-01"),
        hr(7603, "T7D1", "2026-10-01", status="T"),
        hr(7604, "T7D1", "2026-09-01"),
        hr(7604, "T7Q1", "2026-10-20"),
        hr(7605, "T7Q1", "2026-09-01"),
        hr(7605, "T7D1", "2026-10-27"),
    ]
    legacy = [
        {"BEMS_ID": 7100, "INFERRED_TEAM": t, "SOURCE": "LABOR", "LABOR_RECORDS": 50} for t in (b, a)
    ]
    with localcontext() as ctx:
        ctx.prec = 3
        rows = infer(events, people, legacy, covered_through=covered)
    assert rows == infer(events[::-1], people[::-1], legacy[::-1], covered_through=covered)
    return rows


def test_a08_a242_contract_and_readback():
    rows = contract_rows()
    day, minute = timedelta(days=1), timedelta(minutes=1)
    start = CUT - 30 * day
    assert rows[0].legacy_team == "PROD-A" and rows[0].legacy_source == "LABOR"
    assert rows[0].first_evidence == BASE and rows[0].last_evidence == BASE + 2 * day + 30 * minute
    assert rows[3].acctg_dept_cd == "T7D9"
    expected = """7100|PROD-A|LABOR_PLURALITY|2|4|0|90.000000|0.50000000|1|PROD-B|2|S07-plurality-v2
7200|PROD-D|LABOR_PLURALITY|3|4|0|60.000000|0.75000000|0|PROD-C|1|S07-plurality-v2
7300|PROD-A|LABOR_PLURALITY|1|1|0|30.000000|1.00000000|0|||S07-plurality-v2
7400||UNKNOWN|0|0|2|0.000000||0|||S07-plurality-v2
7500|QA|DEPT_FALLBACK|0|0|0|0.000000||0|||S07-plurality-v2
7604|QA|DEPT_FALLBACK|0|0|0|0.000000||0|||S07-plurality-v2
7605|QA|DEPT_FALLBACK|0|0|0|0.000000||0|||S07-plurality-v2
7700|PROD-A|LABOR_PLURALITY|1|3|0|10.000000|0.33333333|1|PROD-B|1|S07-plurality-v2
7800|PROD-B|LABOR_PLURALITY|1|1|0|45.000000|1.00000000|0|||S07-plurality-v2
7801|PROD-A|LABOR_PLURALITY|1|1|0|15.000000|1.00000000|0|||S07-plurality-v2
7900|PROD-A|LABOR_PLURALITY|1|1|0|0.166667|1.00000000|0|||S07-plurality-v2
7901|PROD-A|LABOR_PLURALITY|1|1|0|0.000001|1.00000000|0|||S07-plurality-v2"""
    assert canonical_readback_text(rows[::-1]) == expected
    assert readback_sha(rows) == sha256(expected.encode()).hexdigest()
    for row in rows:
        values = row.to_row()
        spec = REGISTRY["team_inference"]
        assert tuple(values) == spec.projection
        assert canonical_row(spec, values) == (values, ())
        assert InferenceRow.from_row(values) == row
        assert row.window_start == start and row.window_end == CUT


def test_running_max_touching_and_single_rounding_not_effort_plurality():
    def span(key, start, end):
        return event(
            key,
            "45",
            " QA ",
            BASE + timedelta(microseconds=start),
            END_UTC=BASE + timedelta(microseconds=end),
        )

    events = [
        span("outer", 0, 20),
        span("inner", 1, 2),
        span("overlap", 7, 21),
        span("touch", 21, 22),
        span("separate", 50, 58),
        event("longer", 45, "R", length=500),
        event("teamless", 45, None, BASE - timedelta(days=1)),
    ]
    (row,) = infer(events)
    assert (row.inferred_team, row.evidence_count, row.total_evidence_count) == ("QA", 5, 6)
    assert row.top_share == Decimal("0.83333333")
    assert row.teamless_evidence_count == 1 and row.first_evidence == BASE
    assert row.effort_minutes == Decimal("0.000001")


def test_exact_department_keys_person_keys_and_inactive_or_undated_references():
    people = [
        hr(1, "T7Q1", None),
        hr(2, "T7Q1", None),
        hr(2, "T7D1"),
        hr(3, "t7q1"),
        hr(4, "T7Q1", status="a"),
        hr(5, "T7Q1"),
        hr(5, "T7Q1", status="T"),
    ]
    legacy = [{"BEMS_ID": 1, "INFERRED_TEAM": "LEGACY", "SOURCE": "LABOR", "LABOR_RECORDS": 500}]
    rows = infer([event("a", "01", "  "), event("b", 1, None), event("c", 5, None)], people, legacy)
    assert [(r.person_key, r.inferred_team, r.legacy_team, r.acctg_dept_cd) for r in rows] == [
        ("01", None, None, None),
        ("1", "QA", "LEGACY", "T7Q1"),
        ("2", "PROD-A", None, "T7D1"),
        ("5", None, None, None),
    ]
    assert rows[1].basis == "DEPT_FALLBACK" and rows[1].teamless_evidence_count == 1


def test_exact_evidence_bytes_and_sql_driver_types():
    (row,) = infer([event("k", "01", "Équipe"), event("m", "01", "A/B")], covered_through=None)
    assert row.inferred_team == "A/B"
    payload = (
        '{"method":"COUNT_PLURALITY;TIE=TEAM_NAME_CODE_POINT_ASC;EFFORT=OWNER_TEAM_UNION",'
        '"total_count":2,"teamless_count":0,"runner_up_team":"Équipe","runner_up_count":1,'
        '"first_evidence_utc":"2026-10-01T10:00:00Z","last_evidence_utc":"2026-10-01T10:30:00Z",'
        '"window_start_utc":"2026-09-26T00:00:00Z","window_end_utc":"2026-10-26T00:00:00Z",'
        '"acctg_dept_cd":null,"legacy_team":null,"legacy_source":null,"legacy_labor_records":null,'
        '"clock_covered_through_utc":null}'
    )
    assert row.evidence_sha == sha256(payload.encode()).hexdigest()
    raw = row.to_row()
    raw.update(WindowEndUtc=CUT.replace(tzinfo=None), EffortMinutes=Decimal(30))
    assert InferenceRow.from_row(raw) == row
    raw["IsTie"] = "false"
    with pytest.raises(ValueError, match="BAD_BOOLEAN"):
        InferenceRow.from_row(raw)


@pytest.mark.parametrize("alias", ["BEMS", "bems "])
def test_ambiguous_person_refused_only_for_admitted_events(alias):
    events = [event("1", "bems", "A"), event("2", alias, "B")]
    with pytest.raises(ValueError, match="TEAM_INFERENCE_PERSON_KEY_AMBIGUOUS"):
        infer(events)
    events.append(event("2", alias, "B", rev="2", IS_VOIDED=True))
    assert [row.person_key for row in infer(events)] == ["bems"]


def test_policy_and_window_guards_and_empty_digest():
    policy = load_policy(Path(__file__).resolve().parents[2], "rebuild-v1")
    assert inference_window(policy) == 30
    for days in (0, 367):
        with pytest.raises(ValueError, match="TEAM_INFERENCE_WINDOW_INVALID"):
            infer([], window_days=days)
    with pytest.raises(ValueError, match="TEAM_INFERENCE_LOCAL_DATE_INVALID"):
        infer([], cutoff_local_date=LOCAL - timedelta(days=1))
    assert readback_sha(infer([])) == sha256(b"").hexdigest()


if __name__ == "__main__":
    # Reproduce the 21 fields behind the compact evidence table.
    records = contract_rows()
    full = RowHasher(REGISTRY["team_inference"].projection)
    data = [full.add(row.to_row()) for row in records]
    print(
        json.dumps({"result_sha": readback_sha(records), "jsonl_sha": full.hexdigest(), "rows": data})
    )
