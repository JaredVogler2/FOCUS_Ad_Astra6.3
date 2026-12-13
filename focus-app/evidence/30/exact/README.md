# Exact Python scheduling shortcuts

**Synthetic result for one aircraft and 1,800 jobs.** The executable decision digest, validator counts and decoder fingerprint matched. The revised neutral decoder made 403,011 fewer function calls (14.4%). With three repetitions on a shared host, elapsed time varied enough that the call counts are the stronger evidence.

| Measurement | [Before](before.json) | [After](after.json) |
| --- | ---: | ---: |
| Median CPU seconds per decode | 1.3782 | 1.3507 |
| Median wall seconds per decode | 1.5340 | 1.3671 |
| Wall seconds, minimum to maximum | 1.261–1.737 | 1.076–1.474 |
| Profiled calls including built-ins | 2,800,640 | 2,397,629 |
| Calendar advances | 7,959 | 5,979 |
| Certificate interval computations | 5,574 | 3,712 |
| Duty ledger probes including commit rechecks | 10,510 | 9,428 |
| Crew attempts | 2,780 | 2,780 |
| Process peak RSS, KiB | 202,868 | 202,488 |

## What changed

- The [calendar search](../../../focus/engine/max/optimizer/slots.py) asks for the allowed overtime in a single traversal. The shift first consumes all available regular time. Only work that cannot fit in regular time can use overtime.
- The [engine context](../../../focus/engine/model.py) shares the eligibility service’s maximal certificate intervals with slot search. The entire booking must fit in one valid interval. Adjacent or overlapping credentials never get stitched together. Each admitted cut has its own bounded cache. Neither duty nor crew rank enters it.
- The [crew selector](../../../focus/engine/crew_selection.py) reuses a successful single-person booking probe for the same single-seat request. It still checks the activation cap, probes multi-seat crews together and derives the booking again at commit. No probe survives the selection call.

The [randomized tests](../../../tests/unit/test_exact_shortcuts.py) compare against two-pass calendar fitting across DST and breaks, direct qualification decisions, linear physical overlap checks, exhaustive crew combinations and every regular start minute. They check the last failure reason, changing activation headroom, overlapping carry-in and the rejection of a stale probe. The broader targeted suite below passed 105 tests.

## What ran

[The script](compare.py) extracts commit `24278e49767f00695f75a0ddf0f3335b1253c18f` to a temporary directory for each case. Only the three files linked above differ. The revised files come from commit `59d0a9587201f4c22031ee17c4a0efd5423d2157` and must match the recorded source hashes. Both JSON records include their SHA-256 digests, the Git base, snapshot ID, policy SHA, workload seed and environment. The host ran CPython 3.12.14 on Linux x86-64 with a Xeon Platinum 8573C, five visible logical CPUs, a four-CPU quota and 16 GiB memory limit.

The fixture has 1,080 baseline and 720 open rework jobs, an interwoven network and four positions with four workdays each. Each case admits and verifies the fixture once. Three unprofiled decodes each use a fresh context. The timed interval includes only `Decoder.run`. A fourth fresh decode supplies cProfile counts and overlapping cumulative durations. Peak RSS covers the entire child process, including setup and the separate executable solve.

All eight decodes produced 3,608 phase placements including release nodes and zero deferrals. SHA-256 over placements, deferrals, satisfied phases, milestones, waits, physical duties and commitment results was `d69080cdba14e83502a7729036a361bb2de67309c1a2c1bace70c596e5664b2d`.

Both separate executable solves used zero neighborhood moves and zero repairs with the optional solver disabled. The independent final validator accepted all 1,800 dispositions, 2,269 assignment segments and 3,184 duties with zero violations and zero required skips. V1–V9 all had cases. There were no prior commitments. The executable decision digest was `79b41d28685d9d3cfd9738cf7ea5e80b9c8f56515f9b7c89958138706cf7997d`.

These hashes identify the simulated decisions. They are not publication signatures. This experiment does not measure the 50-aircraft fleet, full task volumes, forecast, publication, display or live systems.

## Reproduce

Run from `focus-app` on Linux with Python 3.12, the verification dependencies and the base Git commit available. Check the recorded comparison first, then create new records in a temporary directory.

```bash
source .venv/bin/activate
(cd evidence/30/exact && python -B compare.py compare)
script="$PWD/evidence/30/exact/compare.py"
output="$(mktemp -d)"
python -B "$script" before > "$output/before.json"
python -B "$script" after > "$output/after.json"
(cd "$output" && python -B "$script" compare)
python -m pytest -q tests/unit/test_exact_shortcuts.py tests/unit/test_crew_selection.py \
  tests/unit/test_ledger_properties.py tests/unit/test_qualification_window.py \
  tests/unit/test_slot_reuse.py tests/unit/test_decoder.py tests/unit/test_engine_context.py \
  tests/integration/test_named_crew.py
```
