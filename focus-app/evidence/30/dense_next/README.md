# Repeated verification of a released V3 snapshot

The snapshot reader now validates up to 256 complete list entries or mapping entries in the current fragment with one canonical encoding. It compares the entire group with its original bytes, including object keys and separators. It checks each row’s size, carries key ordering across groups and preserves the original callback boundaries. Any failed comparison returns to the original per-value reader at the unchanged offset. That reader still handles split and malformed input. Plan reader subclasses retain their existing traversal.

The Python frame decoder also searches for unexpanded literal digests in the smaller token stream first. Each expansion begins after a literal quote or dash and contains only hex digits. An extra valid digest cannot cross that expansion. Any possible match still triggers an exact count over the restored block. Reference order, uniqueness, expansion bounds, frame and document hashes, Base64 and compression checks remain in place. No decoded facts are cached between validations.

## Synthetic measurement

The [paired comparison](paired.json) used a fresh reader for every pass through one complete synthetic release with 4,688 visible jobs and complete eTRAC dates. Both readers restored exactly the same 93,428,577 bytes from the same 6,153,487-byte V3 wire. All timed calls preserved the same canonical retained data. The benchmark used the selective retention setting used by the SQL store’s document verification step. Each reader still checked omitted sections.

| Median of six alternating pairs | Control | Candidate | Reduction |
| --- | ---: | ---: | ---: |
| Process CPU | 6,905.510 ms | 5,588.660 ms | 19.1% |
| Elapsed | 6,957.330 ms | 5,624.776 ms | 19.2% |

The candidate used less CPU in six of six pairs. Shared-host variability was substantial, with candidate CPU ranging from 3.813 to 6.396 seconds. Peak process RSS was 513,908 KiB including synthetic input preparation and simultaneous reference comparisons.

The timer covers `dense_snapshot.document(wire, keep=set())`, including frame unpacking and all canonical JSON checks. Source generation, SQL Server, payload transfer, seal and census reconciliation, typed hydration, scheduling and publication are outside this measurement. It establishes neither full-fleet timing nor production throughput.

## Reproduce

From `focus-app/` on Linux with the verification environment installed, keep commit `84a5d02d5dd55c746c53d215289e108e6f050456` available in local Git history. The script verifies the original module's hash. Both readers use the same current dependencies. Select an allowed CPU index if CPU 2 is unavailable.

```bash
(ulimit -v 875000; PYTHONHASHSEED=42 nice -n 12 taskset -c 2 .venv/bin/python -B -m evidence.30.dense_next.compare > /tmp/dense-repeat.json)
(ulimit -v 875000; PYTHONHASHSEED=42 nice -n 12 taskset -c 2 .venv/bin/python -B -m pytest -q --tb=short tests/unit/test_{dense_group_validation,dense_reader_speed,dense_snapshot,shared_digests}.py tests/integration/test_{dense_staging,plan_wire}.py)
```

[Additional tests](../../../tests/unit/test_dense_group_validation.py) compare the original strict per-value behavior with grouped validation across UTF-8 fragment boundaries, retained and discarded collections, invalid numbers, duplicate and reordered keys, explicit nulls, row limits, extra literal digests and stream callbacks.

The targeted suite passed 131 tests.
