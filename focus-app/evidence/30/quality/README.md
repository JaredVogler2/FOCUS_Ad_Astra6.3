# Quality admission for one synthetic aircraft

**All quality facts matched.** The test used 4,500 baseline jobs and 3,000 aircraft-specific rework jobs on line 1201, including 2,100 completed rework anchors. All 7,500 jobs had inspection triggers. The result included 13,827 phases, 23,846 phase edges, and no new quality gaps. The same pre-existing and propagated restrictions persisted, including 14,663 predecessor conditional and 14,663 predecessor non-executable gaps.

The [comparison](compare.py) checks two SHA-256 digests over the ordered phases, materialized edges, inspections, phase index, role demands and quality gaps in one digest, and final job dispositions and reasons in the other. It requires exact agreement on the full admission gap summary and successful reconciliation. Repeated visits also compare the complete step result and book contents. The checked quality digest is `28573f1740c573a01379ba42d736da0d7e4999a3ae1eb2cffedf0ca5fb974fc3`.

This is a synthetic admission diagnostic. It covers a single aircraft, with no solver, publication or display timing. It cannot establish a fleet SLA or production behavior.

## Controlled source comparison

The [recorded pair](pair.json) identifies the Git base, each source hash, fixture, host, call counts, process peak RSS and all time samples. The baseline is `4f7a718f3aceffd69ed0b3bd21a4db26912dfb86`. Only [codec.py](../../../focus/codec.py) and [ids.py](../../../focus/ids.py) change between the two processes in the temporary checkout. The script checks the revised hashes before running.

- Native record validation recognizes exact frozen dataclass types and exact homogeneous tuple members already in normalized form. Mismatches still use the full conversion path. Wire decoding stays unchanged.
- The edge constructor still validates the complete identity against its current fields. Repeated digest calculations may use an eight-entry cache keyed by all five strictly typed fields. Mutable values, bool lags, oversized payloads and custom digest functions use the generic path.
- The [regression tests](../../../tests/unit/test_quality_exact.py) compare canonical bytes to uncached conversion and exercise malformed nested tuples, naive timestamps, mutable records, altered edge fields and alternate hashes.

Each process uses owner mode seed 2601027, a 120-day horizon, four working days per position and a cut at 2026-10-26 09:40 UTC. Each visit to `QualityStep.apply` gets a fresh pre-quality disposition book. Both ID caches are cleared where present. Three visits per process record process CPU and elapsed seconds, followed by one separate cProfile visit. Process peak RSS includes fixture preparation, retained reference results, profiling and reconciliation. The shared Linux host used CPython 3.12.14, Xeon Platinum 8573C, five logical CPUs, a four-CPU quota and a 16 GiB memory limit.

| Measured quantity | Baseline | Revised |
| --- | ---: | ---: |
| Profiled calls including built-ins | 7,616,045 | 4,902,451 |
| Record constructor validations | 56,168 | 56,168 |
| Recursive conversion calls | 146,330 | 23,400 |
| Content hash calls | 69,023 | 45,177 |
| Median CPU seconds | 2.111 | 1.377 |
| Median elapsed seconds | 2.115 | 1.411 |
| Peak RSS in KiB | 158,456 | 153,972 |

The 35.6% decrease in profiled calls occurred with the same number of record validations. Each of the 23,846 edges saved one repeated content hash.

## Timing uncertainty

An earlier exploratory comparison interleaved both implementations on the same in-memory input with fresh books and cleared ID caches. The sequence was baseline, revised, revised, baseline, baseline, revised. Concurrent jobs affected CPU time as well as elapsed time.

| Exploratory sequence | Process CPU seconds | Elapsed seconds |
| --- | --- | --- |
| Baseline | 2.518, 5.088, 2.925 | 3.130, 5.586, 3.204 |
| Revised | 2.743, 2.672, 3.940 | 3.812, 3.268, 4.835 |

Both returned the same step result and book. The revised median CPU time decreased slightly while the median elapsed time increased. These measurements do not establish a stable speedup.

## Reproduce

From `focus-app` on Linux, use Python 3.12, the verification dependencies and a repository containing the base commit. If the two revised files change later, pass `--revision` with the Git commit that introduced this comparison.

```bash
source .venv/bin/activate
python -B evidence/30/quality/compare.py compare
python -B evidence/30/quality/compare.py run > /tmp/quality-pair-replay.json
python -m pytest -q tests/unit/test_quality_exact.py tests/unit/test_identity_time_memo.py \
  tests/unit/test_domain*.py tests/unit/test_phase*.py tests/unit/test_graph_rules.py \
  tests/unit/test_graph_topology.py tests/integration/test_quality_admission.py
```

The targeted suite passed 286 tests.
