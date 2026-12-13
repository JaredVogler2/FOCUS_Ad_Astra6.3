# Four-position synthetic scheduling sample

The 50-aircraft sample covers 800 jobs. Each aircraft has three common operations and one aircraft-specific open repair per position. Two minor models share 24 baseline definitions. Each aircraft carries its own job identities, 20 PNET links and four injected repair dependencies. These sample counts exercise the source-to-candidate path. The full 6,500–7,500 job inventory per aircraft requires separate evidence.

| Position | Test station | Baseline | Repair | Scheduled | Blocked | Assignments |
| --- | ---: | ---: | ---: | ---: | ---: | ---: |
| 0 | 700 | 150 | 50 | 198 | 2 | 292 |
| 1 | 9901 | 150 | 50 | 197 | 3 | 516 |
| 2 | 9902 | 150 | 50 | 197 | 3 | 288 |
| 3 | 9903 | 150 | 50 | 194 | 6 | 288 |
| Total | | 600 | 200 | 786 | 14 | 1,384 |

The test uses CS700 for position 0. The other three station identifiers are configurable placeholders. Each source window contains four working dates on that aircraft's calendar. The calendar ends November 15, 2026 and leaves a coverage warning on 49 aircraft. Aircraft 1301 starts earlier and explicitly works November 7 and 8. A separate CS744 row uses the last working date at position 3 as a synthetic delivery milestone. The test checks station loads and job availability against every assignment start. Three jobs started a segment after planned station unload, demonstrating that the gate permits carryover.

The executable candidate uses 105 named synthetic workers on three roster shifts, including inspectors. The attendance feed was empty. One missing part and one hold blocked 12 additional dependent jobs. Aircraft 1349 and 1350 retain unknown completion times and penalties. Of the 50 planning rates, 40 were operator/model matches and 10 were same-model estimates. Aircraft 1301 has an intentionally late release and a model estimate. Its CS744 unload on November 10 gives two full local grace days before midnight starting November 13. The last release is 520 minutes late. The known subtotal is exactly 460681975/198 cents, calculated at the daily rate times late minutes divided by 1,440. It excludes both unknown completions.

## Verification

Both runs used a fresh fixture store and the normal file acquisition path. The fixture inputs were removed before replay. Rebuilt snapshot bytes, projection manifest and projection readback matched. The standard scheduler ran its first pass with zero improvement moves and the optional solver disabled. The final candidate passed all 11 required checks with zero violations and zero required skips. Tool overlap was vacuous because the fixture has no tool source. This test stops at candidate validation. Production queries, publication, dashboard delivery, operational readiness and production-scale throughput remain outside its scope.

| Step in milliseconds | First run | Repeat |
| --- | ---: | ---: |
| Prepare fixture | 101 | 86 |
| Acquire and admit | 4,339 | 4,029 |
| Replay and verify | 2,702 | 2,700 |
| Context, scheduling and validation | 2,970 | 2,859 |
| Source comparisons | 9 | 9 |
| Sum of measured stages | 10,121 | 9,683 |

From the application directory, run the following in the project virtual environment.

```sh
pytest -q tests/integration/test_position_trial.py
python -m focus.simulation.position_trial > /tmp/positions.json
```

Compare the source run, snapshot ID and decision digest to `trial.json`. The separate `repeat.json` records the second run's identifiers, times and validation results. Decision digest, inventory, assignments summary, coverage, windows and costs matched across both trials. Execution receipts include variable runtime information, so plan hashes and validation IDs differ. The integration tests also exercise a 120-job profile with uneven position weights, explicitly completed repairs and alternate synthetic station codes.
