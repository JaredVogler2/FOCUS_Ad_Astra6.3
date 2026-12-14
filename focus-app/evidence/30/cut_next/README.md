# Minute windows and evidence in the frozen input

The canonical stream now recognizes exact built-in tuples before looking up a record schema. It can pass a tuple of immutable integer pairs directly to the JSON writer after checking every element and charging the full nesting budget. A single child is still normalized recursively. Tuple subclasses, booleans and other lookalikes retain the general checks. No row data is cached by this change.

## What improved

[Eight alternating pairs per section](inventory.json) measured Python canonical encoding plus SHA-256 with a batch of 256, using the [same typed records](../chunks/compare.py) on both sides. The biggest CPU reductions were **25.1% for pool members** and **35.3% for nested job maps**, both of which carry work windows. Their peak traced allocations fell by 22,584 and 22,528 bytes respectively. People and phases were slower. The sum of section medians fell from 119.48 to 107.63 ms. This sum does not measure the entire snapshot.

| Synthetic section | Rows | Prior median CPU ms | Revised median CPU ms | Pairs using less CPU |
| --- | ---: | ---: | ---: | ---: |
| Job census | 2,048 | 14.75 | 12.25 | 8 / 8 |
| Phases | 2,048 | 26.57 | 27.60 | 4 / 8 |
| Dependency edges | 6,138 | 32.83 | 30.52 | 8 / 8 |
| People | 2,048 | 13.39 | 14.84 | 1 / 8 |
| Pool members | 2,048 | 17.14 | 12.84 | 8 / 8 |
| Nested job maps | 2,048 | 14.80 | 9.58 | 8 / 8 |

## Snapshot check

[The separate snapshot measurement](results.json) used synthetic, reduced-volume data for 50 aircraft with 5,794 released jobs, 12,685 phases and 21,308 edges. The fixture allows 128 baseline tasks and 80 potential rework tasks per aircraft, with increased rework from CS722, a 30-day visibility lead and a 90-day horizon. The driver enables dense shared-digest encoding on this private admission to exercise the same writer below its usual threshold.

Both variants produced exactly the same 156,564,234 canonical bytes in 2,528 chunks. Reconstructing the reference snapshot matched the canonical hash. Every timed build reproduced the reference snapshot ID, all 11,764,327 compressed bytes, counts and gaps. The 7,071 admission gap records were retained. Both variants used the same protocol-3 Rust writer with 1,080 native JSON calls, 29 Python JSON calls and two native frame encodes per build.

After one warmup per variant, eight alternating pairs timed only `build_snapshot` on a fixed admission. Median process CPU moved from 4.305 to 4.177 s with four wins. Median elapsed time rose from 4.551 to 4.908 s with five wins. Shared CPU load varied widely. **This result does not establish faster snapshot preparation or a shorter shift cycle.** Setup, source retrieval, admission, SQL, scheduling, validation and publication fall outside the timed scope.

Both processes ran on one shared logical CPU with CPython 3.12.14 on Linux, a 1,450 MiB address-space limit and hash seed 42. The snapshot comparison peaked at 728,724 KiB RSS including fixture setup, the reference and parity checks. Peak RSS for the inventory comparison was 45,376 KiB. The inventory trace measurements use separate runs on prebuilt inputs.

## Reproduction

From `focus-app` use the verification environment with the [protocol-3 extension](../../../docs/execution/NATIVE_DECISION.md#reproduction) and Git history including `5d2f9f924a41dfb5ee509f171c24cf9ad8d847a9`. The [snapshot driver](compare.py) archives the original application to a temporary directory and switches only the canonical stream. The [inventory driver](inventory.py) loads the earlier codec from that same revision. Both check against the whole-document encoder.

```bash
PYTHONHASHSEED=42 python -B -m evidence.30.cut_next.inventory > /tmp/inventory.json
PYTHONHASHSEED=42 python -B evidence/30/cut_next/compare.py > /tmp/cut.json
python -B -m pytest -q \
  tests/unit/test_{tuple_chunks,canonical_chunks,inventory_chunks,canonical_times,domain_codec,plan_projection}.py \
  tests/unit/test_{snapshot_streaming,dense_snapshot,shared_digests,section_codec}.py \
  tests/native/test_{initial_encoding,codec}.py
python -B -m pytest -q evidence/30/cut_next/test_receipts.py
```

All 397 selected unit and native tests and the additional receipt check passed, including checks for subtype handling, late invalid values, exact split boundaries and mutation during streaming.
