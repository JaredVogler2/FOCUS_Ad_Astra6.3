# Team inference contract · A08 and A242

All 15 synthetic cases matched reference 07 §11.7. SQL Server and the Python mirror agreed on all 21 fields of the 12 returned rows and on the three exclusions. Eight rows used `LABOR_PLURALITY`, three used `DEPT_FALLBACK` and one was `UNKNOWN`. A label alone grants no shift membership or attendance.

## Expected and observed results

Counts show the selected team’s records over all records with a team. Minutes count overlapping intervals on the selected team only once. A dash marks a missing or inapplicable value.

| Person | Expected | Observed | Counts | Teamless | Minutes | Share | Tie | Runner-up and count |
| --- | --- | --- | --- | --- | --- | --- | --- | --- |
| 7100 | PROD-A | PROD-A | 2/4 | 0 | 90.000000 | 0.50000000 | Yes | PROD-B × 2 |
| 7200 | PROD-D | PROD-D | 3/4 | 0 | 60.000000 | 0.75000000 | No | PROD-C × 1 |
| 7300 | PROD-A | PROD-A | 1/1 | 0 | 30.000000 | 1.00000000 | No | — |
| 7400 | UNKNOWN | UNKNOWN | 0/0 | 2 | 0.000000 | — | No | — |
| 7500 | QA fallback | QA fallback | 0/0 | 0 | 0.000000 | — | No | — |
| 7600 | No row | No row | — | — | — | — | — | — |
| 7602 | No row | No row | — | — | — | — | — | — |
| 7603 | No row | No row | — | — | — | — | — | — |
| 7604 | QA fallback | QA fallback | 0/0 | 0 | 0.000000 | — | No | — |
| 7605 | QA fallback | QA fallback | 0/0 | 0 | 0.000000 | — | No | — |
| 7700 | PROD-A | PROD-A | 1/3 | 0 | 10.000000 | 0.33333333 | Yes | PROD-B × 1 |
| 7800 | PROD-B | PROD-B | 1/1 | 0 | 45.000000 | 1.00000000 | No | — |
| 7801 | PROD-A | PROD-A | 1/1 | 0 | 15.000000 | 1.00000000 | No | — |
| 7900 | PROD-A | PROD-A | 1/1 | 0 | 0.166667 | 1.00000000 | No | — |
| 7901 | PROD-A | PROD-A | 1/1 | 0 | 0.000001 | 1.00000000 | No | — |

For 7100, a void removed one PROD-B record and the two overlapping PROD-A intervals totaled 90 minutes. The two blank or null team records for 7400 produced an UNKNOWN label. With no clock evidence, 7600 had no mapping, 7602 had conflicting HR records and 7603 was inactive.

## Evidence fields

Every row used `S07-plurality-v2` and the UTC window `[2026-09-26T00:00Z, 2026-10-26T00:00Z)`. The local cutoff date was 2026-10-25. The [synthetic receipt](../../fixtures/inputs/manufacturing_demo/clock_observations.json) covered the clock feed through `2026-10-26T10:00Z`. The cutoff still excluded the later revision for 7800.

Times below are UTC in 2026. Hashes show the first 12 characters of each evidence SHA-256. The test compared the complete values.

| Person | First evidence | Last evidence | Department | Legacy team | Legacy source | Evidence hash |
| --- | --- | --- | --- | --- | --- | --- |
| 7100 | 10-01 10:00:00 | 10-03 10:30:00 | T7D1 | PROD-A | LABOR | `948ec009b2ba` |
| 7200 | 10-05 08:00:00 | 10-06 08:30:00 | — | — | — | `4c7091ba1010` |
| 7300 | 09-26 00:00:00 | 09-26 00:30:00 | — | — | — | `609e760dc4da` |
| 7400 | — | — | T7D9 | — | — | `97aed8eee959` |
| 7500 | — | — | T7Q1 | — | — | `8e6fa8480fb0` |
| 7604 | — | — | T7Q1 | — | — | `8e6fa8480fb0` |
| 7605 | — | — | T7Q1 | — | — | `8e6fa8480fb0` |
| 7700 | 10-08 08:00:00 | 10-08 10:10:00 | — | — | — | `01aee70c284c` |
| 7800 | 10-09 08:00:00 | 10-09 08:45:00 | — | — | — | `a4c33b788592` |
| 7801 | 10-09 08:00:00 | 10-09 08:15:00 | — | — | — | `3b6fb1a2da42` |
| 7900 | 10-10 08:00:00 | 10-10 08:00:10 | — | — | — | `204ca4f34fee` |
| 7901 | 10-10 08:00:00 | 10-10 08:00:00.000030 | — | — | — | `58ba8dce0823` |

## Reproduction

Run these commands from `focus-app` to check the [expected readback](../../tests/unit/test_team_inference.py) and print every field.

```sh
python -m pytest -q tests/unit/test_team_inference.py
python -m tests.unit.test_team_inference
```

| Digest | Observed SHA-256 |
| --- | --- |
| Readback of the 12 fields in §5.6 | `c65667c380cbabc17f17902c08b00f7ec7375aca3616215224cbcd33a87ec79a` |
| Canonical JSON Lines for all 21 fields | `975555a522145e54b4454b461c858366936fd6ed570cb9525d717071ff1be697` |

The [SQL comparison](../../tests/integration/test_team_inference_sql.py) uses the [Part A synthetic inputs](../../sql/tests/07_eligibility_test.sql). The contract supplies HR rows directly for fallback cases. Routine fixture capture passes an empty HR sequence because the production procedure reads the HR reference in place (P07-18).
