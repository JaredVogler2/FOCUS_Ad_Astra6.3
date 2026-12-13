# Keeping crew assignments and tracking delivery changes

**Stage 16 passed its synthetic checks on December 13, 2026.** A new worker recovered seven assignments from the accepted executable plan. Four kept their start times. One of those four required a different qualified crew. A timing constraint made one previous start unsafe, two pieces merged into one and day three was free to replan.

The [source cut](cut.json) and [candidate receipt](executable.json) preserve identifiers, both attempts and all outcomes. The six-aircraft demonstration scheduled 9 jobs, blocked 7, deferred 2 and verified one completion. The worker took 4.923 seconds with an existing cut. It validated 402 candidates, tried 400 moves, retained the initial winner and stopped at the move limit. All 11 implemented checks returned zero violations and no required skips. Independent release validation, signing and publication remain future work.

## Task commitments

| Prior job | Day | Local start | Outcome | Attempt 1 | Attempt 2 | Reason |
| --- | ---: | --- | --- | --- | --- | --- |
| DEMO-1304-PRE4 | 1 | 2026-10-26 00:00 S3 | UNSAFE | NOT_TRIED | NOT_TRIED | FLOOR_AFTER_COMMITTED_START |
| DEMO-1301-A1 | 0 | 2026-10-26 06:15 S1 | CREW_CHANGED | NOT_POOL_MEMBER: exact crew outside POOL-0141e767340f7cbe7c728063a5486dd25af2736e77f6f279f2f0f87c67432bbb | OK | SAME_SLOT_ALTERNATE_CREW |
| DEMO-1301-FGI | 0 | 2026-10-26 06:15 S1 | KEPT | OK | NOT_TRIED | EXACT_INCUMBENT |
| DEMO-1302-B1 | 1 | 2026-10-27 06:15 S1 | KEPT | OK | NOT_TRIED | EXACT_INCUMBENT |
| DEMO-1302-B2 | 2 | 2026-10-28 08:15 S1 | KEPT | OK | NOT_TRIED | EXACT_INCUMBENT |
| DEMO-1302-B2 | 2 | 2026-10-28 09:20 S1 | MERGED | NOT_TRIED | NOT_TRIED | REMAINING_WORK_RESPLIT: earlier slot defends this phase |
| DEMO-1302-FGI | 3 | 2026-10-29 06:15 S1 | OUT_OF_HORIZON | NOT_TRIED | NOT_TRIED | Day offset 3 is beyond 2 |

The fixture uses a prior cutoff eight hours earlier. Its simulated acceptance clock is 09:55 UTC on October 26, as specified in the [fixture definition](../../../docs/reference/14_SYNTHETIC_FIXTURES.md). The source cut is labeled 09:40 UTC. The test seeds the head before acquisition using separate synthetic clocks. This exercise verifies lookup, compatibility and defense. It cannot establish that acceptance preceded the source cut in real time.

Admission freezes both head references. A worker loads the accepted head for the requested purpose and scope and reports any movement since admission. It checks the policy, cutoff and person namespace. Matching uses the production minutes remaining, so recording progress can split or merge a job without moving a commitment to a different aircraft. The implementation follows the [reviewed corrections](../../docs/execution/spec_conflicts/corrections/prompts_16_COMMITMENTS_md.md).

## Delivery dates

Line 1301 began with a December 10 commitment. An ordinary change needs two distinct accepted forecasts agreeing within one day. A delay of seven days takes effect at once. The raw projection and a new safety alert remain visible even while the commitment holds.

| Plan | Projected | Delta days | Decision | Committed | Pending target | Confirmations | Event |
| --- | --- | ---: | --- | --- | --- | ---: | --- |
| P1 | 2026-12-11 | +1 | HOLD | 2026-12-10 | — | 0 | — |
| P2 | 2026-12-12 | +2 | PENDING | 2026-12-10 | 2026-12-12 | 1 | — |
| P3 | 2026-12-13 | +3 | CONFIRMED | 2026-12-13 | — | 0 | COMMITMENT_CHANGED |
| P4 | 2026-12-19 | +6 | PENDING | 2026-12-13 | 2026-12-19 | 1 | — |
| P5 | 2026-12-20 | +7 | BAD_NEWS | 2026-12-20 | — | 0 | COMMITMENT_BAD_NEWS |
| P6 | 2026-12-19 | -1 | HOLD | 2026-12-20 | — | 0 | — |
| P7 | 2026-12-17 | -3 | PENDING | 2026-12-20 | 2026-12-17 | 1 | — |
| P7 | 2026-12-17 | -3 | REPLAY | 2026-12-20 | 2026-12-17 | 1 | — |
| P8 | 2026-12-17 | -3 | CONFIRMED | 2026-12-17 | — | 0 | COMMITMENT_CHANGED |
| P9 | 2026-12-17 | +0 | HOLD | 2026-12-17 | — | 0 | COMMITMENT_SAFETY_ALERT |

[Recovery tests](DELIVERY.md) cover a crash after writing the observation, duplicate runs, rejected plans, cohort departure and return, unknown dates, signed fixture records, optimistic conflicts and eligibility of historical writes. A legacy row from an ineligible plan can require reconciliation if the same line exhausts its three retries.

## Acceptance checks

| Case | Expected | Observed |
| --- | --- | --- |
| A42 | Protect days 0 to 2, allow a new crew at the same time and free day 3 | Seven outcomes, three exact, one alternate, one unsafe, one merged, one outside the window. A cheaper swap that lost a specific promise was rejected. |
| A43 | Reload only the compatible accepted head and obey updated constraints | Fresh worker loaded the executable head. Forecast was empty. Part timing, certification changes, calendar changes and unavailable crews could prevent reuse. |
| A49 | Hold small shifts, count distinct confirmations and expose safety events | All ten rows matched, including replay, immediate seven-day delay and the last safety alert. The original date stayed December 10. |
| A50 | Preserve history across rejection, replay, recovery and cohort changes | Repeated observation returned the replay flag, the state version stayed at one and the same two event identifiers were retained. |

## Reproduce from focus-app

```bash
python -m pytest -q tests/unit/test_commitments.py tests/unit/test_hysteresis.py tests/integration/test_incumbent_defense.py tests/integration/test_delivery_commitments.py
python -m pytest -q tests/integration/test_incumbent_lookup.py tests/integration/test_commitment_worker.py tests/unit/test_line_precedence.py tests/integration/test_line_precedence_decoder.py
export FOCUS_RUNTIME_DIR="$(mktemp -d)" FOCUS_ROLE=app
python -m evidence.16.previous_shift "$FOCUS_RUNTIME_DIR" > "${FOCUS_RUNTIME_DIR}.json"
source_run=$(python -c 'import json,sys;print(json.load(open(sys.argv[1]))["source_run"])' "${FOCUS_RUNTIME_DIR}.json")
policy=$(python -c 'import json,sys;print(json.load(open(sys.argv[1]))["policy"])' "${FOCUS_RUNTIME_DIR}.json")
python -m focus.cli schedule --source-run "$source_run" --policy "$policy" --purpose EXECUTABLE --budget-seconds 30
```

The specified four modules passed 63 tests with one SQL-only skip. The other four modules passed 38. The full local suite passed 2,520 with 30 skips in 249.59 seconds. Skips here refer to test environments, separate from required scheduling checks.

## SQL Server 2022

The disposable server ran version 16.0.4335.5. Migration v5 added restricted access to the accepted head. Installation, verification and retry passed. A second application made no change. The delivery suite passed 23 tests across the fixture and database, including all 12 SQL cases. Its one skip was the fixture parameter of a SQL-only test. The SQL tests passed 149 cases. The rehearsal's other integration selection passed 77 with four deselected. The [procedure receipt](sql-delivery.json) records the replay output and event IDs. The [one-aircraft storage trial](sql-1.json) matched all 56,021 projected rows across seven tables and rolled back to zero rows.

```bash
bash tools/rehearse_sql.sh 1 > /tmp/focus-16-sql.json
python -m evidence.04.rehearse --aircraft 1 > /tmp/focus-16-offline.json
python -m evidence.04.compare_rehearsals /tmp/focus-16-offline.json /tmp/focus-16-sql.json
```

## Separate scale experiments

The [50-aircraft position trial](positions/README.md) exercised 6,000 jobs and 11,850 aircraft-local links. The [one-aircraft profile](profiling/README.md) isolated repeated scheduling calculations and quantified a severe shortage of simulated repair capacity. These have different scopes from the accepted-head demonstration and from the full 900-second target.
