# Reading the shared V3 dictionary in Rust

On two synthetic 96 MiB frames, the additional Rust reader reduced median CPU time for unpacking both frames by **20.4%**. Both versions already used the Rust token decoder. The [four alternating pairs](paired.json) measure just the first two frames from the [375,000-job sizing exercise](../snapshot50/README.md). They exclude document traversal, JSON validation, SQL, scheduling and display. These timings cannot establish a fleet deadline.

| Measurement for both frames | Median CPU, ms | Median elapsed, ms |
| --- | ---: | ---: |
| Resolve shared entries only | 671.405 → 88.301 | 674.217 → 89.195 |
| Unpack, including dictionary resolution | 2,314.777 → 1,842.324 | 2,342.463 → 1,881.298 |

Each pair used fresh readers. The revised path used less CPU in four of four pairs for each measurement. Peak RSS was 441,424 KiB for the process, including fixture preparation, on a shared four-vCPU Linux host. The source hashes in the receipt identify the changes above the recorded base commit.

## What changed

The [trial](../../../native/src/window.rs) reads the V3 cross-frame dictionary in a fixed 132 MiB table per stream. It checks the input byte and entry limits before allocating the exact result. An identical 32-byte digest in an occupied slot must use a reference. A different digest with the same 22-bit prefix replaces it. A missing reference, an incorrect marker or a truncated value fails the read.

The [Python writer](../../../focus/data/digest_window.py) generated both samples outside the timed region. Together they contain 388,309 entries, including 4,302 references in the second frame. The isolated test compared the complete dictionaries against the original V2 bytes. Both unpack paths checked compressed bytes, local ordinals and expanded SHA-256 against the same original frames. Every timed trial required the expected invocation counts. The two rows in the table overlap.

Only explicit synthetic measurements with a compatible protocol-3 extension invoke this decoder. An older extension lacking the new class uses the Python reader from the start of the document. A failure cannot switch implementations midstream. Python retains canonical JSON checks, framing and the outer hash checks. Ordinary and live dispatch are unchanged.

## Reproduce

From the application directory, build and install the [offline trial wheel](../../../docs/execution/NATIVE_DECISION.md#reproduction) in an isolated verification environment. Set `FRAMES` to the directory containing `0000.frame` and `0001.frame` from the synthetic [fixture generator](../snapshot50/README.md#reproduce).

```sh
python -m pytest -q tests/native/test_digest_window.py tests/native/test_token_restore.py \
  tests/native/test_initial_encoding.py tests/native/test_benchmark_dispatch.py \
  tests/bench/test_native_sql.py tests/unit/test_shared_digests.py \
  tests/unit/test_dense_snapshot.py tests/unit/test_dense_group_validation.py
(ulimit -v 840000 && nice -n 19 python -B -m evidence.30.window_next.compare "$FRAMES" > /tmp/focus-window.json)
```

The [tests](../../../tests/native/test_digest_window.py) include 500 randomized frames, collisions, prior-frame references, invalid sizes, nonminimal representations, malformed native responses, stale reader state, changed checksums and receipt counters.
