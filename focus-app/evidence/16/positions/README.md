# Fifty aircraft sharing crews across 6,000 synthetic jobs

Each of the 50 aircraft received work. This was a partial executable schedule. The first pass placed 1,842 jobs, deferred 4,125 and retained 33 blockers. Every line had unfinished work. All 50 delivery dates and late costs remain unknown. Forty operator/model rates matched and ten used a same-model estimate. The empty known-cost subtotal cannot be used as a fleet cost.

| Position | Test station | Scheduled | Deferred | Blocked | Assignments |
| --- | ---: | ---: | ---: | ---: | ---: |
| 0 | 700 | 1,298 | 200 | 2 | 1,643 |
| 1 | 9901 | 464 | 1,033 | 3 | 633 |
| 2 | 9902 | 51 | 1,440 | 9 | 66 |
| 3 | 9903 | 29 | 1,452 | 19 | 36 |
| Total | | 1,842 | 4,125 | 33 | 2,378 |

- Each line carried 72 baseline tasks and 48 open repairs. Two minor models supplied 144 shared definitions. All 9,450 baseline links and 2,400 repair links were finish-to-start and stayed on their own aircraft. Of the baseline links, 7,300 crossed positions.
- The three roster shifts used 101 synthetic workers, 98 on multiple aircraft. The repeat inspection sorted each worker’s assignment intervals and found zero overlaps. Each aircraft received 32–166 segments. The assignments included 2,285 work, 28 in-process inspection and 65 final inspection segments.
- The primary job-level reasons for deferral were an unplaced predecessor (2,339), no feasible placement (1,780) and no eligible shift (6). Separate phase counts in `scheduling.deferred_reasons` can include multiple phases per job. A missing part, a hold and 31 dependent jobs explain the 33 blockers.

## Scope and timing

Each trial used a fresh process and fixture store. Both ran synthetic acquisition, admission, isolated journal replay, snapshot and projection verification, the first scheduling pass, final validation and source comparisons. The source run, snapshot, decisions, summaries and coverage matched. The 11 checks reported zero violations and zero required skips. No tool feed was available to exercise tool conflicts.

| Measured time in seconds | First | Repeat |
| --- | ---: | ---: |
| Prepare fixture | 0.332 | 0.280 |
| Acquire and admit | 17.450 | 17.501 |
| Replay and verify | 11.610 | 12.317 |
| Build context, solve and validate | 36.459 | 40.764 |
| Compare with sources | 0.034 | 0.057 |
| Total elapsed including temporary storage cleanup | 65.926 | 70.955 |
| Peak process memory in KiB | 577,360 | 544,964 |

The test assumes equal task shares over four positions with four working days each. The station IDs for positions 1–3 are synthetic. CS744 is a separate delivery milestone. The roster has no attendance feed. The calendar ends before 49 due dates. The candidate used zero improvement moves, the optional solver was off and there was no prior shift plan. The test excludes publication and the dashboard. Its 120 jobs per aircraft are a small sample of the 6,500–7,500 target. The full-volume 15-minute requirement remains open.

## Reproduce

Run from the application directory. The observer reads the already validated candidate on the repeat run. Its 15 ms are included in the repeat source comparison.

```sh
. .venv/bin/activate
python -m evidence.16.positions.measure > /tmp/focus-first.json
python -m evidence.16.positions.measure --inspect > /tmp/focus-repeat.json
```

Compare `source_run`, `snapshot_id`, `decision_digest`, `scheduling`, `economics` and `validation.coverage` with `trial.json` and `repeat.json`. The plan hash and validation ID include run-specific information. The repeat’s `post_validation_audit` includes per-line counts and job-level deferral reasons.
