# Fixture snapshot gzip comparison

This synthetic storage probe measures the extra Python memory used to commit and read a single 8,388,623-byte snapshot. The [script](compare.py) generated one canonical JSON document containing Base64 of 6 MiB of pseudorandom bytes with seed 2601027. It checked exact byte equality after every read. The source and all eight readbacks had SHA-256 `fdc300b556d8ab7331724fb3d3203b8d48128aa8eac37a22ff4ef95abe017030`.

Four alternating pairs used fresh temporary stores. Both paths used the same code and input. A threshold one byte above the input size selected the prior inline Base64 transport. The default 8 MiB threshold selected a separate gzip file. The probe mirrors the fixture writer's branch after admission, commits through `FixtureStore.transaction`, then reads with `Plans.read_snapshot`. Snapshot generation, admission, projections and scheduling are outside this measurement.

| Median over four trials | Inline gzip in JSON | Separate gzip file |
|---|---:|---:|
| Peak additional Python allocations during write | 28,137,477 B | 3,751,656 B |
| Peak additional Python allocations during read | 37,572,531 B | 11,187,321 B |
| Write elapsed | 467.9 ms | 447.0 ms |
| Read elapsed | 186.6 ms | 71.3 ms |
| Revision JSON | 8,656,146 B | 435 B |
| Separate gzip file | 0 B | 6,491,943 B |

The table omits the shared HEAD and display files. Python's `tracemalloc` starts separately for each operation after the input is ready. These peaks exclude the existing input, native memory outside the tracer, filesystem caches and the rest of the application. The read peak includes the complete returned wire bytes. Tracing adds overhead to timings. Files are read immediately after writing, with warm filesystem caches. This experiment cannot establish a cold fleet runtime, overall peak RSS or an increase to the 512 MiB wire limit.

## Reproduce

Run from `focus-app` in the verification environment. The script writes measurements to standard output and uses isolated temporary directories for its input and output files.

```bash
PYTHONHASHSEED=0 .venv/bin/python -B -m evidence.30.gzip.compare > /tmp/focus-gzip.json
.venv/bin/python -m pytest -q tests/unit/test_fixture_gzip.py
```

[Individual measurements](results.json) include CPU time, elapsed time, Python peaks, the base Git revision, pending changes and SHA-256 hashes of measured files. The shared Linux host ran CPython 3.12.14 and zlib 1.3.2 on a Xeon Platinum 8573C with a four-CPU quota and 16 GiB memory limit. Allocation counts and timings vary by environment. The [fixture tests](../../../tests/unit/test_fixture_gzip.py) exercise V1, V2 and V3 admission and replay, scoped access, interrupted writes, concurrent inserts and damaged files.
