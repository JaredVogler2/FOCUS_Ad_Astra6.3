# Empty reasons in snapshot projections

The synthetic 7,500-job cut called the reason encoder 93,648 times while iterating job, phase and rework link projections in both manifest and provider order. Exactly 61,858 arguments were empty tuples. Returning the canonical encoder's existing empty-array value for those reduced [isolated median CPU](reasons.json) from 152.183 to 98.064 milliseconds across the combined calls. The change was faster in all 12 alternating pairs. No identifiers, source evidence, nonempty values or indexes persist between calls.

The [provider measurements](providers.json) were mixed on a shared host. The manifest order was slower by median. Both implementations produced the same full 35-table manifest over 93,541 rows and the same independent digest over the affected 24,327 rows in provider order. Timing covers just iteration of those three tables. Scheduling, SQL, file storage and replay verification are outside the measurement.

| Order | Original median CPU (ms) | Revised median CPU (ms) | Pairs faster | Original peak RSS (KiB) | Revised peak RSS (KiB) |
| --- | ---: | ---: | ---: | ---: | ---: |
| Manifest | 633.625 | 688.334 | 6 of 12 | 152,056 | 152,260 |
| Provider | 637.102 | 505.985 | 9 of 12 | 152,056 | 152,308 |

Each Linux process was limited to 550 MiB address space. Synthetic cut preparation in the parent process peaked at 450,840 KiB. The parent waited for one forked child at a time. Each child's peak includes the inherited cut, module imports and projection setup. The separate reason replay measured only encoding on the captured inputs, after comparing every result against canonical JSON.

To reproduce from the application directory on Linux, use the prepared Python 3.12 environment with commit `19e73a2` available. The [script](compare.py) builds a temporary archive of that commit, forces V3 encoding on one aircraft with fixture seed 2601027 and loads the three updated providers for the trial.

```sh
PYTHONHASHSEED=42 nice -n 19 .venv/bin/python -B evidence/30/projection_reasons/compare.py
PYTHONHASHSEED=42 nice -n 19 .venv/bin/python -B evidence/30/projection_reasons/compare.py --reasons-only
.venv/bin/python -B -m pytest -q tests/unit/test_{projection_reasons,projection_memory,dense_projection_stream,work_projection,graph_projection,projection_manifest_speed,snapshot_replay,dense_fixture_pages}.py
```
