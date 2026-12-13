# Reusing certification checks across jobs

The scheduler used to check the same person's qualifications again for every job with different evidence references, even when the approved certification groups and shift window matched. It also repeated full-window and booking checks when a person qualified for no part of a shift.

`EngineContext.qualifies_within` now stores a Boolean for a named person, role, crew count, census state, ordered AND/OR groups and physical window. The table belongs to a single admitted cut and purpose. It clears at 32,768 entries. A cached positive requires proof for the entire window. A cached negative requires both a failed full-window check and **no qualifying subinterval**. Partial validity, unknown requirements and bookings extending outside the window still use the exact booking check. Breaks inside a booking stay inside the qualification interval.

This table holds no evidence, roster decisions, crew selections or bookings. Assignment projection still requests the exact holding IDs and hashes for each person's booking on the original job bundle. The independent validator still checks qualifications and availability separately.

## Measurement

The [paired run](results.json) compares two new executable contexts over the same verified synthetic snapshot. It uses one interwoven aircraft with 4,500 baseline and 3,000 rework jobs. Stage 17 slot reuse is enabled for both. The harness keeps the old Boolean filter as its control. Each case runs neutral and economic redispatch, PATH checks, candidate assembly and independent FINAL validation. After timing the solve it checks another FINAL receipt against fresh indexes.

Both cases scheduled 2,146 jobs and deferred 5,354. They produced 2,687 assignment segments, 4,017 duties, 84 people and identical candidate IDs, receipt IDs and decision hashes. Both attempted 13,123 bookings on the neutral pass and 7,064 on the economic pass. FINAL covered 15 required groups, with zero violations and zero required skips. The commitment group was vacuous because this cut had no prior plan. Delivery date and cost were unknown.

| Probe | Original | Reused |
|---|---:|---:|
| Neutral proof entries | 31,676 | 6,084 |
| Neutral table and keys in bytes | 4,378,040 | 879,056 |
| Economic proof entries | 23,250 | 6,228 |
| Economic table and keys in bytes | 3,771,368 | 892,880 |
| Cumulative decision-cache misses at the end of the second decode | 124,483 | 13,376 |

The [reverse-order repeat](repeat.json) reproduced every identity, decision and cache count. The first run shared its pinned core with the regression suite during the filtered solve. The suite finished before the reference solve. In the repeat the harness ran without those tests. Both measurements are included because contention had a larger effect than the filter.

| Run order | Decode CPU seconds | Solve CPU seconds | Solve wall seconds |
|---|---:|---:|---:|
| First, filtered | 21.597 | 39.623 | 76.702 |
| First, reference | 18.826 | 35.742 | 37.300 |
| Repeat, reference | 15.730 | 27.430 | 28.100 |
| Repeat, filtered | 13.061 | 25.479 | 25.816 |

The repeat used 17% less decoder CPU and 7% less solve CPU with the filter. The repeatable evidence is the smaller table, fewer decision-cache misses and unchanged schedule. The two trials do not establish a general speedup. Process peak RSS was 458,772 KiB in the first run and 458,896 KiB in the repeat.

An external process clock measures CPU, a monotonic clock measures elapsed time and an injected constant optimizer clock gives both candidates identical timing fields. This is a comparison of decisions with fixed search work. Optional moves, resource-boost repairs and the solver are disabled. Setting the move limit alone leaves the independent repair limit enabled. This harness cannot measure deadline handling or establish fleet readiness.

The table sizes include the CPython container and its key tuples via `sys.getsizeof`. Shared references to existing immutable objects are excluded. Decision-cache misses accumulate through each pass, including validation and projection work between passes. Process peak RSS is cumulative and includes snapshot replay. The worker uses one CPU at nice +15 and limits virtual address space to 990,000,000 bytes. Host load and CPU contention affect elapsed times.

## Reproduction

From the application directory on Linux, with the project's Python environment installed and assertions enabled, use the existing replay experiment to prepare a fresh private fixture.

```sh
export PYTHONHASHSEED=0 OPENBLAS_NUM_THREADS=1
work=$(mktemp -d)
.venv/bin/python -B -m evidence.20.replay_optimization.measure "$work" > "$work/receipt.json"
.venv/bin/python -B -m evidence.20.hotpath.trial "$work" filtered reference > "$work/paired.json"
.venv/bin/python -B -m evidence.20.hotpath.trial "$work" reference filtered > "$work/repeat.json"
.venv/bin/python -B -m pytest -q tests/unit/test_qualification_window.py tests/unit/test_crew_selection.py tests/unit/test_eligibility.py tests/unit/test_engine_context.py tests/unit/test_slot_reuse.py tests/unit/test_decoder.py tests/integration/test_named_crew.py
```

The comparison also accepts a preexisting synthetic journal in the original `run.json` and `data/` format. A new capture can change the source-manifest hash. Within each pair the harness requires identical retained candidates, final candidate and receipt IDs, decisions, placements, deferrals, attempts and validation coverage. Source capture and replay are outside the timed solve. The experiment excludes live data, cross-aircraft contention, publication, display and the wider pipeline.
