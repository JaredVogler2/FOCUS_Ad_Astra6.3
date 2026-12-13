# One source revision per fixture seal lookup

The fixture journal stores the run, dataset headers, readiness gaps and manifest in one revision. Previously the snapshot store decoded and authenticated that revision separately for the run and its evidence. The revised lookup follows the fixture HEAD once and decodes both from the same authenticated revision. A later lookup follows HEAD again. A change between calls cannot join headers from different revisions.

The fixture keeps its existing canonical revision checks, typed dataset and run validation, manifest hash check, source scope checks and encoded snapshot identity. It additionally checks that the run identifier in the revision equals the requested identifier. SQL still reads the run and evidence separately. Snapshot construction, independent source reconstruction, projection readback and promotion use their existing validation paths.

## Synthetic result

The [paired trial](results.json) measured a seal lookup on one synthetic aircraft with 7,500 jobs, 46 captured datasets and 31,837 readiness gaps. The gaps occupied 7,975,489 of the 8,101,187 source state bytes. Every lookup produced identical canonical seal bytes. The new lookup was faster by process CPU in all 10 pairs.

| Median per seal lookup | Original | Revised |
| --- | ---: | ---: |
| Source fixture reads | 2 | 1 |
| Process CPU | 661.884 ms | 282.876 ms |
| Elapsed time | 695.786 ms | 315.146 ms |

Peak RSS was 443,360 KiB including synthetic fixture preparation. The parent host was shared. These results apply to a local journal lookup. They do not establish SQL throughput, 50-aircraft timings, publication or the shift deadline.

## Reproduce

Use the prepared Python 3.12 environment on Linux with commit `9c1b912` available. From the application root, run the [comparison](compare.py) and [tests](../../../tests/unit/test_fixture_seal.py).

```sh
PYTHONHASHSEED=42 nice -n 19 .venv/bin/python -B evidence/30/fixture_seal/compare.py
.venv/bin/python -B -m pytest -q tests/unit/test_{fixture_seal,snapshot_replay,snapshot_store,dense_snapshot,shared_digests,snapshot_builder,source_sql,acquisition}.py tests/integration/test_publication_snapshot.py
```

The script archives the control, generates a fresh synthetic journal with seed 2601027, forces V3 for the single aircraft and stops after sealing the run, before inserting any snapshot. It times the two source readers against this same journal, alternating order after one warm-up pair. Each side must match the original seal, the expected content and projection hashes, and the expected number of fixture reads. The source manifest binds acquisition timings, so its exact digest and the seal digest can vary between fresh journals. The script applies a 680 MiB address-space limit.
