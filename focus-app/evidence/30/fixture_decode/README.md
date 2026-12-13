# Reading a fixture source revision

The [comparison](results.json) used one synthetic aircraft with 7,500 jobs and 46 captured datasets. The 31,837 readiness gaps occupied 7,975,489 bytes out of the 8,101,187-byte source state. Both readers loaded the same revision, including HEAD and file checks, SHA-256, parsing, canonical byte comparison and summary verification.

| Per read, 16 alternating pairs | Original | Revised |
| --- | ---: | ---: |
| Median process CPU | 451.400 ms | 390.179 ms |
| Median elapsed time | 590.263 ms | 521.420 ms |

The revised reader used less CPU in 12 of 16 pairs. Peak RSS including setup was 438,016 KiB under a 680 MiB address limit. This local measurement on a shared host covers a single source revision. SQL, scheduling and publication were outside the test.

The source reader lets Python's JSON decoder build dictionaries directly. It retains rejection of floats and nonfinite numbers, UTF-8 validation and the same recursive Unicode and depth check. It must then reproduce the complete input byte for byte before using any fields for summary verification or returning the state. A dictionary has one entry per name, so neither duplicate keys nor escaped aliases can survive that comparison. The [tests](../../../tests/unit/test_fixture_decode.py) challenge these checks with rehashed malformed revisions. HEAD and other fixture records retain the original decoder.

## Reproduce

From the application root on Linux with Python 3.12, use the [comparison script](compare.py) and [shared fixture generator](../fixture_seal/compare.py). The control archive at `9c1b912` must be available. Seed 2601027 and forced V3 encoding give the synthetic journal. A new journal's digest can differ because its manifest records acquisition timings. Both sides must see the same digest within each comparison.

```sh
PYTHONHASHSEED=42 nice -n 19 .venv/bin/python -B evidence/30/fixture_decode/compare.py
.venv/bin/python -B -m pytest -q tests/unit/test_{fixture_decode,fixture_seal,fixture_gzip,dense_fixture_pages,fixture_page_speed,snapshot_replay}.py tests/integration/test_fixture_store.py
```
