"""A129 and A130. Indicators beside team results, independent of the awarded score."""

from dataclasses import replace
from datetime import date, timedelta
from fractions import Fraction
from types import SimpleNamespace

import pytest

from focus.codec import CodecError, canonical_bytes, decode_canonical, strict_loads
from focus.config import load_settings
from focus.contracts.evaluation import decode_loss
from focus.contracts.events import OffplanFact, UnitFact
from focus.data.history_store import JobOutcome, TeamShift
from focus.data.performance_store import StoredJob, StoredShift
from focus.performance import diagnostics, score
from focus.policy import load_policy_set
from tests.unit.test_disruption import END, GOAL_ID, SHIFT, START, U1, U2, A, claim, decision

TODAY = date(2026, 10, 26)


def _unit(status, minutes, uid=U1.id, *, approved=False, silent=False):
    return UnitFact(
        GOAL_ID,
        uid,
        status,
        Fraction(minutes),
        ("NO_REASON_ON_RECORD",) if silent else (),
        approved=approved,
    )


def _extra(minutes, **kw):
    return replace(OffplanFact("test", A, "X", SHIFT, Fraction(minutes), (), True), **kw)


def _facts(silent):
    return (
        _unit("MISSED", silent, silent=True),
        _unit("EARNED", 400 - silent, U2.id),
    )


def _shift(silent, extra):
    return diagnostics.swap_watch(_facts(silent), [_extra(extra)])


def _stored(team, index, watch=None, execution=None):
    day = TODAY + timedelta(days=index // 3)
    number = index % 3 + 1
    first = START + timedelta(hours=8 * index)
    last = END + timedelta(hours=8 * index)
    shift = TeamShift(
        day,
        number,
        first,
        last,
        "DEMO",
        None,
        None,
        None,
        None,
        (),
        loss_by_cause={"swap": watch, "executability": execution},
    )
    # Replay of historical evidence can carry opaque JSON.
    restored = decode_canonical(canonical_bytes(shift), TeamShift)
    return StoredShift(
        SimpleNamespace(team=team, shift_id=f"DEMO:{day}:S{number}"),
        restored,
        True,
    )


def test_typed_and_historical_diagnostics_preserve_exact_wire():
    item = diagnostics.shift_executability(_facts(40), [], [])
    row = _stored("A", 0, _shift(40, 30), item)
    raw = canonical_bytes(row.shift.loss_by_cause)
    typed = decode_loss(raw)
    assert typed == {"swap": _shift(40, 30), "executability": item}
    assert raw == canonical_bytes(typed)
    typed_row = row._replace(shift=replace(row.shift, loss_by_cause=typed))
    assert diagnostics.pooled_diagnostics(iter([typed_row])) == diagnostics.pooled_diagnostics([row])
    assert decode_loss(b'{"flags":["DEMO"]}') == {"flags": ("DEMO",)}
    assert decode_loss(b'{"swap":null,"executability":null}') == {"swap": None, "executability": None}
    broken = strict_loads(raw)
    del broken["swap"]["D"]
    with pytest.raises(CodecError, match="MISSING_FIELD"):
        decode_loss(canonical_bytes(broken))
    with pytest.raises(CodecError, match="DUPLICATE_JSON_KEY"):
        decode_loss(b'{"swap":null,"swap":null}')


def test_swap_watch_definitions():
    series = [
        _shift(miss, credited) for miss, credited in [(50, 0), (100, 60), (0, 200), (40, 100), (20, 40)]
    ]
    total = diagnostics.pooled_swap(iter(series))
    assert [s.possible_swap for s in series] == [0, 60, 0, 40, 20]
    assert total.D == 2000 and total.Uc == 400
    assert total.missed_unexcused == total.missed_no_reason == 210
    assert total.possible_swap == 120
    assert total.swap_share_of_unplanned == Fraction(3, 10)
    assert total.swap_share_of_expected == Fraction(3, 50)
    assert diagnostics.swap_flags(series) == ("SWAP_WATCH",)
    assert not diagnostics.swap_flags(series[:-1])
    rows = [_stored("A", i, w) for i, w in enumerate(series)]
    result = diagnostics.pooled_diagnostics(rows)
    assert result["executability"] is None
    assert result["swap"].possible_swap == total.possible_swap
    assert result["swap"].flags_by_team == {"A": ("SWAP_WATCH",)}
    # Mixing two teams with fewer than five shifts each cannot trigger the watch.
    assert not diagnostics.pooled_diagnostics(rows[:4] + [_stored("B", 4, series[-1])])["swap"].flags


def test_swap_ignores_claimed_misses():
    claimed = _unit("MISSED", 90)
    approved = _unit("MISSED", 10, U2.id, approved=True)
    watch = diagnostics.swap_watch([claimed, approved], [_extra(100)])
    assert watch.missed_unexcused == watch.D == 90
    assert watch.missed_no_reason == watch.possible_swap == 0
    silent = replace(claimed, reasons=("NO_REASON_ON_RECORD",))
    unknown = diagnostics.swap_watch(
        [silent], [_extra(45, credited=None, reasons=("OOS_CLASSIFICATION_UNKNOWN",))]
    )
    assert unknown.missed_no_reason == 90
    assert unknown.Uc is unknown.possible_swap is None
    assert diagnostics.pooled_swap([watch, unknown]).swap_share_of_expected is None
    assert (
        diagnostics.swap_watch(
            [silent], [_extra(45, credited=False, reasons=("OUT_OF_SEQUENCE_BY_CHOICE",))]
        ).possible_swap
        == 0
    )


def test_swap_must_restricted_to_must_units():
    facts = [
        _unit("MISSED", 13, silent=True),
        _unit("MISSED", 25, U2.id, silent=True),
        _unit("MISSED", 90, "approved", approved=True),
        _unit("DONE_BEFORE_SHIFT", 45, "early"),
        _unit("EARNED", 87, "earned"),
    ]
    tiers = {f.unit_id: "MUST" for f in facts} | {U2.id: None}
    watch = diagnostics.swap_watch(facts, [_extra(15)], tiers=tiers)
    assert watch.D == 125 and watch.D_MUST == 100
    assert watch.possible_swap == 15
    assert watch.missed_no_reason_MUST == watch.possible_swap_MUST == 13
    assert watch.swap_share_of_MUST == Fraction(13, 100)
    assert diagnostics.swap_flags([watch] * 5) == ("SWAP_WATCH", "SWAP_WATCH_MUST")
    # Exactly 5% of credited minutes and 2% of MUST expected minutes.
    boundary = diagnostics.swap_watch(_facts(8), [_extra(160)], tiers={U1.id: "MUST", U2.id: "MUST"})
    assert not diagnostics.swap_flags([boundary] * 5)


def test_swap_pooled_by_sums():
    missed = _shift(60, 0)
    extra = _shift(0, 60)
    pooled = diagnostics.pooled_swap([missed, extra])
    assert pooled.missed_unexcused == pooled.Uc == 60
    assert pooled.possible_swap == 0
    assert pooled.swap_share_of_unplanned == 0
    assert diagnostics.pooled_swap([missed, None]) is None
    assert diagnostics.pooled_swap([]) is None


def _review(origin="TEAM-PRE"):
    c = claim("CROSS_TEAM_PREDECESSOR", origin_team=origin)
    return c, decision(c, unit_claims=((U1.id, c.id),))


def test_plan_executability_values():
    c, d = _review()
    work = diagnostics.shift_executability
    a = work([_unit("EARNED", 50), _unit("MISSED", 50, U2.id)], [], [])
    b = work([_unit("MISSED", 100, approved=True), _unit("EARNED", 200, U2.id)], [c], [d])
    e = work([_unit("DONE_BEFORE_SHIFT", 20), _unit("EARNED", 80, U2.id)], [], [])
    rows = [_stored(team, 0, execution=item) for team, item in zip("ABC", [a, b, e], strict=True)]
    total = diagnostics.executability(rows)
    assert diagnostics.pooled_diagnostics(rows)["executability"] == total
    assert total == diagnostics.executability([diagnostics.executability([b, e]), a])
    assert total.B == 500 and total.E == 120 and total.D == 380 and total.Cp == 330
    assert total.adherence_pooled == Fraction(33, 38)
    assert total.unexcused_shortfall_share == Fraction(5, 38)
    assert total.done_before_shift_share == Fraction(1, 25)
    assert total.excused_share == Fraction(6, 25)
    assert total.excused_share_by_cause == {
        "CROSS_TEAM_PREDECESSOR": Fraction(1, 5),
        "DONE_BEFORE_SHIFT": Fraction(1, 25),
    }
    assert total.excused_share_by_causing_team == {
        "TEAM-PRE": Fraction(1, 5),
        "UNATTRIBUTED": Fraction(1, 25),
    }
    assert total == diagnostics.executability(reversed(rows))
    assert work([_unit("DONE_BEFORE_SHIFT", 12)], [], []).adherence_pooled is None


def test_loss_by_causing_team_from_claim_origin():
    facts = [_unit("MISSED", Fraction(65, 3), approved=True)]
    c, d = _review()
    work = diagnostics.shift_executability
    unrelated = claim("LATE_PART", "not-approved")
    first = work(facts, [c, unrelated], [d, d])
    assert first.loss_by_causing_team == {"TEAM-PRE": Fraction(65, 3)}
    assert first.excused_share_by_causing_team == {"TEAM-PRE": Fraction(1)}
    assert c.executing_team not in first.loss_by_causing_team
    other = decision(unrelated, "other", unit_claims=((U1.id, unrelated.id),))
    conflict = work(facts, [c, unrelated], [d, other])
    assert conflict.E == first.E and conflict.excused_share_by_cause == {"MULTIPLE_CAUSES": 1}
    assert conflict.excused_share_by_causing_team == {"UNATTRIBUTED": 1}
    withdrawn = replace(
        other, id=d.id, decision="REJECTED", approved_units=(), unit_claims=(), supersedes=other.id
    )
    assert work(facts, [unrelated], [other, withdrawn]).loss_by_cause == {"UNKNOWN": first.E}


def test_repeat_miss_jobs_threshold():
    def job(team, date_offset, outcome="missed", causes=None):
        day = TODAY - timedelta(days=date_offset)
        shift = f"DEMO:{day}:S1"
        row = JobOutcome("BASELINE", None, outcome, Fraction(90), False, causes=causes)
        return StoredJob("evaluation", team, shift, day, None, row, None)

    two = [job("A", 0), job("A", 0), job("A", 1), job("B", 14), job("C", -1), job("B", 0, "excused")]
    assert not diagnostics.repeat_miss_jobs(two, TODAY)
    third = job("B", 13, "excused", "LATE_PART,DURATION_OVERRUN")
    assert diagnostics.repeat_miss_jobs(two + [third], TODAY) == ("BASELINE",)
    assert diagnostics.repeat_miss_jobs(two + [job("B", 0)], TODAY) == ("BASELINE",)
    assert not diagnostics.repeat_miss_jobs(
        two + [third._replace(job=replace(third.job, soi="OTHER"))], TODAY
    )


def test_alarm_two_consecutive_shifts():
    work = diagnostics.shift_executability
    boundary = work(_facts(40), [], [])
    high = work(_facts(41), [], [])
    assert not diagnostics.plan_quality_alarm([high])
    assert not diagnostics.plan_quality_alarm([high, boundary, high])
    assert not diagnostics.plan_quality_alarm([high, None, high])
    assert diagnostics.plan_quality_alarm([high, high])
    rows = [_stored("A", 3, execution=high), _stored("A", 2, execution=high)]
    assert diagnostics.pooled_diagnostics(rows)["executability"].plan_quality_alarm is None
    assert diagnostics.pooled_diagnostics(rows, fleet=True)["executability"].plan_quality_alarm
    gap = [rows[1], _stored("A", 4, execution=high)]
    assert not diagnostics.pooled_diagnostics(gap, fleet=True)["executability"].plan_quality_alarm
    # Two simultaneous teams are one fleet shift. Sum minutes before deciding.
    mixed = [*rows, _stored("B", 2, execution=work([_unit("EARNED", 300)], [], []))]
    assert not diagnostics.pooled_diagnostics(mixed, fleet=True)["executability"].plan_quality_alarm


@pytest.mark.parametrize("status", ["UNKNOWN", "PENDING"])
def test_unknowns_and_missing_rollup_inputs_stay_unknown(status):
    facts = [_unit(status, 100)]
    assert diagnostics.swap_watch(facts, []) is None
    assert diagnostics.shift_executability(facts, [], []) is None
    assert diagnostics.pooled_diagnostics([_stored("A", 1)]) == {"swap": None, "executability": None}


@pytest.fixture(scope="module")
def policy():
    return load_policy_set(load_settings({})).grading


def _result(units, extras, policy):
    c = score.components(units, extras, [], policy)
    return canonical_bytes((c, score.status_and_score(c, policy)))


def test_swap_never_changes_score(policy):
    units, extras = _facts(68), [_extra(45)]
    before = _result(units, extras, policy)
    assert diagnostics.swap_watch(units, extras).possible_swap == 45
    assert before == _result(units, extras, policy)


def test_executability_changes_no_score(policy):
    units, extras = _facts(68), [_extra(45)]
    before = _result(units, extras, policy)
    assert diagnostics.shift_executability(units, [], []).adherence_pooled == Fraction(332, 400)
    assert before == _result(units, extras, policy)


def test_swap_never_ranked():
    rows = [_stored("A", i, _shift(60, 80)) for i in range(5)]
    watch = diagnostics.pooled_diagnostics(rows)["swap"]
    assert watch.flags and b"rank" not in canonical_bytes(watch).lower()


def test_no_rank_fields():
    item = diagnostics.shift_executability(_facts(10), [], [])
    rows = [_stored("A", 0, _shift(10, 15), item)]
    payload = canonical_bytes(diagnostics.pooled_diagnostics(rows, fleet=True))
    assert b"rank" not in payload.lower()
