# Delivery cost and schedule comparisons

**December 13, 2026 · Synthetic verification · Stage 14**

At 05:40 Eastern a fixture pull admitted the full roster without attendance, a work inventory and a pricing record for each aircraft. Both the [six-line](cost-6.json) and [50-line](cost-50.json) trials checked the stored projection against the independently rebuilt source-run manifest after removing the input directory. Repeating the trials reproduced both files byte for byte. The 50-aircraft cut contains 151 jobs. Six exact customer and model pairs repeat across the larger test register.

The test supplies hypothetical release minutes solely to exercise the evaluator. It uses the owner's supplied proxy table as an assumed scenario effective October 1 for the October 26 synthetic cut. The separate November owner seed remains unchanged. This test cannot establish actual liability, a feasible schedule or end-to-end elapsed time.

## What the two tests show

| Aircraft | Operator and 787 model | USD per day | CS744 unload in October | Due at local midnight | Hypothetical finish relative to due | Exact penalty in cents |
|---|---|---:|---:|---|---|---:|
| 1301 | British Airways 10 | 84,372.07 | 28 | October 31 | 1 minute late | 8,437,207 / 1,440 |
| 1302 | Air Canada 8 | 55,264.43 | 28 | October 31 | 360 minutes late | 5,526,443 / 4 |
| 1303 | United Airlines 9 | 75,960.07 | 29 | November 1 | 2,160 minutes late | 22,788,021 / 2 |
| 1304 | Japan Airlines 9 | 64,281.13 | 29 | November 1 | 1,440 minutes early | 0 |
| 1305 | Singapore Airlines 10 | 55,340.34 | 30 | November 2 | 720 minutes early if the part arrives | 0 conditional |
| 1306 | ANA 9 | 56,508.63 | 30 | November 2 | Unknown crew demand on TST6B | Unknown |

The other 44 illustrative finishes equal their due instants. Total controllable cost on the 49 priced lines is 18,405,331,807 / 1,440 cents, or $127,814.80 at display precision. Unavoidable cost on those lines is zero. For 1306, a known daily rate coexists with an unknown completion. The six-line objective reports partial coverage of five. The larger test reports 48 known finishes, one conditional and one unknown. Each file includes all S07 aircraft rows and its summary, the objective message and reason counts, the criticality report, the last job or first unplaced job per aircraft, and exact cost fractions. The evidence scripts are [fleet_costs.py](fleet_costs.py) and [rate_inputs.py](rate_inputs.py).

## Objective vectors

| Vector | Expected | Observed |
|---|---|---|
| T01 | $76,000 per day times 2,160 late minutes | 11,400,000 cents |
| T02 | $53,400 per day times 360 late minutes | 1,335,000 cents |
| T03 | One minute at $58,282.43 per day | 5,828,243 / 1,440 cents |
| T04 | Early, cost known | Zero cents, supported |
| T05 | Only an explicit cap of 1,000,000 on 1,200,000 applies | 1,000,000 cents. No scenario fraction applied |
| T06 | 500,000 booked, 300,000 modeled | 500,000 cents, zero controllable |
| T07 | Zero price remains known | Zero cents and zero pressure |
| T08 | No term, tie, no due and unplaced job excluded | One each of NO_EFFECTIVE_TERM, TERM_VERSION_CONFLICT, DUE_UNKNOWN and COMPLETION_UNKNOWN |
| T09 | Fewer unknown aircraft first | $1,000,000 all known beats $10 with one unknown |
| T10 | Different unknown sets cannot win on cost | Cheaper swap rejected |
| T11 | Retain each protected commitment | $1 saving rejected on downgrade or loss |
| T12 | Exact cost beats search weights | $80 capped delay beats $100 despite reversed steering preference |
| T13 | Daily exposure ratios for 8, 4 and 2 million cents | 1, 1/2 and 1/4 |
| T14 | Daily criticality for $80k, $40k and $20k late and one early | 1, 1/2, 1/4 and 0 |
| T15 | Slack 0, 359, 360, 1,440, 21,239 and 21,240 | 1,000,000, 1,000,000, 778,801, 367,879, 1 and 0 |

In the two-aircraft owner example the first schedule costs $114,000. The second costs $38,000 plus $13,350 and wins at $51,350. The third has zero known dollars and one missing finish, so both complete schedules defeat it. Moving a kept commitment in the second schedule makes the first win. Tests also reject a policy that could put deferred counts ahead of dollars or bypass the unknown-set check. An open release before the cut cannot produce a credit.

## Acceptance evidence

| Case | Expected | Observed |
|---|---|---|
| A23 | Use the CS744 unload and the delivery grace rule | Changing the grading grace to five days leaves the due unchanged. The earliest station date does not set the due. |
| A45 | Use exact costs with identical unknown sets | T12 passed with and without an additional unpriced aircraft. |
| A46 | Preserve authority and uncertainty | All 20 shuffles gave TERM_VERSION_CONFLICT. The proxy remains ASSUMED. Cross-currency bases are unsupported. |
| A73 | Identify each missing operator and model | QR and TK 787-10 were both listed. Six of eight rows priced, builder exit 2. |
| A74 | Two calendar days in America/New_York | March 8, October 28 and October 30 unload dates gave March 11 04:00Z, October 31 04:00Z and November 2 05:00Z. One extra minute costs 1/1,440 of a day. |
| A75 | Protect incumbents and compare unknown sets | Strict subset wins, swaps and losses fail. Equal sets admit an exact saving. |
| A76 | Report cost coverage for four lines | 0 known gave none with missing lines 1–4. 2 known gave partial with lines 3 and 4 missing. 4 known gave full and an empty list. Each exact message matched. |
| A77 | Distinguish all criticality states and preserve nulls | All six states passed. Grading cannot weight by criticality. |
| A206 | Isolate invalid input by candidate key | Malformed BA 10 rate produced ECON_ROW_INVALID with source error. All six lines remained and the other five were priced. |
| A211 | Reproduce rate authority and exact file rows | The builder verified 94 rates for 63 operators, 12 mapped customer codes and 26 term rows. |
| A212 | Require agreement with the active table | SQL readback verified all six pairs. 84372.0700 agreed with 84372.07. 84372.0800 failed. Missing authority returned RATE_TABLE_UNAVAILABLE and an override bypassed the proxy check. |

The [builder receipt](rate-inputs.json) records all inputs, output checksums, the exit code and unpriced lines. The [SQL Server receipt](sql-rates.json) records the six source and stored decimal strings. The [storage control](sql-1.json) separately compares seven tables and 56,021 projected rows under the current schema. That control uses generated storage data for one aircraft and performs no solve.

## Reproduction from focus-app

```bash
python -m tools.generate_census_fixture --check
python -m pytest -q tests/unit/test_economics*.py tests/unit/test_comparator.py tests/unit/test_urgency.py tests/unit/test_criticality.py tests/unit/test_rate_file.py
python -m pytest -q tests/integration/test_economics_admission.py tests/unit/test_policy_registry.py
python evidence/14/rate_inputs.py
python -m evidence.14.fleet_costs
python tools/check_imports.py
python tools/schema_tool.py generate --check --strict
python -m ruff check .
python -m ruff format --check focus tests evidence/14
bash tools/rehearse_sql.sh 1
python -m pytest -q --tb=short
```

All listed commands exited successfully. The rate wrapper specifically expects the builder to return 2. The focused runs passed 135 objective and 70 policy and acquisition checks. One SQL case in the second run requires the separate disposable database. The offline run passed 2,052 and skipped 26. The SQL Server 2022 rehearsal replayed four migrations including retry and drift verification, passed 149 repository and 72 SQL integration tests, and rolled back the storage control. [Checksums](SHA256SUMS) cover the artifacts here.

The [reviewed stage 14 corrections](../../docs/execution/spec_conflicts/corrections/prompts_14_ECONOMIC_OBJECTIVE_md.md) assign A44 / T16 to the first whole-fleet redispatch at stage 15. The remaining work includes independent candidate validation, plan persistence, acceptance and publication. OD-06 and OD-12 still require workplace economic inputs and approvals. No live source or production timing has been tested.
