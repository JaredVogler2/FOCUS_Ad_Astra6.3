# Dependency tier indexing on 50 synthetic aircraft

The publication step needs to know whether slipping a planned unit by one 420-minute shift would delay a hard successor. A successor that starts 1,440 minutes or more after that unit's planned finish cannot affect its tier under SP-A1. The application now discards those far-future windows before computing their assignment phase digests or allocating window records. It still counts every continuation of a covered phase, even across distant dates, to preserve split-unit identity.

## Result

All four trials returned the **same 23,450 first-day classifications** with identical keys, reasons and rule version. The result includes 7,973 MUST, 7,973 PLAN and 7,504 FILL units. This distribution is an artifact of the chosen graph.

| Index | Wall seconds | CPU seconds | Additional peak RSS, MiB | Child peak RSS, MiB |
| --- | ---: | ---: | ---: | ---: |
| All assignment windows, first | 20.68 | 15.62 | 245.4 | 657.3 |
| Bounded windows, first | 5.00 | 4.50 | 126.2 | 538.1 |
| Bounded windows, second | 7.76 | 6.97 | 126.3 | 538.2 |
| All assignment windows, second | 25.84 | 16.41 | 245.3 | 657.2 |

The bounded index used about 119 MiB less peak resident memory above the shared input in each comparison. It still scans the whole graph and retains an index of the phase records and outgoing release edges.

## Reproduce on Linux

Run from the application root using the project environment.

```sh
PYTHONHASHSEED=0 .venv/bin/python -m evidence.19.tiers.index
```

[The trial](index.py) constructs 375,000 placements over 16 calendar days with 4,500 baseline tasks and 3,000 rework tasks per line. Each task contributes a work phase and a release phase. Baseline task names recur across lines. Rework names include their line. All 1,831,208 hard edges stay within a line. Each line uses one of three fixed sets of predecessor offsets to put successors inside, near or beyond the one-day lookahead. Each work phase lasts 20 minutes.

The parent builds inputs once. Fresh child processes inherit the same inputs and run one index each, in the order shown above. Each child captures its Linux process high-water mark immediately before and after classification. The difference approximates additional peak RSS. It is sensitive to memory reuse, shared pages and operating system accounting. [The recorded output](index.json) includes both measurements in KiB, CPU and wall time in microseconds and a SHA-256 digest of all sorted tier results. The script fails on any digest disagreement.

## Limits

This is an isolated indexing experiment with preassigned times, lightweight input records and fixed finish-to-start dependencies. Both indexes use the application classifier. Their agreement checks that filtering retained the same results for these inputs. It provides no independent validation of planning feasibility or tier logic. The clock excludes input construction, process launch and result hashing. Other workloads were active during the measurements. Two samples per index cannot establish latency guarantees.

No scheduling, database query, crew or resource allocation, shift calendar validation, acceptance or display occurs in this experiment. The timings provide no end-to-end or production verification. See `tests/integration/test_publication_goals.py` for direct tests of slip thresholds, all four dependency types, splits across dates, defended work and unavailable graph facts.
