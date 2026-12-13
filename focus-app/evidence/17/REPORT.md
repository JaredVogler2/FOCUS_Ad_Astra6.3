# Stage 17 · Pre-shift repair and search budgets

On December 13, 2026 the [two-shift trial](fleet/README.md) scheduled all 800 open jobs across 50 synthetic aircraft. With one inspector absent on the second shift, 12 jobs were already complete and 788 jobs were scheduled. All 50 aircraft retained a delivery estimate. With a mechanic absent instead, 88 jobs were deferred and eight delivery dates and costs became unknown.

The 800-job trial checks sharing, progress and commitments at fleet scale. It uses 16 jobs per aircraft and an explicit 14:30 release for the first inspection-bearing baseline jobs. The [one-aircraft trial](reuse/README.md) exercises 7,500 open jobs and a denser network. Neither trial demonstrates a 375,000-job schedule, production performance, signing or authorized display.

## Gate results

| Case | Expected | Observed |
| --- | --- | --- |
| A80 | Keep feasible prior slots and crews, re-place displaced work, run FINAL and recover from invalid repairs. Measure drift at the daily full solve. | Four of four hints kept before a part delay, two kept and two re-placed afterward. FINAL caught a damaged crew. A fresh full solve reproduced the fallback. Earlier availability changed two finishes at the full solve. |
| A96 | Report measured first-pass and search time, moves and repeatability. Warn exactly when the full first pass exceeds the policy share. | All 54 template cells finished at the move bound within the budget. The largest first pass was 5.624 seconds. The tiny-budget test triggered FIRST_PASS_OVER_BUDGET, preserved inventory and still ran FINAL. |

These checks follow the [reviewed corrections](../../docs/execution/spec_conflicts/corrections/prompts_17_PLAN_REPAIR_AND_SEARCH_BUDGET_md.md). The current gate has 11 independent checks including inventory and lineage. The additional stage 18 checks and the A79 publication sequence in stage 20 are still due. The two purposes have separate incumbents and search budgets.

## Four pre-shift commands

The table counts mapped hints outside the protected horizon. Prior assignments can include multiple segments for a single remaining phase. A zero in the deferred column applies to hints only. The worker time includes snapshot reconstruction, planning, validation and verified candidate storage. It excludes building the prior fixture and acquiring the new cut.

| Run | Shift | Purpose | Reason | Method | Hints | Kept | Reassigned | Deferred | Worker ms |
| --- | ---: | --- | --- | --- | ---: | ---: | ---: | ---: | ---: |
| [forecast](forecast-run.json) | 2 | FORECAST | REQUESTED_REPAIR | REPAIR | 4 | 4 | 0 | 0 | 2138 |
| [delay](delay-run.json) | 2 | FORECAST | AUTO_REPAIR | REPAIR | 4 | 2 | 2 | 0 | 1751 |
| [drift](drift-run.json) | 1 | FORECAST | FULL_SOLVE_SHIFT | FULL_SOLVE | 0 | 0 | 0 | 0 | 16510 |
| [execute](execute-run.json) | 2 | EXECUTABLE | AUTO_REPAIR | REPAIR | 2 | 2 | 0 | 0 | 2109 |

Each command ran with a separately prepared [forecast](forecast-cut.json), [delayed part](delay-cut.json), [daily solve](drift-cut.json) or [executable](execute-cut.json) cut. The scheduler selects the shift containing the cutoff plus 60 elapsed minutes. The example cuts are 20 minutes before shift start. An automatic daily solve runs ahead of shift 1. For shifts 2 and 3 it repairs an eligible accepted plan up to 12 hours old. A missing or stale incumbent triggers a full solve. An explicit full solve always runs from scratch with the applicable commitments.

Both repair passes pass their own validation before comparison. The first protects existing assignments, then tries later hints at the same time with the same crew. The second uses delay costs to order work. A tie keeps the first. There is no neighborhood search, delay-repair search or solver in repair mode. Each repair, including a comparison probe, also requires FINAL. Fallback shares the original deadline and records the previous attempt’s time. Failed attempts cannot alter the accepted head.

The delay for 1301 changed a conditional forecast from zero to 4,845 late minutes. The rate was $84,372.07 per day after the two full local calendar days following CS744 unload. Prorating to the minute yielded 2,725,217,861/96 cents, displayed as **$283,876.86**. Aircraft 1306 remained unresolved.

In the [recovery trial](recovery.json), removing a crew member after the two preliminary checks produced CREW_SIZE_MISMATCH. The planner recorded REPAIR_INVALID and independently validated the new full solution. The decision digest matched a direct full solve. In a separate earlier-release trial, two deliveries moved by up to 3,070 minutes. Both alternatives left the same aircraft unresolved, 1306. The full solve recovered **$111,617.22** of controllable known exposure. The ordinary shift 1 comparison in the table had no change.

In the mechanic trial eight committed inspections would start before production ended. The [commitment rules](../../../prompts/16_COMMITMENTS.md) and [independent check](../../../prompts/18_INDEPENDENT_VALIDATOR.md) leave an unsafe commitment unplaced. The 80 resulting dependent deferrals preserve their causes. This trial does not establish that later inspection capacity was exhausted. Work finished with only inspection pending is a separate handoff gap.

The [qualified backup trial](fleet/Contingency.md) kept the same prior plan, completed work and absent mechanic. A new synthetic source record for a fourth available mechanic with the required qualification restored all eight original start times with alternate crews. The scheduler kept all 950 later hints and produced all 50 estimates. This is a separate staffing scenario. No qualification was inferred or added by the scheduler.

The [handoff analysis](fleet/handoff.json) assumes the shift followed the candidate. At the last observation before shift 3, eight jobs in the inspector trial and three in the mechanic trial would have finished production without completing inspection. The existing in-progress contract requires positive remaining production minutes. A later scheduling run needs sourced production completion and outstanding inspection state to distinguish this case from completed work or unknown progress. Neither case ran a third solve.

The local regression run during integration passed 2,601 tests with 30 skips. After the final receipt changes the stage gate passed 47 tests, the related suites passed 64 tests and a targeted worker run passed 15 tests. These counts overlap. No SQL objects changed in this stage.

## Search budget

The [study](search_budget.json) tested three synthetic template fleets at 30, 60 and 120 seconds with 0, 3 and 10 moves, zero delay-repair attempts and the optional solver disabled. Every cell completed with zero violations and zero required skips. The 54 cells took 146.461 seconds in three processes, with the slowest individual solve taking 28.657 seconds.

Costs are controllable known amounts in USD at the 30-second budget. Times are maxima across each group of nine runs and may come from different cells. The last columns count aircraft whose cost remains unknown.

| Fleet | Purpose | 0 moves | 3 moves | 10 moves | First pass ms | Search ms | Min unknown | Max unknown |
| --- | --- | ---: | ---: | ---: | ---: | ---: | ---: | ---: |
| demo | EXECUTABLE | $0.00 | $0.00 | $0.00 | 63 | 165 | 2 | 2 |
| demo | FORECAST | $0.00 | $0.00 | $0.00 | 56 | 197 | 1 | 1 |
| scale_51 | EXECUTABLE | $204,160.71 | $204,160.71 | $204,160.71 | 1688 | 7823 | 10 | 10 |
| scale_51 | FORECAST | $204,160.71 | $204,160.71 | $204,160.71 | 2078 | 9258 | 4 | 4 |
| scale_100 | EXECUTABLE | $183,415.74 | $183,415.74 | $183,415.74 | 5545 | 21765 | 20 | 20 |
| scale_100 | FORECAST | $205,444.20 | $205,444.20 | $190,455.76 | 5624 | 22453 | 6 | 6 |

At 100 aircraft the forecast saved **$14,988.44** with 10 moves while the same six costs remained unknown. The demo has no controllable exposure and was excluded from the decision. The two other fleets have different sizes, seeds and customer mixes. For each purpose, all six comparable pairs at the same move bound reproduced their decisions when the budget doubled from 30 to 60 seconds.

**DEC-34 remains open.** The 1% stopping rule suggests 30 seconds and up to 10 moves for both purposes within this experiment. This does not select a budget for production. The test cannot show what a larger move bound, the production mix, different roster stress or the full processing chain will require. Fixture defaults remain intact. The target remains 900 seconds from the earlier of first pull and cut through authorized display, with the forecast following executable acceptance and finishing at least ten minutes before the next cut.

The [owner-rate](control-owner.json) and [flat $100,000](control-flat.json) controls added 32 runs over five and ten aircraft, two purposes, 0 or 3 moves and 0 or 2 allowed delay repairs. No delay repairs were attempted. Aggregate assignment counts, late minutes, travel and overtime matched across prices. Pricing enters the decision digest, so a different digest alone cannot demonstrate redispatch.

## Reproduce

Run from the application directory with the development environment installed. Use fresh directories because the study refuses to overwrite a report.

```bash
. .venv/bin/activate
python -m pytest -q tests/unit/test_planning_mode.py tests/integration/test_plan_repair.py tests/integration/test_search_budget.py
python -m pytest -q tests/unit/test_slot_reuse.py tests/integration/test_repair_hints.py tests/integration/test_prior_assignments.py tests/integration/test_optimizer_limits.py tests/integration/test_max_pipeline.py tests/integration/test_path_rejection.py tests/integration/test_commitment_worker.py
export FOCUS_ROLE=app
export FOCUS_RUNTIME_DIR="$(mktemp -d)"
python -m evidence.17.previous_shift "$FOCUS_RUNTIME_DIR" --purpose FORECAST --shift 2 > "$FOCUS_RUNTIME_DIR.json"
source_run=$(python -c 'import json,sys;print(json.load(open(sys.argv[1]))["source_run"])' "$FOCUS_RUNTIME_DIR.json")
policy=$(python -c 'import json,sys;print(json.load(open(sys.argv[1]))["policy"])' "$FOCUS_RUNTIME_DIR.json")
python -m focus.cli schedule --source-run "$source_run" --policy "$policy" --purpose FORECAST --planning repair
python -m evidence.17.fleet.contingency
python -m evidence.17.fleet.handoff
python -m evidence.17.recovery
out="$(mktemp -d)"
python tools/search_budget_study.py --fleets demo,scale_51,scale_100 --purposes EXECUTABLE,FORECAST --budgets 30,60,120 --moves 0,3,10 --workers 3 --out "$out/search_budget.json"
for type in owner flat; do python tools/search_budget_study.py --fleets scale_5,scale_10 --purposes EXECUTABLE,FORECAST --moves 0,3 --repairs 0,2 --budgets 30 --rates "$type" --workers 2 --out "$out/control-$type.json" || exit 1; done
```

For the delay case add `--late-part` to preparation and request `--planning auto`. For drift select shift 1 and auto. For the executable run set both purpose arguments to EXECUTABLE and request auto. Repeat preparation for each fresh directory. See the [fleet reproduction](fleet/README.md) and [reuse comparison](reuse/README.md) for the larger experiments. IDs incorporating execution timings or worker identifiers vary between runs. Compare decisions, coverage and reason counts.
