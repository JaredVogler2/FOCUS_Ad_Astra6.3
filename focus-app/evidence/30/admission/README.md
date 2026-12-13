# Dense admission on one synthetic aircraft

Three unprofiled admissions per version produced these results. Each version also ran once under cProfile for call counts. The versions ran sequentially in fresh Python processes on a shared host. Individual sample ranges overlap. This measures admission on a synthetic input and cannot establish the 50-aircraft runtime, a production result or a reliable speedup for other workloads.

| Measure | Baseline aa2143e | Revised |
|---|---:|---:|
| Median admission CPU, seconds | 5.205 | 4.780 |
| Admission CPU range, seconds | 5.014–6.204 | 4.446–6.433 |
| Median admission wall time, seconds | 5.227 | 4.792 |
| Peak process RSS including fixture setup, comparison and profiler, MiB | 454.0 | 455.5 |
| Source-clock visits | 104,594 | 104,594 |
| Timestamp parses | 112,376 | 7,889 |
| Calls to resolve_local | 105,835 | 1,352 |
| TimezonePolicy.from_settings calls | 11,894 | 270 |
| EvidenceRef checks | 52,472 | 52,472 |
| Record checks | 149,768 | 149,768 |

The fixture has 4,500 baseline jobs and 3,000 rework jobs, with 30% of rework open. Both versions reconciled 5,400 admitted jobs and 2,100 verified completions. Both produced 13,827 phases, 23,846 edges and 7,500 inspection triggers. The dense snapshot matched by length (7,467,435 bytes) and SHA-256. A separate digest covers the final disposition book, individual reasons and all sequenced gaps. Both versions preserve conditional parts, the model-rate estimate, missing attendance and predecessor effects. See [results.json](results.json) for all samples, hashes, method counts and gap counts.

## Changes and boundaries

* Bounded reuse of up to 4,096 parsed immutable source timestamps keys on exact text, UTC column semantics and the effective timezone object. Driver timestamps still parse individually. Each daylight-saving adjustment counts on every source-clock visit, including cache hits. The benchmark has no adjustments. The focused tests exercise gaps, folds, explicit offsets and independent counters.
* Qualification evidence resolves the effective zone once per retained capture per build. Every retained source ordinal still creates and validates its own evidence record.
* Dependency propagation reads the three current scheduling flags together. It still visits predecessor and partner links at the same fixed point and sorts multiple active predecessors by their labels.

The harness archives the baseline and overlays only the four hash-checked source files for the revised case. It captures the seeded fixture once per process through the existing test helper, then times the built-in admission pass on a fresh outer mapping of those captured rows. It resets the relevant bounded caches before each sample and enables dense encoding and shared digests for the snapshot comparison, even at one aircraft. It verifies the disposition evidence and counts on every visit, and the snapshot digest on the first and profiled visits. Capture, snapshot encoding, comparisons and profiling are outside the reported admission timings. Acquiring a complete journal, scheduling, independent plan validation, publication and display require separate measurements.

## Reproduce

Run from `focus-app` with the project virtual environment. Each measurement process has a virtual address space limit of 850,000 KiB. Use `--revision <commit>` after `run` to select the commit containing the four revised files if the checkout has moved.

```sh
.venv/bin/python -B evidence/30/admission/compare.py compare
.venv/bin/python -B evidence/30/admission/compare.py run > /tmp/admission-results.json
.venv/bin/python -m pytest -q tests/unit/test_admission_reuse.py tests/unit/test_{admission_readback,readiness,sourcetime,qualifications,graph_rules,graph_topology,propagation,freshness}.py tests/integration/test_quality_admission.py
```

The targeted suite passed 158 tests.
