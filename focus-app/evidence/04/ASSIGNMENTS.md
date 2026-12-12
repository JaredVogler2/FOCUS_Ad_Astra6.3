# Candidate storage and assignment test

On 12 December 2026, the [synthetic shift](assignment_trial.py) and [SQL Server readback](assignment_sql.py) produced identical results twice on fresh SQL Server 2022 Developer instances (16.0.4335.5). The [receipts](assignment-sql.jsonl) bind each input and result to its digest. Each run also passed the 12 SQL test files and the one-aircraft projection check. The [full Python suite](assignment-tests.txt) includes the new fixture and migration tests. The GitLab rehearsal commands were exercised locally. No hosted job or live query ran.

**Scope.** This is a stage 04 test of inputs and candidate data in disposable storage. One shift, one remaining job per aircraft, five possible starts and preassembled crews. The fixture produces a SCENARIO. It cannot publish, authorize work or produce a grade. The full production scheduler and validator remain in the [build sequence](../../docs/execution/SCHEDULING_DELIVERY.md). The earlier 375,000-job [transfer test](REHEARSAL.md) is a different workload.

| Scenario | Assigned | Part holds | Capacity deferrals | Unknown final costs | Neutral → selected known controllable cost | Change |
| --- | ---: | ---: | ---: | ---: | ---: | ---: |
| Contested crew | 2 | 0 | 0 | 0 | $14,182.18 → $12,969.36 | −$1,212.82 |
| Fleet | 50 | 0 | 0 | 0 | $535,110.66 → $432,101.29 | −$103,009.36 |
| Disruption | 45 | 2 | 3 | 5 | $485,976.96 → $386,719.70 | −$99,257.26 |

Compare alternatives within a row. The disruption case prices only 45 aircraft. Display rounding occurs separately for each amount, so a difference can vary by a cent from subtraction of displayed numbers. These modeled differences use a deliberately cost-blind baseline. Actual savings and production performance remain unmeasured.

## The crew decision

Both aircraft were due at midnight in New York on 26 October, the exclusive end of the second full day after planned CS744 unload on 23 October. The cut was 05:40. Only one crew can be activated under the 85% rule. Both releases occur late.

| Line | Customer | Model | Daily proxy rate | Neutral start → release | Selected start → release |
| --- | --- | --- | ---: | --- | --- |
| 1401 | AC | 787-8 | $55,264.43 | 06:15 → 07:30 | 07:15 → 08:30 |
| 1402 | BA | 787-10 | $84,372.07 | 07:15 → 08:30 | 06:15 → 07:30 |

Mechanics 9100001 and 9100002 work 06:15–06:45 on 1402. Inspector 9100003 checks it 06:45–07:30. The same mechanics transfer 07:00–07:15 and work 07:15–07:45 on 1401. The inspector transfers 07:30–07:45 and checks it 07:45–08:30. Each transfer consumes 15 person-minutes. The hour gained on 1402 exceeds the hour lost on 1401 by ($84,372.07 − $55,264.43) ÷ 24, or $1,212.82. The assigned times give the same result if unavoidable exposure through the cut is included on both sides.

## Fleet and disruption

- The 50-line test uses 24 mechanics and 12 inspectors. At most 20 mechanics and 10 inspectors may be used. Each fixed group has a dedicated tool and five available starts. A release requires 30 elapsed minutes with both mechanics and then 45 minutes with its inspector. The generated data defines material receipt, earliest start, required skill and certification end. All times are on one known working day.
- With an absent inspector, 11 inspectors remain and 9 may work. One mechanic's B qualification expires during the second possible task. Lines 1408 and 1427 have no confirmed part. Of 48 orders with parts, 45 fit available crews. Lines 1448, 1449 and 1450 are deferred by the neutral matching. The repricing step retains these identities. The production deferral policy still needs testing on complete job networks.
- The assignment routine uses minimum-cost bipartite matching. It first maximizes coverage and minimizes aggregate start time. Then it prices permutations of those same jobs in those same occupied slots. Unpriced work stays in place. Constraints remove an edge entirely. Prices are exact fractional cents. Missing rates or final releases stay unknown. The [independent check](assignment_checks.py) reconstructs both results, capacities, transfers, qualifications, holds, deadlines and arithmetic. [Tests](../../tests/unit/test_assignment_trial.py) include 80 small matrices checked against exhaustive search plus deliberate result and input mutations.
- The calculation assumes the stored rate table for this test regardless of the historical demo date. The source and policy foreign keys are placeholders from SQL smoke test 01. A temporary source identity writes the synthetic snapshot. A temporary pipeline identity reads it and queries the seeded customer/model view. All 36 customer/model combinations agree with the CSV files, including 10 unpriced combinations across the entire cross-product. Only six priced pairs are used in these assignments. Exact readback checks the stored scenario. Rollback left zero rows or temporary identities from the trial.
- Still outside this case are live source mappings and effective contracts, arbitrary crew formation, control-station calendars across shifts, rework chains, intermediate inspections, overtime, commitments, signed acceptance, intraday collection and official grades. Fixed crews limit feasible combinations. No global optimality or 15-minute result is claimed.

## Reproduce

From the installed application root, choose any of the three offline checks. The optional output path must be new. Each JSON file includes the inputs and both assignments in integer UTC minutes. Use the [isolated SQL prerequisites](../../docs/execution/SYNTHETIC_DEVELOPMENT.md#what-works-today) for the last command.

~~~sh
python -m evidence.04.assignment_trial --case pair --output pair.json
python -m evidence.04.assignment_trial --case fleet --output fleet.json
python -m evidence.04.assignment_trial --case disruption --output disruption.json
python -m pytest -q tests/unit/test_assignment_trial.py tests/integration/test_migration_plan.py
python -m focus.cli migrate --dry-run --catalog fixture
bash tools/rehearse_sql.sh 1 > storage.json 2> rehearsal.log
~~~

The [migration preview](migration-dry-run.json) hashes 27 inputs with 378 batches, accounts for 299 declared objects and lists 31 external sources separately. It reads files and compares an empty fixture ledger. The explicit local build refuses to replace an existing changed file. Tests build in temporary directories. No CLI database installation, rollback or catalog verification is implemented. The SQL rehearsal uses the existing disposable schema verification tool.
