"""S06 qualification facts and the bounded, per-pool eligibility projection."""

from collections import defaultdict
from collections.abc import Mapping
from datetime import datetime, timedelta
from hashlib import sha256

from focus.codec import canonical_bytes
from focus.data import projections
from focus.data.sql import SqlError
from focus.policy import Policy
from focus.timebase import as_utc, from_minute


def eligibility_projection_end(cutoff: datetime, policy: Policy) -> datetime:
    """Only shifts strictly before this instant have projected qualification decisions."""
    return as_utc(cutoff) + timedelta(days=policy.int("qualifications.projection_horizon_days"))


def _all_holdings(snapshot):
    from focus.data.holdings import synthetic_holdings

    facts = snapshot.sections["qualifications"]
    pools = snapshot.sections.get("pools")
    if pools is None:
        return facts.holdings
    virtual = synthetic_holdings(pools.support, snapshot.source_run_id, facts.date_timezone)
    return facts.holdings + virtual


def _catalog(snapshot):
    from focus.data.qualifications import cert_id

    facts = snapshot.sections["qualifications"]
    catalog = {entry.code: entry for entry in facts.catalog}
    if any(entry.id != cert_id(entry.code) for entry in facts.catalog):
        raise SqlError("PROJECTION_KEY_MISMATCH")
    return catalog


def _fits_label(text: str) -> bool:
    # S06 nvarchar(1000) is measured in UTF-16 code units.
    return len(text) <= 1000 if text.isascii() else len(text.encode("utf-16-le")) <= 2000


def _overflow_marker(text: str) -> str:
    digest = sha256(text.encode()).hexdigest()
    return f"… [display truncated, SHA-256 {digest}]"


def _process_names(names):
    if not names:
        return None
    full = canonical_bytes(names).decode()
    if _fits_label(full):
        return full
    # Keep the JSON array valid. Never split a label or its surrogate pairs.
    shown = []
    marker = _overflow_marker(full)
    for name in names:
        if not _fits_label(canonical_bytes([*shown, name, marker]).decode()):
            break
        shown.append(name)
    return canonical_bytes([*shown, marker]).decode()


def _requirement_text(text):
    if text is None or _fits_label(text):
        return text
    # A fragment of an AND/OR expression might look like the complete rule.
    # Send readers to the lossless group/option rows instead.
    return "See SnapshotRequirementGroup and SnapshotRequirementOption " + _overflow_marker(text)


def _certifications(snapshot):
    held = {h.cert for h in projections.shared(snapshot, _all_holdings)}
    catalog = projections.shared(snapshot, _catalog)
    if not held <= catalog.keys() or any(not catalog[code].is_holdable for code in held):
        raise SqlError("PROJECTION_KEY_MISMATCH")
    for entry in snapshot.sections["qualifications"].catalog:
        yield (
            (entry.id,),
            {
                "CertCode": entry.code,
                "CertType": entry.cert_type,
                "InRequirements": entry.in_requirements,
                "InAlternatives": entry.in_alternatives,
                "InHoldings": entry.code in held,
                "InCourseMap": entry.in_course_map,
                "InQaPolicy": entry.in_qa_policy,
                "IsHoldable": entry.is_holdable,
                "CriticalProcessNames": _process_names(entry.critical_process_names),
            },
        )


def _bundle_index(snapshot):
    """Keep provenance in the key even for identical OR lists and display text."""
    from focus.data.qualifications import bundle_id, inspector_groups

    facts = snapshot.sections["qualifications"]
    inspector = inspector_groups(facts.inspector)
    bundles = {bundle_id("QA_POLICY", inspector): ("QA_POLICY", inspector)}
    for job, req in facts.requirements.items():
        if req.job != job or (req.bundle is None) != (req.origin is None):
            raise SqlError("PROJECTION_KEY_MISMATCH")
        if req.bundle is not None:
            if req.bundle.groups != tuple(group.options for group in req.groups):
                raise SqlError("PROJECTION_KEY_MISMATCH")
            bundles[req.bundle_id] = (req.origin, req.groups)
    return bundles


def _bundles(snapshot):
    from focus.data.qualifications import canonical_text

    for ident, (origin, groups) in projections.shared(snapshot, _bundle_index).items():
        yield (
            (ident,),
            {
                "Origin": origin,
                "GroupCount": len(groups),
                "CanonicalText": _requirement_text(canonical_text(tuple(g.options for g in groups))),
            },
        )


def _groups(snapshot):
    for ident, (_, groups) in projections.shared(snapshot, _bundle_index).items():
        for ordinal, group in enumerate(groups, 1):
            yield (
                (ident, ordinal),
                {
                    "GroupOrigin": group.origin,
                    "AlternativeGroupId": group.alternative_group_id,
                    "ApprovalRef": group.approval_ref,
                    "OptionCount": len(group.options),
                },
            )


def _options(snapshot):
    catalog = projections.shared(snapshot, _catalog)
    for ident, (_, groups) in projections.shared(snapshot, _bundle_index).items():
        for ordinal, group in enumerate(groups, 1):
            for position, code in enumerate(group.options, 1):
                if code not in catalog:
                    raise SqlError("PROJECTION_KEY_MISMATCH")
                yield (ident, ordinal, position), {"CertId": catalog[code].id}


def _jobs(snapshot, *, ordered=False):
    from focus.data.qualifications import census_code

    requirements = snapshot.sections["qualifications"].requirements.values()
    for req in sorted(requirements, key=lambda r: r.job) if ordered else requirements:
        yield (
            (req.job,),
            {
                "LineNumber": req.line,
                "Soi": req.soi,
                "CensusState": census_code(req.state),
                "BundleId": req.bundle_id,
                "Basis": req.basis,
                "PositiveRowsKept": req.positive_rows_kept,
                "PositiveRowsDropped": req.positive_rows_dropped,
                "DistinctPositiveCodes": req.distinct_positive_codes,
                "ApprovedGroups": req.approved_groups,
                "UnapprovedAlternativeRows": req.unapproved_alternative_rows,
                "HasAffirmativeCensus": req.has_affirmative_census,
                "CensusEvidenceRef": req.census_evidence,
                "ReworkClass": req.rework_class,
                "RequirementText": _requirement_text(req.text),
            },
        )


def _holdings(snapshot):
    people = snapshot.sections["workforce"].people.keys() | {
        person.id for person in snapshot.sections["pools"].support.people
    }
    catalog = projections.shared(snapshot, _catalog)
    for h in projections.shared(snapshot, _all_holdings):
        if h.person not in people:
            raise SqlError("PROJECTION_KEY_MISMATCH")
        yield (
            (h.id,),
            {
                "PersonId": h.person,
                "CertId": catalog[h.cert].id,
                "SourceOrdinal": h.source_ordinal,
                "RawStatus": h.raw_status,
                "RawLastCertDate": h.raw_start,
                "RawCertExpDate": h.raw_expiry,
                "Status": h.status,
                "StartForm": h.start_form,
                "StartProblem": h.start_problem,
                "ExpiryForm": h.expiry_form,
                "ExpiryProblem": h.expiry_problem,
                "Validity": h.validity,
                "ValidFromUtc": h.valid_from,
                "ValidToUtc": h.valid_to,
                "DateTimezone": h.date_timezone,
                "Applicability": h.applicability,
                "RevokedAtUtc": h.revoked_at,
                "RevocationWindows": len(h.revoked_windows),
            },
        )


def _revocations(snapshot):
    catalog = projections.shared(snapshot, _catalog)
    facts = snapshot.sections["qualifications"]
    for (person, cert), windows in facts.revocations.items():
        if person not in snapshot.sections["workforce"].people or cert not in catalog:
            raise SqlError("PROJECTION_KEY_MISMATCH")
        for w in windows:
            yield (
                (person, catalog[cert].id, w.start),
                {
                    "ReinstatedAtUtc": w.end,
                    "RevokeEvidenceRef": w.revoke_ref,
                    "ReinstateEvidenceRef": w.reinstate_ref,
                },
            )


def _crew_block(snapshot, job):
    durations = snapshot.sections.get("durations")
    if durations is not None:
        estimates = durations["estimates"] if isinstance(durations, Mapping) else durations.estimates
        for reason in getattr(estimates[job], "reasons", ()):
            code = reason.partition(":")[0]
            if code in {"FLOW_CREW_INVALID", "STANDARD_MISSING"}:
                return code
    return "CREW_DEMAND_UNAVAILABLE"


def _slots(snapshot, *, ordered=False):
    from focus.data.qualifications import CensusState, bundle_id, census_code, inspector_groups

    facts = snapshot.sections["qualifications"]
    inspector_id = bundle_id("QA_POLICY", inspector_groups(facts.inspector))
    phases = snapshot.sections["phases"]
    for phase in sorted(phases, key=lambda p: p.id) if ordered else phases:
        req = facts.requirements[phase.job]
        for position, role in enumerate(phase.role_demands, 1):
            if role.role == "INSPECTOR" and role.count == 1:
                basis = "QA_POLICY_INSPECTOR"
                bundle, ident, state = facts.inspector, inspector_id, CensusState.REQUIRED
            elif role.role == "MECHANIC" and role.count >= 0:
                basis = "FOCUS_FLOW_BUDGET.TOTAL_MECHANICS_SIMULTANEOUS"
                bundle, ident, state = req.bundle, req.bundle_id, req.state
            else:
                raise SqlError("PROJECTION_KEY_MISMATCH")
            # A phase may add the crew count, never change the admitted requirements.
            if role.bundle is not None:
                if (
                    bundle is None
                    or role.bundle.groups != bundle.groups
                    or role.bundle.census != bundle.census
                    or role.bundle.role != role.role
                    or role.bundle.count != role.count
                ):
                    raise SqlError("PROJECTION_KEY_MISMATCH")
            elif role.count and bundle is not None:
                raise SqlError("PROJECTION_KEY_MISMATCH")
            if not role.count:
                blocked = _crew_block(snapshot, phase.job)
            elif role.team is None:
                blocked = "TEAM_UNKNOWN"
            elif req.state is CensusState.UNKNOWN:
                blocked = "REQUIREMENTS_UNKNOWN"
            else:
                blocked = None
            yield (
                (phase.id, position),
                {
                    "JobId": phase.job,
                    "RoleCode": role.role,
                    "CrewCount": role.count,
                    "DemandTeam": role.team,
                    "BundleId": ident,
                    "CensusState": census_code(state),
                    "DemandBasis": basis,
                    "BlockedReason": blocked,
                },
                role.bundle,
            )


def _role_demands(snapshot, *, ordered=False):
    for key, row, _ in _slots(snapshot, ordered=ordered):
        yield key, row


def _decisions(snapshot):
    from focus.eligibility import Eligibility, HoldingIndex

    facts = snapshot.sections["qualifications"]
    pools = snapshot.sections["pools"]
    # P07-05 nests the authoritative shift horizon in the calendar section.
    horizon = (
        snapshot.sections["calendars"].shifts
        if "cs_facts" in snapshot.sections
        else snapshot.sections["shifts"]
    )
    shifts = {shift.id: shift for shift in horizon}
    if len(shifts) != len(horizon):
        raise SqlError("DUPLICATE_PROJECTION_KEY")
    demand = defaultdict(dict)
    for _, row, bundle in _slots(snapshot):
        if row["BlockedReason"] is None:
            demand[row["DemandTeam"]][row["BundleId"]] = bundle
    team_codes = {
        team: frozenset(code for b in bundles.values() for g in b.groups for code in g)
        for team, bundles in demand.items()
    }
    service = Eligibility(
        snapshot.id,
        snapshot.policy_id[4:],
        HoldingIndex(projections.shared(snapshot, _all_holdings)),
        facts.requirements,
        team_codes,
    )
    decisions = []
    for pool in pools.book.pools():
        shift = shifts.get(pool.shift_id)
        if shift is None or pools.shift_starts[pool.shift_id] != shift.start:
            raise SqlError("PROJECTION_KEY_MISMATCH")
        if from_minute(shift.start) >= pools.eligibility_end:
            continue
        window = shift.start, max([shift.end, *(end for _, end in shift.ot_windows)])
        for ident, bundle in demand.get(pool.team, {}).items():
            for person in pool.members:
                decision = service.decide_window(person, bundle, window)
                decisions.append(((pool.id, ident, person), window, decision))
    return decisions


def _qualifications(snapshot):
    for key, (start, end), result in projections.shared(snapshot, _decisions):
        pieces = [(from_minute(a), from_minute(b)) for a, b in result.pieces]
        first = pieces[0] if pieces else (None, None)
        yield (
            key,
            {
                "WindowStartUtc": from_minute(start),
                "WindowEndUtc": from_minute(end),
                "Decision": result.decision,
                "DecisionCode": result.code,
                "QualifiedFromUtc": first[0],
                "QualifiedToUtc": first[1],
                "QualifiedPieces": len(pieces),
                "QualifiedIntervalsJson": canonical_bytes(pieces).decode() if len(pieces) > 1 else None,
                "MissingDetail": result.missing,
            },
        )


def _reasons(snapshot):
    for key, _, result in projections.shared(snapshot, _decisions):
        for group in result.groups:
            options = zip(group.reasons, group.holding_ids, strict=True)
            for ordinal, ((_, reason), holding) in enumerate(options, 1):
                yield (*key, group.ordinal, ordinal), {"Reason": reason.value, "HoldingId": holding}


def register_eligibility_projections(*, shift_section="shifts") -> None:
    """Publish complete tables only after admission has produced their parent rows."""
    facts = ("workforce", "qualifications")
    people = (*facts, "pools")
    # S05 job and phase rows are finalized together during phase expansion.
    work = (*facts, "phases")
    decisions = (*work, "pools", shift_section)
    for table, records, requires in (
        ("Certification", _certifications, facts),
        ("RequirementBundle", _bundles, facts),
        ("RequirementGroup", _groups, facts),
        ("RequirementOption", _options, facts),
        ("JobRequirement", _jobs, work),
        ("RoleDemand", _role_demands, work),
        ("PersonHolding", _holdings, people),
        ("HoldingRevocation", _revocations, people),
        ("Qualification", _qualifications, decisions),
        ("QualificationReason", _reasons, decisions),
    ):
        projections.register_complete_projection("focus.Snapshot" + table, records, requires)
