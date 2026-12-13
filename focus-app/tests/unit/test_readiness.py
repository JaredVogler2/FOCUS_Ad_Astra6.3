"""Admission uses the active policy set and retains all reasons in deterministic order."""

from collections import Counter

import pytest

from focus.config import load_settings
from focus.data.datasets import CaptureResult
from focus.data.readiness import (
    GAP_CATALOG,
    DispositionBook,
    Gap,
    dataset_status_gaps,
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
