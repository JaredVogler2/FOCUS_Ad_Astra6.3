# Estimating the remaining work after a missed start

A missing finish can have two very different causes. An undated part shortage leaves the affected work and aircraft finish unknown. A missed commitment can leave the next feasible slot open for investigation. This [experiment](compare.py) tested the second case using the [six synthetic CS722 shifts](../horizon/SHIFTS.md), with 50 aircraft and only 16 baseline plus 10 potential rework jobs per aircraft. The normal simulation still issued one set of plans per cut.

| October shift | Original priced aircraft | With additional estimates | Deferred jobs given dates | Jobs still blocked |
| --- | ---: | ---: | ---: | ---: |
| 26 S1 | 50 | 50 | 0 | 0 |
| 26 S2 | 31 | 49 | 257 | 13 |
| 26 S3 | 50 | 50 | 0 | 0 |
| 27 S1 | 32 | 49 | 201 | 5 |
| 27 S2 | 46 | 49 | 39 | 5 |
| 27 S3 | 35 | 49 | 174 | 5 |

**48 of 50 aircraft have a finish at every cut in this experiment**, up from 28 in the original study. The proposed additional estimates cover 671 deferred job occurrences across four cuts, adding 792 work segments, 111 in-process QA segments, 119 final QA segments and 451 travel duties. One job can appear at several cuts. At each incomplete cut one aircraft still had an undated shortage, line 1205 on October 26 and 1247 on October 27. Each such fleet cost remains unknown. The [receipt](comparison.json) retains each line's estimated finish in synthetic line order 1201–1250, in UTC epoch minutes or null. Known subtotals use exact cents from each operator and model's rate and each minute past the two full local calendar days following CS744 unload.

## How the experiment protects existing work

After an original forecast was recorded, two read-only trials used its exact snapshot, including the current source cutoff, and read the same newly accepted synthetic forecast as incumbent. Both used repair mode, zero local moves and zero additional optimizer repairs. All eight trials passed independent FINAL validation with all 15 required groups checked, zero violations and zero required skips.

* Ordinary repair changed two assignments and lost two original work duties and three transfers on October 27 S1. On S2 it retained all assignments but changed one transfer. Those results failed the stricter preservation check.
* [Pinned repair](retain.py) replayed existing phases in their original placement order before seeking additional work. The normal booking checks ran first. A proposed addition that displaced an existing duty, including travel or inspection wait, was rejected. Across the four incomplete cuts, the driver checked all 2,834 original assignment segments, 3,407 original duties and 2,319 known releases. It required each assignment and duty with its original multiplicity, each release at the same minute, and each known aircraft finish unchanged. Only jobs deferred by `FLOOR_AFTER_COMMITTED_START` or directly or indirectly waiting on that reason could gain conditional dates. The original unsafe commitments stayed recorded.

Two fresh runs reproduced the entire comparison receipt byte for byte. This is an offline comparison only. The driver checks both fixture heads, publication revision and SQLite write count across the experiment. It reproduces the original [audit](../horizon/shifts.json) byte for byte, including all twelve decision digests and frozen goal bindings. Neither research result enters dispatch, grading, the next shift or a published plan. These extra calls are unsuitable for a production timing claim. A single-pass implementation and a full-density trial would still be needed.

## Reproduce

From `focus-app` in the project Python environment, use a separate process for the instrumentation. The temporary SQLite study and synthetic publication store are discarded on exit.

```sh
python -m pytest -q evidence/30/tail_next
work=$(mktemp -d)
python -m evidence.30.tail_next.compare > "$work/comparison.json"
cmp "$work/comparison.json" evidence/30/tail_next/comparison.json
```
