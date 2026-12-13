# Exact V1 snapshot replay

A single synthetic aircraft with 4,500 baseline jobs and 3,000 open rework jobs produced a 114,237,609-byte snapshot. Six fresh Python processes independently recovered the same snapshot ID, source manifest SHA and census counts. [The measurements](results.json) show one run per path and variant on a shared Linux host.

| Operation | Original wall time | Replay wall time | Original peak RSS | Replay peak RSS |
|---|---:|---:|---:|---:|
| Load by authorized snapshot ID for validation and publication preparation | 18.07 s | 12.74 s | 560.0 MiB | 440.1 MiB |
| Load by admitted run ID for the scheduling worker | 26.69 s | 13.46 s | 559.8 MiB | 440.2 MiB |
| Reconstruct and verify every stored projection for the position trial | 32.36 s | 23.96 s | 736.2 MiB | 615.6 MiB |

The timings cover retrieval from the fixture journal, source reconstruction, snapshot validation and the indicated projection checks. Peak RSS is the Linux process high-water mark including imports, divided by 1,024 to convert KiB to MiB. Workers share the host filesystem cache. There is no cache flush or CPU isolation. The run-ID control was slower than the similar scoped control, so the size of the wall-time improvement warrants repeated measurement. Each pair reduced peak RSS by about 120 MiB.

This is a read-path measurement. Source capture, scheduling, independent plan validation, publication, authorized display, SQL Server and the complete 50-aircraft cycle are outside these timings. The V1 payload limit remains unchanged.

## What changed

The scope and run checks remain ahead of payload inflation or dataset retrieval. The stored artifact still passes the gzip size, single-member, SHA, metadata and sealed projection-manifest checks. The worker reconstructs the snapshot from the sealed captures using the pinned source run, policy, code reference, admission revision and incumbent references.

When the stored document is already available, the worker compares the canonical reconstruction to it through the final byte. Large documents are compared in bounded batches. The original immutable bytes can then back the rebuilt payload. This avoids building a second complete JSON tree from storage or retaining a second copy of the canonical document. The position trial rebuilds first so it can compute a projection manifest before reading the artifact and its projections together from one revision.

All paths recheck source lineage and recount the exact census, including unique job identities and disposition totals. The ordinary storage APIs, snapshot insertion and independent stager still perform strict JSON decoding and canonical verification. A failed reconstruction of an already-loaded document invokes the strict storage check to keep corruption distinguishable from an admission failure.

## Reproduction

From the application root run the following commands. The benchmark creates a temporary synthetic journal, uses a separate admission process, alternates the order of the control and replay variants, compares their identities, and cleans up automatically.

```sh
.venv/bin/python -m evidence.20.replay_optimization.measure > /tmp/focus-replay.json
.venv/bin/python -m pytest -q tests/unit/test_snapshot_{replay,streaming,builder,store}.py \
    tests/integration/test_{pipeline_schedule,position_trial,publication_snapshot}.py
```

All 77 selected tests passed. They include foreign-scope refusal before inflation, resealed noncanonical input, changed headers and census, mismatched source metadata, projection loss, early and trailing bytes, and the forecast clock after the real rebuild.
