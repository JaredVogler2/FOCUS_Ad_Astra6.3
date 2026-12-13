"""Admission uses the active policy set and retains all reasons in deterministic order."""

from collections import Counter
from dataclasses import replace

import pytest

from focus.config import load_settings
from focus.data.datasets import CaptureResult
from focus.data.readiness import (
    GAP_CATALOG,
    DispositionBook,
    Gap,
    dataset_status_gaps,
    gap_detail,
    open_decision_gaps,
    row_invalid_gaps,
    sequence,
)
from focus.data.scope import ScopeConfig, build_census, reconcile
from focus.policy import load_policy_set


@pytest.fixture(scope="module")
def policies():
    return load_policy_set(load_settings({}))


def _book(policies):
    rows = tuple(
        {"LINE_NUMBER": 17, "SHOP_ORDER_IDENTIFIER": str(i), "SHOP_ORDER_STATUS": status, "TEAM": "A"}
        for i, status in enumerate(("PLANNED", "COMPLETE", "PREVIEW", "ON HOLD"))
    )
    census = build_census(
        CaptureResult("master_task_list", "ROWS", rows), ScopeConfig("DEMO", "787"), policies.planning
    )
    return DispositionBook.from_census(census)


def test_precedence_sets_grow_once_and_retain_lower_priority_reasons(policies):
    book = _book(policies)
    j, done, preview, hold = tuple(book)
    assert book.final(j) == "ADMITTED" and not book.unschedulable(j)
    assert book.executable_only_any(preview) and not book.unschedulable(preview)
    assert book.unschedulable(hold)
    assert book.add(j, "BLOCKED", "TEAM_UNKNOWN")
    assert not book.add(j, "BLOCKED", "TEAM_UNKNOWN")
    assert book.add(j, "BLOCKED", "STANDARD_MISSING")
    assert book.final(j) == "BLOCKED" and book.unschedulable(j)
    assert book.add(j, "QUARANTINED", "UNKNOWN_STATUS")
    assert book.final(j) == "QUARANTINED"
    assert book.add(j, "EXCLUDED", "SCOPE_EXCLUDED: approved")
    assert book.final(j) == "EXCLUDED"
    assert book.reasons(j) == (
        "SCOPE_EXCLUDED: approved",
        "UNKNOWN_STATUS",
        "TEAM_UNKNOWN",
        "STANDARD_MISSING",
    )
    assert book.add(done, "BLOCKED", "TEAM_UNKNOWN")
    assert book.final(done) == "VERIFIED_COMPLETE"
    assert book.flag_conditional(preview, "PART_NOT_RECEIVED: A")
    assert not book.flag_conditional(preview, "PART_NOT_RECEIVED: A")
    assert book.flag_executable_only(preview, "PART_NOT_RECEIVED: A")
    assert not book.flag_executable_only(preview, "PART_NOT_RECEIVED: A")
    assert book.conditional_any(preview)
    assert reconcile(book.census, book).ok
    gaps = list(book.job_gaps())
    assert Counter(g.code for g in gaps)["PART_NOT_RECEIVED"] == 1
    gap = next(g for g in gaps if g.code == "SCOPE_EXCLUDED")
    assert gap.entity_key == j and gap.line == 17 and gap.effect == "INFO"
    assert gap.detail == "approved"
    with pytest.raises(KeyError):
        book.add("foreign", "BLOCKED", "TEAM_UNKNOWN")
    with pytest.raises(ValueError, match="INVALID_DISPOSITION"):
        book.add(j, "CANCELLED", "TEAM_UNKNOWN")
    book.seal()
    with pytest.raises(ValueError, match="ADMISSION_SEALED"):
        book.flag_executable_only(j, "STATUS_FORECAST_ONLY")


def test_one_gap_per_decision_with_catalog_effect(policies):
    assert not open_decision_gaps(policies, "fixture")
    gaps = open_decision_gaps(policies, "live")
    assert len(gaps) == 24 and sum(g.effect == "INFO" for g in gaps) == 13
    for gap in gaps:
        assert gap.code == gap.decision_ref
        assert (gap.scope, gap.effect) == ("POLICY", GAP_CATALOG[gap.code].effect)
    assert GAP_CATALOG["WORKFORCE_CONFLICT"].scope == "PERSON"
    assert "ASSIGNMENT_CONFLICT" not in GAP_CATALOG
    assert "HOLDING_PERSON_UNKNOWN" not in GAP_CATALOG
    assert GAP_CATALOG["SHORTAGE_REOPENED"].effect == "BLOCKS_EXECUTABLE"


def test_gap_sequence_preserves_distinct_occurrences_and_breaks_ties():
    scopes = ("RUN", "DATASET", "POLICY", "LINE", "AIRCRAFT", "TEAM", "PERSON", "JOB")
    gaps = [Gap("TEST", s, "INFO", "same") for s in scopes]
    gaps.extend(
        [Gap("TEST", "JOB", "INFO", "same", line=3), Gap("TEST", "JOB", "INFO", "same", line=7)]
    )
    assert sequence(reversed(gaps)) == gaps
    assert len(sequence(gaps + gaps)) == 2 * len(gaps)


@pytest.mark.parametrize(
    "text, expected",
    [
        ("A" * 400, "A" * 400),
        ("A" * 401, "A" * 399 + "…"),
        ("𐀀" * 200, "𐀀" * 200),
        ("A" * 398 + "𐀀", "A" * 398 + "𐀀"),
        ("A" * 398 + "𐀀B", "A" * 398 + "…"),
        ("A" * 397 + "𐀀BC", "A" * 397 + "𐀀…"),
    ],
)
def test_gap_detail_obeys_utf16_limit_without_splitting_characters(text, expected):
    assert Gap("TEST", "JOB", "INFO", gap_detail(text)).detail == expected


def test_long_gap_details_preserve_every_reason_and_key_in_snapshot():
    from focus.codec import strict_loads
    from focus.data.snapshot_builder import StepResult, admit, build_snapshot
    from tests.unit.test_snapshot_builder import capture, row
    from tests.unit.test_workforce import _context

    soi = "A "
    master = capture("master_task_list", [row(soi)])
    detail = "𐀀" * 220
    reasons = [f"CYCLE: {detail}{suffix}" for suffix in ("A", "B")]
    executable = f"PREDECESSOR_NOT_EXECUTABLE: {detail}"
    conditional = f"PREDECESSOR_CONDITIONAL: {detail}"

    class LongReasons:
        name = "long_reasons"
        order = 1
        requires = ()

        def apply(self, ctx):
            job = ctx.census.job_index[1, soi]
            for reason in reasons:
                ctx.book.add(job, "QUARANTINED", reason)
            ctx.book.flag_executable_only(job, executable)
            ctx.book.flag_conditional(job, conditional)
            return StepResult({})

    snapshot = build_snapshot(admit(_context({master.dataset: master}), steps=(LongReasons(),)))
    (job,) = strict_loads(snapshot.payload.raw)["census"]["jobs"]
    assert job["soi"] == soi
    assert job["reasons"] == reasons
    assert job["executable_only"] == [executable]
    assert job["conditional"] == [conditional]
    assert job["disposition"] == "QUARANTINED"
    assert Counter(gap.effect for gap in snapshot.gaps) == {
        "BLOCKS_ALL_PLANS": 2,
        "BLOCKS_EXECUTABLE": 1,
        "CONDITIONAL": 1,
    }
    for gap in snapshot.gaps:
        assert gap.detail == "𐀀" * 199 + "…"
        assert gap.entity_key == job["job_id"]


def test_dataset_failure_is_not_a_certified_empty_or_a_row_error():
    captures = {
        status: CaptureResult(status, status)
        for status in ("FAILED", "EMPTY_UNCERTIFIED", "NOT_PROBED", "CERTIFIED_EMPTY")
    }
    captures["econ_term"] = CaptureResult(
        "econ_term",
        "ROWS",
        ({"DailyRate": "12,5"},),
        errors=({"ordinal": 0, "column": "DailyRate", "code": "BAD_DECIMAL"},),
    )
    assert {g.code for g in dataset_status_gaps(captures)} == {
        "DATASET_FAILED",
        "DATASET_EMPTY_UNCERTIFIED",
        "DATASET_NOT_PROBED",
    }
    (bad,) = row_invalid_gaps(captures)
    assert (bad.code, bad.effect, bad.dataset) == ("SOURCE_ROW_INVALID", "INFO", "econ_term")
    assert "DailyRate" in bad.detail and "ordinal 0" in bad.detail and "12,5" not in bad.detail


@pytest.mark.parametrize(
    "status, expected_code",
    [
        ("FAILED", "DATASET_FAILED"),
        ("NOT_PROBED", "DATASET_NOT_PROBED"),
        ("EMPTY_UNCERTIFIED", "DATASET_EMPTY_UNCERTIFIED"),
        ("CERTIFIED_EMPTY", "ATTENDANCE_FEED_EMPTY"),
    ],
)
def test_optional_attendance_records_receipt_status_without_blocking(policies, status, expected_code):
    policy = policies.planning
    key = "workforce.assignment_attendance_feeds"
    legacy = replace(
        policy,
        values={
            **policy.values,
            key: replace(policy.raw(key), value="PERSON_TEAM_MAP_AND_ATTENDANCE_SHIFT"),
        },
    )
    name = "attendance_shift"
    captures = {
        name: CaptureResult(name, status, error_code="RECEIPT_MISSING" if status == "FAILED" else None)
    }
    (note,) = dataset_status_gaps(captures, policy)
    assert (note.dataset, note.scope, note.code, note.effect) == (
        name,
        "DATASET",
        expected_code,
        "INFO",
    )
    if status == "FAILED":
        assert "RECEIPT_MISSING" in note.detail
    previous = dataset_status_gaps(captures, legacy)
    if status == "CERTIFIED_EMPTY":
        assert not previous
    else:
        assert previous == [replace(note, effect="BLOCKS_EXECUTABLE")]
    assert previous == dataset_status_gaps(captures)
    for required_for_capacity in ("shift_roster", "person_team_map", "availability_exceptions"):
        capture = CaptureResult(required_for_capacity, "FAILED")
        (gap,) = dataset_status_gaps({capture.dataset: capture}, policy)
        assert (gap.code, gap.effect) == ("DATASET_FAILED", "BLOCKS_EXECUTABLE")


@pytest.mark.parametrize(
    "status,code",
    [
        ("FAILED", "DATASET_FAILED"),
        ("CERTIFIED_EMPTY", "ATTENDANCE_FEED_EMPTY"),
        ("ROWS", "SOURCE_STALE"),
    ],
)
def test_pre_shift_snapshot_keeps_advisory_attendance_and_known_absence(status, code):
    from focus.data.snapshot_builder import admit, build_snapshot
    from focus.data.workforce import WorkforceStep
    from tests.unit.test_workforce import CUT, DAY, _assignment, _context, _mark, _roster

    key = "888"
    job = {
        "LINE_NUMBER": 101,
        "SHOP_ORDER_IDENTIFIER": "INSTALL",
        "SHOP_ORDER_STATUS": "PLANNED",
        "TEAM": "ASSY",
        "LOAD_TIMESTAMP": CUT.isoformat(),
    }
    absent = _mark(key, PRESENT=False, LOAD_TIMESTAMP="2026-10-25T06:00:00")
    captures = {
        "master_task_list": CaptureResult("master_task_list", "ROWS", (job,)),
        "person_team_map": CaptureResult(
            "person_team_map", "ROWS", (_assignment(key, LOAD_TIMESTAMP=CUT.isoformat()),)
        ),
        "shift_roster": CaptureResult(
            "shift_roster", "ROWS", (_roster(key),), receipt={"covered_through_utc": CUT}
        ),
        "attendance_shift": CaptureResult(
            "attendance_shift", status, (absent,) if status == "ROWS" else ()
        ),
    }
    snapshot = build_snapshot(admit(_context(captures), steps=(WorkforceStep(),)))
    (gap,) = snapshot.gaps
    assert (gap.dataset, gap.code, gap.effect) == ("attendance_shift", code, "INFO")
    facts = snapshot.sections["workforce"]
    person = facts.by_native["fixture-demo", key]
    assert facts.assignments[0].person == facts.roster[0].person == person
    if status == "ROWS":
        assert facts.attendance[DAY, 1, person].present is False
    else:
        assert not facts.attendance
