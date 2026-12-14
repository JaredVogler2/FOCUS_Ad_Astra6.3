# Validation cost of captured evidence

In [six alternating pairs](results.json) on one synthetic CS722 aircraft, constructing 32,927 source references took **45.2% less median CPU**. The trial was faster in all six reference comparisons. Across the entire admission the median fell 2.4% with just three CPU wins, so the evidence for a general admission speedup is inconclusive.

| Operation | Prior median CPU ms | Revised median CPU ms | Prior median elapsed ms | Revised median elapsed ms | CPU wins |
| --- | ---: | ---: | ---: | ---: | ---: |
| Reconstruct source references | 248.885 | 136.400 | 257.007 | 136.592 | 6 / 6 |
| Full admission including references | 2,679.942 | 2,615.697 | 2,711.363 | 2,648.724 | 3 / 6 |

All 14 admissions, including the warmups, reconciled 4,575 jobs and matched 9,999 phases, 21,564 edges, 30,167 readiness gaps, ordered reasons and all 6,009,471 snapshot bytes. Peak RSS was 437,192 KiB including fixture generation, retention of replay inputs and parity checks. The shared host varied in load. The timed admission starts with the journal already in memory and ends before building the snapshot. These measurements do not establish 50-aircraft timing, SQL performance, scheduling or publication latency.

## Scope and correctness

The driver uses the same verified synthetic source journal for every admission. It generates one aircraft with 4,500 possible baseline jobs and 3,000 potential rework jobs, a 30-day visibility lead, complete simulated eTRAC dates and a 1:1:4:4 rework mix across positions. Only released jobs appear. The driver sets position 2 to CS722 and enables dense shared digests for the snapshot check. Admission uses a fresh context and resets the bounded caches before each run.

The optimization checks the nine fixed field types directly when constructing an exact `EvidenceRef` with a missing or already-UTC clock. Each record still validates dataset ID, run ID, three hashes and nonnegative ordinal. Any type mismatch, non-UTC clock or subclass uses full schema validation and clock conversion in the original order. No row data is cached. Independent tests compare bytes and exception precedence against full record validation, including ambiguous local times, driver subclasses, booleans, nonfinite numbers, wrong ID namespaces and simultaneous errors.

One instrumented warmup per variant recorded identical sequences of 32,927 input references including 32,585 UTC clocks. Generic `_convert` calls across admission fell from 79,818 to 1,400. The separate reference benchmark then constructed the same 32,927 records from these captured inputs in each sample. This cost is already included in the admission measurement.

## Reproduce

From `focus-app` with the verification environment, Linux and Git history available, run the following commands. The [driver](compare.py) extracts revision `34efed7033dbee6df33b3079f5eaf31493593de2` locally and replaces only `EvidenceRef.__post_init__` for the trial. It pins one logical CPU and limits address space to 900 MiB.

```bash
PYTHONHASHSEED=42 nice -n 10 python -B evidence/30/admit_next/compare.py > /tmp/admit.json
python -B -m pytest -q tests/unit/test_{admission_evidence,admission_readback,admission_reuse}.py \
  tests/unit/test_{domain_codec,domain_runs,domain_purity,durations,graph_rules,graph_topology}.py \
  tests/unit/test_{qualifications,sourcetime,phase_invariants,phase_model,phase_codec}.py \
  tests/integration/test_quality_admission.py evidence/30/admit_next/test_receipt.py
```

All 297 selected checks passed, including the independent receipt check.
