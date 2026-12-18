# 05 · Reduce repeated fleet decoding while preserving economic choices

Follow the [shared review rules](README.md#rules-shared-by-all-prompts). Review only unless implementation is requested separately.

Review the optimizer’s neutral pass, economic redispatch, delay repair and improvement loop. Separate time to the first valid candidate from the cost of comparing alternatives. Treat exact economic behavior as part of the performance specification.

## Inspect

- [Optimizer entry and gating](../../focus-app/focus/engine/max/optimizer/orchestrator.py#L305-L453), [move loop](../../focus-app/focus/engine/max/optimizer/orchestrator.py#L472-L555) and [finalization](../../focus-app/focus/engine/max/optimizer/orchestrator.py#L652-L708). Proposed moves call decode again. The outer stop check follows the two first-pass alternatives. Inspect lower-level cancellation before concluding how much work can overrun.
- [Readiness initialization](../../focus-app/focus/engine/max/optimizer/greedy.py#L213-L300) rebuilds satisfied anchors, release floors, remaining counts and the ready heap. Every typed incoming edge owns its own readiness token.
- [Economic redispatch evidence](../../focus-app/evidence/30/feasible_next/README.md) reports a $115,937.58 conditional improvement on one smaller cut. [The dated trial](../../focus-app/evidence/30/dated/README.md#full-density) shows the large first-pass cost even with moves disabled.

## Design the experiment

1. Time setup, readiness, heap updates, slot search, ledger booking, economic evaluation, validation and persistence per pass and purpose. Count touched phases and edges per proposal. Report overlap with prompt 06 so the same seconds are not claimed twice.
2. Test compact immutable initial counts, release classifications and adjacency indexes keyed by verified cut, policy, purpose and prior commitments. Clone mutable state per candidate and rebuild priority-dependent order. Preserve distinct edge types, signed lag, cycles, first blocking cause, requeues and completed anchors.
3. For local moves, investigate replay from the earliest changed decision. Prove that the entire retained prefix is identical, including tie order, travel, bookings, resource activation and crew qualifications. A change on one aircraft may invalidate another aircraft through shared resources. Fall back to a fresh global decode whenever the prefix is uncertain.
4. Compare fixed-work runs first. Include zero moves to reproduce historical controls, then configured search, feasible repair and fallback to full solve. Measure cancellation boundaries and time remaining for proof and publication. Never issue an unfinished candidate or silently change the search budget.

## Return

Report seconds and decision parity for both purposes, original and changed cuts, two passes, retained moves, objective components and stop reasons. Include the [early kit case](../../focus-app/evidence/30/dated/shift_changes.md) and [unrestricted challenger](../../focus-app/evidence/30/points_next/RESCUE.md) as safeguards. Separate any deliberate quality improvement from the equivalence experiment.
