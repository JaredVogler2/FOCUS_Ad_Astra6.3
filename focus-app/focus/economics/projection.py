"""S07 read model of economics resolved once at admission for the complete census."""

from __future__ import annotations

import json
from collections import Counter
from collections.abc import Mapping
from datetime import datetime
from typing import TYPE_CHECKING

from focus.codec import canonical_bytes
from focus.data import projections
from focus.data.sql import SqlError
from focus.economics.types import AircraftEconomics
from focus.money import display_cents
from focus.timebase import ceil_minute, from_minute, to_minute

if TYPE_CHECKING:
    from focus.data.snapshot_builder import Snapshot


_AIRCRAFT = "SnapshotAircraftEconomics"
_SUMMARY = "SnapshotEconomicsSummary"
_MISMATCH = "PROJECTION_KEY_MISMATCH"
type Row = dict[str, object]


def _display(cents):
    return None if cents is None else display_cents(cents)


def _aircraft(e: AircraftEconomics) -> Row:
    priced = e.status in ("KNOWN", "ZERO")
    if not priced and not e.reasons:
        raise SqlError("PROJECTION_REASON_MISSING")
    return {
        "LineNumber": e.line,
        "Status": e.status,
        "Authority": e.authority,
        "FirstUnknownReason": None if priced else e.reasons[0],
        "ReasonCodes": ";".join(e.reasons) or None,
        "CustomerCode": e.customer_code,
        "MinorModel": e.minor_model,
        "MappingRevisionId": e.mapping_revision_id,
        "ScenarioRevisionId": e.scenario_revision_id,
        "AssignmentId": e.assignment_id,
        "ContractKey": e.contract_key,
        "TermId": e.term_id,
        "SelectorType": e.selector,
        "TermVersion": e.term_version,
        "DailyRateText": e.daily_rate_text,
        "DailyRateCentsDisplay": _display(e.daily_rate_cents),
        "Currency": e.currency,
        "Curve": e.curve,
        "CapPolicy": e.cap_policy,
        "CapCentsDisplay": _display(e.cap_cents),
        "AccruedFloorCentsDisplay": _display(e.accrued_floor_cents),
        "OriginalSaleCentsDisplay": _display(e.original_sale_cents),
        "RateSourceReference": e.rate_source_reference,
        "RateTableId": e.rate_table_id,
        "OperatorName": e.operator_name,
        "RateTableRateText": e.rate_table_rate_text,
        "Cs744UnloadDate": e.cs744_unload,
        "DueProxyDate": e.due_proxy_date,
        "DueUtc": from_minute(e.due_minute) if e.due_minute is not None else None,
        "DueBasis": e.due_basis,
    }


def economics_projection(
    economics: Mapping[int, AircraftEconomics], *, cutoff: datetime | None = None
) -> tuple[list[Row], Row]:
    """Return all aircraft and one summary without the snapshot envelope fields.

    Count a supported rate even when the only gap is the due instant. A past
    due instant is counted independently of whether a rate could be resolved.
    """
    revisions = {
        (e.cutoff_minute, e.active_rate_table_id, e.rate_table_sha) for e in economics.values()
    }
    if len(revisions) > 1:
        raise SqlError(_MISMATCH)
    minute, table_id, file_sha = next(iter(revisions), (None, None, None))
    if cutoff is not None:
        if minute is not None and minute != ceil_minute(cutoff):
            raise SqlError(_MISMATCH)
        # An instant a few seconds before the next minute is not past that minute.
        minute = to_minute(cutoff)

    rows = []
    without_rate, without_due = [], []
    unknown = Counter()
    past_due = priced = 0
    for line, e in sorted(economics.items()):
        if line != e.line:
            raise SqlError(_MISMATCH)
        row = _aircraft(e)
        rows.append(row)
        first = row["FirstUnknownReason"]
        if first is None:
            priced += 1
        else:
            unknown[first] += 1
            if first != "DUE_UNKNOWN":
                without_rate.append(line)
        if e.due_minute is None:
            without_due.append(line)
        elif minute is None:
            raise SqlError("PROJECTION_CUTOFF_MISSING")
        elif e.due_minute <= minute:
            past_due += 1

    # S07 specifies the most frequent causes first. Alphabetical ties make
    # this display independent of the input row order.
    counts = dict(sorted(unknown.items(), key=lambda item: (-item[1], item[0])))
    summary = {
        "AircraftTotal": len(rows),
        "RateKnown": len(rows) - len(without_rate),
        "DueKnown": len(rows) - len(without_due),
        "PricedKnown": priced,
        "PastDueAtCutoff": past_due,
        "AircraftWithoutRateJson": canonical_bytes(without_rate).decode(),
        "AircraftWithoutDueJson": canonical_bytes(without_due).decode(),
        "UnknownByReasonJson": json.dumps(counts, ensure_ascii=False, separators=(",", ":")),
        "RateTableId": table_id,
        "RateTableSha": file_sha,
    }
    return rows, summary


def project_economics(snapshot: Snapshot) -> dict[str, list[Row]]:
    """Include the immutable snapshot's as-of time so replay reproduces the seal."""
    resolved = snapshot.sections["economics"]
    if resolved.keys() != set(snapshot.census.lines):
        raise SqlError(_MISMATCH)
    rows, summary = economics_projection(resolved, cutoff=snapshot.cutoff)
    return {
        _AIRCRAFT: [{"SnapshotId": snapshot.id, **row} for row in rows],
        _SUMMARY: [{"SnapshotId": snapshot.id, **summary, "BuiltAtUtc": snapshot.cutoff}],
    }


def _aircraft_records(snapshot):
    for row in projections.shared(snapshot, project_economics)[_AIRCRAFT]:
        yield (
            (row["LineNumber"],),
            {k: v for k, v in row.items() if k not in ("SnapshotId", "LineNumber")},
        )


def _summary_records(snapshot):
    (summary,) = projections.shared(snapshot, project_economics)[_SUMMARY]
    yield (), {k: v for k, v in summary.items() if k != "SnapshotId"}


def register_economics_projections() -> None:
    """Register both writers in the caller's scoped projection registry."""
    projections.register_complete_projection("focus." + _AIRCRAFT, _aircraft_records, ("economics",))
    projections.register_complete_projection("focus." + _SUMMARY, _summary_records, ("economics",))
