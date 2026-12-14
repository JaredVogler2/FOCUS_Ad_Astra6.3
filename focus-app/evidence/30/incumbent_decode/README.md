# Reading the assignments used to protect work at the next shift

The [publication reader](../../../focus/validation/publication.py) resolves the schema of the outgoing incumbent plan once per document. Each assignment still passes through its domain constructor. The reader checks the exact wire bytes after conversion. The validator still compares the declared assignments to the candidate, crew, source snapshot and policy. This change leaves the lookup of a previously accepted plan intact.

[Measurements](receipt.json) · [Trial](compare.py) · [Mutation and resealing tests](../../../tests/integration/test_incumbent_publication_reader.py) · [Earlier candidate reader study](../plan_decode/README.md)

## Median CPU per read

| Publication | Assignments | Incumbent only, generic → bound | Whole document, generic → bound |
| --- | ---: | ---: | ---: |
| Executable JSON | 693 | 17.317 → 8.865 ms | 269.309 → 266.118 ms |
| Executable framed | 693 | 30.401 → 15.768 ms | 354.410 → 349.132 ms |
| Forecast JSON | 1,164 | 29.787 → 14.398 ms | 429.446 → 370.822 ms |
| Forecast framed | 1,164 | 30.289 → 15.218 ms | 477.249 → 443.503 ms |

The isolated conversion used less CPU in 32 of 32 pairs. Median reduction ranged from 48.1% to 51.7%. The whole publication took less CPU in 24 of 32 pairs, with median reductions of 1.2% to 13.7%. The incumbent bytes were identical across the two formats for each plan. Differences between the two isolated measurements for a plan show timing variation on the shared host. Whole-document differences are especially sensitive to that variation. The results establish no end-to-end or production speedup.

## What the comparison checks

Two synthetic aircraft with 860 open jobs shared the same admitted fixture and decisions as the earlier candidate study. Each plan was also forced through framing to exercise the encoding used at higher density. The control calls the existing generic strict converter on the same field. The alternate binds the fixed schema just before reading it. Each pair used identical publication bytes. A warm-up preceded eight alternating pairs per arm. Each isolated sample averaged three conversions of the already parsed field. The whole-document sample included parsing the entire publication, recovering the candidate, checking its hash, reading the outgoing assignments and confirming canonical encoding. These intervals overlap.

Each output had to match the checked reference. Before timing, both methods independently produced identical FINAL receipts with zero violations and zero required skips on each of four publications. The trial excludes fleet creation, schedule generation, FINAL constraint checks, SQL, signing and display from both timers. Separate tests compare domain errors on malformed rows and verify that both ordinary and framed artifacts with forged fields fail even after recomputing their hashes.

## Reproduce

From the application directory with the locked Python 3.12 verification environment, run

```sh
PYTHONHASHSEED=42 python -B -m evidence.30.incumbent_decode.compare > /tmp/focus-incumbent.json
python -m pytest -q evidence/30/incumbent_decode tests/integration/test_incumbent_publication_reader.py
python -m pytest -q tests/integration/test_plan_wire.py tests/integration/test_validation_artifact.py tests/integration/test_publication_serializer.py tests/integration/test_publication_service.py tests/unit/test_validation_coverage.py
python -m pytest -q tests/integration/test_incumbent_lookup.py tests/integration/test_incumbent_defense.py tests/integration/test_validation_commitments.py tests/integration/test_publication_signing.py
```

The archive used the application at `607d2e9` with the measured reader change, before the grading demonstration switched from v1 to v2. The current command uses the checkout’s fixture policy. Later policy revisions can change publication hashes. Compare both variants within a run. The archived counts, medians and decisions are checked offline against the measured receipt and the earlier v1 plan evidence.
