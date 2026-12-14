"""A54 and A55. Frozen effort, post-cut evidence and independent review."""

from dataclasses import replace
from datetime import UTC, datetime, timedelta
from fractions import Fraction
from hashlib import sha256
from types import SimpleNamespace as NS

import pytest

from focus.codec import content_sha256
from focus.config import load_settings
from focus.contracts.events import (
    ActualIntervalFact,
    AttendanceEvidenceFact,
    ClaimFact,
    DecisionFact,
    DefectEvidenceFact,
    DisruptionClaim,
    ExcusalDecision,
    HoldingEvidenceFact,
    LifecycleEvent,
    UnitFact,
    WorkRef,
)
from focus.contracts.planning import Assignment, CrewRole, EarningUnit, FrozenGoal
from focus.contracts.runs import Edge, RequirementBundle, RoleDemand
from focus.data.observation_store import ObservationHistory
from focus.ids import JobKey, PersonKey, PhaseKey, PoolKey, digest_id
from focus.performance.disruption import (
    NOMINALLY_EXCUSABLE,
    TAXONOMY,
    admit_claim,
    admit_decision,
    approved_units,
    auto_attribute,
    claim_from_fact,
    decision_from_fact,
    effective_claims,
    effective_decisions,
    explained_units,
    taxonomy_errors,
)
from focus.policy import load_policy_set
from focus.timebase import Interval

SCOPE = "SYNTHETIC"
SHIFT = "DEMO:2026-10-26:S1"
START = datetime(2026, 10, 26, 10, tzinfo=UTC)
END = START + timedelta(hours=8)
CUT = START - timedelta(minutes=20)
LATER = END + timedelta(minutes=5)
HOUR = timedelta(hours=1)
MIN = timedelta(minutes=1)
SHIFT_WINDOW = Interval(START, END)
PERSON = PersonKey("P-7", "fixture-demo")
SNAPSHOT_ID = digest_id("SNP", "one")
PLAN_ID = digest_id("PLN", "executable")
GOAL_ID = digest_id("GOAL", (PLAN_ID, "X", SHIFT))
EVIDENCE = "e" * 64


def work(soi, line=101):
    return PhaseKey(JobKey("DEMO", "787", line, soi, None, None, None, None), "WORK", 1)


A = work("SOI-A")
B = work("SOI-B")
PRE = work("SOI-PRE")
GATE = PhaseKey(PRE.job, "RELEASE", 1)
REWORK = work("SOI-RW")


def _unit(key):
    return EarningUnit(
        digest_id("UNIT", (GOAL_ID, key.id, None)),
        key.job,
        key,
        None,
        Fraction(60),
        None,
        None,
        None,
        None,
        "PLAN",
        "TEST",
        "tiers-1",
    )


U1, U2 = (_unit(key) for key in (A, B))
MISSED = tuple(UnitFact(GOAL_ID, u.id, "MISSED", Fraction(60), ()) for u in (U1, U2))


@pytest.fixture(scope="module")
def policy():
    return load_policy_set(load_settings({})).grading


@pytest.fixture(scope="module")
def goal(policy):
    return FrozenGoal(
        GOAL_ID,
        PLAN_ID,
        "X",
        SHIFT,
        SHIFT_WINDOW,
        None,
        (U1, U2),
        Fraction(120),
        content_sha256((U1, U2)),
        policy.policy_id,
    )


def claim(cause="LATE_PART", key="one", **changes):
    c = DisruptionClaim(
        digest_id("CLM", (SCOPE, key, "")),
        GOAL_ID,
        (U1.id,),
        cause,
        "SUBMITTED",
        "MANUAL",
        None,
        "X",
        "Reason for delay",
        "lead",
        END,
        evidence=(EVIDENCE,),
        source_key=key,
        observed_at=END,
        ingested_at=END,
        goal_team="X",
    )
    return replace(c, **changes)


def decision(c, key="review", **changes):
    d = ExcusalDecision(
        digest_id("DEC", (SCOPE, key, "")),
        GOAL_ID,
        (c.id,),
        c.units,
        "APPROVED",
        "STANDARD",
        "reviewer",
        "excusal_decider",
        LATER,
        None,
        reason="Verified independent cause",
        observed_at=LATER,
        ingested_at=LATER,
    )
    return replace(d, **changes)


def test_all_eight_causes_duplicate_claims_union_relief(goal, policy):
    expected = {
        "LATE_PART",
        "CROSS_TEAM_PREDECESSOR",
        "CAPACITY_SHORTAGE",
        "SKILL_SHORTAGE",
        "REWORK_INJECTION",
    }
    assert NOMINALLY_EXCUSABLE == expected
    assert TAXONOMY == expected | {"SAME_TEAM_PREDECESSOR", "DURATION_OVERRUN", "PLAN_CHURN"}
    claims = [
        admit_claim(
            claim(cause, cause, origin_team="Y" if cause == "CROSS_TEAM_PREDECESSOR" else None),
            goal,
            policy,
            unit_facts=MISSED,
        )
        for cause in sorted(TAXONOMY)
    ]
    assert not approved_units(goal, (), claims, MISSED)
    assert explained_units(goal, claims) == {U1.id}
    decisions = []
    for c in claims:
        track = "PLAN_CHURN" if c.cause == "PLAN_CHURN" else "STANDARD"
        d = admit_decision(
            decision(c, c.cause, review_track=track), goal, policy, claims=claims, unit_facts=MISSED
        )
        assert d.is_exception == (c.cause not in expected)
        assert d.unit_claims == ((U1.id, c.id),)
        decisions.append(d)
    approved = approved_units(goal, decisions, claims, MISSED)
    assert approved == {U1.id}
    assert sum(u.standard_person_minutes for u in goal.units if u.id in approved) == 60
    for status in ("EARNED", "UNKNOWN", "PENDING", "DONE_BEFORE_SHIFT"):
        facts = (replace(MISSED[0], status=status), MISSED[1])
        assert not approved_units(goal, decisions, claims, facts)


def test_review_authority_self_review_and_appeals(goal, policy):
    c = claim()
    approved = admit_decision(decision(c), goal, policy, claims=(c,))
    for params, code in [
        ({"authority": "lead"}, "SELF_REVIEW"),
        ({"approved_units": (U2.id,)}, "UNIT_NOT_IN_REVIEWED_CLAIMS"),
        ({"approved_units": ()}, "APPROVAL_UNITS_INVALID"),
    ]:
        with pytest.raises(ValueError, match=code):
            admit_decision(decision(c, **params), goal, policy, claims=(c,))
    with pytest.raises(ValueError, match="AUTHORITY_NOT_REVIEWER"):
        admit_decision(decision(c), goal, policy, claims=(c,), reviewer_granted=False)
    with pytest.raises(ValueError, match="AUTHORITY_NOT_REVIEWER"):
        admit_decision(decision(c), goal, replace(policy, mode="live"), claims=(c,))
    rejected = decision(
        c,
        "appeal",
        decision="REJECTED",
        approved_units=(),
        supersedes=approved.id,
        observed_at=LATER + MIN,
        ingested_at=LATER + MIN,
    )
    rejected = admit_decision(rejected, goal, policy, claims=(c,), decisions=(approved,))
    history = (approved, rejected)
    assert effective_decisions(history) == (rejected,)
    assert approved_units(goal, history, (c,), MISSED, as_of=LATER) == {U1.id}
    assert not approved_units(goal, history, (c,), MISSED)
    with pytest.raises(ValueError, match="DECISION_ALREADY_SUPERSEDED"):
        admit_decision(
            decision(c, "late", supersedes=approved.id), goal, policy, claims=(c,), decisions=history
        )
    with pytest.raises(ValueError, match="REASON_REQUIRED"):
        admit_decision(
            replace(rejected, reason="small"), goal, policy, claims=(c,), decisions=(approved,)
        )
    with pytest.raises(ValueError, match="UNIT_ALREADY_EARNED"):
        admit_decision(
            decision(c), goal, policy, claims=(c,), unit_facts=(replace(MISSED[0], status="EARNED"),)
        )


def test_withdrawal_does_not_move_relief_to_another_reviewed_claim(goal, policy):
    first, second = claim(), claim(key="second")
    both = decision(first, claim_ids=(first.id, second.id))
    d = admit_decision(both, goal, policy, claims=(first, second))
    withdrawn = claim(
        key="withdraw",
        status="WITHDRAWN",
        supersedes=first.id,
        observed_at=LATER + HOUR,
        ingested_at=LATER + HOUR,
    )
    history = (first, second, withdrawn)
    assert approved_units(goal, (d,), history, MISSED, as_of=LATER) == {U1.id}
    assert not approved_units(goal, (d,), history, MISSED)
    with pytest.raises(ValueError, match="CLAIM_NOT_EFFECTIVE"):
        admit_decision(both, goal, policy, claims=history)


def test_large_review_preserves_claim_order_explicit_links_and_partial_withdrawal(goal, policy):
    units = tuple(_unit(work(f"SOI-{i}")) for i in range(1024))
    goal = replace(
        goal, units=units, b0=Fraction(60 * len(units)), membership_sha=content_sha256(units)
    )
    ids = tuple(u.id for u in units)
    missed = tuple(replace(MISSED[0], unit_id=uid) for uid in ids)
    ordinary = claim(units=ids)
    exception = claim("DURATION_OVERRUN", "overlap", units=ids[::2])
    claims = (exception, ordinary)
    original = decision(ordinary, claim_ids=(ordinary.id, exception.id))
    default = admit_decision(original, goal, policy, claims=claims, unit_facts=missed)
    assert not default.is_exception
    assert default.unit_claims == tuple((uid, ordinary.id) for uid in sorted(ids))

    links = tuple((uid, ordinary.id if i % 2 else exception.id) for i, uid in enumerate(ids))
    explicit = decision(ordinary, "explicit", claim_ids=original.claim_ids, unit_claims=links)
    linked = admit_decision(explicit, goal, policy, claims=claims, unit_facts=missed)
    assert linked.is_exception and linked.unit_claims == tuple(sorted(links))
    assert approved_units(goal, (default, linked), claims, missed) == set(ids)
    withdrawal = claim(
        key="withdrawn",
        units=ids,
        status="WITHDRAWN",
        supersedes=ordinary.id,
        observed_at=LATER + HOUR,
        ingested_at=LATER + HOUR,
    )
    history = (*claims, withdrawal)
    assert approved_units(goal, (linked,), history, missed, as_of=LATER) == set(ids)
    corrected = (replace(missed[0], status="EARNED"), replace(missed[1], status="PENDING"), *missed[2:])
    assert approved_units(goal, (default, linked), history, corrected) == set(ids[2::2])


def test_review_rejects_missing_duplicate_and_invalid_links_and_replay_never_infers_them(goal, policy):
    first, second = claim(), claim(key="other", units=(U2.id,))
    claims = (first, second)
    original = decision(first, claim_ids=(first.id, second.id), approved_units=(U1.id, U2.id))
    # Only admission may derive absent links. Replay cannot reassign a unit to another claim.
    assert not approved_units(goal, (original,), claims, MISSED)
    assert approved_units(
        goal, (admit_decision(original, goal, policy, claims=claims),), claims, MISSED
    ) == {
        U1.id,
        U2.id,
    }
    valid = (U1.id, first.id)
    for links in (
        (valid,),
        (valid, valid, (U2.id, second.id)),
        (valid, (U2.id, first.id)),
        (valid, (U2.id, digest_id("CLM", "not-reviewed"))),
    ):
        with pytest.raises(ValueError, match="UNIT_NOT_IN_REVIEWED_CLAIMS"):
            admit_decision(replace(original, unit_claims=links), goal, policy, claims=claims)
    for malformed in (
        replace(original, unit_claims=(valid, (U2.id, first.id))),
        replace(original, claim_ids=(first.id,), unit_claims=(valid, (U2.id, second.id))),
        replace(original, approved_units=(U1.id,), unit_claims=(valid, (U2.id, second.id))),
    ):
        assert approved_units(goal, (malformed,), claims, MISSED) == {U1.id}


def test_taxonomy_is_exact_and_policy_cannot_redefine_it(goal, policy):
    assert taxonomy_errors(policy) == ()
    for key, code in [
        ("disruption.causes", "TOOL_OR_EQUIPMENT_DOWN"),
        ("disruption.nominally_excusable", "DURATION_OVERRUN"),
    ]:
        values = dict(policy.values)
        values[key] = replace(values[key], value=(*policy.seq(key), code))
        altered = replace(policy, values=values)
        assert taxonomy_errors(altered) == ("POLICY_TAXONOMY_MISMATCH",)
        for cause in TAXONOMY:
            with pytest.raises(ValueError, match="POLICY_TAXONOMY_MISMATCH"):
                admit_claim(claim(cause), goal, altered)


def test_notes_and_evidence_rules(goal, policy):
    for cause in ("SAME_TEAM_PREDECESSOR", "DURATION_OVERRUN"):
        c = claim(cause, evidence=(), notes="123456789 ")
        with pytest.raises(ValueError, match="NOTES_REQUIRED"):
            admit_claim(c, goal, policy)
        admit_claim(replace(c, notes="1234567890"), goal, policy)
    with pytest.raises(ValueError, match="EVIDENCE_REQUIRED"):
        admit_claim(claim(evidence=()), goal, policy)
    for cause, team in [
        ("CROSS_TEAM_PREDECESSOR", "X"),
        ("CROSS_TEAM_PREDECESSOR", None),
        ("SAME_TEAM_PREDECESSOR", "Y"),
        ("REWORK_INJECTION", "Y"),
    ]:
        with pytest.raises(ValueError, match="ORIGIN_TEAM_UNEVIDENCED"):
            admit_claim(claim(cause, origin_team=team), goal, policy)
    churn = claim("PLAN_CHURN", "churn")
    ordinary = claim()
    with pytest.raises(ValueError, match="PLAN_CHURN_SEPARATE_REVIEW"):
        admit_decision(
            decision(churn, claim_ids=(churn.id, ordinary.id)), goal, policy, claims=(churn, ordinary)
        )
    with pytest.raises(ValueError, match="REASON_REQUIRED"):
        admit_decision(
            decision(churn, reason="ok", review_track="PLAN_CHURN"), goal, policy, claims=(churn,)
        )


def test_mechanic_must_name_same_aircraft_predecessor(goal, policy):
    c = claim("CROSS_TEAM_PREDECESSOR", origin_team="Y", evidence=())
    other = work("SOI-PRE", 102)
    opts = {
        "predecessor_lines": {PRE.job.id: 101, other.job.id: 102},
        "predecessor_teams": {PRE.job.id: "Y", other.job.id: "Y"},
    }
    with pytest.raises(ValueError, match="PREDECESSOR_REQUIRED"):
        admit_claim(c, goal, policy, **opts)
    with pytest.raises(ValueError, match="PREDECESSOR_NOT_ON_AIRCRAFT"):
        admit_claim(c, goal, policy, predecessor_job_id=other.job.id, **opts)
    linked = admit_claim(c, goal, policy, predecessor_job_id=PRE.job.id, **opts)
    assert linked.evidence == ("PREDECESSOR:" + PRE.job.id,)


def test_feed_and_command_share_claim_review_rules(goal, policy):
    row = ClaimFact(
        digest_id("CLM", (SCOPE, "C", "")),
        "C",
        END,
        END,
        "X",
        SHIFT,
        (WorkRef(A),),
        "PLAN_CHURN",
        None,
        None,
        (EVIDENCE,),
        None,
        "SUBMITTED",
        "lead",
        END,
        None,
    )
    c = admit_claim(claim_from_fact(row, goal), goal, policy)
    assert c.units == (U1.id,) and c.reported_by == "lead"
    d = DecisionFact(
        digest_id("DEC", (SCOPE, "D", "")),
        "D",
        LATER,
        LATER,
        "X",
        SHIFT,
        ("C",),
        (WorkRef(A),),
        "APPROVED",
        "reviewer",
        "excusal_decider",
        LATER,
        "Updated work order",
        None,
        None,
    )
    bound = decision_from_fact(d, goal, claims=(c,))
    assert bound.review_track == "PLAN_CHURN"
    assert admit_decision(bound, goal, policy, claims=(c,)).is_exception
    with pytest.raises(ValueError, match="AUTHORITY_NOT_REVIEWER"):
        decision_from_fact(replace(d, authority_role="manager"), goal, claims=(c,))
    with pytest.raises(ValueError, match="UNIT_NOT_IN_GOAL"):
        claim_from_fact(replace(row, work_refs=(WorkRef(work("SOI-A", 102)),)), goal)


def assignment(phase, team, start):
    source = digest_id("RUN", SCOPE)
    pool = PoolKey("DEMO", team, START.date(), 1, source)
    crew = (CrewRole(PERSON, "MECHANIC", "a" * 64, digest_id("AVL", team)),)
    return Assignment(
        digest_id("ASG", phase.id),
        phase,
        1,
        start,
        start + HOUR,
        SHIFT,
        pool,
        crew,
        "EXECUTABLE",
        (),
        None,
        (),
    )


def edge(pred, succ, kind="FS", rule="PHASE_CHAIN"):
    pid = pred if isinstance(pred, str) else pred.id
    return Edge(
        digest_id("EDG", (pid, succ.id, kind, 0, rule)),
        pid,
        succ.id,
        kind,
        0,
        True,
        "PART" if rule == "PART_RELEASE" else "QA",
        rule,
        None,
        None,
        None,
        None,
        (),
    )


def inputs(*, edges=(), origin=None, pre_team="Y"):
    req = RequirementBundle((("CERT-7",),), "MECHANIC", 1, "required", ())

    def phase(key):
        return NS(
            id=key.id,
            line=key.job.line,
            kind=key.kind,
            status="OPEN",
            actual_start=None,
            actual_end=None,
            role_demands=(RoleDemand("X", "MECHANIC", 1, req),),
        )

    assignments = (
        assignment(A, "X", START + HOUR),
        assignment(B, "X", START + 2 * HOUR),
        assignment(PRE, pre_team, START),
    )
    plan = NS(snapshot_id=SNAPSHOT_ID, purpose="EXECUTABLE", assignments=assignments)
    graph = NS(
        edges=edges,
        release_milestones=(),
        classification_refs={REWORK.job.id: "defect-file"},
        rework_links=(NS(child_job=REWORK.job.id, defect_origin_team=origin, link_status="LINKED"),),
    )
    snap = NS(
        scope=SCOPE,
        cutoff=CUT,
        id=SNAPSHOT_ID,
        census=NS(by_id={REWORK.job.id: NS(team="X", is_rework=True)}),
        sections={"graph": graph, "phases": tuple(phase(key) for key in (A, B, PRE, GATE, REWORK))},
    )
    return {"plan": plan, "snapshot": snap}


def auto(goal, policy, history, *, now=LATER, unit_facts=MISSED, fixture=None, **kwargs):
    return auto_attribute(
        goal,
        unit_facts,
        history,
        scope=SCOPE,
        as_of=now,
        policy=policy,
        credit_deadline=END,
        source_cutoff=CUT,
        **(fixture or inputs()),
        **kwargs,
    )


def labor(key, minutes):
    return ActualIntervalFact(
        digest_id("AIV", key.id),
        "labor-" + key.id,
        END,
        END,
        "1",
        key,
        PERSON,
        START,
        START + minutes * MIN,
        False,
        EVIDENCE,
    )


def event(key, kind, at):
    return LifecycleEvent(
        digest_id("EVT", (key.id, kind)),
        "lifecycle_events",
        "SOURCE",
        kind,
        key,
        None,
        at,
        at,
        at,
        at,
        None,
        "1",
        kind == "COMPLETED",
        None,
        (),
        source_key=key.id + kind,
    )


def test_call_off_after_cutoff_is_capacity_evidence(goal, policy):
    absent = AttendanceEvidenceFact(
        digest_id("EVT", "off"),
        "off",
        START,
        START,
        PERSON,
        SHIFT,
        False,
        "Unavailable",
        START,
        EVIDENCE,
    )
    h = ObservationHistory(attendance=(absent,))
    assert not auto(goal, policy, h, now=END - MIN)
    assert not auto(goal, policy, h, usable_feeds={"lifecycle_events"})
    earlier = replace(absent, observed_at=CUT, recorded_at=CUT)
    assert not auto(goal, policy, replace(h, attendance=(earlier,)))
    [first] = auto(goal, policy, h)
    assert first.cause == "CAPACITY_SHORTAGE" and first.status == "SUBMITTED"
    assert first.evidence == ("ATTENDANCE:" + EVIDENCE,)
    assert set(first.units) == {U1.id, U2.id}
    assert first.id == digest_id("CLM", (SCOPE, first.source_key, 1))
    reviewed = admit_decision(decision(first), goal, policy, claims=(first,), unit_facts=MISSED)
    with_claim = replace(h, claims=(first,), decisions=(reviewed,))
    assert not auto(goal, policy, with_claim, now=LATER + HOUR)
    back = replace(
        absent,
        id=digest_id("EVT", "back"),
        source_key="back",
        present=True,
        observed_at=LATER + MIN,
        recorded_at=LATER + MIN,
        ingested_at=LATER + MIN,
    )
    corrected = replace(with_claim, attendance=(back, absent))
    assert not auto(goal, policy, corrected, now=LATER)
    [withdrawn] = auto(goal, policy, corrected, now=LATER + HOUR)
    assert withdrawn.supersedes == first.id and withdrawn.status == "WITHDRAWN"
    assert withdrawn.id == digest_id("CLM", (SCOPE, first.source_key, 2))
    claims = (first, withdrawn)
    assert effective_claims(claims) == (withdrawn,) and effective_claims(claims, as_of=LATER) == (
        first,
    )
    assert not approved_units(goal, (reviewed,), claims, MISSED)
    assert not auto(goal, policy, replace(corrected, claims=claims), now=LATER + 2 * HOUR)


def test_revocation_then_reinstatement_window(goal, policy):
    revoke = HoldingEvidenceFact(
        digest_id("EVT", "r"), "r", START, START, PERSON, "CERT-7", "REVOKED", START, EVIDENCE
    )
    back = replace(
        revoke,
        id=digest_id("EVT", "back"),
        source_key="back",
        event="REINSTATED",
        effective_at=START + MIN,
        observed_at=END,
        ingested_at=END,
    )
    assert not auto(goal, policy, ObservationHistory(holdings=(revoke, back)))
    late = replace(back, effective_at=START + HOUR + MIN)
    [affected] = auto(goal, policy, ObservationHistory(holdings=(late, revoke)))
    assert (affected.cause, affected.units, affected.evidence) == (
        "SKILL_SHORTAGE",
        (U1.id,),
        ("HOLDING:" + EVIDENCE,),
    )
    other = replace(revoke, cert_code="UNRELATED")
    assert not auto(goal, policy, ObservationHistory(holdings=(other,)))


def test_blame_walks_through_release_nodes(goal, policy):
    supplied = inputs(edges=(edge(PRE, GATE), edge(GATE, A)))
    h = ObservationHistory()
    assert not auto(goal, policy, h, fixture=supplied)
    claims = auto(goal, policy, h, fixture=supplied, usable_feeds={"lifecycle_events"})
    [c] = claims
    assert (c.cause, c.origin_team, c.status) == ("CROSS_TEAM_PREDECESSOR", "Y", "SUBMITTED")
    assert c.units == (U1.id,) and c.evidence == ("PREDECESSOR:" + PRE.id,)
    complete = event(PRE, "COMPLETED", START + HOUR)
    assert not auto(
        goal,
        policy,
        ObservationHistory(events=(complete,)),
        fixture=supplied,
        usable_feeds={"lifecycle_events"},
    )
    later = event(PRE, "COMPLETED", START + 2 * HOUR)
    [delayed] = auto(goal, policy, ObservationHistory(events=(later,)), fixture=supplied)
    assert delayed.cause == "CROSS_TEAM_PREDECESSOR"
    same = inputs(edges=(edge(PRE, GATE), edge(GATE, A)), pre_team="X")
    [own] = auto(goal, policy, ObservationHistory(events=(later,)), fixture=same)
    assert own.cause == "SAME_TEAM_PREDECESSOR" and own.status == "PROPOSED"
    assert not approved_units(goal, (), (own,), MISSED)


def test_no_part_or_churn_inference_from_a_static_snapshot(goal, policy):
    rel = digest_id("REL", ("PART", 101, 7))
    fixture = inputs(edges=(edge(rel, A, rule="PART_RELEASE"),))
    assert not auto(goal, policy, ObservationHistory(), fixture=fixture)
    graph = NS(
        edges=(),
        rework_links=(),
        classification_refs={},
        release_milestones=(NS(id=rel, line=101, kind="PART", ready_at=None),),
    )
    current = NS(scope=SCOPE, cutoff=END, sections={"graph": graph}, census=fixture["snapshot"].census)
    [late] = auto(goal, policy, ObservationHistory(), fixture=fixture, current_snapshot=current)
    assert late.cause == "LATE_PART" and late.units == (U1.id,) and late.evidence == ("PART:" + rel,)
    later_goal = NS(team="X", shift_id=SHIFT, plan_id=digest_id("PLN", "second"), units=(U2,))
    assert not auto(goal, policy, ObservationHistory(), later_goal=later_goal)
    [churn] = auto(goal, policy, ObservationHistory(), later_goal=later_goal, auto_plan_churn=True)
    assert churn.cause == "PLAN_CHURN" and churn.units == (U1.id,)
    [canceled] = auto(goal, policy, ObservationHistory(events=(event(B, "CANCELLED", START + HOUR),)))
    assert canceled.cause == "PLAN_CHURN" and canceled.units == (U2.id,)
    prior = event(B, "COMPLETED", START + MIN)
    assert not auto(
        goal, policy, ObservationHistory(events=(prior, event(B, "DETABBED", START + HOUR)))
    )


def test_defect_origin_explicit_never_from_dag_or_executor(goal, policy):
    reverse = inputs(edges=(edge(REWORK, PRE),))
    h = ObservationHistory(intervals=(labor(REWORK, 20),))
    [unknown] = auto(goal, policy, h, fixture=reverse)
    assert (
        unknown.cause == "REWORK_INJECTION"
        and unknown.status == "PROPOSED"
        and unknown.origin_team is None
    )
    origin = DefectEvidenceFact(
        digest_id("DEF", "origin"), "origin", END, END, REWORK.job, "SOI-PRE", "NC", "Z", EVIDENCE
    )
    classified = inputs(edges=(edge(REWORK, PRE),), origin="Q")
    [backed] = auto(goal, policy, h, fixture=classified)
    ref = sha256(b"defect-file").hexdigest()
    assert (
        backed.origin_team == "Q"
        and "DEFECT:" + ref in backed.evidence
        and backed.status == "SUBMITTED"
    )
    admit_claim(backed, goal, policy, snapshot=classified["snapshot"])
    [named] = auto(goal, policy, replace(h, defects=(origin,)), fixture=classified)
    assert named.status == "SUBMITTED" and named.origin_team == "Z" and named.executing_team == "X"
    assert "DEFECT:" + EVIDENCE in named.evidence
    admit_claim(named, goal, policy, defects=(origin,))
    with pytest.raises(ValueError, match="ORIGIN_TEAM_UNEVIDENCED"):
        admit_claim(replace(named, origin_team="X"), goal, policy, defects=(origin,))
    [premature] = auto(
        goal, policy, replace(h, defects=(replace(origin, observed_at=CUT),)), fixture=reverse
    )
    assert premature.status == "PROPOSED" and premature.origin_team is None


@pytest.mark.parametrize("minutes", [174, 186])
def test_no_automatic_overrun_excuse_below_or_above_3x(goal, policy, minutes):
    h = ObservationHistory(intervals=(labor(A, minutes),))
    [c] = auto(goal, policy, h)
    assert c.status == "PROPOSED" and c.cause == "DURATION_OVERRUN" and c.units == (U2.id,)
    assert not approved_units(goal, (), (c,), MISSED)
    with pytest.raises(ValueError, match="CLAIM_NOT_EFFECTIVE"):
        admit_decision(decision(c), goal, policy, claims=(c,))
    same = replace(labor(A, 60), id=digest_id("AIV", "duplicate"), source_key="duplicate")
    assert not auto(goal, policy, ObservationHistory(intervals=(same, labor(A, 60))))


def test_duplicate_receipts_survive_later_completion_and_withdrawal(goal, policy):
    c = admit_claim(claim(), goal, policy, unit_facts=MISSED)
    original = decision(c)
    reviewed = admit_decision(original, goal, policy, claims=(c,), unit_facts=MISSED)
    withdrawn = claim(key="withdrawn", status="WITHDRAWN", supersedes=c.id)
    completed = (replace(MISSED[0], status="EARNED"),)
    kwargs = {"claims": (c, withdrawn), "unit_facts": completed}
    assert admit_claim(replace(c, ingested_at=LATER + HOUR), goal, policy, **kwargs) == c
    assert (
        admit_decision(
            replace(original, ingested_at=LATER + HOUR), goal, policy, decisions=(reviewed,), **kwargs
        )
        == reviewed
    )
    with pytest.raises(ValueError, match="REVISION_CONTENT_CONFLICT"):
        admit_claim(replace(c, reported_by="other"), goal, policy, **kwargs)
    with pytest.raises(ValueError, match="REVISION_CONTENT_CONFLICT"):
        admit_decision(
            replace(original, reason="later explanation"), goal, policy, decisions=(reviewed,), **kwargs
        )
    with pytest.raises(ValueError, match="AUTHORITY_NOT_REVIEWER"):
        admit_decision(original, goal, policy, decisions=(reviewed,), reviewer_granted=False, **kwargs)


def test_amended_unit_requires_exact_goal_and_stays_separate(goal, policy):
    from focus.performance.amendments import amendment_unit

    addition = amendment_unit(goal.id, REWORK, Fraction(25, 3))
    c = claim(units=(addition.id,))
    elsewhere = amendment_unit(digest_id("GOAL", "elsewhere"), REWORK, Fraction(25, 3))
    with pytest.raises(ValueError, match="UNIT_NOT_IN_GOAL"):
        admit_claim(c, goal, policy, amendments=(elsewhere,))
    c = admit_claim(c, goal, policy, amendments=(addition,))
    facts = (UnitFact(goal.id, addition.id, "MISSED", Fraction(25, 3), ()),)
    d = admit_decision(decision(c), goal, policy, claims=(c,), unit_facts=facts, amendments=(addition,))
    assert approved_units(goal, (d,), (c,), facts) == {addition.id}
    assert goal.units == (U1, U2) and goal.b0 == 120


def test_job_level_cancellation_and_prerequisite_completion(goal, policy):
    canceled = replace(event(A, "CANCELLED", START), work=None, job=A.job)
    [c] = auto(goal, policy, ObservationHistory(events=(canceled,)))
    assert c.cause == "PLAN_CHURN" and c.units == (U1.id,)
    supplied = inputs(edges=(edge(PRE, GATE), edge(GATE, A)))
    done = replace(event(PRE, "COMPLETED", START + HOUR), work=None, job=PRE.job)
    assert not auto(
        goal,
        policy,
        ObservationHistory(events=(done,)),
        fixture=supplied,
        usable_feeds={"lifecycle_events"},
    )


def test_attribution_index_is_local_to_a_cut_and_preserves_review(goal, policy):
    from focus.performance.disruption import attribution_index

    absent = AttendanceEvidenceFact(
        digest_id("EVT", "late"), "late", START, START, PERSON, SHIFT, False, None, START, EVIDENCE
    )
    h = ObservationHistory(attendance=(absent,))
    fixture = inputs()
    index = attribution_index(**fixture, history=h, as_of=LATER, policy=policy)
    indexed = auto(goal, policy, h, fixture=fixture, index=index)
    assert indexed == auto(goal, policy, h, fixture=fixture)
    assert index.window(START, END) is index.window(START, END)
    with pytest.raises(ValueError, match="ATTRIBUTION_INPUT_MISMATCH"):
        auto(goal, policy, replace(h, attendance=()), fixture=fixture, index=index)
    with pytest.raises(ValueError, match="ATTRIBUTION_INPUT_MISMATCH"):
        auto(goal, policy, h, fixture=fixture, index=index, now=LATER + MIN)
    with pytest.raises(ValueError, match="CREDIT_DEADLINE_MISMATCH"):
        auto(
            replace(goal, ot_window=Interval(END, END + HOUR)), policy, h, fixture=fixture, index=index
        )
    [c] = indexed
    d = admit_decision(decision(c), goal, policy, claims=(c,), unit_facts=MISSED)
    corrected = (replace(MISSED[0], status="EARNED"), MISSED[1])
    h = replace(h, claims=(c,), decisions=(d,))
    assert not auto(goal, policy, h, fixture=fixture, unit_facts=corrected)
    assert approved_units(goal, h.decisions, h.claims, corrected) == {U2.id}


def test_typed_predecessor_start_is_distinct_from_completion(goal, policy):
    started = event(PRE, "STARTED", START)
    correction = event(PRE, "COMPLETED", START + HOUR + MIN)
    h = ObservationHistory(events=(started, correction))
    for relation, blocked in (("FS", True), ("FF", False), ("SS", False), ("SF", False)):
        supplied = inputs(edges=(edge(PRE, A, relation),))
        assert bool(auto(goal, policy, h, fixture=supplied)) is blocked
    # A job-level completion, void and replay are resolved by lifecycle rules.
    open_history = ObservationHistory(events=(started,))
    assert not auto(
        goal,
        policy,
        open_history,
        fixture=inputs(edges=(edge(PRE, A, "SS"),)),
        usable_feeds={"lifecycle_events"},
    )
    other = inputs(edges=(edge(PRE, A),))
    next(p for p in other["snapshot"].sections["phases"] if p.id == PRE.id).line = 102
    assert not auto(goal, policy, h, fixture=other, usable_feeds={"lifecycle_events"})


def test_new_post_cut_part_gate_only_applies_to_its_aircraft(goal, policy):
    rel = digest_id("REL", ("PART", 101, 8))
    fixture = inputs()
    graph = NS(
        edges=(edge(rel, A, rule="PART_RELEASE"),),
        rework_links=(),
        classification_refs={},
        release_milestones=(NS(id=rel, line=101, kind="PART", ready_at=None),),
    )
    current = NS(scope=SCOPE, cutoff=END, sections={"graph": graph}, census=fixture["snapshot"].census)
    [late] = auto(goal, policy, ObservationHistory(), fixture=fixture, current_snapshot=current)
    assert late.cause == "LATE_PART" and late.units == (U1.id,)
    graph.release_milestones[0].line = 102
    assert not auto(goal, policy, ObservationHistory(), fixture=fixture, current_snapshot=current)
    graph.release_milestones[0].line = 101
    graph.release_milestones[0].ready_at = START
    assert not auto(goal, policy, ObservationHistory(), fixture=fixture, current_snapshot=current)
