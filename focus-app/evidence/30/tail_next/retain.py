"""An experimental, stricter replay of a fixture forecast. No plan or score writes."""

from unittest.mock import patch

from focus.engine.duty_types import LedgerError
from focus.engine.max.optimizer import orchestrator
from focus.engine.max.optimizer.greedy import Decoder


def pinned_repair(ctx, services, previous, options):
    # Original placement order is topological for scheduled phases, including
    # zero-duration releases. Replay this entire prefix before attempting gaps.
    order = {phase: i for i, phase in enumerate(previous.placements)}
    protected = previous.ledger

    class Prefix(Decoder):
        def _key(self, ident):
            if ident in order:
                return -1, order[ident], ident
            return super()._key(ident)

    make = ctx.new_ledger

    def new_ledger():
        ledger = make()
        plan = ledger.plan

        def guard(*args, **kwargs):
            booking = plan(*args, **kwargs)
            if protected.booking(booking.assignment_id) is None:
                for person, rows in booking.new_shift_items.items():
                    if any(old not in rows for old in protected.shift_items(person, booking.shift_id)):
                        raise LedgerError("PRIOR_DUTY_CHANGED")
            return booking

        ledger.plan = guard
        return ledger

    with patch.object(orchestrator, "Decoder", Prefix), patch.object(ctx, "new_ledger", new_ledger):
        return orchestrator.run_plan(ctx, services, requested_mode="repair", **options)
