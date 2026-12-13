"""Project sealed qualifications and verify every member, interval and option in both stores."""

import pytest

from focus.codec import canonical_bytes, strict_loads
from focus.data.repositories import Repositories
from focus.timebase import from_minute
from tests.support.eligibility import authority, build_projection, projected_shifts

pytestmark = pytest.mark.sqlserver


def test_qualification_projection_round_trip(store):
    case = build_projection(store)
    snapshot, rows = case.snapshot, case.rows
    repos = Repositories.bind(store)
    required = {
        "Certification",
        "JobRequirement",
        "RequirementBundle",
        "RequirementGroup",
        "RequirementOption",
        "PersonHolding",
        "HoldingRevocation",
        "RoleDemand",
        "Qualification",
        "QualificationReason",
    }
    assert all(rows[f"focus.Snapshot{name}"] for name in required)
    assert repos.snapshots.projection_counts(snapshot.id) == {
        t.table: t.rows for t in case.manifest.tables if t.rows
    }
    assert repos.snapshots.insert_with_projections(snapshot, rows, case.manifest) == snapshot.id
    assert repos.snapshots.get(snapshot.id).payload == snapshot.payload
    repos.snapshots.verify(snapshot.id, case.manifest)
    requirements = {r["Soi"]: r for r in rows["focus.SnapshotJobRequirement"]}
    assert len(requirements) == 19
    assert requirements["DEMO-1305-ROOT5"]["RequirementText"] == "(B OR C) AND (A)"
    assert requirements["DEMO-1306-PSC6"]["CensusState"] == "AFFIRMATIVELY_NONE"
    assert requirements["DEMO-1306-TST6B"]["CensusState"] == "UNKNOWN"
    assert requirements["DEMO-1306-TST6B"]["BundleId"] is None
    _compare_authority(case)


def _compare_authority(case):
    snapshot, rows = case.snapshot, case.rows
    service = authority(case)
    pools = snapshot.sections["pools"]
    requirements = snapshot.sections["qualifications"].requirements
    expected = {}
    expected_reasons = {}
    for phase in snapshot.sections["phases"]:
        if snapshot.dispositions[phase.job] != "ADMITTED":
            continue
        for role in phase.role_demands:
            bundle = requirements[phase.job].bundle_id
            for shift in projected_shifts(case):
                pool = pools.book.pool_for(role.team, shift)
                if not pool:
                    continue
                window = (
                    shift.start,
                    max(shift.end, shift.ot_windows[-1][1] if shift.ot_windows else shift.end),
                )
                for member in pool.members:
                    decision = service.decide_window(member, role.bundle, window)
                    key = pool.id, bundle, member
                    expected[key] = (
                        decision.decision,
                        decision.code,
                        decision.missing,
                        from_minute(window[0]),
                        from_minute(window[1]),
                        tuple((from_minute(a), from_minute(b)) for a, b in decision.pieces),
                    )
                    for group in decision.groups:
                        options = zip(group.reasons, group.holding_ids, strict=True)
                        for ordinal, ((_, reason), holding) in enumerate(options, 1):
                            expected_reasons[*key, group.ordinal, ordinal] = reason.value, holding
    for row in rows["focus.SnapshotQualification"]:
        key = row["PoolId"], row["BundleId"], row["PersonId"]
        decision, code, missing, start, end, pieces = expected.pop(key)
        assert (row["Decision"], row["DecisionCode"], row["MissingDetail"]) == (decision, code, missing)
        assert (row["WindowStartUtc"], row["WindowEndUtc"]) == (start, end)
        assert row["QualifiedPieces"] == len(pieces)
        assert (row["QualifiedFromUtc"], row["QualifiedToUtc"]) == (
            pieces[0] if pieces else (None, None)
        )
        assert row["QualifiedIntervalsJson"] == (
            canonical_bytes(pieces).decode() if len(pieces) > 1 else None
        )
    assert not expected
    for row in rows["focus.SnapshotQualificationReason"]:
        key = row["PoolId"], row["BundleId"], row["PersonId"], row["GroupOrdinal"], row["OptionOrdinal"]
        assert (row["Reason"], row["HoldingId"]) == expected_reasons.pop(key)
    assert not expected_reasons
    shifted = {s.id for s in projected_shifts(case)}
    assert len(shifted) == 9 and case.shifts[-1].id not in shifted
    for row in rows["focus.SnapshotPool"]:
        assert row["EligibilityProjected"] == (row["ShiftId"] in shifted)


def test_a249_exact_code_bytes_python_and_sql(store):
    case = build_projection(store, variant="abc")
    _compare_authority(case)
    rows = case.rows
    codes = {c["CertCode"]: c for c in rows["focus.SnapshotCertification"]}
    assert len({codes[code]["CertId"] for code in ("A", "a", "A ")}) == 3
    assert not codes["X" * 25]["IsHoldable"]
    assert any(n["Code"] == "CERT_CODE_TOO_LONG_TO_HOLD" for n in rows["focus.SnapshotWorkforceNote"])
    expected = [
        ["2026-10-26T10:00:00Z", "2026-10-26T12:00:00Z"],
        ["2026-10-26T18:00:00Z", "2026-10-26T19:30:00Z"],
    ]
    partial = [
        q for q in rows["focus.SnapshotQualification"] if q["Decision"] == "QUALIFIED_PART_WINDOW"
    ]
    assert partial and all(strict_loads(q["QualifiedIntervalsJson"]) == expected for q in partial)
    jobs = {r["Soi"]: r["BundleId"] for r in rows["focus.SnapshotJobRequirement"]}
    for soi in ("DEMO-1301-A1", "DEMO-1302-B1", "DEMO-1302-B2"):
        decisions = {
            q["Decision"] for q in rows["focus.SnapshotQualification"] if q["BundleId"] == jobs[soi]
        }
        assert decisions == {"NOT_QUALIFIED"}
