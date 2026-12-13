"""Workforce projection ownership, final conflicts, real and virtual capacity."""

from dataclasses import replace
from types import SimpleNamespace

import pytest

from focus.codec import canonical_bytes
from focus.config import load_settings
from focus.data import projections
from focus.data.pools import build_pools
from focus.data.qualifications import QualificationsFacts, build_catalog, inspector_bundle
from focus.data.sql import SqlError
from focus.data.workforce import Note
from focus.data.workforce_projection import register_workforce_projections
from focus.data.workforce_wire import workforce_document
from focus.policy import load_policy_set
from focus.timebase import from_minute
from tests.support.shifts import Requirements, fixture_shift
from tests.unit.test_workforce import CUT, DAY, demo_workforce

RUN = "RUN-" + "b" * 64
SNAPSHOT = "SNP-" + "e" * 64
SHIFTS = (fixture_shift(DAY, 1), fixture_shift(DAY, 3))


def _project(**sections):
    snapshot = SimpleNamespace(namespace="FIXTURE", id=SNAPSHOT, source_run_id=RUN, sections=sections)
    return projections.projection_rows(snapshot)


def _pools(facts):
    policy = load_policy_set(load_settings({})).planning
    return build_pools(
        facts,
        SHIFTS,
        DAY,
        Requirements(),
        SimpleNamespace(by_id={}),
        policy,
        cutoff=CUT,
        run_id=RUN,
        site="DEMO",
    )


@pytest.fixture(scope="module")
def workforce():
    return demo_workforce()


def test_only_independent_tables_are_projected_before_final_conflicts(workforce):
    assert _project() == {}
    rows = _project(workforce=workforce)
    assert set(rows) == {"focus.SnapshotOrgChartEntry", "focus.SnapshotWorkforceNote"}
    assert len(rows["focus.SnapshotOrgChartEntry"]) == len(workforce.org_chart) == 3
    assert rows["focus.SnapshotWorkforceNote"] == []
    assert "focus.SnapshotPerson" in projections.projection_manifest(rows).deferred_tables
    assert _project() == {}
    with projections.workforce_writers() as registry:
        register_workforce_projections()
        assert len(registry["focus.SnapshotPerson"].column_providers) == 1
    assert not projections.provider_registered("focus.SnapshotPerson")


def test_determinism_of_sections_and_ids(workforce):
    pools = _pools(workforce)
    second = demo_workforce()
    second_pools = _pools(second)
    assert canonical_bytes(workforce_document(workforce)) == canonical_bytes(workforce_document(second))
    assert canonical_bytes(pools) == canonical_bytes(second_pools)
    rows = _project(workforce=workforce, pools=pools)
    repeated = _project(workforce=second, pools=second_pools)
    assert projections.projection_manifest(rows) == projections.projection_manifest(repeated)
    assert len(rows["focus.SnapshotPerson"]) == 131
    assert len(rows["focus.SnapshotTeamAuthority"]) == 41
    synthetic = {p["PersonId"] for p in rows["focus.SnapshotPerson"] if p["IsSynthetic"]}
    assert len(synthetic) == 90
    assert all(p["PersonId"] not in synthetic for p in rows["focus.SnapshotTeamAuthority"])
    assert all(
        not m["IsExecutable"] and m["IsForecast"] and m["OtCapMinutes"] == 0
        for m in rows["focus.SnapshotPoolMember"]
        if m["PersonId"] in synthetic
    )
    totals = {
        (p["Team"], p["ShiftNumber"]): (
            p["NExecutable"],
            p["CapExecutable"],
            p["NForecast"],
            p["CapForecast"],
        )
        for p in rows["focus.SnapshotPool"]
    }
    assert totals["PROD-A", 1] == (7, 5, 7, 5)
    assert totals["PROD-A", 3] == (3, 2, 3, 2)
    assert totals["MHE", 1] == (0, 0, 10, 8)
    assert totals["QA", 3] == (2, 1, 2, 1)
    assignment = rows["focus.SnapshotPersonAssignment"][0]
    assert assignment["RawEffectiveFromLocal"].tzinfo is None
    assert assignment["EffectiveFromUtc"].utcoffset() is not None
    assert assignment["RawEffectiveFromLocal"] != assignment["EffectiveFromUtc"].replace(tzinfo=None)


def test_shift_mismatch_propagates_to_all_person_projections(workforce):
    target = next(r for r in workforce.roster if r.shift_number == 1)
    facts = replace(
        workforce,
        roster=tuple(replace(r, team="CHANGED") if r is target else r for r in workforce.roster),
    )
    assert not facts.base_conflicts
    pools = _pools(facts)
    rows = _project(workforce=facts, pools=pools)
    (conflict,) = rows["focus.SnapshotWorkforceConflict"]
    assert (conflict["PersonId"], conflict["Code"], conflict["ShiftNumber"]) == (
        target.person,
        "ROSTER_ASSIGNMENT_MISMATCH",
        1,
    )
    assert [p["PersonId"] for p in rows["focus.SnapshotPerson"] if p["IsConflicted"]] == [target.person]
    label = next(r for r in rows["focus.SnapshotTeamAuthority"] if r["PersonId"] == target.person)
    assert label["EffectiveBasis"] == "CONFLICTED" and label["EffectiveTeam"] is None
    assert all(m["PersonId"] != target.person for m in rows["focus.SnapshotPoolMember"])
    with pytest.raises(SqlError, match="PROJECTION_KEY_MISMATCH"):
        _project(workforce=facts, pools=replace(pools, authority=_pools(workforce).authority))


def test_notes_merge_across_sections_and_keep_each_occurrence(workforce):
    notes = (Note("assignment", "A", "x", "two"), Note("assignment", "A", "x", "one"))
    policy = load_policy_set(load_settings({})).planning
    qualifications = QualificationsFacts(
        {},
        (),
        {},
        build_catalog({}, (), (), policy),
        inspector_bundle(policy),
        (Note("matrix", "A", "Z", "keys only", 4),),
        "America/New_York",
    )
    pools = replace(_pools(workforce), notes=(Note("assignment", "A", "Z", "upper"),))

    def project(items):
        return _project(
            workforce=replace(workforce, notes=items), pools=pools, qualifications=qualifications
        )["focus.SnapshotWorkforceNote"]

    rows = project(notes)
    assert rows == project(tuple(reversed(notes)))
    assert [(r["NoteSeq"], r["Detail"], r["Occurrences"]) for r in rows] == [
        (1, "upper", 1),
        (2, "one", 1),
        (3, "two", 1),
        (4, "keys only", 4),
    ]


def test_eligibility_needs_provider_and_strict_horizon(workforce):
    pools = replace(_pools(workforce), eligibility_end=from_minute(SHIFTS[1].start))
    rows = _project(workforce=workforce, pools=pools)["focus.SnapshotPool"]
    assert not any(p["EligibilityProjected"] for p in rows)
    table = "focus.SnapshotQualification"
    with projections.workforce_writers():
        projections.register_projection(table, projections._keys()[table])
        projections.register_columns(table, lambda snapshot: {})
        rows = _project(workforce=workforce, pools=pools)["focus.SnapshotPool"]
        assert {p["ShiftNumber"] for p in rows if p["EligibilityProjected"]} == {1}
    assert not projections.provider_registered(table)


def test_keys_cannot_disappear_during_projection(workforce):
    pools = _pools(workforce)
    with pytest.raises(SqlError, match="DUPLICATE_PROJECTION_KEY"):
        _project(
            workforce=replace(workforce, roster=(*workforce.roster, workforce.roster[0])), pools=pools
        )
    with pytest.raises(SqlError, match="PROJECTION_KEY_MISMATCH"):
        _project(workforce=workforce, pools=replace(pools, authority={}))


def test_synthetic_person_cannot_be_projected_as_real_via_spoofed_basis(workforce):
    pools = _pools(workforce)
    target = next(m for m in pools.book.member_rows if m.how == "SYNTHETIC")
    forged = replace(target, how="ASSIGNED", basis="SCHEDULED_ROSTER", executable=True)
    book = replace(
        pools.book, member_rows=tuple(forged if m is target else m for m in pools.book.member_rows)
    )
    with pytest.raises(SqlError, match="INVALID_VIRTUAL_SUPPORT"):
        _project(workforce=workforce, pools=replace(pools, book=book))


def test_shift_foreign_key_and_capacity_are_bound_to_the_admitted_calendar(workforce):
    pools = _pools(workforce)
    rows = _project(workforce=workforce, pools=pools, calendars=SimpleNamespace(shifts=SHIFTS))
    shifts = {s.id: s for s in SHIFTS}
    projected = {p["PoolId"]: shifts[p["ShiftId"]] for p in rows["focus.SnapshotPool"]}
    assert len(projected) == 12
    for member in rows["focus.SnapshotPoolMember"]:
        shift = projected[member["PoolId"]]
        assert (member["ShiftDate"], member["ShiftNumber"]) == (shift.start_date, shift.number)
        assert member["RegularCapMinutes"] == shift.regular_cap
        assert (member["OtCapMinutes"], member["OtStartUtc"], member["OtEndUtc"]) == (0, None, None)
    for invalid in (SHIFTS[:1], SHIFTS + SHIFTS):
        with pytest.raises(SqlError, match="PROJECTION_KEY_MISMATCH|DUPLICATE_PROJECTION_KEY"):
            _project(workforce=workforce, pools=pools, calendars=SimpleNamespace(shifts=invalid))
    with pytest.raises(SqlError, match="PROJECTION_KEY_MISMATCH"):
        _project(workforce=workforce, pools=replace(pools, shift_starts={}), shifts=SHIFTS)


@pytest.mark.parametrize("change", ["regular_cap", "regular_windows", "ot_window", "ot_cap"])
def test_corrupt_member_windows_cannot_pass_the_calendar_projection(workforce, change):
    pools = _pools(workforce)
    book = pools.book
    member = next(m for m in book.member_rows if m.how == "ASSIGNED")
    shift = next(s for s in SHIFTS if s.id == member.shift_id)
    changed = {
        "regular_cap": {"regular_cap": member.regular_cap + 1},
        "regular_windows": {"regular_windows": ((shift.start, shift.end),)},
        "ot_window": {"ot_cap": 1, "ot_window": (shift.start, shift.start + 1)},
        "ot_cap": {"ot_cap": 61, "ot_window": (shift.end, shift.end + 61)},
    }[change]
    forged = replace(member, **changed)
    mutated = replace(book, member_rows=tuple(forged if m is member else m for m in book.member_rows))
    with pytest.raises(SqlError, match="PROJECTION_KEY_MISMATCH"):
        _project(
            workforce=workforce,
            pools=replace(pools, book=mutated),
            calendars=SimpleNamespace(shifts=SHIFTS),
        )
