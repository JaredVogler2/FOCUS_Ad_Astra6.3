"""Whole-booking eligibility, direct evidence and projected decisions (C05, C34)."""

from dataclasses import replace
from datetime import UTC, datetime, timedelta
from hashlib import sha256
from pathlib import Path
from types import SimpleNamespace

import pytest

from focus.codec import canonical_bytes
from focus.contracts.runs import RequirementBundle, RoleDemand
from focus.data.holdings import Holding, build_holdings
from focus.data.qualifications import CensusState
from focus.eligibility import Eligibility, HoldingIndex, NotPlaceable, Reason, qualification_sha
from focus.ids import digest_id
from focus.policy import load_policy
from focus.timebase import Interval, from_minute, to_minute
from tests.support.shifts import fixture_shift
from tests.unit.test_pools import _pools
from tests.unit.test_workforce import demo_workforce


def bundle(*groups):
    return RequirementBundle(
        tuple(tuple(g) for g in groups),
        "MECHANIC",
        1,
        "required" if groups else "affirmatively_none",
        (),
    )


def holding(person, cert, start=0, end=100, *, ident=None, status="ACTIVE", revoked=None, windows=()):
    return Holding(
        id=ident or f"{person}-{cert}",
        person=person,
        cert=cert,
        status=status,
        validity="PERPETUAL" if end is None else "BOUNDED",
        valid_from=from_minute(start),
        valid_to=from_minute(end) if end is not None else None,
        revoked_at=from_minute(revoked) if revoked is not None else None,
        revoked_windows=tuple((from_minute(a), from_minute(b)) for a, b in windows),
        raw_status=status,
        raw_start=None,
        raw_expiry=None,
        start_form=None,
        start_problem=None,
        expiry_form=None,
        expiry_problem=None,
        applicability="ALL_JOBS_REQUIRING_CODE",
        source_ordinal=0,
        date_timezone="UTC",
        evidence=None,
    )


def authority(*holdings, requirements=None, demand=None):
    return Eligibility("snap", "policy", HoldingIndex(holdings), requirements or {}, demand or {})


def example():
    return authority(
        *(
            holding(p, c)
            for p, codes in {
                "abc": ("A", "B", "C"),
                "a_only": ("A",),
                "b_only": ("B",),
                "a_b2": ("A", "B2"),
            }.items()
            for c in codes
        )
    )


def test_a12_only_an_individual_superset_qualifies():
    e = example()
    job = bundle(("A",), ("B",))
    assert e.check_bundle("abc", job, 10, 20).code == "CERT_BUNDLE_HELD"
    assert e.check_bundle("a_only", job, 10, 20).reason == "missing (B:NOT_HELD)"
    assert e.check_bundle("b_only", job, 10, 20).reason == "missing (A:NOT_HELD)"
    assert e.check_bundle("nobody", job, 10, 20).reason == "missing (A:NOT_HELD) AND (B:NOT_HELD)"
    with pytest.raises(NotPlaceable, match="CERT_BUNDLE_NOT_HELD"):
        e.evidence("a_only", job, 10, 20)


def test_a12_approved_alternatives_checked_separately():
    e = example()
    job = bundle(("A",), ("B", "B2"))
    assert e.evidence("a_b2", job, 1, 2) == ("a_b2-A", "a_b2-B2")
    assert e.evidence("abc", job, 1, 2) == ("abc-A", "abc-B")
    denied = e.check_bundle("a_only", job, 1, 2)
    assert denied.status == "denied" and denied.reason == "missing (B:NOT_HELD OR B2:NOT_HELD)"
    assert e.check_bundle("a_b2", bundle(("A",), ("B",)), 1, 2).status == "denied"
    second = e.explain("a_b2", job, 1, 2)[1]
    assert (second.ordinal, second.satisfied_by, second.holding) == (2, "B2", "a_b2-B2")
    assert second.holding_ids == (None, "a_b2-B2")
    assert second.reasons == (("B", Reason.NOT_HELD), ("B2", Reason.VALID))


def test_unknown_census_never_waives_requirements_even_for_an_empty_bundle():
    e = example()
    for unknown in (None, RequirementBundle((), "MECHANIC", 1, "unknown", ())):
        decision = e.check_bundle("abc", unknown, 1, 2)
        assert (decision.code, decision.status) == ("REQUIREMENTS_UNKNOWN", "unknown")
        with pytest.raises(NotPlaceable):
            e.decide_window("abc", unknown, (1, 2))
        with pytest.raises(NotPlaceable):
            e.bundle_intervals("abc", unknown, (1, 2))
    assert e.check_bundle("nobody", bundle(), 1, 2).code == "AFFIRMATIVELY_NONE"
    assert e.decide_window("nobody", bundle(), (1, 2)).decision == "NO_REQUIREMENTS"
    assert e.evidence("nobody", bundle(), 1, 2) == ()


def test_protocol_checks_job_state_and_conservatively_rounds_booking():
    e = authority(
        holding("p", "A", 0, 10),
        requirements={
            "job": SimpleNamespace(state=CensusState.REQUIRED),
            "unknown": SimpleNamespace(state=CensusState.UNKNOWN),
        },
    )
    role = RoleDemand("team", "MECHANIC", 1, bundle(("A",)))
    phase = SimpleNamespace(job="job")
    iv = Interval(from_minute(0), from_minute(10))
    assert e.check("p", role, phase, iv).status == "allowed"
    later = Interval(iv.start, iv.end + timedelta(microseconds=1))
    assert e.check("p", role, phase, later).reason == "missing (A:EXPIRES_DURING_INTERVAL)"
    for job in ("unknown", "absent"):
        assert e.check("p", role, SimpleNamespace(job=job), iv).status == "unknown"
    with pytest.raises(ValueError, match="SNAPSHOT_MISMATCH"):
        e.check("p", role, phase, iv, SimpleNamespace(id="different"))


def test_a13_future_revoked_and_status():
    index = HoldingIndex(
        (
            holding("p", "A", 10, 20, revoked=18, windows=((11, 15),)),
            holding("p", "U", status="UNKNOWN"),
            replace(holding("p", "I"), validity="UNKNOWN", valid_from=None, valid_to=None),
            holding("p", "P", end=None),
        )
    )
    for s, e, reason in (
        (0, 10, Reason.NOT_YET_VALID),
        (10, 11, Reason.VALID),
        (11, 12, Reason.REVOKED),
        (14, 17, Reason.REVOKED),
        (15, 18, Reason.VALID),
        (15, 19, Reason.REVOKED),
        (15, 21, Reason.EXPIRES_DURING_INTERVAL),
        (20, 21, Reason.EXPIRED),
    ):
        ok, actual, ident = index.holds("p", "A", s, e)
        assert actual is reason
        assert ok == (reason is Reason.VALID) == (ident is not None)
    assert index.holds("p", "U", 10, 15)[1] is Reason.STATUS_UNKNOWN
    assert index.holds("p", "I", 10, 15)[1] is Reason.VALIDITY_UNKNOWN
    assert index.holds("p", "P", 0, 10**10)[0]
    assert index.held_intervals("p", "A", (0, 100)) == ((10, 11), (15, 18))


def test_a13_subminute_coverage_never_rounds_outwards():
    second = timedelta(seconds=1)
    h = replace(
        holding("p", "A"),
        valid_from=from_minute(0) + second,
        valid_to=from_minute(10) + second,
        revoked_windows=((from_minute(3) + second, from_minute(4) + second),),
        revoked_at=from_minute(8) + second,
    )
    index = HoldingIndex([h])
    assert index.held_intervals("p", "A", (0, 15)) == ((1, 3), (5, 8))
    assert index.holds("p", "A", 0, 1)[1] is Reason.NOT_YET_VALID
    assert index.holds("p", "A", 4, 5)[1] is Reason.REVOKED
    assert index.holds("p", "A", 8, 9)[1] is Reason.REVOKED
    assert index.holds("p", "A", 10, 11)[1] is Reason.EXPIRED


@pytest.mark.parametrize("status", ["SUSPENDED", "unknown"])
@pytest.mark.parametrize("apply_latest", [False, True])
def test_y01_status_precedence_matches_whole_and_partial_decisions(status, apply_latest, monkeypatch):
    # Independent-row interpretation is tested as a counterfactual, never a production override.
    if not apply_latest:
        monkeypatch.setattr("focus.eligibility.blocking_status", lambda rows: None)
    rows = [
        {
            "BEMS_ID": "001",
            "CERT_CODE": "A",
            "LAST_CERT_DATE": "2026/01/01",
            "CERT_EXP_DATE": "2027/12/31",
            "STATUS": "ACTIVE",
        },
        {
            "BEMS_ID": "001",
            "CERT_CODE": "A",
            "LAST_CERT_DATE": "20261015",
            "CERT_EXP_DATE": "",
            "STATUS": status,
        },
        {
            "BEMS_ID": "001",
            "CERT_CODE": "B",
            "LAST_CERT_DATE": "2026-10-01",
            "CERT_EXP_DATE": "2027/12/31",
            "STATUS": "ACTIVE",
        },
    ]
    policy = load_policy(Path(__file__).resolve().parents[2], "rebuild-v1")
    holdings, _ = build_holdings(rows, {("BEMS", "001"): "p"}, {}, policy, digest_id("RUN", ("hold",)))
    e = authority(*reversed(holdings))
    s = to_minute(datetime(2026, 10, 27, 10, tzinfo=UTC))
    window = s, s + 180
    expected = Reason("STATUS_" + status.upper()) if apply_latest else Reason.VALID
    job = bundle(("A",))
    assert e.index.holds("p", "A", *window)[1] is expected
    result = e.decide_window("p", job, window)
    assert result.pieces == (() if apply_latest else (window,))
    assert result.groups[0].reasons == (("A", expected),)
    assert e.check_bundle("p", job, s + 30, s + 45).status == ("denied" if apply_latest else "allowed")
    alt = bundle(("A", "B"))
    assert e.decide_window("p", alt, window).decision == "QUALIFIED_WHOLE_WINDOW"
    assert e.evidence("p", alt, s + 30, s + 45) == (holdings[2 if apply_latest else 0].id,)


def test_older_inactive_row_does_not_override_new_active_or_error_order():
    h = holding("p", "A", 1500, 1600)
    index = HoldingIndex((h, holding("p", "A", 0, 100, ident="old", status="SUSPENDED")))
    assert index.holds("p", "A", 1500, 1501) == (True, Reason.VALID, h.id)
    assert index.holds("p", "A", 1600, 1601) == (False, Reason.EXPIRED, None)


def test_whole_window_yes_reusable_others_recomputed():
    e = authority(
        holding("p", "A", 20, 40, ident="zzz"),
        holding("p", "A", 25, 30, ident="aaa"),
        holding("p", "B", 0, 100),
    )
    job = bundle(("A", "B"))
    window = e.decide_window("p", job, (0, 100))
    assert window.decision == "QUALIFIED_WHOLE_WINDOW" and window.groups[0].holding == "p-B"
    # Sub-window evidence can change both chosen option and covering holding.
    assert e.evidence("p", job, 20, 40) == ("zzz",)
    assert e.evidence("p", job, 25, 30) == ("aaa",)
    assert e.explain("p", job, 25, 30)[0].holding_ids == ("aaa", "p-B")
    a = bundle(("A",))
    assert e.check_bundle("p", a, 0, 100).status == "denied"
    partial = e.decide_window("p", a, (0, 100))
    assert partial.pieces == ((20, 40),) and partial.decision == "QUALIFIED_PART_WINDOW"
    assert e.check_bundle("p", a, 25, 30).status == "allowed"
    assert e.check_bundle("p", a, 40, 50).status == "denied"


def test_a41_usable_applicable_counts_valid_demanded_codes_only():
    e = authority(
        holding("p", "A"),
        holding("p", "B"),
        holding("p", "C", revoked=50),
        holding("p", "X", end=2),
        holding("p", "other"),
        holding("q", "A"),
        demand={"PROD-A": frozenset("ABCX")},
    )
    assert e.usable_applicable("p", "PROD-A", 10, 50) == 3
    assert e.usable_applicable("q", "PROD-A", 10, 50) == 1
    assert e.usable_applicable("p", "PROD-A", 10, 51) == 2
    assert e.usable_applicable("p", "PROD-A ", 10, 50) == 0


def test_a41_rare_holders_over_shift_window():
    e = authority(holding("p", "B"), holding("q", "B"), holding("r", "B", end=50))
    job = bundle(("B",))
    members = ("p", "p", "q", "r", "s")
    assert e.rare_holders(members, job, (0, 100), 2) == {"p", "q"}
    assert e.rare_holders(members, job, (0, 50), 2) is None
    assert e.rare_holders(members, bundle(("X",)), (0, 50), 2) is None


def test_qualification_sha_recomputed_by_validator():
    job = bundle(("A",), ("B", "B2"))
    e = example()
    evidence = e.evidence("a_b2", job, 10, 15)
    payload = {
        "person": "a_b2",
        "bundle": "bnd",
        "code": "CERT_BUNDLE_HELD",
        "start": 10,
        "end": 15,
        "holdings": ["a_b2-A", "a_b2-B2"],
    }
    expected = sha256(canonical_bytes(payload)).hexdigest()
    assert qualification_sha("a_b2", "bnd", 10, 15, evidence, "CERT_BUNDLE_HELD") == expected
    for changed in (("a_b2-A", "forged"), tuple(reversed(evidence))):
        assert qualification_sha("a_b2", "bnd", 10, 15, changed, "CERT_BUNDLE_HELD") != expected


def test_a249_exact_code_bytes_python():
    e = example()
    for code in ("A ", "a", " A", "A" * 25):
        assert e.check_bundle("abc", bundle((code,)), 1, 2).reason == f"missing ({code}:NOT_HELD)"


def test_a11_no_borrowing_from_other_team_or_shift():
    facts = demo_workforce()
    shift = fixture_shift(facts.production_day, 1)
    policy = load_policy(Path(__file__).resolve().parents[2], "rebuild-v1")
    result = _pools(facts, policy, shift)
    people = [facts.by_native["fixture-demo", native] for native in ("DEMO-B1-01", "DEMO-A2-01")]
    e = authority(*(holding(p, "A", end=None) for p in people))

    def eligible(team, purpose="EXECUTABLE", placeable=True, executable=True, job=None):
        demand = RoleDemand(team, "MECHANIC", 1, job or bundle(("A",)))
        return e.eligible_members(
            result.book,
            shift,
            purpose,
            demand,
            shift.start,
            shift.end,
            placeable=placeable,
            executable_eligible=executable,
        )

    assert eligible("PROD-B") == {people[0]}
    assert not eligible("PROD-A") and not eligible("PROD-B ")
    assert not eligible("PROD-B", placeable=False) and not eligible("PROD-B", executable=False)
    assert not eligible("MHE", job=bundle())
    assert len(eligible("MHE", "FORECAST", job=bundle())) == 10


def test_latest_same_date_conflict_cannot_be_resolved_by_input_order():
    active = holding("p", "A", 1440, 3000, ident="active")
    suspended = replace(active, id="suspended", status="SUSPENDED")
    for rows in ((active, suspended), (suspended, active)):
        e = authority(*rows)
        assert e.index.holds("p", "A", 1500, 1600) == (False, Reason.STATUS_SUSPENDED, None)
        assert not e.bundle_intervals("p", bundle(("A",)), (1500, 1600))


def test_index_and_decision_caches_are_scoped_and_preserve_source_evidence():
    from focus.contracts.runs import EvidenceRef

    requirement = bundle(("A",))
    ref = EvidenceRef(
        digest_id("DS", ("test",)),
        0,
        None,
        "1" * 64,
        "2" * 64,
        "3" * 64,
        None,
        None,
        digest_id("RUN", ("test",)),
    )
    other = replace(ref, ordinal=1)
    held = authority(holding("p", "A"))
    missing = authority()
    for evidence in (ref, other, ref):
        requested = replace(requirement, evidence=(evidence,))
        assert held.check_bundle("p", requested, 1, 2).evidence == (evidence,)
        assert held.check_bundle("p", requested, 1, 2).status == "allowed"
        assert missing.check_bundle("p", requested, 1, 2).status == "denied"
    for start, end in ((0, 0), (2, 1), (False, 1)):
        with pytest.raises(ValueError, match="INTERVAL_EMPTY_OR_REVERSED"):
            held.check_bundle("p", requirement, start, end)


def test_a248_unholdable_codes_never_satisfy_a_group():
    code = "A" * 25
    e = authority(holding("p", code))
    assert e.index.holds("p", code, 0, 1) == (False, Reason.NOT_HELD, None)
    assert not e.bundle_intervals("p", bundle((code,)), (0, 1))
