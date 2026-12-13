"""S06 projections retain source provenance and whole-interval qualification evidence."""

from dataclasses import replace
from types import SimpleNamespace

import pytest

from focus.codec import strict_loads
from focus.contracts.runs import RoleDemand
from focus.data import projections
from focus.data.eligibility_projection import register_eligibility_projections
from focus.data.fixture_store import FixtureStore
from focus.data.holdings import RevocationWindow
from focus.data.qualifications import RequirementGroup, cert_id
from focus.data.sql import SqlError
from focus.eligibility import Eligibility
from focus.ids import PhaseKey
from focus.timebase import from_minute
from tests.support.eligibility import build_projection


@pytest.fixture(scope="module")
def case(tmp_path_factory):
    return build_projection(
        FixtureStore(tmp_path_factory.mktemp("qualifications") / "abc"), variant="abc"
    )


def _project(case, **sections):
    snapshot = case.snapshot
    return projections.projection_rows(replace(snapshot, sections={**snapshot.sections, **sections}))


def _one(rows, table, **criteria):
    (result,) = (r for r in rows["focus.Snapshot" + table] if criteria.items() <= r.items())
    return result


def _phase(case, soi):
    job = _one(case.rows, "JobRequirement", Soi=soi)["JobId"]
    return next(p for p in case.snapshot.sections["phases"] if p.job == job)


def test_defer_dependent_tables_until_their_foreign_keys_exist(case):
    before = case.snapshot.sections
    sections = {k: before[k] for k in ("workforce", "qualifications")}
    early = projections.projection_rows(replace(case.snapshot, sections=sections))
    assert "focus.SnapshotCertification" in early
    assert "focus.SnapshotRequirementOption" in early
    assert "focus.SnapshotJobRequirement" not in early
    assert "focus.SnapshotPersonHolding" not in early
    sections.update(pools=before["pools"], shifts=before["shifts"])
    later = projections.projection_rows(replace(case.snapshot, sections=sections))
    assert "focus.SnapshotPersonHolding" in later
    assert "focus.SnapshotRoleDemand" not in later
    assert "focus.SnapshotQualification" not in later
    assert not any(p["EligibilityProjected"] for p in later["focus.SnapshotPool"])
    with projections.workforce_writers():
        register_eligibility_projections()
        register_eligibility_projections()
        assert projections.provider_registered("focus.SnapshotQualification", case.snapshot)
    assert not projections.provider_registered("focus.SnapshotQualification")


def test_one_decision_per_projected_member_and_distinct_placeable_bundle(case, monkeypatch):
    calls = []
    original = Eligibility.decide_window

    def checked(service, person, bundle, window):
        calls.append((person, window))
        return original(service, person, bundle, window)

    monkeypatch.setattr(Eligibility, "decide_window", checked)
    rows = _project(case)
    projected = {p["PoolId"]: p for p in rows["focus.SnapshotPool"] if p["EligibilityProjected"]}
    assert {p["ShiftId"] for p in projected.values()} == {s.id for s in case.shifts[:-1]}
    demands = rows["focus.SnapshotRoleDemand"]
    expected = {
        (m["PoolId"], r["BundleId"], m["PersonId"])
        for m in rows["focus.SnapshotPoolMember"]
        if m["PoolId"] in projected
        for r in demands
        if r["DemandTeam"] == projected[m["PoolId"]]["Team"] and r["BlockedReason"] is None
    }
    decisions = rows["focus.SnapshotQualification"]
    assert len(expected) == len(decisions) == len(calls)
    assert expected == {(r["PoolId"], r["BundleId"], r["PersonId"]) for r in decisions}
    for row in decisions:
        shift_id = projected[row["PoolId"]]["ShiftId"]
        shift = next(s for s in case.shifts if s.id == shift_id)
        assert row["WindowStartUtc"] == from_minute(shift.start)
        assert row["WindowEndUtc"] == from_minute(max([shift.end, *(b for _, b in shift.ot_windows)]))


def test_all_valid_options_cite_their_own_holding_id(case):
    r = case.rows
    person = _one(r, "Person", BemsId="DEMO-A1-07")["PersonId"]
    pool = _one(r, "Pool", Team="PROD-A", ShiftId=case.shifts[0].id)["PoolId"]
    bundle = _one(r, "JobRequirement", Soi="DEMO-1305-ROOT5")["BundleId"]
    keys = {"PoolId": pool, "BundleId": bundle, "PersonId": person}
    assert _one(r, "Qualification", **keys)["Decision"] == "QUALIFIED_WHOLE_WINDOW"
    for group, option, code in ((1, 1, "B"), (1, 2, "C"), (2, 1, "A")):
        reason = _one(r, "QualificationReason", **keys, GroupOrdinal=group, OptionOrdinal=option)
        assert reason["Reason"] == "VALID"
        holding = _one(r, "PersonHolding", HoldingId=reason["HoldingId"])
        assert holding["PersonId"] == person and holding["CertId"] == cert_id(code)


def test_partial_window_preserves_both_pieces_and_closed_revocation(case):
    shift = case.shifts[0]
    person = _one(case.rows, "Person", BemsId="DEMO-A1-07")["PersonId"]
    facts = case.snapshot.sections["qualifications"]
    a, b = from_minute(shift.start + 30), from_minute(shift.start + 45)
    event = RevocationWindow(a, b, "R1", "R2")
    holdings = tuple(
        replace(h, revoked_windows=((a, b),)) if h.person == person and h.cert == "A" else h
        for h in facts.holdings
    )
    changed = replace(
        facts, holdings=holdings, revocations={**facts.revocations, (person, "A"): (event,)}
    )
    r = _project(case, qualifications=changed)
    revocation = _one(r, "HoldingRevocation", PersonId=person, CertId=cert_id("A"))
    assert revocation["RevokedAtUtc"] == a and revocation["ReinstatedAtUtc"] == b
    assert revocation["RevokeEvidenceRef"] == "R1" and revocation["ReinstateEvidenceRef"] == "R2"
    assert _one(r, "PersonHolding", PersonId=person, CertId=cert_id("A"))["RevocationWindows"] == 1
    pool = _one(r, "Pool", Team="PROD-A", ShiftId=shift.id)["PoolId"]
    bundle = _one(r, "JobRequirement", Soi="DEMO-1301-FGI")["BundleId"]
    keys = {"PoolId": pool, "BundleId": bundle, "PersonId": person}
    row = _one(r, "Qualification", **keys)
    assert row["Decision"] == "QUALIFIED_PART_WINDOW"
    assert row["QualifiedPieces"] == 2
    assert row["QualifiedFromUtc"] == row["WindowStartUtc"] and row["QualifiedToUtc"] == a
    assert strict_loads(row["QualifiedIntervalsJson"]) == [
        ["2026-10-26T10:00:00Z", "2026-10-26T10:30:00Z"],
        ["2026-10-26T10:45:00Z", "2026-10-26T19:30:00Z"],
    ]
    reason = _one(r, "QualificationReason", **keys)
    assert reason["Reason"] == "REVOKED" and reason["HoldingId"] is None
    assert _one(_project(case), "Qualification", **keys)["Decision"] == "QUALIFIED_WHOLE_WINDOW"


def test_approved_provenance_and_policy_cannot_be_lost_when_groups_match(case):
    facts = case.snapshot.sections["qualifications"]
    job = _phase(case, "DEMO-1303-NC3").job
    req = facts.requirements[job]
    approved = RequirementGroup(("B",), "APPROVED_ALTERNATIVE", "G", "approval")
    changed = replace(req, groups=(approved,), approved_groups=1)
    r = _project(case, qualifications=replace(facts, requirements={**facts.requirements, job: changed}))
    assert _one(r, "JobRequirement", JobId=job)["BundleId"] == changed.bundle_id != req.bundle_id
    assert _one(r, "RequirementGroup", BundleId=changed.bundle_id)["ApprovalRef"] == "approval"
    assert _one(r, "RequirementGroup", BundleId=req.bundle_id)["ApprovalRef"] is None
    phase = _phase(case, "DEMO-1301-A1")
    key = PhaseKey(phase.key.job, "FINAL_QA", 1)
    inspector = RoleDemand("QA", "INSPECTOR", 1, facts.inspector)
    qa_phase = replace(
        phase,
        key=key,
        id=key.transport_id,
        kind="FINAL_QA",
        role_demands=(inspector,),
        elapsed_minutes=20,
    )
    r = _project(case, phases=(qa_phase,))
    role = _one(r, "RoleDemand", PhaseId=key.transport_id)
    assert role["DemandBasis"] == "QA_POLICY_INSPECTOR"
    assert _one(r, "RequirementBundle", BundleId=role["BundleId"])["Origin"] == "QA_POLICY"
    pools = {p["PoolId"] for p in r["focus.SnapshotPool"] if p["Team"] == "QA"}
    assert r["focus.SnapshotQualification"]
    assert all(d["PoolId"] in pools for d in r["focus.SnapshotQualification"])


@pytest.mark.parametrize(
    ("cause", "expected"),
    [
        ("FLOW_CREW_INVALID", "FLOW_CREW_INVALID"),
        ("STANDARD_MISSING", "STANDARD_MISSING"),
        ("FLOW_CONFLICT", "CREW_DEMAND_UNAVAILABLE"),
    ],
)
def test_zero_demand_is_never_clamped_and_records_source_cause(case, cause, expected):
    phase = _phase(case, "DEMO-1301-A1")
    slot = RoleDemand("PROD-A", "MECHANIC", 0, None)
    estimate = SimpleNamespace(reasons=(f"{cause}: test",))
    r = _project(
        case,
        phases=(replace(phase, role_demands=(slot,)),),
        durations=SimpleNamespace(estimates={phase.job: estimate}, statistics=(), episodes=()),
    )
    demand = _one(r, "RoleDemand", PhaseId=phase.id)
    assert demand["CrewCount"] == 0 and demand["BlockedReason"] == expected
    assert r["focus.SnapshotQualification"] == []


def test_unknown_team_and_census_stay_blocked(case):
    phase = _phase(case, "DEMO-1301-A1")
    unknown = _phase(case, "DEMO-1306-TST6B")
    r = _project(
        case,
        phases=(
            replace(phase, role_demands=(replace(phase.role_demands[0], team=None),)),
            replace(unknown, role_demands=(RoleDemand("TST", "MECHANIC", 1, None),)),
        ),
    )
    assert _one(r, "RoleDemand", PhaseId=phase.id)["BlockedReason"] == "TEAM_UNKNOWN"
    slot = _one(r, "RoleDemand", PhaseId=unknown.id)
    assert slot["BlockedReason"] == "REQUIREMENTS_UNKNOWN"
    assert slot["CensusState"] == "UNKNOWN" and slot["BundleId"] is None
    assert r["focus.SnapshotQualificationReason"] == r["focus.SnapshotQualification"] == []


def test_never_publish_mismatched_phase_bundle_or_shift(case):
    phase = _phase(case, "DEMO-1301-A1")
    wrong = _phase(case, "DEMO-1301-A2")
    with pytest.raises(SqlError, match="PROJECTION_KEY_MISMATCH"):
        _project(case, phases=(replace(phase, role_demands=wrong.role_demands),))
    with pytest.raises(SqlError, match="PROJECTION_KEY_MISMATCH"):
        _project(case, shifts=case.shifts[1:])


def test_full_row_stream_rejects_duplicates_missing_columns_and_wrong_keys():
    table = "focus.SnapshotQualificationReason"
    key = ("pool", "bundle", "person", 1, 2)
    values = {"Reason": "NOT_HELD", "HoldingId": None}
    records = [(key, values)]
    snapshot = SimpleNamespace(id="s", namespace="FIXTURE")
    with projections.workforce_writers():
        projections.register_complete_projection(table, lambda _: records, ())
        rows = projections.projection_rows(snapshot)
        assert rows[table][0]["PersonId"] == "person"
        assert tuple(rows[table][0]) == tuple(c.name for c in projections._fields(table))
        for extra, error in (
            ((key, values), "DUPLICATE_PROJECTION_KEY"),
            ((key[:-1], values), "INVALID_PROJECTION_KEY"),
            (((*key[:-1], 3), {"Reason": "NOT_HELD"}), "PROJECTION_COLUMN_MISMATCH"),
            (((*key[:-1], 3), {**values, "PersonId": "bad"}), "PROJECTION_COLUMN_MISMATCH"),
        ):
            records[:] = [(key, values), extra]
            with pytest.raises(SqlError, match=error):
                projections.projection_rows(snapshot)
        with pytest.raises(SqlError, match="DUPLICATE_PROJECTION_PROVIDER"):
            projections.register_complete_projection(table, lambda _: (), ())


def test_display_width_does_not_discard_options_or_split_surrogate_pairs(case):
    from hashlib import sha256

    from focus.codec import canonical_bytes
    from focus.data.qualifications import canonical_text

    facts = case.snapshot.sections["qualifications"]
    source = next(entry for entry in facts.catalog if entry.code == "B")
    labels = ("a" * 48 + "🛠" * 190, "b" * 48 + "🛠" * 190, "c" * 48 + "🛠" * 190)
    catalog = tuple(
        replace(entry, critical_process_names=labels) if entry is source else entry
        for entry in facts.catalog
    )
    codes = tuple(f"long-code-{i:03d}-" + "x" * 80 for i in range(13))
    catalog += tuple(
        replace(source, code=code, id=cert_id(code), is_holdable=False, in_holdings=False)
        for code in codes
    )
    job = _phase(case, "DEMO-1303-NC3").job
    req = facts.requirements[job]
    options = tuple((code,) for code in codes)
    text = canonical_text(options)
    changed = replace(
        req,
        distinct_positive_codes=len(codes),
        positive_rows_kept=len(codes),
        groups=tuple(RequirementGroup(option, "POSITIVE_CODE") for option in options),
        bundle=replace(req.bundle, groups=options),
        text=text,
        positive_codes=codes,
    )
    revised = replace(facts, catalog=catalog, requirements={**facts.requirements, job: changed})
    rows = _project(case, qualifications=revised, phases=())
    projections.projection_manifest(rows)
    displayed = _one(rows, "Certification", CertId=source.id)["CriticalProcessNames"]
    assert len(displayed.encode("utf-16-le")) <= 2000
    shown = strict_loads(displayed)
    assert shown[:-1] == list(labels[:2])
    assert "truncated" in shown[-1] and sha256(canonical_bytes(labels)).hexdigest() in shown[-1]
    expression = _one(rows, "JobRequirement", JobId=job)["RequirementText"]
    assert _one(rows, "RequirementBundle", BundleId=changed.bundle_id)["CanonicalText"] == expression
    assert "truncated" in expression and sha256(text.encode()).hexdigest() in expression
    assert revised.requirements[job].text == text and len(text) > 1000
    assert [
        o["CertId"]
        for o in rows["focus.SnapshotRequirementOption"]
        if o["BundleId"] == changed.bundle_id
    ] == [cert_id(code) for code in codes]
