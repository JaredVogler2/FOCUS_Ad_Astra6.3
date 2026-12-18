# 06 · Count active and available crew seats with bounded minute masks

[Implementation rules](README.md) · [Original review](../06-crew-search.md)

Implement a Python experiment for the gap between the existing seat-mask path and the event sweep in `focus-app/focus/engine/max/optimizer/slots.py`. First count how often the fallback has one role, constant qualification coverage, two or three seats and **some but insufficient** activation room. Report the share of shift-search time. If the share is negligible on the target workload, document the upper bound and stop.

## Add one narrow branch

In `_possible`, keep the native trial and current fast paths in their existing order. Add a separately switchable helper after those paths, before the event sweep. Require the same ledger and shift guards as the existing mask path, a positive duration, at most 4,096 candidate minutes, and `0 < room < role.count`. Request whole-shift qualification through `_SlotReuse.qualified`. On partial coverage, unsupported bounds or uncertain inputs return the fallback sentinel. Keep the current event sweep intact.

Use two small arrays of integers. Bit i denotes the possible start at `first + i`. Element k holds starts covered by at least k distinct people. Build each person's mask by taking the union of clipped gaps from `_SlotReuse.free`. Use the exclusive stop bound from `_seat_mask`.

```text
n = role.count
required_active = n - room
initialize total[0..n] and reusable[0..required_active] to zero
for person in distinct qualified members:
    bits = union of that person's candidate gaps
    update(total, n, bits)
    if person in active: update(reusable, required_active, bits)
return total[n] AND reusable[required_active]

update(counts, limit, bits):
    for k from limit down to 2:
        counts[k] |= bits AND counts[k-1]
    counts[1] |= bits
```

Descending updates prevent one person filling multiple seats. Pass nonzero results to `_masked_minutes`. Preserve the current empty-cache rules and final skipped-attempt diagnostic. Continue through `SlotSearch.find`, actual segment fitting and `choose_crew` in `focus-app/focus/engine/crew_selection.py`. A surviving minute still requires the full ledger check.

## Scope, verification and rollback

Compute masks at the cut for one probe. Discard before the next booking, rollback or cap change. Read active membership afresh. Between shifts retain no masks. For M people, G gaps and B machine words per bounded window, target O((G + M × n) × B) work and O(n × B) auxiliary mask space instead of sorting distinct event boundaries. Measure allocations as well as time.

From `focus-app` run the existing controls and add seeded differential tests.

```sh
python -m pytest -q tests/unit/test_slot_masks.py tests/unit/test_slot_empty_sweep.py tests/unit/test_saturated_slots.py tests/unit/test_slot_reuse.py tests/unit/test_crew_selection.py tests/integration/test_slot_optimizer_parity.py
```

Keep the existing fallback test valid with the switch off. With it on, compare every emitted minute to the uncached sweep, including breaks, overlapping gaps, revocations, one active seat short, removal and nested rollback. Compare final crew, failures, transfers and duties to exhaustive search. Require lower elapsed worker time under real mixed activation frequency and unchanged economic outcomes. Disable the branch if slower, rarely used or divergent.
