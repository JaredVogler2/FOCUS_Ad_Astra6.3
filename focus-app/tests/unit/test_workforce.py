"""Stage 07 workforce admission contracts, with no pool or shift dependency."""

from datetime import UTC, datetime, timedelta
from decimal import Decimal
from pathlib import Path

import pytest

from focus.config import load_settings
from focus.contracts.runs import SourceRun
from focus.data.datasets import CaptureResult, FixtureDatasetReader
from focus.data.registry import REGISTRY
from focus.data.scope import ScopeConfig
from focus.data.snapshot_builder import AdmissionContext
from focus.data.source_values import canonical_row
from focus.data.sourcetime import TimezonePolicy
from focus.data.team_inference import reference_inference
from focus.data.workforce import WorkforceStep, active_assignment
from focus.ids import digest_id
from focus.policy import load_policy_set

CUT = datetime(2026, 10, 26, 10, tzinfo=UTC)
DAY = CUT.date()
ZONE = "America/New_York"


def _context(captures, *, zone=ZONE, mode="FIXTURE"):
    cfg = load_settings({})
    policies = load_policy_set(cfg)
    run = SourceRun(
        digest_id("RUN", (cfg.scope_key, "workforce")),
        cfg.scope_key,
        "workforce",
        mode,
        "CAPTURING",
        CUT,
        CUT,
        None,
        (),
        None,
    )
    ctx = AdmissionContext(
        run,
        captures,
        policies.planning,
        policies,
        cfg,
        TimezonePolicy.from_settings(None, ZONE, zone),
        CUT,
        mode,
    )
    ctx.scope = ScopeConfig(cfg.site, cfg.program)
    return ctx


def demo_workforce():
    directory = Path(__file__).resolve().parents[2] / "fixtures" / "inputs" / "manufacturing_demo"
    reader = FixtureDatasetReader()
    captures = {
        name: reader.capture(REGISTRY[name], directory, CUT)
        for name in (
            "person_team_map",
            "shift_roster",
            "attendance_shift",
            "availability_exceptions",
            "carry_in",
            "ot_authorizations",
        )
    }
    assert all(result.captured for result in captures.values())
    return WorkforceStep().apply(_context(captures)).sections["workforce"]


def _admit(*, zone=ZONE, mode="FIXTURE", **datasets):
    captures = {
        name: CaptureResult(name, "ROWS", tuple(rows)) if not isinstance(rows, CaptureResult) else rows
        for name, rows in datasets.items()
    }
    result = WorkforceStep().apply(_context(captures, zone=zone, mode=mode))
    return result.sections["workforce"], result.gaps


def _assignment(person="888", **update):
    return {
        "BEMS_ID": person,
        "ROLE": "MECH",
        "TEAM": "ASSY",
        "BASIS": "ASSIGNED",
        "IN_SCOPE": True,
        "EFFECTIVE_FROM": "2026-10-26T06:00:00",
        "EFFECTIVE_TO": None,
        **update,
    }


def _roster(person="888", **update):
    return {
        "PERSON_KEY": person,
        "SHIFT_NUMBER": 1,
        "ROLE": "MECH",
        "TEAM": "ASSY",
        "EFFECTIVE_FROM": "2026-10-26",
        "EFFECTIVE_TO": None,
        **update,
    }


def _mark(person="888", **update):
    return {
        "BEMS_ID": person,
        "PRESENT": True,
        "LOAD_TIMESTAMP": "2026-10-26T06:00:00",
        "PRODUCTION_DAY": "2026-10-26",
        "SHIFT_NUMBER": 1,
        "HOURS": "7.50",
        "SOURCE": "BADGE",
        **update,
    }


def _exception(key, **update):
    return {
        "EXCEPTION_KEY": key,
        "SOURCE_REVISION": "1",
        "PERSON_KEY": "888",
        "PRODUCTION_DAY": "2026-10-26",
        "SHIFT_NUMBER": 1,
        "KIND": "LEAVE",
        "OBSERVED_AT_UTC": CUT,
        "IS_VOIDED": False,
        **update,
    }


def _carry(key, **update):
    return {
        "CARRY_IN_KEY": key,
        "PERSON_KEY": "888",
        "START_UTC": CUT - timedelta(minutes=15),
        "END_UTC": CUT + timedelta(minutes=30),
        "KIND": "TOOL",
        "LINE_NUMBER": 1305,
        **update,
    }


def test_a242_leading_zero_key_not_matched():
    observation = {
        "SOURCE_EVENT_KEY": "E1",
        "SOURCE_REVISION": "1",
        "IS_VOIDED": False,
        "OBSERVED_AT_UTC": CUT,
        "START_UTC": CUT - timedelta(hours=1),
        "END_UTC": CUT,
        "PERSON_KEY": "0012345",
        "TEAM": "ASSY",
    }
    hr = {"BEMS_ID": 12345, "ACCTG_DEPT_CD": "0999", "EMPL_STAT_CD": "A", "EFFDT": DAY}
    refs = {"ACCTG_DEPT_CD": "0999", "PRIMARY_TEAM": "QA"}
    labels = reference_inference(
        (observation,),
        (hr,),
        (refs,),
        (),
        cutoff=CUT,
        cutoff_local_date=DAY,
        window_days=30,
        covered_through=CUT,
    )
    facts, _ = _admit(team_inference=[row.to_row() for row in labels], mode="LIVE")
    assert facts.inference["0012345"].inferred_team == "ASSY"
    assert facts.inference["12345"].inferred_team == "QA"
    assert len(facts.people) == 2 and not facts.assignments and not facts.attendance
    assert facts.by_native["BEMS", "0012345"] != facts.by_native["BEMS", "12345"]
    assert [(n.code, n.entity_key) for n in facts.notes] == [("PERSON_KEY_NUMERIC_MISMATCH", "0012345")]


def test_a247_feed_with_only_out_of_scope_rows_is_empty():
    facts, gaps = _admit(
        person_team_map=[_assignment(IN_SCOPE=False), _assignment("ID2", IN_SCOPE="0")]
    )
    assert [g.code for g in gaps] == ["ASSIGNMENT_FEED_EMPTY"]
    assert not facts.assignments and len(facts.people) == 2
    assert all(p.sources == {"ASSIGNMENT"} for p in facts.people.values())


def test_people_exact_keys_namespace_and_sources():
    facts, _ = _admit(
        person_team_map=[_assignment(), _assignment("Case ")],
        shift_roster=[_roster(), _roster("case")],
        attendance_shift=[_mark(), _mark("Case")],
        people_directory=[{"PERSON_KEY": "OTHER"}],
    )
    assert len(facts.people) == 4
    ident = facts.by_native["fixture-demo", "888"]
    person = facts.people[ident]
    assert ident == digest_id("PER", ("fixture-demo", "888")) == digest_id("PER", person.key)
    assert not person.synthetic and person.purpose_scope == "ANY" and person.origin == "FIXTURE_DEMO"
    assert person.sources == {"ASSIGNMENT", "ROSTER", "ATTENDANCE"}
    assert ("fixture-demo", "OTHER") not in facts.by_native
    assert len({facts.by_native["fixture-demo", k] for k in ("Case ", "Case", "case")}) == 3
    with pytest.raises(TypeError):
        facts.people[ident] = person


def test_a09_effective_assignment_half_open_to_the_second():
    boundary = "2026-10-26T06:01:00"
    before = _assignment(EFFECTIVE_TO=boundary, SUPERINTENDENT="First")
    after = _assignment(EFFECTIVE_FROM=boundary, TEAM="OTHER")
    facts, gaps = _admit(person_team_map=[after, before, {**before, "SUPERINTENDENT": "Second"}])
    assert not gaps and not facts.base_conflicts
    assert [a.seq for a in facts.assignments] == [1, 2]
    first, last = facts.assignments
    assert first.superintendent == "First" and first.source_timezone == ZONE and first.start == CUT
    assert first.raw_from == datetime(2026, 10, 26, 6)
    assert last.start == first.end == CUT + timedelta(minutes=1)
    assert active_assignment(facts, first.person, CUT - timedelta(seconds=1)) is None
    assert active_assignment(facts, first.person, CUT) == first
    assert active_assignment(facts, first.person, first.end) == last


def test_a10_duplicates_conflicts_and_roster_role_only():
    a = _assignment()
    r = _roster()
    facts, gaps = _admit(
        person_team_map=[
            a,
            a,
            _assignment(ROLE="QA"),
            _assignment("person2"),
            _assignment("person2", TEAM="ASSY "),
        ],
        shift_roster=[r, r, _roster(SHIFT_NUMBER=2), _roster("person3"), _roster("person3", ROLE="QA")],
    )
    assert not gaps and len(facts.assignments) == 4 and len(facts.roster) == 4
    p1, p2, p3 = (facts.by_native["fixture-demo", native] for native in ("888", "person2", "person3"))
    assert [(c.seq, c.code) for c in facts.base_conflicts[p1]] == [
        (1, "ASSIGNMENT_CONFLICT"),
        (2, "ROSTER_CONFLICT"),
    ]
    assert facts.base_conflicts[p2][0].code == "ASSIGNMENT_CONFLICT"
    assert p3 not in facts.base_conflicts
    assert active_assignment(facts, p1, CUT) is None


def test_roster_to_date_is_exclusive_and_problem_rows_cannot_create_spans():
    facts, gaps = _admit(
        shift_roster=[
            _roster(EFFECTIVE_TO="2026-10-27"),
            _roster(SHIFT_NUMBER=2, EFFECTIVE_FROM="2026-10-27"),
            _roster(SITE="DEMO "),
            _roster(TEAM=None),
            _roster(SHIFT_NUMBER=4),
        ],
        person_team_map=[_assignment(TEAM=None)],
    )
    assert [g.code for g in gaps] == ["ROSTER_SHIFT_UNDEFINED"]
    assert (
        gaps[0].scope == "PERSON" and gaps[0].entity_key in facts.people and "888" not in gaps[0].detail
    )
    assert len(facts.roster) == 2 and not facts.assignments and not facts.base_conflicts
    assert {n.code for n in facts.notes} == {
        "TEAM_UNKNOWN",
        "ROSTER_TEAM_MISSING",
        "ROSTER_SITE_MISMATCH",
    }


def test_person_map_requires_declared_zone_and_receipt_overrides_fixture_default():
    facts, gaps = _admit(zone=None, person_team_map=[_assignment()])
    assert not facts.assignments and [g.code for g in gaps] == ["SOURCE_TIMEZONE_POLICY_MISSING"]
    capture = CaptureResult(
        "person_team_map", "ROWS", (_assignment(),), receipt={"source_timezone": "UTC"}
    )
    facts, _ = _admit(person_team_map=capture)
    assert facts.assignments[0].start == CUT.replace(hour=6)


def test_present_text_zero_is_not_present():
    bad, issues = canonical_row(REGISTRY["attendance_shift"], _mark("ID1", PRESENT="0"), 0)
    assert [e.code for e in issues] == ["BAD_BOOLEAN"]
    facts, _ = _admit(
        attendance_shift=[
            bad,
            _mark("ID2", PRESENT=False),
            _mark("ID3", LOAD_TIMESTAMP="2026-10-26T06:00:00.001"),
            _mark("ID4", PRODUCTION_DAY="2026-10-27"),
        ]
    )
    assert len(facts.attendance) == 2 and facts.attendance_days == {DAY, DAY + timedelta(days=1)}
    absent = facts.attendance[DAY, 1, facts.by_native["fixture-demo", "ID2"]]
    assert not absent.present and absent.loaded_at == CUT and absent.hours == Decimal("7.50")
    assert facts.production_day == DAY


def test_leave_latest_visible_revision_only_and_non_leave_duty():
    facts, _ = _admit(
        shift_roster=[_roster()],
        availability_exceptions=[
            _exception("later", SOURCE_REVISION="2", IS_VOIDED=True),
            _exception("later", SOURCE_REVISION="10", EVIDENCE_REF="keep"),
            _exception(
                "later",
                SOURCE_REVISION="11",
                IS_VOIDED=True,
                OBSERVED_AT_UTC=CUT + timedelta(seconds=1),
            ),
            _exception("void", SHIFT_NUMBER=2),
            _exception("void", SHIFT_NUMBER=2, SOURCE_REVISION="2", IS_VOIDED=True),
            _exception("lower", SHIFT_NUMBER=3, KIND="leave"),
            _exception(
                "valid",
                KIND="CLASS",
                START_LOCAL="2026-10-26T08:00:00",
                END_LOCAL="2026-10-26T09:00:00",
            ),
            _exception(
                "foreign-zone",
                KIND="CLASS",
                LOCAL_TIME_ZONE="America/Chicago",
                START_LOCAL="2026-10-26T08:00:00",
                END_LOCAL="2026-10-26T09:00:00",
            ),
            _exception(
                "bad", KIND="CLASS", START_LOCAL="2026-10-26T09:00:00", END_LOCAL="2026-10-26T08:00:00"
            ),
        ],
    )
    person = facts.by_native["fixture-demo", "888"]
    assert facts.leave == {(person, DAY, 1)}
    assert len(facts.leave_marks) == 1 and facts.leave_marks[0].evidence == "keep"
    assert [(d.kind, d.start, d.end) for d in facts.locked_duty] == [
        ("OTHER", CUT.replace(hour=12), CUT.replace(hour=13)),
        ("OTHER", CUT.replace(hour=13), CUT.replace(hour=14)),
    ]
    assert [n.code for n in facts.notes] == ["AVAILABILITY_EXCEPTION_UNUSABLE"] * 2


def test_locked_carry_in_not_clipped_unknowns_reported_and_deterministic():
    rows = [
        _carry("known"),
        _carry("at-cut", END_UTC=CUT),
        _carry("foreign", PERSON_KEY="unknown"),
        _carry("odd", KIND="X"),
    ]
    facts, _ = _admit(shift_roster=[_roster()], carry_in=rows)
    duty = facts.locked_duty
    assert len(duty) == 2 and {d.kind for d in duty} == {"TOOL", "OTHER"}
    assert all(
        d.line == 1305
        and d.start == CUT - timedelta(minutes=15)
        and d.end == CUT + timedelta(minutes=30)
        for d in duty
    )
    assert len({d.id for d in duty}) == 2 and len(facts.people) == 1
    assert {n.code for n in facts.notes} == {"CARRY_IN_PERSON_UNKNOWN", "CARRY_IN_KIND_UNKNOWN"}
    assert _admit(shift_roster=[_roster()], carry_in=rows)[0] == facts


def test_authorizations_preserve_supplied_minutes_and_inclusive_end():
    auth = {
        "TEAM": "ASSY",
        "SHIFT_NUMBER": 1,
        "DATE_FROM": DAY.isoformat(),
        "DATE_TO": DAY.isoformat(),
        "MINUTES": 90,
        "AUTHORITY": "test",
        "EVIDENCE_REF": "R",
    }
    facts, _ = _admit(ot_authorizations=[auth, {**auth, "MINUTES": 30}])
    assert [o.minutes for o in facts.ot] == [90, 30]
    assert all(o.from_date == DAY == o.to_date and o.evidence == "R" for o in facts.ot)


def test_demo_workforce_repeatable():
    facts = demo_workforce()
    assert facts == demo_workforce()
    assert (
        len(facts.people) == len(facts.assignments) == len(facts.roster) == len(facts.attendance) == 41
    )
    assert not facts.base_conflicts and len(facts.leave) == 1


def test_invalid_source_fields_never_admit_facts_or_oversized_keys():
    rows = (_roster(TEAM=" "), _roster("A" * 65), _roster("failed", EFFECTIVE_TO="malformed"))
    capture = CaptureResult(
        "shift_roster",
        "ROWS",
        rows,
        errors=(
            {"ordinal": 1, "column": "PERSON_KEY", "code": "BAD_TEXT"},
            {"ordinal": 2, "column": "EFFECTIVE_TO", "code": "BAD_SOURCE_DATE"},
        ),
    )
    facts, _ = _admit(shift_roster=capture, person_team_map=[_assignment(TEAM="")])
    assert not facts.roster and not facts.assignments
    assert ("fixture-demo", "A" * 65) not in facts.by_native
    assert {n.code for n in facts.notes} == {"TEAM_UNKNOWN", "ROSTER_TEAM_MISSING"}


def test_certified_empty_carry_in_is_distinct_from_unavailable():
    status = lambda state: CaptureResult("carry_in", state)
    _, gaps = _admit(carry_in=status("FAILED"))
    assert [g.code for g in gaps if g.dataset == "carry_in"] == ["CARRY_IN_UNAVAILABLE"]
    _, gaps = _admit(carry_in=status("CERTIFIED_EMPTY"))
    assert not any(g.dataset == "carry_in" for g in gaps)
