"""Atomic in-process inspection and retained production duty (R12.15)."""

from __future__ import annotations

from typing import TYPE_CHECKING

from focus.engine.duty_types import Booking, LedgerError
from focus.ids import digest_id

if TYPE_CHECKING:
    from collections.abc import Mapping

    from focus.contracts.runs import Phase, Shift
    from focus.engine.ledger import DutyLedger


def commit_inspection(
    ledger: DutyLedger,
    phase: Phase,
    inspector: Booking,
    shift: Shift,
    placed: Mapping[str, str],
) -> Booking | None:
    """Commit a selected inspector and return any companion WAIT booking.

    The placement index maps phase IDs to the last committed assignment of each
    phase. The prior booking, not a fresh crew search, supplies every retained
    person. Callers must also remove the companion when undoing a placement.
    """
    if (
        phase.kind != "IP_QA"
        or inspector.line != phase.line
        or inspector.kind != "WORK"
        or len(inspector.crew) != 1
        or inspector.shift_id != shift.id
        or sum(b - a for a, b, _ in inspector.segments) != phase.elapsed_minutes
    ):
        raise LedgerError("INVALID_INSPECTION_BOOKING", phase.id)
    prior_id = phase.retained_crew_from
    if prior_id is None:
        ledger.commit(inspector)
        return None
    work_id = placed.get(prior_id)
    work = ledger.booking(work_id) if work_id else None
    if (
        work is None
        or work.kind != "WORK"
        or work.shift_id != shift.id
        or work.line != phase.line
        or work.segments[-1][1] > inspector.segments[0][0]
    ):
        raise LedgerError("WAIT_DUTY_INFEASIBLE", prior_id)
    start, end = work.segments[-1][1], inspector.segments[-1][1]
    # Only scheduled breaks are free. Individual exceptions and unavailable
    # overtime must fail the entire booking, never shorten the retained duty.
    windows = tuple(
        (max(start, a), min(end, b), is_ot)
        for is_ot, parts in ((False, shift.regular_windows), (True, shift.ot_windows))
        for a, b in parts
        if start < b and a < end
    )
    with ledger.transaction():
        ledger.commit(inspector)
        try:
            return ledger.book(
                digest_id("ASG", ("WAIT", work.assignment_id, inspector.assignment_id)),
                work.crew,
                work.line,
                shift.id,
                work.pool_id,
                windows,
                "WAIT",
            )
        except LedgerError as exc:
            raise LedgerError("WAIT_DUTY_INFEASIBLE", exc.code) from exc
