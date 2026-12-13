"""Mutations of actual placements, independently of planner admission and label decisions."""

from dataclasses import replace
from datetime import timedelta

import pytest

from focus.data.readiness import DispositionBook
from focus.engine.max.optimizer.orchestrator import solve
from focus.engine.model import EngineContext
from focus.ids import digest_id
from focus.validation.plan import validate
from tests.integration.validator_cases import change
from tests.unit.test_decoder import _admit, _small_source

_PAIR = (1302, "0744")


@pytest.fixture(scope="module")
def fleet(tmp_path_factory):
    fixture, rows = _small_source(["FX-1302-J01", "FX-1302-J02"])
    # These are preserved source offsets, not offsets reapplied to RESOLVED dates.
    rows["cs_windows"][0].update(
        LOAD_OFFSET=-2, UNLOAD_OFFSET=3, LOAD_REF_POS="P0", UNLOAD_REF_POS="P1"
    )
    snapshot = _admit(tmp_path_factory.mktemp("station-source"), fixture).snapshot
    plans = {}
    for purpose in ("EXECUTABLE", "FORECAST"):
        ctx = EngineContext.from_snapshot(snapshot, purpose)
        _, plan, _ = solve(ctx, max_moves=0, solver_enabled=False)
        receipt = validate(snapshot, snapshot.policy, plan, kind="PATH")
        assert receipt.valid and not receipt.required_skips, receipt
        assert receipt.check_counts["E_CS"] == 1
        assert receipt.check_counts["E_CAPABILITY"] == len(plan.assignments) == 2
        plans[purpose] = plan
    return snapshot, plans


def _codes(snap, plan, check):
    receipt = validate(snap, snap.policy, plan, kind="PATH")
    assert not receipt.required_skips, receipt
    assert receipt.coverage[check].status == "CHECKED"
    return {v.code for v in receipt.violations if v.check == check}


def _station_codes(fleet, **changes):
    snap, plans = fleet
    stations = replace(snap.sections["cs_facts"], **changes)
    variant = replace(snap, sections={**snap.sections, "cs_facts": stations})
    return _codes(variant, plans["EXECUTABLE"], "E_CS")


@pytest.mark.parametrize(
    ("fields", "code"),
    [
        ({"status": "GAP"}, "CS_FACT_NOT_ADMITTED"),
        ({"source_dataset_id": digest_id("DS", ("another-run", "cs_windows"))}, "CS_FACT_FOREIGN_RUN"),
        ({"station": 701, "load_id": 8001, "load_offset": 2}, "CS_RAW_FIELD_MISMATCH"),
        ({"line": 1301}, "CS_RAW_FIELD_MISMATCH"),
        ({"station_text": "744"}, "CS_RAW_FIELD_MISMATCH"),
        ({"station": 701}, "CS_RAW_FIELD_MISMATCH"),
        ({"load_id": 7002}, "CS_RAW_FIELD_MISMATCH"),
        ({"active_load_ids": (7001, 7002)}, "CS_RAW_FIELD_MISMATCH"),
        ({"source_row_ordinals": (1,)}, "CS_RAW_FIELD_MISMATCH"),
        ({"load_offset": 2}, "CS_RAW_FIELD_MISMATCH"),
        ({"unload_offset": -3}, "CS_RAW_FIELD_MISMATCH"),
        ({"load_ref_pos": "P1"}, "CS_RAW_FIELD_MISMATCH"),
        ({"unload_ref_pos": None}, "CS_RAW_FIELD_MISMATCH"),
        ({"mbu": "OTHER"}, "CS_RAW_FIELD_MISMATCH"),
    ],
)
def test_cs_same_run_binding(fleet, fields, code):
    snap, _ = fleet
    facts = dict(snap.sections["cs_facts"].cs_facts)
    facts[_PAIR] = replace(facts[_PAIR], **fields)
    assert _station_codes(fleet, cs_facts=facts) == {code}


def test_cs_no_fallback_or_cross_station_substitution(fleet):
    snap, _ = fleet
    stations = snap.sections["cs_facts"]
    facts = dict(stations.cs_facts)
    fact = facts.pop(_PAIR)
    assert (1302, "744") in facts
    assert _station_codes(fleet, cs_facts=facts) == {"CS_FACT_MISSING"}
    facts[_PAIR] = replace(fact, earliest_at=fact.earliest_at - timedelta(minutes=1))
    assert _station_codes(fleet, cs_facts=facts) == {"CS_RAW_FIELD_MISMATCH"}
    (raw,) = stations.raw_cs_rows
    for changed in ({"IS_ACTIVE": False}, {"LINE_NUMBER": 1301}, {"CONTROL_STATION": 745}):
        assert _station_codes(fleet, raw_cs_rows=({**raw, **changed},)) == {"CS_RAW_ROW_MISSING"}
    older = {**raw, "LOAD_ID": raw["LOAD_ID"] - 1}
    assert not _station_codes(fleet, raw_cs_rows=(raw, {**older, "IS_ACTIVE": False}))
    assert _station_codes(fleet, raw_cs_rows=(raw, older)) == {"CS_RAW_FIELD_MISMATCH"}


def test_cs_duplicate_rows_must_agree(fleet):
    snap, _ = fleet
    stations = snap.sections["cs_facts"]
    facts = dict(stations.cs_facts)
    facts[_PAIR] = replace(facts[_PAIR], source_row_ordinals=(0, 1))
    (raw,) = stations.raw_cs_rows
    assert not _station_codes(fleet, cs_facts=facts, raw_cs_rows=(raw, raw))
    changed = {**raw, "UNLOAD_OFFSET": -3}
    assert _station_codes(fleet, cs_facts=facts, raw_cs_rows=(raw, changed)) == {
        "CS_RAW_FIELD_MISMATCH"
    }


@pytest.mark.parametrize(
    ("purpose", "labels", "code"),
    [
        ("EXECUTABLE", ("SCHEDULED_ROSTER",), "CONDITIONAL_IN_EXECUTABLE"),
        ("FORECAST", (), "CONDITIONAL_UNLABELLED"),
        ("FORECAST", ("ATTENDANCE_CONFIRMED",), "CONDITIONAL_MISLABELLED"),
        ("FORECAST", ("SCHEDULED_ROSTER", "SCHEDULED_ROSTER"), "CONDITIONAL_MISLABELLED"),
    ],
)
def test_roster_evidence_depends_on_purpose(fleet, purpose, labels, code):
    snap, plans = fleet
    plan = plans[purpose]
    first, second = plan.assignments
    assert first.conditional_reasons == (() if purpose == "EXECUTABLE" else ("SCHEDULED_ROSTER",))
    altered = change(plan, assignments=(replace(first, conditional_reasons=labels), second))
    assert _codes(snap, altered, "E_CAPABILITY") == {code}


@pytest.mark.parametrize("purpose", ["EXECUTABLE", "FORECAST"])
def test_placement_requires_admission(fleet, purpose):
    snap, plans = fleet
    plan = plans[purpose]
    job = plan.assignments[0].phase.job.transport_id
    book = DispositionBook.from_census(snap.census)
    book.add(job, "BLOCKED", "STATUS_ON_HOLD")
    book.seal()
    changed = replace(snap, dispositions=book)
    assert _codes(changed, plan, "E_CAPABILITY") == {"NOT_PLACEABLE_FOR_PURPOSE"}


def test_forecast_only_job_evidence_cannot_be_omitted_in_either_purpose(fleet):
    snap, plans = fleet
    job = plans["EXECUTABLE"].assignments[0].phase.job.transport_id
    book = DispositionBook.from_census(snap.census)
    book.flag_executable_only(job, "CS_DATE_SEMANTICS_UNCONFIRMED")
    book.seal()
    changed = replace(snap, dispositions=book)
    assert _codes(changed, plans["EXECUTABLE"], "E_CAPABILITY") == {
        "NOT_PLACEABLE_FOR_PURPOSE",
        "CONDITIONAL_IN_EXECUTABLE",
    }
    assert _codes(changed, plans["FORECAST"], "E_CAPABILITY") == {"CONDITIONAL_MISLABELLED"}


def test_inferred_nominal_crew_is_conditional_even_without_label(fleet):
    snap, plans = fleet
    plan = plans["EXECUTABLE"]
    seat = plan.assignments[0].crew[0]
    pools = snap.sections["pools"]
    rows = tuple(
        replace(row, how="INFERRED", basis="INFERRED_NOMINAL", executable=False)
        if row.availability_id == seat.availability_id
        else row
        for row in pools.book.member_rows
    )
    altered = replace(pools, book=replace(pools.book, member_rows=rows))
    changed = replace(snap, sections={**snap.sections, "pools": altered})
    assert _codes(changed, plan, "E_CAPABILITY") == {"CONDITIONAL_IN_EXECUTABLE"}
