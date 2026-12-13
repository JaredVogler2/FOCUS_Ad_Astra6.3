"""Small canonical projections with independently checkable evidence for the weekly league."""

from dataclasses import replace
from datetime import UTC, datetime, timedelta
from decimal import Decimal
from fractions import Fraction

import pytest

from focus.codec import canonical_bytes, content_sha256
from focus.config import load_settings
from focus.contracts.events import OffplanFact, OosFact, UnitFact
from focus.contracts.planning import EarningUnit, FrozenGoal
from focus.data.gridiron_inputs import Row
from focus.gridiron.contracts import (
    Franchise,
    GateContext,
    League,
    LeagueMode,
    Participant,
    Phase,
    WeekEvidence,
    WeekWindow,
)
from focus.gridiron.identity import gridiron_id
from focus.gridiron.policy import GridironPolicy
from focus.gridiron.ratings import rate_franchise, rate_week
from focus.gridiron.serializers import decode_rating, rating_payload
from focus.ids import JobKey, PhaseKey, digest_id
from focus.performance import score as canonical
from focus.performance.outcomes import job_rows
from focus.policy import load_policy_set
from focus.timebase import Interval

SCOPE = "SITE=DEMO;PROGRAM=787"
LEAGUE = League(
    gridiron_id("GLG", SCOPE, "TEST"), SCOPE, "TEST", "Synthetic", LeagueMode.FIXTURE, "UTC"
)
TEAM = Franchise(
    gridiron_id("GFR", LEAGUE.id, "RIV"),
    LEAGUE.id,
    "RIV",
    "DEMO-RIV",
    "Riveters",
    "RIV",
    "#000000",
    "#FFFFFF",
)
START = datetime(2026, 8, 10, tzinfo=UTC)
END = START + timedelta(weeks=1)
CUTOFF = END + timedelta(hours=48)
SEASON = gridiron_id("GSN", LEAGUE.id, "2026")
WEEK = WeekWindow(
    gridiron_id("GWK", SEASON, 1), SEASON, 1, Phase.REGULAR, "2026-W33", START, END, CUTOFF
)
COVERED = Row(
    scope_key=SCOPE,
    observation_run_id=digest_id("OBR", "synthetic"),
    as_of_utc=CUTOFF,
    mode="FIXTURE",
    status="ROWS",
    complete=True,
    covered_through_utc=CUTOFF,
    rows_seen=1,
    admitted=1,
    content_sha=content_sha256("coverage"),
    is_head=True,
)


def _phase(label):
    return PhaseKey(JobKey("DEMO", "787", 1301, label, None, None, None, None), "WORK", 0)


def _source(index, grading):
    """Build the frozen goal and permanent rows with the same producers as the weekly views."""
    start = START + timedelta(days=index, hours=6)
    window = Interval(start, start + timedelta(hours=8))
    shift_id = f"DEMO|{start.date()}|1"
    plan = digest_id("PLN", index)
    key = digest_id("GOAL", (plan, TEAM.focus_team, shift_id))
    identity = {
        "scope_key": SCOPE,
        "team": TEAM.focus_team,
        "shift_id": shift_id,
        "production_day": start.date(),
        "evaluation_id": digest_id("EVL", index),
    }
    units, facts, extras, violations = [], [], [], []
    # Day one: 200 earned, 200 missed, 50 excused (all behind gate), 50 extra.
    # Day two: 100 earned out of sequence, none behind gate.
    work = (
        ((200, "EARNED", 1), (200, "MISSED", 2), (50, "MISSED", 3))
        if not index
        else ((100, "EARNED", 0),)
    )
    for seq, (minutes, status, lag) in enumerate(work, 1):
        phase = _phase(f"JOB{index}-{seq}")
        uid = digest_id("UNIT", (key, phase.id, 1))
        units.append(
            EarningUnit(
                uid,
                phase.job,
                phase,
                1,
                Fraction(minutes),
                "baseline_proxy",
                start.date() - timedelta(days=lag),
                Fraction(lag, 8),
                None,
                "PLAN",
                "TEST",
                "v1",
            )
        )
        facts.append(UnitFact(key, uid, status, Fraction(minutes), (), approved=seq == 3))
    if index:
        violations.append(
            OosFact(
                digest_id("SQV", "test"),
                phase,
                start,
                key,
                uid,
                Fraction(minutes),
                True,
                True,
                "OUT_OF_SEQUENCE_BY_CHOICE",
            )
        )
    else:
        extras.append(
            OffplanFact(
                digest_id("EVT", "extra"),
                _phase("EXTRA"),
                TEAM.focus_team,
                shift_id,
                Fraction(50),
                (),
                True,
                window.end,
                key,
            )
        )
    components = canonical.components(facts, extras, violations, grading)
    frozen = FrozenGoal(
        key,
        plan,
        TEAM.focus_team,
        shift_id,
        window,
        None,
        tuple(units),
        components.B0,
        content_sha256(tuple(u.id for u in units)),
        grading.policy_id,
    )
    goal = Row(
        **identity,
        goal_id=key,
        plan_id=plan,
        window_end_utc=window.end,
        overtime_end_utc=None,
        unit_count=len(units),
        membership_sha=frozen.membership_sha,
        payload=frozen,
    )
    shift = Row(
        **identity,
        shift_number=1,
        window_start_utc=start,
        window_end_utc=window.end,
        status=canonical.status_and_score(components, grading)[0],
        revision=1,
        goal_id=key,
        plan_of_record_id=plan,
        policy_sha=grading.semantic_sha,
        components=components,
        reasons=components.reasons,
        evaluated_at_utc=window.end,
        version=1,
    )
    unit_rows = tuple(
        Row(
            **identity,
            goal_id=key,
            unit_id=u.id,
            unit_seq=i,
            job_id=u.job.id,
            phase_kind=u.phase.kind,
            segment_ordinal=u.segment,
            line_number=u.job.line,
            gate_basis=u.gate_basis,
            spm=u.standard_person_minutes,
            standard_person_minutes=u.standard_person_minutes,
            behind_factor=u.behind_factor,
        )
        for i, u in enumerate(units, 1)
    )
    jobs = tuple(
        Row(
            **identity,
            seq=i,
            unit_id=j.unit_id,
            job_id=j.job_id,
            soi=j.soi,
            line_number=j.line_number,
            phase_kind=j.phase_kind,
            phase_ordinal=j.phase_ordinal,
            minutes=j.minutes,
            outcome=j.outcome,
            origin=j.origin,
            out_of_sequence=j.out_of_sequence,
        )
        for i, j in enumerate(job_rows(units, facts, extras, violations, ()), 1)
    )
    return shift, goal, unit_rows, jobs


def _defect(index=1):
    return Row(
        scope_key=SCOPE,
        evidence_id=digest_id("DEF", index),
        job_id=_phase("JOB0-1").job.id,
        root_job_id=None,
        rework_class="NC",
        origin_team=TEAM.focus_team,
        ingested_at_utc=START,
        content_sha=content_sha256(index),
    )


def _bind(ev, coverage=COVERED, *, revision=1):
    from focus.gridiron.evidence import feed_receipts

    feeds = tuple(
        feed_receipts(
            ev.week,
            ev.shifts,
            ev.jobs,
            ev.goals,
            ev.units,
            coverage,
            ev.defects,
            CUTOFF,
            revision=revision,
        )
    )
    return replace(
        ev, feeds=feeds, inputs_sha=content_sha256(sorted(r.source_digest_sha for r in feeds))
    )


@pytest.fixture(scope="module")
def inputs():
    cfg = load_settings({"FOCUS_GRIDIRON_ENABLED": "true"})
    policies = load_policy_set(cfg)
    ctx = GateContext(LEAGUE, GridironPolicy.from_policy(policies.gridiron), cfg)
    shifts, goals, units, jobs = zip(*(_source(i, policies.grading) for i in (0, 1)), strict=True)
    return WeekEvidence(
        WEEK,
        (TEAM,),
        (),
        "",
        ctx,
        policies.grading,
        shifts=shifts,
        jobs=jobs[0] + jobs[1],
        goals=goals,
        units=units[0] + units[1],
        defects=(_defect(),),
    )


def _rating(ev):
    from focus.gridiron.evidence import franchise_inputs

    policy = ev.context.policy
    receipts, status, reasons = franchise_inputs(ev, TEAM, policy)
    return tuple(receipts), rate_franchise(TEAM.id, receipts, status, reasons, {}, policy)


def test_pooled_not_averaged(inputs):
    ev = _bind(inputs)
    rows, team = _rating(ev)
    assert team.canonical_status == "demonstration" and team.status == "READY"
    assert len(rows) == 5
    measures = {r.code: r for r in rows}
    result = measures["PLAN_ADHERENCE"]
    assert (result.numerator, result.denominator, result.raw, result.sample) == (
        300,
        500,
        Fraction(3, 5),
        500,
    )
    assert result.raw != Fraction(3, 4)
    assert measures["OUTPUT_ATTAINMENT"].raw == Fraction(7, 10)
    assert measures["SEQUENCE_DISCIPLINE"].raw == Fraction(4, 5)
    quality = measures["FIRST_PASS_QUALITY"]
    assert (quality.numerator, quality.denominator, quality.unit, quality.raw) == (
        1,
        3,
        "jobs",
        Fraction(2, 3),
    )
    gate = measures["GATE_RECOVERY"]
    assert (gate.numerator, gate.denominator, gate.raw) == (200, 400, Fraction(1, 2))
    assert all(a.raw == measures[a.measure].raw for a in team.attributes if a.status == "READY")
    assert team.attributes[0].rating == Decimal("68.3")
    assert all(a.weight == 0 and a.rating is None for a in team.attributes if a.status == "UNAVAILABLE")


def test_receipts_reproduce(inputs):
    from focus.gridiron.evidence import reconcile

    ev = _bind(inputs)
    shuffled = _bind(
        replace(
            inputs,
            shifts=inputs.shifts[::-1],
            jobs=inputs.jobs[::-1],
            goals=inputs.goals[::-1],
            units=inputs.units[::-1],
        )
    )
    assert ev.inputs_sha == shuffled.inputs_sha
    assert {f.code: f for f in ev.feeds} == {f.code: f for f in shuffled.feeds}
    expected = {
        "TEAM_SHIFT_PERFORMANCE": [(s.evaluation_id, s.revision) for s in ev.shifts],
        "JOB_OUTCOME": [(j.evaluation_id, j.seq, content_sha256(j)) for j in ev.jobs],
        "GOAL_UNITS": [(g.goal_id, g.membership_sha) for g in ev.goals],
        "DEFECT_EVIDENCE": [(d.evidence_id, d.content_sha) for d in ev.defects],
    }
    assert {f.code for f in ev.feeds} == expected.keys()
    for receipt in ev.feeds:
        assert receipt.source_digest_sha == content_sha256(sorted(expected[receipt.code]))
        assert receipt.id == gridiron_id("GFD", ev.week.id, 1, receipt.code, receipt.source_digest_sha)
    rows, rating = _rating(ev)
    proof = reconcile(ev, TEAM, rows, rating)
    assert not proof.failures
    assert {v["id"] for v in proof.checks} == {"R1", "R2", "R3", "R4", "R5", "R6"}
    assert proof.sha == content_sha256({"checks": proof.checks, "inputs_sha": proof.inputs_sha})
    result = rate_week(ev, {}, ev.context.policy)
    assert result.outcome == "FROZEN" and result.franchises[0].reconciliation_sha == proof.sha
    encoded = rating_payload(result)
    assert rating_payload(decode_rating(encoded)) == encoded
    assert encoded == rating_payload(rate_week(shuffled, {}, ev.context.policy))


@pytest.mark.parametrize("tamper", ["R1", "R2", "R3", "R4", "R5", "R6"])
def test_direct_reconciliation_detects_tampering(inputs, tamper):
    from focus.gridiron.evidence import reconcile

    ev = _bind(inputs)
    rows, rating = _rating(ev)
    wrong = gridiron_id("GPL", LEAGUE.id, "SYNTHETIC_PERSON", 1)
    if tamper == "R1":
        ev = replace(ev, jobs=(Row(ev.jobs[0], minutes=Fraction(201)), *ev.jobs[1:]))
    if tamper == "R2":
        ev = replace(
            ev,
            jobs=tuple(
                Row(r, evaluation_id=digest_id("EVL", "obsolete"))
                if r.evaluation_id == ev.shifts[1].evaluation_id
                else r
                for r in ev.jobs
            ),
        )
    if tamper == "R3":
        rows = tuple(
            replace(row, numerator=Fraction(10)) if row.code == "PLAN_ADHERENCE" else row
            for row in rows
        )
    if tamper == "R4":
        rating = replace(rating, defense=Decimal("0.1"))
    if tamper == "R5":
        rows = (replace(rows[0], refs=(wrong,)), *rows[1:])
    if tamper == "R6":
        shares = tuple((u.unit_id, 1) for u in ev.units)
        second = gridiron_id("GPL", LEAGUE.id, "SYNTHETIC_PERSON", 2)
        ev = replace(
            ev, persons=(Participant(wrong, TEAM.id, shares), Participant(second, TEAM.id, shares))
        )
    failed = reconcile(ev, TEAM, rows, rating)
    assert tamper in failed.failures
    assert wrong.encode() not in canonical_bytes(failed)


def test_reconciliation_mismatch_withholds_the_card(inputs):
    ev = _bind(replace(inputs, jobs=(Row(inputs.jobs[0], minutes=Fraction(201)), *inputs.jobs[1:])))
    run = rate_week(ev, {}, ev.context.policy)
    assert run.outcome == "FROZEN" and "R1" in run.proofs[0].failures
    (team,) = run.franchises
    assert team.status == "UNKNOWN" and "RECONCILIATION_FAILED:R1" in team.reasons
    assert team.overall is team.offense is team.defense is None


@pytest.mark.parametrize(
    "adjustment,reason",
    [
        ({"status": "EMPTY_UNCERTIFIED"}, "DEFECT_FEED_NOT_CERTIFIED"),
        ({"status": "NOT_PROBED"}, "DEFECT_FEED_NOT_CERTIFIED"),
        ({"complete": False}, "DEFECT_FEED_NOT_CERTIFIED"),
        ({"covered_through_utc": CUTOFF - timedelta(microseconds=1)}, "DEFECT_FEED_BEHIND"),
    ],
)
def test_uncertified_defect_feed_withholds_every_card(inputs, adjustment, reason):
    ev = _bind(inputs, Row(COVERED, **adjustment))
    head = next(r for r in ev.feeds if r.code == "DEFECT_EVIDENCE")
    assert head.issue == (
        "WATERMARK_BEFORE_CUTOFF" if reason == "DEFECT_FEED_BEHIND" else "FEED_NOT_CERTIFIED"
    )
    rows, rating = _rating(ev)
    assert rating.status == "UNKNOWN" and reason in rating.reasons
    assert len(rows) == 5 and all(a.rating is a.raw is None for a in rating.attributes)


@pytest.mark.parametrize(
    "outcome,reason", [(None, "UNIT_OUTCOME_MISSING"), ("open", "UNIT_OUTCOME_OPEN")]
)
def test_incomplete_behind_gate_unit_withholds_all_attributes(inputs, outcome, reason):
    jobs = tuple(
        Row(r, outcome=outcome) if r.unit_id == inputs.units[1].unit_id else r
        for r in inputs.jobs
        if outcome or r.unit_id != inputs.units[1].unit_id
    )
    ev = _bind(replace(inputs, jobs=jobs))
    _, rating = _rating(ev)
    assert rating.status == "UNKNOWN" and reason in rating.reasons
    assert all(a.rating is None for a in rating.attributes)


def test_certified_empty_and_defect_saturation(inputs):
    empty = _bind(
        replace(inputs, defects=()), Row(COVERED, status="CERTIFIED_EMPTY", admitted=0, rows_seen=0)
    )
    rows, team = _rating(empty)
    assert team.status == "READY"
    assert next(r for r in rows if r.code == "FIRST_PASS_QUALITY").raw == 1
    many = _bind(
        replace(inputs, defects=tuple(_defect(i) for i in range(5))),
        Row(COVERED, admitted=5, rows_seen=5),
    )
    rows, team = _rating(many)
    assert team.status == "READY"
    assert next(r for r in rows if r.code == "FIRST_PASS_QUALITY").raw == 0


def test_unscored_shift_makes_franchise_unknown(inputs):
    bad = Row(inputs.shifts[1], status="unknown")
    ev = _bind(replace(inputs, shifts=(inputs.shifts[0], bad)))
    _, team = _rating(ev)
    assert team.status == "UNKNOWN" and "SHIFTS_NOT_SCORED: 1 of 2" in team.reasons
    ev = _bind(replace(inputs, shifts=tuple(Row(s, policy_sha="0" * 64) for s in inputs.shifts)))
    _, team = _rating(ev)
    assert team.status == "UNKNOWN" and "GRADING_POLICY_MISMATCH" in team.reasons


def test_unknown_goal_evidence_and_unmatched_outcomes(inputs):
    for partial in (
        replace(inputs, goals=()),
        replace(inputs, units=inputs.units[:-1]),
        replace(inputs, units=(Row(inputs.units[0], behind_factor=None), *inputs.units[1:])),
        replace(inputs, units=(Row(inputs.units[0], spm=None), *inputs.units[1:])),
    ):
        _, team = _rating(_bind(partial))
        assert team.status == "UNKNOWN" and "GOAL_PAYLOAD_INCOMPLETE" in team.reasons
    duplicate = Row(inputs.jobs[0], seq=22)
    _, team = _rating(_bind(replace(inputs, jobs=(*inputs.jobs, duplicate))))
    assert team.status == "UNKNOWN" and "UNIT_OUTCOME_MISSING" in team.reasons


def test_empty_week_requires_covered_feeds(inputs):
    from focus.gridiron.evidence import feed_receipts

    empty = replace(inputs, shifts=(), goals=(), jobs=(), units=(), defects=())
    covered = Row(COVERED, status="CERTIFIED_EMPTY", admitted=0, rows_seen=0)
    certified = _bind(empty, covered)
    assert all(f.status == "CERTIFIED_EMPTY" and f.rows_read == 0 for f in certified.feeds)
    _, neutral = _rating(certified)
    assert neutral.status == "NEUTRAL" and neutral.reasons == ("NO_PLANNED_WORK",)
    incomplete = feed_receipts(WEEK, (), (), (), (), covered, (), END)
    assert all(r.status == "NOT_PROBED" for r in incomplete if r.code != "DEFECT_EVIDENCE")
    _, unknown = _rating(replace(certified, feeds=incomplete))
    assert unknown.status == "UNKNOWN" and "FEED_NOT_CERTIFIED" in unknown.reasons
    _, unknown = _rating(_bind(empty, None))
    assert unknown.status == "UNKNOWN" and "DEFECT_FEED_NOT_CERTIFIED" in unknown.reasons
    unreadable = _bind(empty, Row(covered, status="FAILED"))
    result = rate_week(unreadable, {}, unreadable.context.policy)
    assert result.outcome == "REJECTED" and result.reason == "FEED_UNREADABLE" and not result.franchises


def test_reconciliation_uses_six_place_display_precision(inputs):
    from focus.gridiron.evidence import reconcile

    normal = _bind(inputs)
    receipts, rating = _rating(normal)
    for extra, valid in ((Fraction(4, 10**7), True), (Fraction(5, 10**7), False)):
        altered = Row(inputs.jobs[0], minutes=inputs.jobs[0].minutes + extra)
        proof = reconcile(replace(normal, jobs=(altered, *inputs.jobs[1:])), TEAM, receipts, rating)
        assert ("R1" not in proof.failures) is valid


def test_positive_crew_reconciliation_and_membership_gate(inputs):
    from focus.gridiron.evidence import player_inputs, reconcile

    assigned = tuple((u.unit_id, 2) for u in inputs.units)
    roster = tuple(
        Participant(gridiron_id("GPL", LEAGUE.id, "SYNTHETIC_PERSON", i), TEAM.id, assigned)
        for i in (1, 2)
    )
    ev = replace(_bind(inputs), persons=roster)
    records = tuple(player_inputs(ev, TEAM, ev.context.policy))
    assert len(records) == 2
    for player_id, measures, shifts, reasons in records:
        assert not reasons and shifts == 2
        assert all(
            m.subject_id == player_id and player_id.encode() not in canonical_bytes(m.refs)
            for m in measures
        )
        assert {m.code: m.sample for m in measures} == {
            "PLAN_ADHERENCE": 500,
            "SEQUENCE_DISCIPLINE": 500,
            "GATE_RECOVERY": 400,
        }
        assert {m.code: m.raw for m in measures} == {
            "PLAN_ADHERENCE": Fraction(3, 5),
            "SEQUENCE_DISCIPLINE": Fraction(4, 5),
            "GATE_RECOVERY": Fraction(1, 2),
        }
    receipts, rating = _rating(ev)
    proof = reconcile(ev, TEAM, receipts, rating)
    assert not proof.failures
    sample = next(item for item in proof.checks if item["id"] == "R6")
    assert Fraction(sample["observed"]) == Fraction(sample["expected"]) == 550
    assert b"GPL-" not in canonical_bytes(proof)
    live = replace(ev, context=replace(ev.context, league=replace(LEAGUE, mode=LeagueMode.LIVE_TEAM)))
    assert not tuple(player_inputs(live, TEAM, ev.context.policy))


def test_no_behind_gate_units_carry_the_attribute_only(inputs):
    # Keep only day two. It has newly earned work, with no behind-gate units.
    ev = _bind(
        replace(
            inputs,
            shifts=inputs.shifts[1:],
            goals=inputs.goals[1:],
            units=inputs.units[-1:],
            jobs=inputs.jobs[-1:],
        )
    )
    rows, team = _rating(ev)
    gate = next(r for r in rows if r.code == "GATE_RECOVERY")
    assert gate.raw is None and gate.reason == "NO_SAMPLE" and gate.sample == 0
    assert team.status == "READY"
    attribute = next(a for a in team.attributes if a.code == "COMEBACK")
    assert attribute.status == "NEUTRAL" and attribute.rating == attribute.prior
    assert attribute.raw is None and attribute.reason == "NO_SAMPLE"


def test_later_revision_rekeys_feed_receipts_without_changing_source_rows(inputs):
    original = _bind(inputs)
    later = _bind(inputs, revision=2)
    assert original.inputs_sha == later.inputs_sha
    assert {f.id for f in original.feeds}.isdisjoint({f.id for f in later.feeds})
    correction = Row(inputs.shifts[1], revision=2)
    changed = _bind(replace(inputs, shifts=(inputs.shifts[0], correction)), revision=2)
    assert changed.inputs_sha != original.inputs_sha
