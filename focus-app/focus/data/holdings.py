"""Certificate holdings and exact revocation windows from immutable source rows."""

from __future__ import annotations

import re
from collections import defaultdict
from collections.abc import Iterable, Mapping, Sequence
from dataclasses import dataclass, replace
from datetime import UTC, date, datetime
from functools import lru_cache
from types import MappingProxyType
from typing import TYPE_CHECKING

from focus.calendar import site_timezone
from focus.contracts.runs import EvidenceRef
from focus.data.datasets import CaptureResult
from focus.data.source_sql import revision_sort_key
from focus.data.sourcetime import TimezonePolicy, parse_datetime
from focus.data.workforce import Note
from focus.ids import digest_id
from focus.policy import Policy, PolicyError
from focus.timebase import next_local_midnight, start_of_local_day

if TYPE_CHECKING:
    from focus.simulation.pools import VirtualSupport

type _People = Mapping[tuple[str, str], str]
type _Rows = CaptureResult | Iterable[Mapping[str, object]]
type _Windows = Mapping[tuple[str, str], tuple[RevocationWindow, ...]]

_FORMS = {
    "YYYY/MM/DD": (re.compile(r"([0-9]{4})/([0-9]{2})/([0-9]{2})"), "SLASH"),
    "YYYY-MM-DD": (re.compile(r"([0-9]{4})-([0-9]{2})-([0-9]{2})"), "ISO"),
    "YYYYMMDD": (re.compile(r"([0-9]{4})([0-9]{2})([0-9]{2})"), "COMPACT"),
}


@dataclass(frozen=True, slots=True)
class DateParse:
    value: date | None
    form: str | None
    problem: str | None
    sentinel: bool


@dataclass(frozen=True, slots=True)
class RevocationWindow:
    start: datetime
    end: datetime | None
    revoke_ref: str | None
    reinstate_ref: str | None


@dataclass(frozen=True, slots=True)
class Holding:
    id: str
    person: str
    cert: str
    status: str
    validity: str
    valid_from: datetime | None
    valid_to: datetime | None
    revoked_at: datetime | None
    revoked_windows: tuple[tuple[datetime, datetime], ...]
    raw_status: str | None
    raw_start: str | None
    raw_expiry: str | None
    start_form: str | None
    start_problem: str | None
    expiry_form: str | None
    expiry_problem: str | None
    applicability: str
    source_ordinal: int | None
    date_timezone: str
    evidence: EvidenceRef | None
    # Y01-04 needs the status date even when expiry failed and there is no valid interval.
    start_date: date | None = None


def parse_cert_date(raw: str | None, forms: Sequence[str], sentinel: str | None) -> DateParse:
    """Accept an explicit sentinel by date value only when parsing an expiry."""
    if raw is None or (type(raw) is str and not raw.strip()):
        return DateParse(None, None, "BLANK", False)
    if type(raw) is not str or raw != raw.strip():
        return DateParse(None, None, "MALFORMED", False)
    for form in forms:
        if form not in _FORMS:
            raise PolicyError("POLICY_VALUE_FORBIDDEN", "qualifications.accepted_date_forms")
        pattern, label = _FORMS[form]
        if match := pattern.fullmatch(raw):
            try:
                value = date(*map(int, match.groups()))
            except ValueError:
                return DateParse(None, label, "OUT_OF_RANGE", False)
            if sentinel is not None and value == parse_cert_date(sentinel, forms, None).value:
                return DateParse(None, "SENTINEL", None, True)
            return DateParse(value, label, None, False)
    return DateParse(None, None, "MALFORMED", False)


def map_status(raw: str | None, active: Sequence[str], inactive: Sequence[str]) -> str:
    if raw in active:
        return "ACTIVE"
    return raw if raw in inactive else "UNKNOWN"


def is_holdable(code: str) -> bool:
    """A248. The person feed can record at most 20 characters, including spaces."""
    return len(code) <= 20


def _namespace(by_native: _People, requested: str | None) -> str:
    if requested is not None:
        return requested
    namespaces = {ns for ns, _ in by_native if not ns.startswith("virtual:")}
    if len(namespaces) > 1:
        raise ValueError("PERSON_NAMESPACE_REQUIRED")
    return next(iter(namespaces), "BEMS")


def indexed_rows(source: _Rows):
    """Retain original ordinals, including holes for invalid source rows."""
    if not isinstance(source, CaptureResult):
        yield from enumerate(source)
    elif source.status == "ROWS":
        invalid = {issue["ordinal"] for issue in source.errors}
        for ordinal, row in enumerate(source.rows):
            if ordinal not in invalid:
                yield ordinal, row


def _utc(value: object) -> datetime:
    stamp = parse_datetime(value)
    return stamp.replace(tzinfo=UTC) if stamp.tzinfo is None else stamp.astimezone(UTC)


def _visible(events: _Rows, cutoff: datetime | None):
    """Capture already resolves revisions. Also support uncollapsed observation lists."""
    latest = {}
    for ordinal, row in indexed_rows(events):
        if cutoff is not None and _utc(row["OBSERVED_AT_UTC"]) > cutoff:
            continue
        key = row.get("HOLDING_EVENT_KEY", ordinal)
        rank = revision_sort_key(row.get("SOURCE_REVISION", ""))
        if key not in latest or rank > latest[key][0]:
            latest[key] = rank, row
        elif rank == latest[key][0] and row != latest[key][1]:
            raise ValueError("REVISION_CONTENT_CONFLICT")
    selected = []
    for _, row in latest.values():
        if row.get("IS_VOIDED", False) is not False:
            continue
        selected.append((_utc(row["EFFECTIVE_AT_UTC"]), (row.get("EVIDENCE_REF") or "").encode(), row))
    return sorted(selected, key=lambda entry: entry[:2])


def build_revocations(
    events: _Rows,
    by_native: _People,
    *,
    notes: list[Note] | None = None,
    cutoff: datetime | None = None,
    namespace: str | None = None,
) -> _Windows:
    """Apply the latest visible events by effective time, including future revocations."""
    ns = _namespace(by_native, namespace)
    windows = defaultdict(list)
    opened = {}
    for at, _, row in _visible(events, cutoff):
        native = row["BEMS_ID"]
        person = by_native.get((ns, native))
        if person is None:
            if notes is not None:
                notes.append(Note("holding_events", "HOLDING_PERSON_UNKNOWN", native))
            continue
        key = (person, row["CERT_CODE"])
        ref = row.get("EVIDENCE_REF")
        if row["EVENT"] == "REVOKED":
            opened.setdefault(key, (at, ref))
        elif row["EVENT"] == "REINSTATED":
            if key in opened:
                start, revoke_ref = opened.pop(key)
                if start < at:
                    windows[key].append(RevocationWindow(start, at, revoke_ref, ref))
        elif notes is not None:
            notes.append(
                Note("holding_events", "HOLDING_EVENT_UNKNOWN", row.get("HOLDING_EVENT_KEY", native))
            )
    for key, (start, ref) in opened.items():
        windows[key].append(RevocationWindow(start, None, ref, None))
    return MappingProxyType({key: tuple(items) for key, items in windows.items()})


def _validity(start: DateParse, expiry: DateParse, zone: str):
    if expiry.value == date.max:
        expiry = replace(expiry, problem="UNREPRESENTABLE")
    if not start.problem and not expiry.problem:
        try:
            begin = start_of_local_day(start.value, zone)
        except OverflowError:
            start = replace(start, problem="OUT_OF_RANGE")
        else:
            if expiry.sentinel:
                return start, expiry, "PERPETUAL", begin, None
            try:
                end = next_local_midnight(expiry.value, zone)
            except OverflowError:
                expiry = replace(expiry, problem="UNREPRESENTABLE")
            else:
                if begin < end:
                    return start, expiry, "BOUNDED", begin, end
                expiry = replace(expiry, problem="RANGE_INVALID")
    return start, expiry, "UNKNOWN", None, None


def build_holdings(
    rows: _Rows,
    by_native: _People,
    revocations: _Windows,
    policy: Policy,
    run_id: str,
    *,
    namespace: str | None = None,
    tz: TimezonePolicy | None = None,
) -> tuple[tuple[Holding, ...], tuple[Note, ...]]:
    from focus.data.qualifications import evidence_ref, holding_policy

    ns = _namespace(by_native, namespace)
    forms, sentinel, active, inactive = holding_policy(policy)
    zone = site_timezone(policy)

    # Many people share the same issue and expiry dates. Cache just this capture's boundaries.
    @lru_cache(maxsize=2048)
    def validity(raw_start, raw_expiry):
        start = parse_cert_date(raw_start, forms, None)
        expiry = parse_cert_date(raw_expiry, forms, sentinel)
        return _validity(start, expiry, zone)

    holdings = []
    notes = []
    for ordinal, row in indexed_rows(rows):
        native = row["BEMS_ID"]
        person = by_native.get((ns, native))
        if person is None:
            notes.append(Note("mechanic_certs", "HOLDING_PERSON_UNKNOWN", native))
            continue
        cert = row["CERT_CODE"]
        if cert is None or not cert.strip():
            notes.append(Note("mechanic_certs", "HOLDING_CERT_BLANK", native))
            continue
        if not is_holdable(cert):
            notes.append(Note("mechanic_certs", "CERT_CODE_TOO_LONG_TO_HOLD", cert))
            continue
        raw_start, raw_expiry = row["LAST_CERT_DATE"], row["CERT_EXP_DATE"]
        start, expiry, kind, begin, end = validity(raw_start, raw_expiry)
        identity = digest_id("HLD", (run_id, ordinal))
        if start.problem:
            notes.append(Note("mechanic_certs", f"HOLDING_START_{start.problem}", identity))
        if expiry.problem:
            problem = (
                "RANGE_INVALID" if expiry.problem == "RANGE_INVALID" else f"EXPIRY_{expiry.problem}"
            )
            notes.append(Note("mechanic_certs", f"HOLDING_{problem}", identity))
        windows = revocations.get((person, cert), ())
        revoked = next((w.start for w in windows if w.end is None), None)
        closed = tuple((w.start, w.end) for w in windows if w.end is not None)
        evidence = evidence_ref(rows, ordinal, run_id, tz) if isinstance(rows, CaptureResult) else None
        holdings.append(
            Holding(
                id=identity,
                person=person,
                cert=cert,
                status=map_status(row["STATUS"], active, inactive),
                validity=kind,
                valid_from=begin,
                valid_to=end,
                revoked_at=revoked,
                revoked_windows=closed,
                raw_status=row["STATUS"],
                raw_start=raw_start,
                raw_expiry=raw_expiry,
                start_form=start.form,
                start_problem=start.problem,
                expiry_form=expiry.form,
                expiry_problem=expiry.problem,
                applicability="ALL_JOBS_REQUIRING_CODE",
                source_ordinal=ordinal,
                date_timezone=zone,
                evidence=evidence,
                start_date=start.value,
            )
        )
    return tuple(holdings), tuple(notes)


def synthetic_holdings(support: VirtualSupport, run_id: str, tz: str) -> tuple[Holding, ...]:
    """Use only the precomputed union for a virtual person's own team and horizon."""
    begin, end = support.validity
    result = []
    for person in support.people:
        ns = person.namespace
        if (
            not ns.startswith("virtual:")
            or person.key.namespace != ns
            or not person.synthetic
            or person.purpose_scope != "FORECAST_ONLY"
            or person.origin != "SYNTHETIC_VIRTUAL"
            or person.id != person.key.id
        ):
            raise ValueError("INVALID_VIRTUAL_SUPPORT")
        for cert in sorted(support.union_codes[ns.removeprefix("virtual:")]):
            if not is_holdable(cert):
                continue
            result.append(
                Holding(
                    id=digest_id("HLD", (run_id, person.id, cert)),
                    person=person.id,
                    cert=cert,
                    status="ACTIVE",
                    validity="BOUNDED",
                    valid_from=begin,
                    valid_to=end,
                    revoked_at=None,
                    revoked_windows=(),
                    raw_status="SYNTHETIC",
                    raw_start=None,
                    raw_expiry=None,
                    start_form=None,
                    start_problem=None,
                    expiry_form=None,
                    expiry_problem=None,
                    applicability="SYNTHETIC_TEAM_UNION",
                    source_ordinal=None,
                    date_timezone=tz,
                    evidence=None,
                )
            )
    return tuple(result)
