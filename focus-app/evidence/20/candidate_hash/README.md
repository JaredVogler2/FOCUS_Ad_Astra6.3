# Candidate hashing comparison

Run from the application directory on Linux.

```sh
.venv/bin/python -m evidence.20.candidate_hash.trial
.venv/bin/python -m pytest -q tests/unit/test_plan_projection.py
```

Each mode builds the same deterministic synthetic projection in a new process. There are
50 line numbers with distinct assignments, two crew members per assignment and one
disposition per job. Times overlap intentionally. This exercises the digest inputs only.
It provides no scheduling feasibility, production throughput or end-to-end timing evidence.

[The saved run](results.json) measures decision projection and hashing followed by one
candidate payload hash. The reference materializes the decision sections and canonical
JSON bytes. The new path streams canonical JSON groups into SHA-256. Both paths check
both digests for equality. Each child also verifies the constructor and the final
decision digest after measurement. Tests cover actual projected and rehydrated fixture
plans, frozen decision hashes, commitment changes, and rejection of late edits.

| Assignments | Method | Peak RSS (KiB) | Increase since setup (KiB) | Combined wall time (s) |
| ---: | --- | ---: | ---: | ---: |
| 1,000 | Materialized | 33,364 | 8,956 | 0.197 |
| 1,000 | Streamed | 25,452 | 1,024 | 0.134 |
| 20,000 | Materialized | 214,876 | 169,940 | 4.651 |
| 20,000 | Streamed | 49,260 | 4,352 | 2.338 |

RSS is the Linux process high-water mark from `getrusage`. The increase is measured
against that mark after input construction. Wall times are individual observations on a
shared host and will vary. Streaming bounds temporary encoding groups. The source plan,
assignment lookup, sorted commitments and keys used to order mappings still consume
memory proportional to their own sizes.
