# Stage 19 · Independent input load

[Revision 10](../../../focus/data/snapshot_builder.py) seals the team, station and three master task timestamps needed at readback. Revision 9 cuts still replay byte for byte. The stager refuses historical cuts that lack these facts. It does one full snapshot load under [R02-06](../../../docs/execution/spec_conflicts/detail/R02.md#r02-06--pages-say-the-stager-loads-a-compact-validation-input-stored-at-admission-no-table-holds-one-and-the-publish-stage-validates-readback-from-the-full-snapshot).

Each of four fresh Python readers produced the same **FINAL** receipt bytes as its case's worker. Each covered 15 required groups with zero violations and zero required skips. No reader imported the scheduling engine. Validation includes checking reasons for deferred work. It does not require a release time for every task when the data makes one unknowable.

| Synthetic inventory | Jobs | Edges | Raw snapshot bytes | Load and verify, s | Build indexes, s | Decode candidate, s | FINAL, s | Peak MiB |
|---|---:|---:|---:|---:|---:|---:|---:|---:|
| [1 aircraft × 4,500 baseline + 3,000 rework](aircraft.json) | 7,500 | 25,874 | 114,237,609 | 32.380 / 32.467 | 0.541 / 0.287 | 3.801 / 2.904 | 1.971 / 1.244 | 563.4 / 563.7 |
| [50 aircraft × 80 baseline + 40 rework each](fleet.json) | 6,000 | 18,627 | 82,466,905 | 18.894 / 18.988 | 0.446 / 0.288 | 2.376 / 1.627 | 1.709 / 0.976 | 416.0 / 415.8 |

The first and second numbers show separate processes reading the same cut. Measurements use wall seconds with a shared host and normal OS file caching. The JSON includes CPU milliseconds and cumulative Linux process high water marks in KiB. The load includes local fixture revision checks, snapshot decompression, digest and canonical checks, manifest verification and reconstruction of typed validation facts. Local fixture documents co-locate additional data. The SQL path only selects the scoped snapshot and source run header including its manifest. The [integration tests](../../../tests/integration/test_publication_snapshot.py) check SQL query shape with a transport double and exercise executable and forecast READBACK validation separately.

This profile isolates stager inputs. It excludes acquisition, solve, publication, signing, database latency and display. Neither case demonstrates a shift deadline or an end-to-end run with 375,000 tasks. The [Stage 18 size limit](../../18/volume/Storage.md) still applies. The single-aircraft snapshot grew by 688,143 bytes versus that earlier profile. Loading the snapshot dominated the measured steps. A future storage revision should target repeated facts and identifiers in the snapshot and preserve exact validation results before increasing the payload limit.

## Reproduce

Run from `focus-app` with the project environment on Linux.

```sh
.venv/bin/python -m evidence.19.staging.trial aircraft
.venv/bin/python -m evidence.19.staging.trial fleet
```

[The script](trial.py) acquires and replays a four-position synthetic cut in temporary storage, solves an executable candidate with optional improvement passes disabled, and saves the candidate and reference receipt. Each fresh process then loads the cut, builds validation indexes, decodes the candidate and independently repeats FINAL. A mismatch fails the trial. Each run compares its own records because wall timings can vary.
