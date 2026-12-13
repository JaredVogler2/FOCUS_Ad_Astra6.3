# Dated source admission

[Six paired measurements](results.json) on one synthetic line show **6.3% lower
median CPU** for full admission. The faster path won four of six full admission
pairs and all six comparisons of the two changed operations combined. Other
processes shared the host. This measurement excludes capture, journal
readback, snapshot encoding, storage, scheduling and publication. It does
not establish 50-aircraft or SQL performance.

| Interval | Before, median CPU | After, median CPU | Faster pairs |
| --- | ---: | ---: | ---: |
| Propagate constraints | 193.707 ms | 53.743 ms | 6/6 |
| Emit per-job gaps | 172.433 ms | 128.988 ms | 5/6 |
| Both combined per sample | 374.026 ms | 182.731 ms | 6/6 |
| Full admission including both | 2,822.362 ms | 2,644.388 ms | 4/6 |

Median elapsed time for full admission changed from 2,826.212 ms to
2,655.346 ms. Peak RSS including setup and verification was 427,848 KiB.
The process address-space limit was 716 MiB.

For a network without partner links, propagation first proves every open
predecessor occurs earlier in the supplied order and each open job occurs
once. Each job can then inherit its parents' final flags in one pass. No
reverse index or queue is needed in that case. Unordered inputs, cycles
and partner links retain the sparse worklist. The same inheritance logic
orders reasons on both paths. ASCII text has one UTF-16 unit per character,
so validation checks its length directly. Non-ASCII fields retain their
code-page or strict UTF-16 checks.

The input has 4,688 released jobs, 10,248 phases, 22,004 edges and 30,733
readiness gaps. It has no cycles or partner links. Every measured sample
reconciles all jobs and checks a digest of dispositions, reasons and
ordered gaps. Both warmups additionally build the full 6,153,487-byte
dense snapshot and match its SHA-256. Tests compare ordered evidence
against independent repeated passes, exercise backwards links, cycles,
anchors, partners and multiple parents, and check text rejection boundaries.

## Reproduce

From `focus-app` with the verification environment and Git history available,
run the following commands. The comparison extracts the archived control at
`84a5d02d5dd55c746c53d215289e108e6f050456`, loads the two trial functions from
the checkout and reuses the same verified input rows. Each pass creates
a fresh admission context, resets bounded caches and runs all built-in checks.
The timer covers `_admit_readback`. The six measured pairs alternate execution
order after one warmup pair. All 65 focused checks passed on fixture storage.

```sh
PYTHONHASHSEED=42 .venv/bin/python evidence/30/admission_next/compare.py
.venv/bin/python -m pytest -q tests/unit/test_{readiness,line_precedence,propagation,fixture_gap_wire,forward_admission,graph_topology}.py tests/sql/test_repository_contract.py
```
