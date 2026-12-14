# Repeated UTC timestamps in verified plan hashes

Independent hashing took **10.4% less median CPU time for executable work and 19.6% less for the forecast** on this five-aircraft synthetic cut. The two encoders returned identical unsigned candidate hashes, full plan hashes and FINAL validation receipts. The [raw samples](paired.json) include substantial host variation.

## Why this matters

The [full-density reference](../dated/50/native.md) recorded 90.629 s for executable assembly, 39.731 s for final validation, 178.778 s for forecast assembly and 81.222 s for its final validation. Those intervals include other work. No full-density hash-only timing was recorded there. Plan records are also streamed in earlier scheduling gates, publication and readback. Each worker must still verify its own inputs.

[The streaming encoder](../../../focus/codec.py) now formats a date or UTC timestamp once per distinct value while it remains in the current stream's table. The table holds at most 4,096 entries, clears on overflow and releases references on completion or generator close. Both keys and results are immutable. Every field and row is still read. The cache holds no crew records, hash results, plans or validation verdicts.

Only exact built-in dates and exact datetimes with the UTC singleton qualify. UTC dates and times retain the canonical ISO representation, including microseconds. A local clock reading repeated during a daylight-saving transition can compare equal across two different instants. Such readings, naive datetimes, other time zones and subclasses go through the existing conversion and rejection path. The [focused tests](../../../tests/unit/test_canonical_times.py) cover these cases, a mutable time zone, eviction, stream isolation and exact framed bytes.

## Measurement

The [driver](compare.py) extracts the original app at `e3553520b9f8233a4eb72787017ef192f6d949c0`, builds one admitted snapshot and solves both purposes once with the original codec. Each of five lines has 96 baseline and 64 rework jobs with one shared production team, CS722 at position 2, assumed rework weights of 1, 1, 4, 4 and all eTRAC dates present. All 800 jobs are open. Both scheduling passes use a fixed decision clock, zero improvement and repair moves, and no optional solver. Only the test lowers the dense plan threshold to exercise framed encoding.

Each encoding variant replaces only the stream used in the [validator's hash reconstruction](../../../focus/validation/plan.py). The driver reruns FINAL outside the timer with each variant and checks the whole receipt against the original. Both purposes checked 800 jobs and 2,764 edges with zero violations and zero required skips. The initial cut had no prior commitments. All 800 forecast jobs were conditional.

Timed samples measure only `_hashes`, including frame compression and both SHA-256 calculations. Each measurement must match the candidate hash and the hash of the original unframed full record. Four original–revised–revised–original blocks give eight samples per version. The conversion counts come from a separate untimed traversal of the complete record in one stream. The validator hashes individual fields in separate streams, so those counts illustrate repetition, not the exact number of calls in a timed sample.

| Plan | Assignments | Duty rows | UTC conversions | Median CPU ms | Median elapsed ms |
| --- | ---: | ---: | ---: | ---: | ---: |
| Executable | 795 | 1,286 | 4,163 → 532 | 63.077 → 56.510 | 63.101 → 56.846 |
| Forecast | 1,167 | 2,043 | 6,421 → 903 | 103.645 → 83.337 | 104.325 → 84.632 |

Two standalone controls streamed 16,384 UTC timestamps with six samples per version. Median CPU time changed from 63.164 to 14.312 ms with 256 distinct minutes and from 56.649 to 42.477 ms with all values distinct. The latter also exercises repeated eviction. A preliminary variant that still called the generic normalizer on misses was slower on unique times. The measured version formats exact UTC values directly.

The shared Linux Xeon Platinum 8573C host ran CPython 3.12.14 with a four-vCPU quota and 16 GiB available. Other work, including database startup, overlapped this study. Peak process RSS was 124,040 KiB under a 768 MiB address-space cap. All observations are retained, including one revised executable hash taking 278.91 ms of CPU. A reserved runner and a full pipeline comparison would be needed to quantify any effect on shift readiness. No SQL connection, live data, Rust dispatch, signing, publication or display was used by this driver.

## Reproduce

Use the locked Python environment from `focus-app` with the base Git revision available locally. Run the driver by path so its archived source tree takes precedence.

```sh
PYTHONHASHSEED=42 .venv/bin/python -B evidence/30/times_next/compare.py > /tmp/focus-times.json
.venv/bin/python -B -m pytest -q tests/unit/test_canonical_times.py tests/unit/test_canonical_chunks.py \
    tests/unit/test_inventory_chunks.py tests/unit/test_domain_codec.py tests/unit/test_domain_plans.py \
    tests/unit/test_plan_projection.py tests/unit/test_candidate_seal.py tests/unit/test_snapshot_streaming.py \
    tests/unit/test_dense_snapshot.py tests/unit/test_shared_digests.py tests/integration/test_plan_wire.py
```

The 292 targeted tests passed, including framed publication, prior commitments, interrupted read-model recovery and preservation of frozen goals.
