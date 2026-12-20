# Search budget and schedule quality

**DEC-34 remains open.** Keep the [fixture policy](../../fixtures/policies/rebuild-v1.json) unchanged. On the full-density synthetic cut, the executable first pass alone exceeded the 420-second scheduling target. Increasing the search budget cannot recover that time. No measured configuration qualifies for production.

## What the controls mean

| Setting | Fixture default | Stage 17 template proposal, `open_decision` | Stage 30 dated fleet trial |
| --- | ---: | ---: | ---: |
| `optimizer.budget_seconds_by_purpose` for executable / forecast | 30 / 30 | 30 / 30 | 30 / 30 |
| `optimizer.max_neighborhood_moves` | 400 | 10 | 0 |
| `optimizer.max_repairs` | 20 | 0 | 20 |
| Optional solver | Off | Off | Off |

A [full solve](../../focus/engine/max/optimizer/orchestrator.py) always evaluates a neutral schedule and a second schedule ordered by cost of delay. Each passes independent checks before comparison. The first-pass warning threshold is 50% of budget, or 15 seconds here. A zero move limit disables only neighborhood search. Delay repairs may still run. `MOVE_LIMIT` proves neither timeliness nor optimality.

[Shift repair](../../evidence/17/REPORT.md) preserves feasible accepted slots and crews. It runs two validated passes without improvement search. Automatic planning uses a full solve for shift 1 and can repair a compatible plan up to 12 hours old for later shifts. An invalid repair triggers a full solve under the original deadline. In the [early kit receipt test](../../evidence/30/dated/shift_changes.md), the executable gained an on-time finish while the repaired forecast retained $83,388.35 of exposure. A separate full forecast found zero late cost on that cut.

## Measured results

**Stage 17.** The [54 template runs](../../evidence/17/search_budget.json) covered the demo and 51- and 100-aircraft fleets, both purposes, 30/60/120 seconds and 0/3/10 moves. All reached the move bound with zero violations or required skips under the 11 checks then available. The longest first pass took 5.624 seconds. At 100 aircraft and 1,400 jobs, ten moves at 30 seconds reduced forecast controllable cost from $205,444.20 to $190,455.76 with the same six unknown aircraft. Doubling time at fixed move limits left decisions unchanged. The demo had no controllable cost and contributed no budget recommendation. The [owner-rate](../../evidence/17/control-owner.json) and [flat-rate](../../evidence/17/control-flat.json) controls matched aggregate assignments, lateness, travel plus waiting and overtime in all 16 pairs. Neither tried a delay repair.

**Stage 30.** The [dated file trial](../../evidence/30/dated/50/native.json) covered 50 aircraft, 214,697 released jobs and 956,932 edges. Both plans passed FINAL with zero violations or required skips. Neither attempted an improvement move or delay repair. Economic redispatch still improved both plans.

| Result | Executable | Forecast |
| --- | ---: | ---: |
| First pass | 665.643 s | 2,082.847 s |
| Subsequent search | 0.604 s | 0.000 s |
| Jobs placed | 70,143 | 214,697 conditional |
| Aircraft with unknown cost | 40 | 0 |
| Neutral → selected | 718,845 → 475,635 travel and wait minutes | $12,903,161.38 → $12,533,252.70 controllable cost |

Economic redispatch reduced forecast exposure by **$369,908.68 (2.87%)** at identical coverage. This estimate assumes parts arrive and predecessors finish as scheduled. Dispatch still requires observed readiness. This first cut had no prior commitments and lacked individual tool availability data. The [file intervals](../../evidence/30/dated/README.md#elapsed-time-in-the-file-benchmark) totaled 5,157.150 seconds from pull through both validations, excluding publication and display.

## December 20 recheck plan

The [production-shaped file suite](../../evidence/30/scale_recheck/README.md#production-shape) reached all four FINAL results per size on one and five aircraft. Both engines stopped at deadlines. The five-aircraft executable first passes alone took 285.984 s and 231.383 s on a shared machine. The full rotating study has 2,160 independent solves (three sizes, three seeds, two purposes, six budgets, five move limits and four repair limits). The original in-memory mode loses finished cells on interruption.

### Resuming the serial study

The optional [journal](../../focus/simulation/budget_checkpoint.py) records the exact configuration, clean checkout, package and source hashes, CPU profile, Python hash seed and ordered test cells. It requires one serial writer. A completed cell includes its immutable FINAL validation, coverage counts and reasons, snapshot and policy bindings, exact amounts, search stops and costs. A fresh context and solver run are required for every new cell. The first pair uses the configured limit of 400 moves and 20 repairs. All other bounds remain separate diagnostics.

Run on a clean, pinned checkout with the verification environment. Use a private output directory outside the checkout with sufficient space for the full fleet.

```sh
export PYTHONHASHSEED=42
nice -n 8 python tools/search_budget_study.py --shape production --fleets rotating_fleets \
  --aircraft 10,25,50 --purposes EXECUTABLE,FORECAST --budgets 30,60,120,240,480,960 \
  --moves 400,0,3,10,40 --repairs 20,0,2,5 --rates owner --workers 1 \
  --checkpoint "$out/owner.sqlite" --out "$out/owner.json"
```

After interruption, rerun the same command on that same revision and environment. The log counts committed results. SQLite commits the receipt and new event hash together. A missing terminal event records an interrupted session. A failed attempt leaves a controlled code. The reader checks the ordered hash chain, reconstructs the validation record and verifies its binding and coverage. The hashes detect accidental damage, with no assertion of independent signing. Protect the database and its files as a unit. Preserve a damaged copy and start a separate study if it cannot be authenticated.

Complete fleets are replayed from their verified receipts. A partially measured fleet is readmitted, and its full cut metadata must still match before the first missing cell runs. Load is measured again and charged to each subsequent solve. Elapsed time is the sum of observed session intervals. Offline time and unobserved tails of interrupted attempts are unknown. A complete report requires every matrix cell. The command publishes it by linking a fully flushed file without overwriting an existing output. A retry after a lost report can use a new report filename with the same journal. Omit `--checkpoint` for the original in-memory mode, including multiple workers. No scheduler settings or policy file changed.

[Recovery tests](../../tests/integration/test_budget_checkpoint.py) exercise changed sources, rates and axes, interruptions after a successful cell, a second writer, damaged interior or tail events and invalid completed results. All 11 initial tests passed. Adding the full validation record then broke the existing multi-process result transfer because frozen mappings cannot pass through the worker queue. Transferring canonical data and decoding the typed receipt restored that test. The corrected combined run passed 106 checks including the policy suite. Lint and import checks passed. A [clean recovery rehearsal](../../evidence/30/budget_recovery/README.md) then matched 32 resumed cells to fresh observations, including every exact cost and unknown identity. The 2,160-cell production study has no verified recommendation.

## What would justify a production budget

Nine [reduced SQL cycles](../../evidence/30/dated/README.md#sql-trial-with-rust-and-verified-input-reuse) reached authorized display in 196.006–343.077 seconds with 3,040 jobs. Three [full-density SQL attempts](../../evidence/30/dated/README.md#sql-deadline-at-full-density) reached the 900-second limit during acquisition before scheduling. Recheck cold start, recovery and repeat from the earlier of first pull and cut through authorized display, with the executable ready by shift start.

Run the [rotating study](../../../prompts/30_SIMULATION_SCALE_PERFORMANCE.md#64-search-budget-study-dec-34) on 10, 25 and 50 production-shaped synthetic aircraft and repeat on dated release cuts. The [study tool](../../tools/search_budget_study.py) currently supports template and production shapes. Compare like-for-like coverage, commitments and rates. Reserve at least 150 seconds for executable improvement within 420 seconds including load. End forecast search at least ten minutes before the next cut. Stop increasing time when doubling saves less than 1% on every comparable fleet. Prefer the largest tested bounds that reach the move limit on time in at least 95% of runs without exceeding the available window.
