"""Resolve shortage scope, dated release evidence and purpose-specific work constraints."""

from __future__ import annotations

from collections import defaultdict
from collections.abc import Iterable, Mapping, Sequence
from dataclasses import dataclass
from datetime import UTC, date, datetime
from types import MappingProxyType

from focus.contracts.runs import EvidenceRef, ReleaseMilestone, SourceDataset
from focus.data.graph_types import Diagnostic, Evidence
from focus.data.readiness import DispositionBook
from focus.data.registry import REGISTRY
from focus.data.scope import Census
from focus.data.source_sql import revision_sort_key
from focus.data.source_values import SourceValueError, canonical_value
from focus.data.sourcetime import SourceTimeError, parse_datetime
from focus.ids import digest_id
from focus.policy import Policy, PolicyError
from focus.timebase import as_utc, ceil_minute, from_minute, next_local_midnight


@dataclass(frozen=True, slots=True)
class PartEvent:
    key: str
    revision: str | int
    record_id: int
    kind: str
    effective_at: datetime
    observed_at: datetime
    evidence: str | None


@dataclass(frozen=True, slots=True)
class EventState:
    received_at: datetime | None
    confirmed_by: str | None
    reopened_at: datetime | None
    eta_at: datetime | None
    reasons: tuple[str, ...]
    diagnostics: tuple[Diagnostic, ...]


@dataclass(frozen=True, slots=True)
class Shortage:
    record_id: int
    line: int
    item_number: str | None
    used_on: str | None
    used_on_job: str | None
    root_job: str | None
    scope_keys: tuple[str, ...]
    status: str
    ecd: date | None
    eta_at: datetime | None
    received_at: datetime | None
    reopened_at: datetime | None
    release_id: str | None
    source_reason_code: str | None
    source_team: str | None
    created: date | None
    reasons: tuple[str, ...]
    evidence: EvidenceRef


@dataclass(frozen=True, slots=True)
class PartLink:
    milestone_id: str
    job_id: str
    evidence: tuple[EvidenceRef, ...] = ()


@dataclass(frozen=True, slots=True)
class PartsBuild:
    shortages: tuple[Shortage, ...]
    releases: tuple[ReleaseMilestone, ...]
    line_unresolved: Mapping[int, tuple[str, ...]]
    diagnostics: tuple[Diagnostic, ...]


def _walk(job: str, parent_of: Mapping[str, str | None], known: Mapping[str, str | None]):
    chain = []
    seen = set()
    cursor = job
    while cursor is not None:
        if cursor in known:
            return chain, known[cursor]
        if cursor in seen:
            return chain, None
        seen.add(cursor)
        chain.append(cursor)
        cursor = parent_of.get(cursor)
    return chain, chain[-1]


def root_chain(job: str, parent_of: Mapping[str, str | None]) -> tuple[list[str], bool]:
    """Preserve the entire visited prefix, even when a parent repeats."""
    chain, root = _walk(job, parent_of, {})
    return chain, root is None


def root_index(parent_of: Mapping[str, str | None]) -> dict[str, str | None]:
    """Reuse resolved suffixes to find every root in linear time, including cycles."""
    resolved = {}
    for job in parent_of:
        if job not in resolved:
            chain, root = _walk(job, parent_of, resolved)
            for member in chain:
                resolved[member] = root
    return resolved


def _utc(value: object) -> datetime:
    # Both event timestamps are UTC by the explicit landing schema.
    instant = parse_datetime(value)
    return instant.replace(tzinfo=UTC) if instant.tzinfo is None else as_utc(instant)


def _visible(events, cutoff):
    """Also accept uncollapsed observations for replay. Preserve original ordinals."""
    latest = {}
    invalid = defaultdict(list)
    for ordinal, row in enumerate(events):
        if isinstance(row, PartEvent):
            key, revision, observed = row.key, row.revision, as_utc(row.observed_at)
        else:
            observed = _utc(row["OBSERVED_AT_UTC"])
            key = canonical_value("varchar(128)", row["PART_EVENT_KEY"], False)
            revision = row["SOURCE_REVISION"]
        if observed > cutoff:
            continue
        if type(revision) not in (str, int) or not key:
            raise ValueError("SOURCE_VALUE_INVALID")
        rank = revision_sort_key(str(revision))
        prior = latest.get(key)
        if prior is None or rank > prior[0]:
            latest[key] = (rank, ordinal, row, observed)
        elif rank == prior[0] and row != prior[2]:
            raise ValueError("REVISION_CONTENT_CONFLICT")
    by_record = defaultdict(list)
    for key, (_, ordinal, row, observed) in sorted(latest.items()):
        if isinstance(row, PartEvent):
            event = row
        else:
            record = canonical_value("int", row["RECORD_ID"], False)
            try:
                if canonical_value("bit", row["IS_VOIDED"], False):
                    continue
                event = PartEvent(
                    key,
                    row["SOURCE_REVISION"],
                    record,
                    canonical_value("varchar(12)", row["EVENT"], False),
                    _utc(row["EFFECTIVE_AT_UTC"]),
                    observed,
                    row.get("EVIDENCE_REF"),
                )
            except (SourceTimeError, SourceValueError):
                # A malformed reopen must never silently leave an old receipt in force.
                invalid[record].append((ordinal, row["SOURCE_REVISION"]))
                continue
        by_record[event.record_id].append((event, ordinal))
    return by_record, invalid


def apply_events(events: Sequence[PartEvent]) -> EventState:
    """Resolve one record's selected events in effective order, including future receipts."""
    received = reopened = eta = confirmed_by = None
    diagnostics = []
    if events and any(e.record_id != events[0].record_id for e in events):
        raise ValueError("MIXED_PART_RECORDS")
    for event in sorted(events, key=lambda e: (as_utc(e.effective_at), e.kind, e.key)):
        at = as_utc(event.effective_at)
        if event.kind in ("RECEIVED", "DELETED"):
            received, confirmed_by, reopened = at, event.kind, None
        elif event.kind == "REOPENED":
            if received is None:
                diagnostics.append(
                    Diagnostic(
                        "PART_REOPEN_WITHOUT_RECEIPT",
                        "DATASET",
                        event.key,
                        None,
                        f"Record {event.record_id} has no current receipt",
                    )
                )
            else:
                received, confirmed_by, reopened = None, None, at
        elif event.kind == "ETA":
            eta = at
        else:
            diagnostics.append(
                Diagnostic(
                    "PART_EVENT_UNKNOWN",
                    "DATASET",
                    event.key,
                    None,
                    f"Record {event.record_id} has an unknown event kind",
                )
            )
    reasons = ("REOPENED",) if reopened else ("SHORTAGE_DELETED",) if confirmed_by == "DELETED" else ()
    return EventState(received, confirmed_by, reopened, eta, reasons, tuple(diagnostics))


def _ceiling(at: datetime) -> datetime:
    return from_minute(ceil_minute(at))


def _floor(state, ecd, site_zone, cutoff, why):
    if state.received_at:
        return "CONFIRMED", "TIMESTAMP", _ceiling(state.received_at)
    if state.eta_at:
        precision = "TIMESTAMP"
        at = state.eta_at
        why.append("TIMED_ETA")
    elif ecd:
        precision = "DATE"
        at = next_local_midnight(ecd, site_zone)
        why.append("DATE_ONLY_ECD_FLOOR")
        if at <= cutoff:
            why.append("PAST_ECD_NOT_RECEIPT")
    else:
        why.append("UNKNOWN_ECD")
        return "UNKNOWN", "NONE", None
    if state.reopened_at:
        return "REVOKED", precision, _ceiling(max(at, state.reopened_at))
    return "CONDITIONAL", precision, _ceiling(at)


def _optional(row, column, why):
    """A rejected source value remains in the capture, never a truncated identifier."""
    sql_type = REGISTRY["etracs_active"].types[column]
    try:
        value = canonical_value(sql_type, row.get(column))
        if value is None or sql_type != "date":
            return value
        day = date.fromisoformat(value)
        if column != "ETRAC_ECD" or day != date.max:
            return day
    except SourceValueError:
        pass
    if "SOURCE_ROW_INVALID" not in why:
        why.append("SOURCE_ROW_INVALID")
    return None


def _check_policy(policy):
    if (
        policy.str("parts.date_only_floor") != "END_OF_LOCAL_DATE"
        or policy.str("parts.timestamp_floor") != "CEIL_MINUTE"
        or not policy.bool("parts.executable_requires_confirmed_receipt")
        or policy.str("parts.unresolved_used_on") != "LINE_CONDITIONAL_BLOCK_EXECUTABLE"
    ):
        raise PolicyError("POLICY_VALUE_FORBIDDEN", "unsupported part release policy")


_SHORTAGE_STATUS = {
    "CONFIRMED": "RECEIVED",
    "CONDITIONAL": "LINKED",
    "REVOKED": "REOPENED",
    "UNKNOWN": "UNKNOWN_ECD",
}


def build_parts(
    rows: Iterable[Mapping],
    events: Iterable[Mapping | PartEvent],
    census: Census,
    policy: Policy,
    site_zone: str,
    cutoff: datetime,
    dataset_ids: Mapping[str, str | SourceDataset],
    run_id: str,
    *,
    evidence: Evidence | None = None,
) -> PartsBuild:
    """Retain all active shortages on WIP lines, with linkage independent of receipt state."""
    _check_policy(policy)
    cutoff = as_utc(cutoff)
    if evidence is None:
        from focus.data.graph_admission import captured_evidence

        evidence = captured_evidence(dataset_ids, run_id)
    lines = set(census.lines)
    diagnostics = []
    by_record, invalid = _visible(events, cutoff)
    shortages, releases = [], []
    unresolved = defaultdict(list)
    seen = set()

    def ref(dataset, ordinal, revision=None):
        result = evidence(dataset, ordinal, revision)
        expected = dataset_ids[dataset]
        if (
            result.dataset_id != (expected.id if isinstance(expected, SourceDataset) else expected)
            or result.source_run_id != run_id
            or result.ordinal != ordinal
            or result.revision != revision
        ):
            raise ValueError("SOURCE_EVIDENCE_MISMATCH")
        return result

    for ordinal, row in enumerate(rows):
        record = canonical_value("int", row["RECORD_ID"], False)
        line = canonical_value("int", row["LINE_NUMBER"], False)
        if record in seen:
            raise ValueError("DUPLICATE_SHORTAGE_RECORD")
        seen.add(record)
        selected = by_record.pop(record, ())
        if line not in lines:
            diagnostics.append(
                Diagnostic(
                    "SCOPE_LINE_NOT_IN_CENSUS",
                    "LINE",
                    str(record),
                    line,
                    "Active shortage is outside the WIP census",
                )
            )
            continue
        state = apply_events([event for event, _ in selected])
        diagnostics.extend(state.diagnostics)
        rejected = invalid.get(record, ())
        if rejected:
            state = EventState(None, None, None, None, ("SOURCE_ROW_INVALID",), ())
        why = list(state.reasons)
        ecd = _optional(row, "ETRAC_ECD", why)
        created = _optional(row, "ETRAC_CREATED_DT", why)
        used_on = _optional(row, "USED_ON", why)
        item = _optional(row, "ITEM_NUMBER", why)
        reason_code = _optional(row, "REASON_CODE", why)
        team = _optional(row, "TEAM", why)
        status, precision, floor = _floor(state, None if rejected else ecd, site_zone, cutoff, why)
        blank = not (used_on or "").strip()
        job = None if blank else census.job_index.get((line, used_on))
        source = ref("etracs_active", ordinal)
        milestone_id = root = None
        scope = ()
        if job is None:
            description = (
                "UNRESOLVED_USED_ON: blank USED_ON exposes unresolved affected scope on this line"
                if blank
                else f"USED_ON_NOT_IN_CENSUS: {used_on} is not a job on line {line}"
            )
            unresolved[line].append(f"Record {record} {description}")
            why.append(description)
            shortage_status = "UNRESOLVED_USED_ON"
        else:
            chain, cyclic = root_chain(job, census.parent_of)
            if cyclic:
                why.append("ROOT_CHAIN_CYCLE")
            else:
                root = chain[-1]
            scope = tuple(j for j in chain if j not in census.verified_complete)
            milestone_id = digest_id("REL", ("PART", line, record))
            refs = (
                source,
                *(ref("part_events", idx, event.revision) for event, idx in selected),
                *(ref("part_events", idx, revision) for idx, revision in rejected),
            )
            releases.append(
                ReleaseMilestone(
                    milestone_id,
                    f"R:PART:{record}",
                    "PART",
                    line,
                    f"Part {item or record} for {census.label(job)}",
                    status,
                    precision,
                    floor,
                    floor if status == "CONFIRMED" else None,
                    state.reopened_at,
                    scope,
                    tuple(why),
                    refs,
                    record,
                )
            )
            shortage_status = _SHORTAGE_STATUS[status]
        shortages.append(
            Shortage(
                record,
                line,
                item,
                used_on,
                job,
                root,
                scope,
                shortage_status,
                ecd,
                state.eta_at,
                state.received_at,
                state.reopened_at,
                milestone_id,
                reason_code,
                team,
                created,
                tuple(why),
                source,
            )
        )
    for record, entries in sorted(by_record.items()):
        for event, _ in entries:
            diagnostics.append(
                Diagnostic(
                    "PART_EVENT_RECORD_UNKNOWN",
                    "DATASET",
                    event.key,
                    None,
                    f"No active shortage for record {record}",
                )
            )
    for line, details in sorted(unresolved.items()):
        diagnostics.append(
            Diagnostic(
                "MATERIAL_SCOPE_UNRESOLVED",
                "LINE",
                None,
                line,
                f"{len(details)} active shortages without a resolved job",
                "BLOCKS_EXECUTABLE",
            )
        )
    return PartsBuild(
        tuple(sorted(shortages, key=lambda s: (s.line, s.record_id))),
        tuple(sorted(releases, key=lambda m: (m.line, m.record_id))),
        MappingProxyType(
            {line: tuple(sorted(details)) for line, details in sorted(unresolved.items())}
        ),
        tuple(sorted(diagnostics, key=lambda d: (d.code, d.line or 0, d.entity_key or "", d.detail))),
    )


def _not_received(m):
    return f"PART_NOT_RECEIVED: {m.label} (forecast floor {m.forecast_at.isoformat()})"


def release_floor(m: ReleaseMilestone, purpose: str) -> tuple[int | None, bool, str]:
    """A forecast can be conditional. An estimate alone never permits physical work."""
    if purpose not in ("EXECUTABLE", "FORECAST", "SCENARIO"):
        raise ValueError("INVALID_PURPOSE")
    if m.kind != "PART":
        raise ValueError("PART_RELEASE_REQUIRED")
    if m.status == "CONFIRMED":
        return ceil_minute(m.ready_at), False, "CONFIRMED"
    if m.status == "UNKNOWN":
        return None, False, f"PART_RELEASE_UNKNOWN: {m.label} has no ECD, no ETA and no current receipt"
    if m.status == "REVOKED":
        reason = f"{m.label} (receipt revoked {m.reopened_at.isoformat()})"
        if purpose == "EXECUTABLE":
            return None, False, f"SHORTAGE_REOPENED: {reason}"
        return ceil_minute(m.forecast_at), True, f"REOPENED: {reason}"
    if purpose == "EXECUTABLE":
        return None, False, _not_received(m)
    return (
        ceil_minute(m.forecast_at),
        True,
        "TIMED_ETA" if m.precision == "TIMESTAMP" else "DATE_ONLY_ECD_FLOOR",
    )


def attach_part_releases(
    parts: PartsBuild, census: Census, reasons: DispositionBook
) -> tuple[PartLink, ...]:
    """Install all scope edges. One unknown release vetoes any other, ready release."""
    links = []
    if parts.line_unresolved:
        for ident, job in census.by_id.items():
            if job.key.line in parts.line_unresolved and ident not in census.verified_complete:
                reasons.flag_executable_only(ident, "MATERIAL_SCOPE_UNRESOLVED")
                reasons.flag_conditional(ident, "MATERIAL_SCOPE_UNRESOLVED")
    for milestone in parts.releases:
        minute, _, reason = release_floor(milestone, "EXECUTABLE")
        for job in milestone.scope_keys:
            links.append(PartLink(milestone.id, job, milestone.evidence))
            if minute is not None:
                continue
            if milestone.status == "UNKNOWN":
                reasons.add(job, "BLOCKED", reason)
            else:
                reasons.flag_executable_only(job, reason)
                if milestone.status == "REVOKED":
                    reasons.flag_executable_only(job, _not_received(milestone))
                reasons.flag_conditional(
                    job, f"PART_CONDITIONAL: conditional part ETA {milestone.label}"
                )
    return tuple(links)
