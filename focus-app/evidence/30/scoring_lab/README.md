# Synthetic scoring checks

The registered studies and archived examples use the historical `grading-demo-v1` control, including
80/20 attainment and adherence, the old manual excusal rules and a sequence charge based on net demand.
All arms run under that bundle from the first scheduling cut. The simulator defaults to
`grading-demo-v2` with 60/40 weights, verified automatic relief and a sequence charge based on work
planned before relief. A new run under v2 changes several rules at once. To isolate the effect of
weights, use the calibration grid on a single run. Calibration checks its policy against the frozen
goals and every team-shift. The registered studies reject v2 data and mixed revisions.

The lab is read-only with respect to performance records, publication and policy. A score comparison starts with the stored grading policy and reconstructs the canonical result. It stops on a score, status or component discrepancy. Team-weeks use summed components, with each shift's own line criticality preserved. Unavailable inputs stay unknown.

## Measured

- [Axiom checks](axioms/AXIOMS.md) cover 20 registered variations from SC0 through SC9 and 11 properties. Each method ran on 42 inputs including 21 that mix tiers, aircraft, relief, and criticality. Eleven variations passed all properties and the other nine exhibited the specified failures. Passing an axiom screen alone cannot justify changing the grading policy.
- [Stored demonstration](calibration/calibration.json) covers three synthetic team-shifts on October 26, 2026. Two had demonstration scores and one was unknown. The combined shift score stayed unknown.
- [Simulation calibration](calibration-sim/calibration.json) reflects two days of reduced synthetic work on three aircraft. Six production teams and QA yielded 42 team-shift records. Eighteen had demonstration scores, 24 were neutral, and none was graded against a late plan. The sample spans only one week. There are no consecutive weeks for estimating stability.
- [Earlier three-aircraft diagnostic](reduced/paired-check.json) records two separate executions with six behavior presets, a 20-minute cut lead, 16 baseline and 8 rework tasks per aircraft, and no search moves or repairs. There were eight deliberate skips. Neither discretionary out-of-sequence starts nor escaped defects occurred. This is insufficient for the archetype acceptance checks. The two runs shared the same facts digest and decision measurements. The [first](reduced/receipt-2.json) and [second](reduced/receipt-1.json) Python source fingerprints differed during ongoing development, so both receipts are retained. This is a cross-revision comparison. It does not demonstrate a repeat on one clean commit.
- [Earlier three-aircraft re-scoring diagnostic](reduced/grid-summary.json) exercised 20 methods in 12 environments using only the second reduced run. Four pooled, non-neutral production team-weeks contributed to each comparison. No full experiment or paired best-response estimate came from this run.

## Ten-aircraft diagnostic

[First execution](reduced-smoke/first.json) and [independent replay](reduced-smoke/replay.json) used the smoke fleet, 12 production teams plus QA, three days, fleet seed 101 and run seed 20261101. Each aircraft had 16 baseline and 8 rework tasks. The reduced switch limited this check to executable plans with zero optimizer moves or repairs. Both executions ran in one Python process with a new temporary database for each. The recorded source and lab fingerprints identify a development checkout with uncommitted changes. This is a scoring experiment with simulated shift times.

- Each execution produced nine plans, 117 team-shift evaluations and 156 frozen units. The lab matched each FINAL check to its decision, snapshot and policy and inspected all 15 required validation groups. All plans had zero violations and zero required skips.
- The two executions had identical facts, database bytes, decision digests and measurement summaries. The first call took 45.223 seconds and the replay took 32.767 seconds. The wall times cover the simulator call only. Neither includes an operational database publication or an authorized dashboard read.
- TB2 deliberately skipped 150 of 325 planned standard person-minutes (46.2%, outside its 24–30% target). TB3 showed no observed priority inversions. TB4 had zero discretionary violations and TB8 had zero escaped defects. The run cannot satisfy the behavioral acceptance test.
- [Re-scoring summary](reduced-smoke/grid-summary.json) identifies the replay used for the grid. Six non-neutral production team-weeks contributed to each of 240 comparisons (20 variants × 12 environments). Re-scoring a single mixed assignment supplies no matched experiment arms.

## Open evidence

The [decision review](DECISION_REPORT.md) records SG1 only. SG2–SG6 have no qualifying measurements. The full-density tiny and smoke runs, EX1, EX2, EX4–EX6, their dependent EX3 and EX7 analyses, hold-out confirmation and a blinded company pilot remain outstanding. Neither the reduced workloads nor their observed scores can establish crew performance, grade thresholds, accuracy of an incentive model or a delivery-time target. The safety stop, recovered capacity and tiered substitution proposals remain isolated in the lab.

The earlier three-aircraft receipts use version 1 and are retained for historical context. The ten-aircraft receipts use version 3. It adds explicit replay proof and an audit of plan coverage, frozen membership and score bindings to version 2's database digest. Only version 3 caches are admitted for new comparisons. A grading policy that adopts any OD-21 Part B proposal requires a new study baseline before the current contrasts may be used. Rebuild the trial in a fresh directory if using a different simulator revision. The implementation includes a Holm correction helper but the exploratory tables do not perform confirmatory multiple-testing analysis.

## Reproduction

From the application root, activate the pinned verification environment. Use a fresh directory for the following reduced checks. Full-density runs omit the diagnostic switch and require a separate compute budget.

```bash
python -m pytest -q tests/scoring_lab tests/unit/test_scoring_candidates.py tests/integration/test_scoring_tools.py
python -m tools.scoring_lab axioms --candidates all --out runtime/lab-check/axioms
python -m focus.sim.runner --grading-policy-id grading-demo-v1 --aircraft 3 --team-count 6 --days 2 --db runtime/lab-check/floor.db --seed 3 --baseline-tasks 16 --rework-tasks 8 --horizon-days 38 --max-moves 0 --max-repairs 0
python tools/calibrate_scores.py sim runtime/lab-check/floor.db --lead 20 --out runtime/lab-check/calibration-sim
python -m tools.scoring_lab simulate --spec tools/scoring_lab/specs/smoke.yaml --workers 1 --reduced-diagnostic --out runtime/lab-check/studies
cp runtime/lab-check/studies/smoke/*/receipt.json runtime/lab-check/first.json
python -m tools.scoring_lab simulate --spec tools/scoring_lab/specs/smoke.yaml --workers 1 --reduced-diagnostic --out runtime/lab-check/studies --rerun
cp runtime/lab-check/studies/smoke/*/receipt.json runtime/lab-check/replay.json
python -m tools.scoring_lab metrics --facts runtime/lab-check/studies --candidates all --env all --out runtime/lab-check/metrics
python -m tools.scoring_lab decide --prereg tools/scoring_lab/preregistration.yaml --metrics runtime/lab-check/metrics --out runtime/lab-check/DECISION_REPORT.md
```

A single invocation with `--rerun` in an empty directory executes both passes and retains the first digest, decision list and wall time inside the replay receipt. The commands above split the passes to retain both receipts. The full-density behavioral and deterministic replay checks are available separately via `python -m pytest -q tests/scoring_lab/full_tiny.py`.

For the stored calibration, point the fixture reader at a completed manufacturing demo with its October 26 evaluation loaded. Use the same grading bundle that issued the goals. The historical example below expects a v1 publication. For a current demo, omit the grading override.

```bash
FOCUS_GRADING_POLICY_ID=grading-demo-v1 FOCUS_ROLE=web python tools/calibrate_scores.py store --from 2026-10-26 --to 2026-10-26 --lead 20 --out runtime/lab-check/calibration
```

For a separately budgeted study, run each of the five main specifications without the diagnostic switch, using the same simulator revision and a fresh output directory. The best-response command writes additional EX3b YAML files for sufficiently supported strategies, grouped by identical behavior across team sizes. The listed cases are proposed runs. Producing a YAML file does not measure the equilibrium.

```bash
for spec in ex1_rescore_grid ex2_twins ex4_reliability ex5_fairness ex6_safety
do
  python -m tools.scoring_lab simulate --spec "tools/scoring_lab/specs/$spec.yaml" --workers 1 --out runtime/lab-study/studies || exit 1
done
python -m tools.scoring_lab metrics --facts runtime/lab-study/studies --out runtime/lab-study/metrics
python -m tools.scoring_lab best-response --twins runtime/lab-study/studies/ex2 --out runtime/lab-study/responses
python -m tools.scoring_lab decide --prereg tools/scoring_lab/preregistration.yaml --metrics runtime/lab-study/metrics --out runtime/lab-study/DECISION_REPORT.md
```

Synthetic evidence only. The private retrospective and pilot entry points require company-only sources. They refuse output paths in the repository and return data unavailable until those sources are connected.

## Full-density attempt on 258fffd

[Console receipt](attempt-258fffd.jsonl) from a clean synthetic checkout, 20 December 2026. The axiom run covered 20 variations and matched the control. The full tiny run from the checked-in spec with one worker and `--rerun` exited 2 at the simulation admission gate. No study result was admitted. The original temporary database was automatically discarded, so the specific failed assertion cannot be inferred from the exit code. Smoke was downstream of that command and did not start. Preserve failed proof details on retry. No experiment, replay or policy change follows from this attempt.

### Rejection retention

The lab now writes a new `rejection-*.json` for each failed execution or replay before the temporary database closes. The report contains the design and source hashes, elapsed time, worker peak memory, and committed plan counters including the actual stop and repeatability flag. A missing database or unreadable counter table produces null. Neither exception text nor raw scoring data is copied. A failure never replaces a prior receipt and remains unavailable to the recursive study loader. The normal output still requires all checks. The 33 admission tests passed including deadline, repeated failure and before-creation cases.

## Default deadline and separate fixed-work trial

[Clean 7b5823b rejection](tiny-7b5823b.rejection.json), full 3-aircraft, two-day profile. All twelve plans recorded independent final checks with zero violations and zero required skips. All four full solves ended on their 30-second deadline. All eight repairs ended in repair mode. The run took 761.347 seconds with a worker peak of 718 MiB. No cache entry, repeatability pass or score comparison was accepted.

For a separate **offline** replay use the additional monotonic guard below. The configured move and repair bounds, grading control, purpose split, planning mode and disabled optional solver stay in place. Each full solve must complete the configured 400 moves or exhaust applicable proposals, with up to 20 delay repairs. A repair has no neighborhood. Every selected plan must still have independent FINAL validation. A deadline remains a failed experiment. The guard is recorded in the simulator profile and cache key. Replay checks the work trace alongside decisions, facts, database bytes and the audit. Mixing guard settings is rejected. Metrics keep the override diagnostic and cannot clear SG2–SG6. Omit the override for the ordinary control.

```sh
python -m pytest -q tests/scoring_lab/test_work_guard.py tests/scoring_lab/full_work.py tests/scoring_lab/test_experiment_admission.py tests/integration/test_scoring_tools.py
PYTHONHASHSEED=1 python -m tools.scoring_lab simulate --spec tools/scoring_lab/specs/tiny.yaml --workers 1 --work-guard-seconds 36000 --out "$out/long"
PYTHONHASHSEED=2136 python -m tools.scoring_lab simulate --spec tools/scoring_lab/specs/tiny.yaml --workers 1 --work-guard-seconds 36000 --rerun --out "$out/long"
```

53 tests passed including a small mechanical check. Initial testing exposed the distinction between a zero neighborhood in repair mode and the configured full solve. The corrected test exercised two 400-move solves, each with 402 validations, plus four repairs. It makes no claims about the registered study outcomes.

## Full ten-aircraft smoke study, December 20

The [clean 7b5823b attempt](smoke-7b5823b.rejection.json) used the unmodified three-day smoke design, nominal floor, ten aircraft, 12 production teams and QA. It ran for 7,947.999 s, with peak worker RSS of 1,793 MiB on the shared four-CPU host. The CLI returned 2 and preserved the rejection. The independent validators found zero violations and zero required skips on all 18 plans. The three executable and three forecast full solves reached DEADLINE with repeatability false. The twelve second- and third-shift repairs finished in REPAIR mode. No row in this attempt is eligible for calibration, comparisons or parameter selection. Retain v1 for historical controls, keeping the active v2 demonstration separate.

The [check](test_deadlines.py) compares the experiment and grading hashes, every purpose in order, decision identities and stop reasons with the tiny and smoke rejections. The 53-test combined selection also exercises incomplete inputs, policy admission and the separate fixed-work guard. From the indicated clean synthetic checkout, using a fresh private output directory, reproduce the design with

```sh
python -m tools.scoring_lab simulate --spec tools/scoring_lab/specs/smoke.yaml --workers 2 --out "$out/lab/retry"
```

Run the verification from the current working revision with

```sh
python -m pytest -q --tb=short evidence/30/scoring_lab/test_deadlines.py tests/scoring_lab/test_work_guard.py tests/scoring_lab/test_experiment_admission.py
```

A deadline can vary by host. Every incomplete attempt stays outside the registered evidence set. These counts demonstrate a failed timing condition and successful rejection, with no threshold or policy change.
