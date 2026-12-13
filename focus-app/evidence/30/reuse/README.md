# Identity and time reuse

The [isolated measurements](results.json) compare the Python reference at `c4c8b75` with the two changed files identified by SHA-256. The same Intel Xeon Platinum 8573C host ran the [300-aircraft template](../template/300/python.md) with CPython 3.12.14, a 4-vCPU quota and 16 GiB of memory. These measurements use process CPU time, five repetitions, fixed sequences, no SQL and no optimization search. A rerun using a temporary module import instead of the original in-memory loader matched all six digests.

| Median CPU milliseconds | Cold sample size | Before | With cache | Repeating sample size | Before | With cache |
| --- | ---: | ---: | ---: | ---: | ---: | ---: |
| Transport identifiers | 4,096 | 21.534 | 23.198 | 8,192 | 39.506 | 7.582 |
| UTC minute conversion | 4,096 | 7.231 | 6.634 | 8,192 | 16.360 | 6.705 |
| New York midnight | 2,048 | 5.308 | 6.194 | 4,096 | 10.320 | 2.571 |

Repeated identifiers and dates cost less CPU. A stream of entirely new IDs and dates can cost more. Fleet hit rates remain to be measured. At most 8,192 identities, 8,192 instants, 8,192 minute starts and 4,096 local clocks are retained in separate caches. The local cache keys include the actual zone object. Untyped payloads always use a fresh hash.

Run from a project checkout with the reference commit available.

```bash
PYTHONPATH=. python -B evidence/30/reuse/compare.py
```
