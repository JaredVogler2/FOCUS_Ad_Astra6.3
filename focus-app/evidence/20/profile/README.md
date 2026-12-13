# Where two Stage 20 steps spend CPU

**Prioritize snapshot size and repeated reads.** At 2,400 synthetic jobs, reading the stored snapshot and rebuilding it from sealed source data accounted for 39.1% of executable scheduling samples. The decoder accounted for 21.8%. The [existing size analysis](../../18/volume/Storage.md) already shows that even a lower bound for the full 375,000-job V1 payload exceeds the 512 MiB raw limit.

## What ran

The [sampler](sample.py) uses one fresh process and a temporary file-backed journal per workload. Each cut has one aircraft, 60% baseline jobs and 40% open rework, an interwoven dependency network, and four positions of four working days each. It uses the [position fixture](../../../focus/simulation/position_trial.py) and Stage 20 trial clock at the October 26, 2026 09:40 UTC cut. The pipeline runs `acquire_admit` and `schedule_executable` with zero improvement moves and the optional solver disabled. It rereads the persisted request for the second step.

All jobs were scheduled in each run. Each candidate passed with zero violations and zero required skips. [Aggregate measurements](results.json) omit raw captures, identities, stack traces and plan contents.

| Jobs | Acquisition CPU / wall seconds | Scheduling CPU / wall seconds | Peak KiB | Assignment segments | Snapshot read + rebuild | Decoder |
|---|---:|---:|---:|---:|---:|---:|
| 300 | 4.50 / 5.10 | 3.54 / 3.62 | 134,024 | 378 | 41.6% | 10.6% |
| 1,200 | 8.69 / 9.42 | 13.43 / 13.96 | 226,352 | 1,518 | 37.8% | 17.2% |
| 2,400 | 19.69 / 20.50 | 25.28 / 25.56 | 363,792 | 2,995 | 39.1% | 21.8% |

The last two columns divide inclusive sample counts by all scheduling samples. A stack counts once per matching category. Categories overlap. At 2,400 jobs, 4,204 acquisition samples and 5,187 scheduling samples were recorded.

* Canonical JSON encoding and strict decoding accounted for 57.7% of acquisition samples and 54.0% of scheduling samples. Fixture storage appeared in 16.7% and 15.1% respectively. SQL Server has different storage overhead.
* Projection manifest generation appeared in 19.8% of acquisition samples. Candidate projection appeared in 17.7% of scheduling samples.
* Each commit in the [duty ledger](../../../focus/engine/ledger.py) retains the proposed shift rows in its booking. In a separate stress check, 400 consecutive one-minute bookings for one person on one shift held 80,200 row references across 657,600 bytes of tuple containers. This grows as `n(n+1)/2`. In the separate 1,200-job pipeline probe, the neutral and economic passes held only 122,560 and 122,544 tuple bytes, with at most 11 rows per tuple. These counts exclude the underlying duty objects. Keep the historical booking values intact for now.

## What to test next

1. Compare reconstructed canonical bytes with the stored snapshot in bounded blocks. [The worker](../../../focus/engine/schedule_cli.py) and [publication preparation](../../../focus/validation/stored.py) each load and independently rebuild the cut. Preserve that independence and check scope, census counts, policy, source and projection seals, CRC, exact length and hashes. Exercise malformed headers, altered rows, truncation and trailing bytes. Release verified buffers promptly.
2. Extend the [typed packing experiment](../packing/README.md) to emit admitted sections by aircraft, with shared resources bound once by an ordered manifest. Stream projection rows in exact SQL key order with duplicate and type checks. Preserve V1 replay, independent readback, atomic promotion and a single global resource ledger.
3. Repeat across mixed-model aircraft with shared resource contention, prior commitments, failures and real publication checks. Measure the full cut through authorized display.

## Limits and reproduction

These are single observations on shared Linux with CPython 3.12.14. Each child adds 10 to its nice value and limits virtual address space to 990,000,000 bytes. Peak resident memory is cumulative for that child, including setup. The timed intervals cover each role invocation with instrumentation. They exclude process startup, fixture creation, request setup, inter-step work and cleanup. Each SIGPROF timer requests a 2 ms interval. Python can coalesce or delay signals, including time in native calls. CPU seconds come from the process clock and wall seconds from the monotonic clock. Use sample proportions for prioritization only.

The largest cut stays below the 4,000-job [encoder switch](../../../focus/data/snapshot_builder.py). These runs exclude SQL, cross-aircraft competition, shift-to-shift repair, forecast, publication, display and scoring. The 15-minute whole-fleet objective remains open.

From `focus-app` on Linux with the project's verification environment installed, run the following. The output preserves the same schema as the archived measurements. CPU times and sample counts vary by host.

```bash
PYTHONHASHSEED=0 OPENBLAS_NUM_THREADS=1 .venv/bin/python -B -m evidence.20.profile.sample > /tmp/focus-profile.json
```

For a shorter run, append `--case 300`, `--case 1200`, `--case 2400` or `--case ledger` before the output redirection. The ledger probe wraps the decoder only to inspect retained tuples after each pass. The sampler never modifies the application or an existing journal.

The [second run](repeat.json) matched every assignment count, disposition, validation outcome and retained duty tuple count. For 2,400 jobs it used 15.46 seconds for acquisition and 27.97 for scheduling. Snapshot reading and reconstruction accounted for 31.0% of scheduling samples, and the decoder accounted for 22.0%. Peak resident memory reached 364,460 KiB. Both samples predate the subsequent optimization experiments.
