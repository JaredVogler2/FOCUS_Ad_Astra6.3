# Progress

Every session starts by reading this file and `STATUS.json`, and ends by updating both. The owner's words are in
[`OWNER_REQUIREMENTS.md`](OWNER_REQUIREMENTS.md) (verbatim, dated); app-level decisions in [`DECISIONS.md`](DECISIONS.md);
specification inconsistencies in [`SPEC_CONFLICTS.md`](SPEC_CONFLICTS.md); the reconciliation of the owner's brief of
2026-12-04 in [`BRIEF_RECONCILIATION.md`](BRIEF_RECONCILIATION.md); the answer to the owner's economics addendum of the
same day in [`BRIEF_ADDENDUM_2026-12-04_ECONOMICS.md`](BRIEF_ADDENDUM_2026-12-04_ECONOMICS.md).

## Freeze an offline critical-ratio screen and its paired controls · 2026-12-20

The full dispatch replay, resident binding, scoped SQL and paired reader selection passed 119 tests on 063fd09. [The literature review](../../evidence/30/algorithm_discovery/REVIEW.md) screens five deterministic alternatives. The [registered comparison](../../evidence/30/algorithm_discovery/PROTOCOL.md) keeps the existing placement, proofs, protections and objective under a separate offline method identity. Development controls restored the immutable source, completed a cold 400-move solve and accounted for 21 commitment outcomes in automatic repair. Fixed an integer skip-count reporting error, confusion between configured and actual repair work, and a test import. Ruff, actionlint and architecture imports passed. All 77 selected evidence tests passed, 12 for this experiment. No method is qualified. Synthetic data only. Production, stress, scoring, display and the wider acceptance gates remain open.

On a fresh clean worktree at this checkpoint, from focus-app run `PYTHONHASHSEED=1 taskset -c 3 python -m evidence.30.algorithm_discovery.study /workspace/receipts/algorithm/registered-v1 noise` first. Review the three control/control pairs per primary purpose. Only for complete controls run the same command with `pairs`, then `replay`. Preserve failures. Recompute price, protection, fixed-work and clock decisions from every attempt. Inspect /workspace/discovery-base.log and /workspace/receipts/algorithm/rescue.json for the 728-job control. Monitor `tail /workspace/{dispatchall,activation,resident,production,bounds,readiness,worklong,smoke,ci-fixed,localci,floor14}.log` and `gh pr checks 1`. Verify the 14-day demonstration pair under /workspace/receipts/floor14-{1,2136}. Compare validated per-shift decisions, protected jobs, exact late cost and scoring on both histories. Review /workspace/receipts/resident with the matched observer before drawing conclusions. When memory permits, verify `ps -p 36158 -o state,args` names only the paused synthetic bounds loop including 200000. Resume that shell with `kill -CONT 36158`. If unavailable, use a clean 258fffd checkout, fresh output and `PYTHONHASHSEED=42 taskset -c 2 python tools/benchmark.py --suite released --sizes 50 --released-jobs 200000 --runtime-limit 7200 --out /workspace/receipts/released-200000`. Finish 06 before 07–12. Keep Stage 31 gated.

## Evict failed dispatch reads and reauthenticate isolated retries · 2026-12-20

[Hosted checks](../../evidence/30/ci_recovery/README.md) resumed. Both ae926e0 events passed 16 jobs each and failed one unchanged dispatch test each. Reproduced the failure. A corrupt isolated read now discards both cuts before retry. Fresh authorization binds the role, process, thread, scope, repositories, policy set and SQL factory. Active resident and board failures abort. The original and ten new tests passed. Broader dispatch checks are running. [Calibration](../../evidence/30/floor_admission/README.md) at clean 6d7d71b reproduced both SQLite hashes and the unmodified 42 observations, then rejected six damaged copies. [150,000 jobs](../../evidence/30/scale_recheck/README.md) on clean 258fffd took 3,445.284 s. Both purposes passed FINAL with complete inventory but exhausted their deadlines before a move. The 103,598 executable blockers and all 150,000 conditional jobs remain distinct. All 65 selected evidence tests passed. The 14-day reduced simulation is running under two hash seeds in sequence. Neither run replaces full-density or configured-policy evidence.

Check /workspace/dispatchall.log for the complete `PYTHONHASHSEED=2136 python -m pytest -q --tb=short tests/integration/test_dispatch_replay.py tests/integration/test_scoped_sql_payload.py tests/integration/test_cycle_replay.py tests/integration/test_resident_binding.py tests/integration/test_dispatch_accepted.py tests/integration/test_paired_replay.py tests/bench/test_benchmark_session.py` result. Predeclare the offline control and first alternative from /workspace/discovery/focus-app/evidence/30/algorithm_discovery/REVIEW.md. Monitor `tail /workspace/{dispatchall,activation,resident,production,bounds,readiness,worklong,smoke,ci-fixed,localci,floor14}.log` and `gh pr checks 1`. Verify the 14-day demonstration pair under /workspace/receipts/floor14-{1,2136}. Compare validated per-shift decisions, protected jobs, exact late cost and scoring on both histories. Review /workspace/receipts/resident with the matched observer before drawing conclusions. When memory permits, verify `ps -p 36158 -o state,args` names only the paused synthetic bounds loop including 200000. Resume that shell with `kill -CONT 36158`. If unavailable, use a clean 258fffd checkout, fresh output and `PYTHONHASHSEED=42 taskset -c 2 python tools/benchmark.py --suite released --sizes 50 --released-jobs 200000 --runtime-limit 7200 --out /workspace/receipts/released-200000`. Finish 06 before 07–12. Keep Stage 31 gated.

## Require complete validated floor evidence before calibration · 2026-12-20

[Calibration admission](../../evidence/30/floor_admission/README.md) now checks plan and grade history in one SQLite read transaction. Each expected shift, current purpose, linked FINAL digest, required check, inventory, incumbent, and frozen earning unit must reconcile. An invalid simulated plan no longer yields a complete study. Rejected shifts preserve existing obligations, withhold unobserved grades and avoid stale forecast amounts. The first fault test assumed the wrong shift held promises, and the first goal check used the draft instead of the frozen digest. Both were corrected against the recorded units. All 147 selected tests passed on the complete change set, including concurrent mutation, a zero-work interval, new arrivals and failed execution. Both undamaged copies kept 42 results, with exact aggregate parity against 82bfd92. Six failed inputs rejected. Full registrations, long simulation, complete scale and display receipts remain open. The prior local CI manager/fixture subset passed 34 on a targeted rerun. Investigate the earlier full-run failures when their traces finish.

From a clean checkout at this commit run `PYTHONHASHSEED=42 python -m evidence.30.floor_admission.verify /workspace/receipts/verified-floor`. Check each receipt against control-82bfd92.json. For the separate 14-day dynamic demonstration use a new private directory per process, `python -m focus.sim.runner --aircraft 50 --days 14 --cs722 --release-lead-days 30 --baseline-tasks 16 --rework-tasks 8 --horizon-days 70 --max-moves 0 --max-repairs 0 --seed 2601027 --db "$out/fleet.db"` under hash seeds 1 and 2136, then `python tools/calibrate_scores.py sim "$out/fleet.db" --lead 20 --out "$out/calibration"`. This reduced diagnostic cannot count as a full-density or timing result. The default 50-aircraft case and 135,000-job primary remain separate. Keep the algorithm study offline in /workspace/discovery. Monitor /workspace/{activation,resident,production,bounds,readiness,worklong,smoke,ci-fixed,localci}.log and /workspace/receipts. The 150k worker continues. Its launch shell alone is paused to queue 200k while the 135k observer uses RAM. Once there is headroom check `ps -p 36158 -o state,args` for the synthetic 120000 150000 200000 loop then `kill -CONT 36158` only for that matching process. If unavailable use a clean 258fffd checkout and `PYTHONHASHSEED=42 taskset -c 2 python tools/benchmark.py --suite released --sizes 50 --released-jobs 200000 --runtime-limit 7200 --out /workspace/receipts/released-200000` with fresh output. Check `gh pr checks 1`, finish 06–12 and Stage 30 before Stage 31.

## Preserve the standalone calibration admission defect before sharing the lab audit · 2026-12-20

At clean 82bfd92 two runs of the small simulation agreed on their receipts. The standalone calibration reader accepted all six corrupted copies, even when all validation records were removed. [Reproduction](../../evidence/30/floor_admission/README.md). This affects standalone synthetic research. The registered lab has separate controls. Keep both outside operational scheduling. The ae926e0 local parity retry passed, and at the last hosted check 14 of 18 jobs had passed with four running.

In /workspace/floor/focus-app, share plan, inventory and goal admission with `read_sim`, preserve v1 registration and v2 calibration separation, and add missing-record and forged-evidence tests. Run `python -m pytest -q --tb=short tests/scoring_lab tests/integration/test_fleet_simulation.py` and compare /workspace/receipts/recheck-floor unchanged vs altered copies. Monitor /workspace/{activation,resident,production,bounds,readiness,worklong,smoke,ci-fixed,localci}.log and /workspace/receipts. The 150k worker continues. Its launch shell alone is paused to queue 200k while the 135k observer uses RAM. Once there is headroom check `ps -p 36158 -o state,args` for the synthetic 120000 150000 200000 loop then `kill -CONT 36158` only for that matching process. If unavailable use a clean 258fffd checkout and `PYTHONHASHSEED=42 taskset -c 2 python tools/benchmark.py --suite released --sizes 50 --released-jobs 200000 --runtime-limit 7200 --out /workspace/receipts/released-200000` with fresh output. Check `gh pr checks 1`, finish 06–12 and Stage 30 before Stage 31.

## Verify the fixed-scope SQL acquisition comparisons · 2026-12-20

All eight arms on clean c698d26 matched every field of all 46 feed records. The four spooled runs each processed 39,023 rows through 24 datasets. Peak source-worker RSS was 580 MiB throughout. The edit exchange was larger than full on this fixture and no variant won both comparisons or lowered median combined time. Retain full capture. [Packet and limitations](../../evidence/30/verified_refresh/README.md). The disposable SQL Server 2022 installation passed 56 checks and the selected source replica groups passed 140. 149 additional local checks passed. Full downstream parity and primary timing remain unproved.

Inspect /workspace/receipts/{resident,activation,readiness} and /workspace/{resident,activation,ci-fixed,localci,worklong,smoke,bounds,production}.log. Run `gh pr checks 1` and verify the previous CI rerun against ae926e0. Measure 06 with `python -m evidence.30.partial_activation.profile released-135000 /path/to/new/directory` only if the ea5e98b job did not complete. Keep code and receipts for configured search separate from diagnostic controls. Audit floor simulation, calibration and lab registrations while the primary count runs. Then finish 06–12 and remaining Stage 30 work before starting Stage 31.

## Quantify isolated readiness reuse and prepare crew opportunity counts · 2026-12-20

On clean ae327df the two-pass probes saved 1,699 incoming edge visits per purpose with the same ordered pops, outgoing visits, validated outcomes and decisions. The five zero-move pairs won 2/5 executable and 3/5 forecast. Neither purpose beat control noise, and forecast median increased. No promotion. See [paired evidence](../../evidence/30/readiness_only/README.md) and [crew counting method](../../evidence/30/partial_activation/README.md). The first joint collection failed on duplicate module names. Renaming the new observer test restored collection. 75 targeted checks passed, then 20 evidence checks after lint. Local 45e0c5c browser replay passed 135 tests. Configured 05 search, remaining 03 SQL control, scale, lab and hosted CI are still open.

Run the brief 06 observer in a new clean checkout from this commit at focus-app with `set -e; export PYTHONHASHSEED=42; out=/workspace/receipts/activation; mkdir "$out"; for case in template production-1 released-135000; do nice -n 7 python -m evidence.30.partial_activation.profile "$case" "$out/$case"; done`. Check 03 with `python -m evidence.30.verified_refresh.packet /workspace/receipts/verified-matched evidence/30/verified_refresh/matched.json`. Then run `bash evidence/30/resident_cut/run.sh /workspace/receipts/resident` from clean 45e0c5c after SQL is free. Check `gh pr checks 1` and /workspace/{readiness,production,bounds,localci,ci-fixed,worklong,smoke}.log. Retain the incumbent, resolve 06 by its observed share before 07–12 and finish all Stage 30 gaps. Stage 31 remains gated.

## Restore the checked reader contract and centralize policy consumption · 2026-12-20

The last green historical push and PR inspected were 93731f3. Earlier hosted logs identified two genuine regressions. The 50065a7 edge comparison failed after the stream layout became mandatory. The 736ceb8 work guard read a budget directly. Local retries also exposed duplicate rule, cutoff and repair readers. Repaired dependencies without changing registry tests, policy, evidence or validation thresholds. All 199 affected checks and a second overlapping 74-check set passed. The additional CI step passed 43 evidence tests. Ruff, imports and actionlint passed. Hosted jobs at ae327df were refused at startup for account billing or spending limits.

Check PR #1, actions and the remaining jobs in /workspace/{localci,ui45,matched,readiness,bounds,production,smoke,worklong}.log and /workspace/receipts. From a new clean checkout run `python -m pytest -q -p no:cacheprovider tests --ignore=tests/ui --ignore=tests/sql` and the remaining synthetic checks in .github/workflows/focus-app-ci.yml. Keep all results from ci45 separate. After matched 03, run `bash evidence/30/resident_cut/run.sh /workspace/receipts/resident` on clean 45e0c5c, then fresh SQL CI. Measure actual partial activation opportunities for 06 before adding a branch. Continue 07–12 and all Stage 30 gaps. Keep Stage 31 gated.

## Isolate per-optimizer readiness and checkpoint complete alternating pairs · 2026-12-20

All 98 checks passed, including 22 initial differential checks and legacy combined-cache coverage. Twenty-five checks also passed on the working tree, plus Ruff and import boundaries. Each synthetic optimizer run can reuse immutable initial counts within a configurable bound. Each decode still rebuilds demand, heap and crew state. The switch defaults off. Timing benefits remain unverified. Local 45e0c5c native CI rebuilt the locked wheel after installing the missing rustfmt component. All 195 native tests and the paired verifier passed. No hosted capacity restored yet.

From this clean revision set `out=/workspace/receipts/readiness`. Use the two probe and paired commands in evidence/30/readiness_only/README.md. Preserve complete groups with --records, a separate fresh output name for any retry. Monitor /workspace/{readiness,production,matched,localci,ui45,bounds,smoke,worklong}.log and /workspace/receipts. Once 03 releases SQL, run `bash evidence/30/resident_cut/run.sh /workspace/receipts/resident` in /workspace/resident/focus-app at 45e0c5c. Measure 06 partial activation eligibility before adding any masks. Then complete 07–12, studies and coverage. Stage 31 remains gated.

## Time the original readiness setup before isolating reuse · 2026-12-20

Clean 45e0c5c, 700 jobs, four PATH gates and two FINAL checks. Readiness including initial key construction consumed 1.90–3.33 ms CPU per decode, under 1% here. This measured zero moves and zero repairs explicitly, with a 120-second guard. Preserve it only for diagnosis. One reproduction check passed. The configured production-shaped file workers started on 9f28503. The GitHub draft now records the SQL miss, differing decisions and blocked hosted CI. No experiment promoted.

Preserve pending studies. In detached /workspace/ready isolate the initial readiness experiment from existing assignment and qualification caches. Run `python -m pytest -q --tb=short tests/unit/test_decoder.py tests/unit/test_commitments.py tests/integration/test_line_precedence_decoder.py tests/integration/test_economic_steering.py tests/integration/test_plan_repair.py tests/integration/test_path_rejection.py tests/unit/test_decode_trial.py tests/bench/test_compare_decodes.py tests/unit/test_initial_readiness.py` then the matched offline studies. Check /workspace/{matched,production,localci,ui45,native45,bounds,worklong,smoke}.log and /workspace/receipts. On clean 45e0c5c run `bash evidence/30/resident_cut/run.sh /workspace/receipts/resident` after all eight matched 03 receipts. Continue 06–12 and Stage 30. No Stage 31 start.

## Reprice all 32 template decisions and both 120,000-job plans · 2026-12-20

All 16 template trials completed at clean 9f28503 with 32 valid plans, positive V1–V9 counts and no required skips. Every search reached DEADLINE. All solver-on calls timed out. Decision digests differed at 51, 150 and 300 aircraft. The 120,000-job control at 258fffd missed acquisition and scheduling targets with both searches nonrepeatable. It held 80,869 jobs and kept 40 penalties unknown. The 45e0c5c memory probe measured 65,653 bytes retained and a graph peak of 1,062,924 bytes for 102 entries. A 29-check rerun passed without warnings and regenerated the exact summary. Local actionlint, import and policy checks, schema and the fixture pipeline passed. Missing rustfmt stopped the local native run before compilation. Installed the pinned component and started a fresh build. Stage 30 remains in progress.

In clean 9f28503 focus-app run `out=/workspace/receipts; python -m focus.cli benchmark --suite production --sizes 1,5,10,25,50 --engine both --runtime-limit 10800 --out "$out/production"`. Check /workspace/{production,matched,bounds,localci,native45,ui45,smoke,worklong}.log and /workspace/receipts. After matched SQL, run `bash evidence/30/resident_cut/run.sh /workspace/receipts/resident` from clean 45e0c5c. Measure static readiness and restore costs in /workspace/ready against the existing combined trial. Test changes separately and continue 05–12. Account billing still blocks hosted CI. Stage 31 gated.

## Verify a bounded source-only precedence template across two adjacent cuts · 2026-12-20

123 checks passed after fixing policy loading in the two-cut fixture. The preparation probe compiled 102 rulesets for 2,774 prior orders and authenticated the 2,897-order target. The first probe accessed an incomplete fixture clock. Rechecking the generated timestamp fixed it. Forty admission, template and worker instrumentation checks then passed, along with Ruff, imports and shell syntax. The same business scope is now under test on clean c698d26 for 03. The 120,000-job lower bound completed with nonrepeatable search. Inspect the receipt before quoting economics. CI retries on 3d5a78c still refused at startup for account billing or spending limit. All experimental options remain off.

From a clean checkout run `python -m evidence.30.resident_cut.memory > /workspace/receipts/memory.json` and after /workspace/receipts/verified-matched completes run `bash evidence/30/resident_cut/run.sh /workspace/receipts/resident`. Reconcile /workspace/receipts/released-120000/released_120000/50/python.json and all template receipts. Check /workspace/{matched,bounds,template,smoke,worklong}.log. For 05 measure existing decode_trial frontier separately from qualification sharing before editing, run fixed-work differentials and continue briefs 06–12. Repeat CI locally against a pinned checkout. Stage 31 remains gated.

## Retain eight SQL controls and isolate the two divergent economic feeds · 2026-12-20

On clean f9c9a32 all eight SQL workers completed after 56 server checks and 140 replica test passes. Each carried 4,688 jobs. Inventory and 44 of 46 feeds matched. Different synthetic business scopes changed the economic table and operator mapping bytes. Exclude these times from comparisons. Seven packet and scope checks passed. Both draft workflows on 3d5a78c were retried after 16 hosted jobs were refused at startup for account billing or spending limits. Both spec checks and pinned local actionlint passed. Leave account settings to the owner.

From this clean checkpoint run `bash evidence/30/verified_refresh/run.sh /workspace/receipts/verified-matched fixed` then `python -m evidence.30.verified_refresh.packet /workspace/receipts/verified-matched /workspace/receipts/matched.json`. Reconcile all 46 records and keep both trials disabled. Preserve pending working tree 04 direct templates and resident runner. Run `python -m pytest -q tests/unit/test_template_pair.py tests/unit/test_template_reuse.py tests/integration/test_template_admission.py`. Monitor /workspace/{bounds,template,smoke,worklong}.log and check hosted CI. Continue 05–12 after 04. Keep Stage 31 gated.

## Bind resident reuse to an immutable verified cut and two committed leases · 2026-12-20

51 admission and census checks passed. The paired suite passed 121 and failed three pipe-session checks on an obsolete test double. Supplying real fixture services fixed all 39 session checks. The complete 124-check rerun passed along with Ruff and import checks. The frozen binding cannot retain decisions, approvals or credentials. The disposition book and job index no longer permit reassignment after sealing. Keep the resident worker opt-in pending matched SQL and browser results. The 51-aircraft deadline trials used different move counts, so they do not show parity.

Check /workspace/receipts/{verified-refresh,template,released-120000,lab} and /workspace/{verifiedrefresh,template,bounds,worklong,smoke}.log. Continue the source-only template experiment in /workspace/admission with `python -m pytest -q tests/unit/test_template_pair.py tests/unit/test_template_reuse.py`. Run isolated and resident controls on disposable SQL Server. Continue the production suite and briefs 05–12. Preserve all failures. Stage 31 gated.

## Attach the clean 5,772-test inventory to every catalog case · 2026-12-20

Clean 258fffd returned 5,707 passes, 64 SQL integration skips and one SQL benchmark skip. The dedicated SQL and UI folders were outside this invocation. JUnit produced a policy-property warning. Verified SHA-256 for all 426 files and retained counts by 2,914 distinct module and function pairs. Five receipt and index tests passed. All 182 cases now have a file-level recheck row. Eleven have no passing invocation here. Preserve partial coverage. Started the separate full template suite with the optional solver and the native wheel on clean 9f28503.

Inspect /workspace/{admretry,verifiedrefresh,bounds,template,smoke,worklong}.log and /workspace/receipts before restarting. Current SQL script runs at f9c9a32. Check 04 fixture worker with `python -m pytest -q --tb=short tests/unit/test_snapshot_replay.py tests/unit/test_admission_readback.py tests/unit/test_template_reuse.py tests/integration/test_paired_replay.py tests/integration/test_cycle_replay.py tests/integration/test_scoped_sql_payload.py tests/integration/test_resident_binding.py tests/bench/test_benchmark_session.py`. Add the versioned direct PNET trial, cold and resident SQL arms. After template runs, use `python -m focus.cli benchmark --suite production --sizes 1,5,10,25,50 --engine both --runtime-limit 10800 --out "$out/production"` on clean 9f28503. Continue mapping missing SQL and browser checks. No stage 31 work until prerequisite verification.

## Preserve primary SQL timeout and reconcile 35 projection acknowledgments · 2026-12-20

Clean 258fffd, SQL Server 2022 Developer, first sample stopped during acquire_admit at 900.109 s. Recorded 1,702,212 rows across 35 acknowledged projection writes. Snapshot storage took 517.562 s including 434.249 s for projections. Scheduler, signer and browsers were not reached. Five release evidence checks passed. Retain the missed target as a defect. No comparison, acceptance or dispatch. Local disk pressure eased when the disposable server exited. Restored all parked synthetic scratch and toolchain. All 18 earlier CI checks passed on e46a71e. Newer draft checks pending.

Check /workspace/{units,bounds,verifiedrefresh,worklong,smoke,solverinstall}.log and /workspace/receipts first. Continue isolated 04 under /workspace/admission, rerunning `python -m pytest -q --tb=short tests/unit/test_snapshot_replay.py tests/unit/test_admission_readback.py tests/unit/test_template_reuse.py tests/integration/test_paired_replay.py tests/integration/test_cycle_replay.py tests/integration/test_scoped_sql_payload.py tests/integration/test_resident_binding.py tests/bench/test_benchmark_session.py`. On a clean checkout with the separate optional solver and native wheel run `/workspace/solver/bin/python -m focus.cli benchmark --suite template --sizes 51,100,150,300 --engine both --solver both --runtime-limit 2700 --out "$out/template"` then `python -m focus.cli benchmark --suite production --sizes 1,5,10,25,50 --engine both --runtime-limit 10800 --out "$out/production"`. Preserve interrupted pairs before testing arms separately. Reserve ample transaction log space before a longer SQL diagnosis. Follow remaining 30 gates and briefs 05–12. Stage 31 gated.

## Reconcile configured 135,000-job decisions and both deadline misses · 2026-12-20

Clean 258fffd file worker, one pinned CPU, 1,882.604 s and 3,671 MiB. Both plans accounted for every job with zero violations and zero required skips. Executable scheduled 42,963, held 92,037 and kept 40 finishes unknown. All 50 forecast finishes conditional. Four independent evidence tests passed. Both first passes overran the 30 s policy budget. DEADLINE before any move makes this run ineligible. No SQL publication or signed-in timing in this receipt. Retain both prior exclusions. Stage 30 remains in progress.

From clean 258fffd focus-app set out=/workspace/receipts. For jobs in 120000 150000 200000 run `taskset -c 2 python tools/benchmark.py --suite released --sizes 50 --released-jobs "$jobs" --runtime-limit 7200 --out "$out/released-$jobs"`. Monitor /workspace/{bounds,primary-sql,units,smoke,worklong}.log and receipts. After primary SQL, run `bash evidence/30/verified_refresh/run.sh /workspace/receipts/verified-refresh` in clean f9c9a32. Continue isolated 04 in /workspace/admission. Do not start Stage 31.

## Stream fixture SQL rows once through a private checked gzip spool · 2026-12-20

167 capture, freshness, refresh and evidence checks passed, plus Ruff, import boundaries and runner syntax. Verified 4,688 orders with matching byte exports. In this fixture all prior row timestamps change. Edits cost 2,711,344 bytes versus 2,099,120 for the full file. Kept both options disabled. SQL parity and end-to-end benefit remain open. The configured 135,000 file run has returned and needs reconciliation. Primary SQL, unit and two laboratory runs continue.

Reconcile /workspace/receipts/primary-file/released_135000/50/python.json with python -m pytest -q evidence/30/released_fleet. Check /workspace/primary-sql.log and /workspace/receipts/primary-sql. Once port 16393 is free, run `bash evidence/30/verified_refresh/run.sh /workspace/receipts/verified-refresh` in a clean detached worktree. Start the released bounds, stress and 04 resident fixture study. Retain full search failures. See /workspace/{units,smoke,worklong}.log. Stage 31 gated.

## Reconcile all SQL reporting tables and verify interrupted source recovery · 2026-12-20

Clean 50065a7 passed six SQL and fixture projection checks, 10 complete 35-table reads of 78,956 rows and two receipt tests. Two forced readiness aborts left zero rows. Interrupted second cut retained version one, retried the 80,260 rows and replayed with zero extra writes. Median gains on the small comparisons were within the direct range. No trial enabled. Full file reached forecast after 1,106.484 seconds. The lead target and manager speedups remain open. Full tiny with extended offline guard and ordinary smoke are running.

Check /workspace/{primary,worklong,units,smoke,primary-sql}.log and /workspace/receipts first. Launch `PYTHONHASHSEED=42 python tools/benchmark.py --suite pipeline --workload released-135000 --sizes 50 --observe-board --engine native --runtime-limit 900 --out "$out/primary-sql"` on clean 258fffd in a new 4,096 MiB SQL Server 2022 Developer via tools/disposable_sql.sh, verify_sql_server.sh and restore procedure in evidence/30/board_time/run.sh. Preserve any failure. Audit full file. Transfer and test the 03 private sink from /workspace/input. Then perform 04. Stage 31 gated.

## Separate fixed-work scoring replay from deadline controls · 2026-12-20

Clean default full tiny failed admission after 761.347 seconds, 718 MiB peak. Four full solves stopped on deadlines and eight repairs completed. Zero violations and zero required skips across 12 plans. The new offline guard retains 400 moves, 20 repairs, the monotonic safety stop and the incumbent. The initial audit expected a nonzero repair neighborhood in error. Corrected and verified 53 tests, including two 400-move solves on a small cut. Six real SQL projection and fixture tests passed at 50065a7. Source recovery, full smoke and 135k remain open.

Check /workspace/{jobs,primary,smoke,units,worklong}.log and /workspace/receipts first. From a new clean worktree execute the two full tiny commands in evidence/30/scoring_lab/README.md using guard 36000 and separate hash seeds. Keep them diagnostic. Audit /workspace/receipts/jobs/{compare,recovery}.json. Run primary SQL with --observe-board per evidence/30/pull_to_display/README.md once Docker is free. Transfer the tested SQL capture changes from /workspace/input, verify the 45 feeds on disposable SQL, continue 03 then 04. Keep Stage 31 gated.

## Verify interrupted signing against fresh control decisions · 2026-12-20

Fresh and interrupted signer controls on clean a50a079 have the same two decision hashes and match the independent reference. Recovery took 374.214294 seconds to the lead and 645.077187 to management. Same-key replay took a further 13.571 seconds. All 18 timeline checks passed. The SQL clock discrepancy and restricted work limits make the results diagnostic. The lab retry shows both initial solves stopped on DEADLINE. Subsequent repairs are repeatable so far. Stage 31 gated.

Check /workspace/jobs.log and /workspace/receipts/{jobs,lab/retry,primary-file} for completion first. Audit the two-cut SQL receipts and run primary SQL per evidence/30/pull_to_display/README.md. Preserve lab deadlines, add a distinct full work trial with a longer offline guard and the original 400 moves and 20 repairs. Continue brief 03 on /workspace/input with journal and clock parity. Rerun `python -m pytest -q evidence/30/pull_to_display`.

## Bind synthetic order refresh to frozen revisions and an independent census · 2026-12-20

94 checks passed for the isolated exchange, full and delta paths, same-count replacement, observation-ordered correction, reopen, stale feed and commit interruption. The planning feed matrix covers 45 external inputs plus derived team inference. This tool cannot certify a stage. Producer and endpoint measurements are open. Both original policy and release gates remain unchanged.

Check the concurrent results under /workspace/receipts for recovery, primary file, lab/retry and units before repeating. Run `PYTHONHASHSEED=42 bash evidence/30/checked_jobs/run.sh "$out/jobs"` from clean 50065a7 when the current SQL recovery is finished. Then launch the primary SQL trial using the procedure in evidence/30/pull_to_display/README.md. Continue 03 with the private SQL capture sink. Run `python -m pytest -q tests/unit/test_order_refresh.py tests/unit/test_order_history.py tests/unit/test_order_delta.py tests/unit/test_capture.py tests/unit/test_verified_capture.py tests/unit/test_source_encoding.py` and disposable source readers.

## Preserve rejected scoring simulations without admitting partial data · 2026-12-20

33 scoring study admission tests passed, including repeated failure, unreadable or missing DB and no loading rejected runs as facts. Draft PR #1 updated and verified open and draft at 50065a7. Both UI jobs passed at e46a71e. The previous full tiny attempt remains failed. The current release and lab gates remain open.

In a fresh worktree run `PYTHONHASHSEED=42 python -m tools.scoring_lab simulate --spec tools/scoring_lab/specs/tiny.yaml --workers 1 --rerun --out "$out/lab/retry"` and separately smoke with two workers. Inspect rejection files, keep policy intact and retain all attempts. Finish the 23,176 recovery and 135k file audit from /workspace/receipts. Start `bash evidence/30/checked_jobs/run.sh "$out/jobs"` in /workspace/jobs/focus-app after recovery, then the primary SQL procedure. Continue brief 03.

## Check ordered job bindings and isolate projection readback trials · 2026-12-20

164 targeted unit and fixture checks passed after 19 initial failures on unsupported options. Added disabled scalar, job and count controls, checked lookahead for job mappings, 35-table comparison and two-cut recovery drivers. The direct path remains enabled. No SQL timing or full-scale gain claimed. Pending SQL precommit replay and head continuity, full tiny failure investigation and default 135k controls. Stage 31 gated.

Check /workspace/receipts/recovery and /workspace/{controls,primary,units}.log before any rerun. When the current SQL server exits, run `PYTHONHASHSEED=42 bash evidence/30/checked_jobs/run.sh "$out/jobs"` from a clean checkout with the native wheel. Keep all failed attempts. Run the primary SQL procedure in evidence/30/pull_to_display/README.md separately. First add lab rejection diagnostics and retry full tiny and smoke in separate outputs. Then brief 03, starting with tools/order_history.py.

## Verify the fresh two-display control and preserve the rejected lab attempt · 2026-12-20

Fresh disposable SQL Server 2022 at clean a50a079, 23,176 jobs, 50 aircraft. The independent reference matched, eight proofs passed, lead 337.872531 seconds and manager 596.961664 seconds. Both decision hashes matched the archive. Zero moves and the clock mismatch keep this diagnostic. All 17 timeline tests passed. Clean 258fffd matched SC0 in the 20-variation axiom screen. Full tiny exited 2 with UNVALIDATED_SIMULATION before replay and smoke. No study admitted. The original temporary DB was deleted on failure. The primary 135k file run, broad suite and interrupted signer control continue. Stage 31 gated.

Check /workspace/receipts and /workspace/{controls,primary,units}.log first. Run `python -m evidence.30.double_sql.audit "$out/recovery/receipt.json" --reference "$out/reference.json"` and the timeline reader. Apply the isolated 02 changes from /workspace/input after verifying its diff. Add failure profiles, retry `python -m tools.scoring_lab simulate --spec tools/scoring_lab/specs/tiny.yaml --workers 1 --rerun --out "$out/lab/retry"` and separately run smoke. Keep both required search and independent checks. Next run the SQL primary in evidence/30/pull_to_display/README.md.

## Index all synthetic requirements and catalog cases · 2026-12-20

[Verification index](SYNTHETIC_INDEX.md) covers all 70 requirements and 182 cases. 66 evidence and index checks passed. This checks structure only. Behavioral coverage stays partial until verified against each expectation. Owner questions and source lines are cross-referenced. GitHub reported draft #1 mergeable at 258fffd. The clean double SQL trials, full tiny replay and broad non-browser suite are in progress.

Check /workspace/{controls,units,lab}.log and /workspace/receipts before rerunning anything. From focus-app use `python -m evidence.30.pull_to_display.timeline "$out/fresh/receipt.json" --pair fresh-01` and repeat for recovery. Run `python -m tools.scoring_lab simulate --spec tools/scoring_lab/specs/tiny.yaml --rerun --out "$out/lab/studies"` then smoke with `--workers 2` and no reduction. Use `python -m pytest -q -rs tests --ignore=tests/ui --ignore=tests/sql` to repeat the broad suite. Next run `python tools/benchmark.py --suite released --sizes 50 --released-jobs 135000 --runtime-limit 3600 --out "$out/primary-file"` and the separate SQL procedure in evidence/30/pull_to_display/README.md. Retain all failures. Keep defaults unchanged and Stage 31 gated.

## Reconcile both signed-in clocks and expose the lead observer · 2026-12-20

Brief 01 partial. Clean a50a079, disposable SQL Server 2022, 11,588 jobs and 50 lines. The lead saw 44 checked actions in 229.424616 s and management saw the fleet in 366.665733 s. All eight proofs passed. Zero extra moves, seeded replica and separate SQL clock make this diagnostic only. The offline reader reproduced the 23,176-job archive and recovery, and rejects missing or altered observations. The combined run passed 150 with two SQL skips. The archived A81 receipt test passed separately and 16 importer tests passed. The README note moved outside the common main-branch insertion.

Continue Stage 30. From focus-app use `PYTHONHASHSEED=42 python -B -m evidence.30.double_sql.reference > "$out/reference.json"`, `bash evidence/30/double_sql/run.sh "$out/fresh"`, `bash evidence/30/double_sql/recover.sh "$out/recovery"` and `python -m evidence.30.pull_to_display.timeline "$out/fresh/receipt.json" --pair fresh-01` (repeat for recovery). Check /workspace/receipts and /workspace/controls.log before repeating any run. Run the primary SQL command in evidence/30/pull_to_display/README.md on its own disposable instance. Map all catalog cases, recheck CI and pursue matched controls before enabling any trial. Stage 31 gated.

## Compare settled rollup rows in both layouts · 2026-12-20

Draft PR #1 and the clean remote branch agreed at 2f87078. GitHub UI job 155905896592 failed, its paired job passed and the failing log download was denied. The parity readers could capture different loading states. Chromium passed 20 checks including the four-width matrix, delayed rows, stale data, denial and retry. Three delayed or cancelled reads passed separately. No scoring or scheduling changes.

Stage 30 remains open. Next from focus-app run `python -m pytest -q tests/unit/test_benchmark_observer.py tests/integration/test_pipeline_status.py evidence/30/board_time evidence/30/double_sql evidence/30/board_next evidence/30/recovery_next` then `PYTHONHASHSEED=42 bash evidence/30/board_time/run.sh "$(mktemp -d)/board"` on disposable SQL Server 2022. Build brief 01 offline importer and verify fresh and recovery controls. Keep the 135k timeout and reduced search out of baseline comparisons. Recheck CI and map all catalog entries. Hold Stage 31.

## Released fleet and deterministic timing · December 19, 2026

The [GovCloud guide](../../../starter-kit/guides/FOCUS-Kiro-GovCloud.md) and [general guide](../../../starter-kit/guides/FOCUS-Kiro-Codex.md) include Crew dashboard reviews, IDE specifications, CLI checks and a synthetic Codex experiment. The [starter kit](../../../starter-kit/README.md) includes both PDFs and the complete prompt series. Internal configuration, database mappings and replay remain unverified.

The [Codex and Kiro handoff](../../../README.md#codex-and-kiro-handoff) links the measured results and the next prompt for each tool. Codex can continue synthetic performance work while Kiro IDE verifies the internal mappings. Kiro CLI replay depends on that review. Kiro Crew can test synthetic cases independently. No live database was accessed for this handoff.

[Four synthetic profiles](../../evidence/30/released_fleet/README.md) now exercise 50 aircraft with 120,000, 135,000, 150,000 or 200,000 released jobs across the file benchmark, floor simulator and disposable SQL benchmark. The simulator tracks completed jobs by production day and reconciles the full initial cut. The reduced six-shift trial allowed new work on the second day. Reconcile actual completion semantics and the assumed rework distribution internally with Kiro before calibration.

The 135,000-job file cut reached independent executable validation with full inventory, no violations and no required skips. Forecasting started after 821.530 seconds and exceeded the 900-second worker limit. A separate diagnostic with zero additional moves and repairs finished in 1,334.182 seconds. It matched the earlier executable decisions, scheduled 42,963 jobs and kept 92,037 blocked. All 135,000 were placed conditionally. Thirty late forecast finishes cost a synthetic $11,115,309.05. Executable costs remain unknown for 40 aircraft. Forecast first-pass time was 404.231 seconds. A third acquisition isolated 132.506 seconds rebuilding from source records and 88.355 seconds staging reporting pages.

Three template comparisons preserved scheduling decisions and exact economics. None cleared the speed test in both purposes. Keep the existing scheduler. Reusing static scheduler facts and preparing compressed input during hashing remain isolated fixture experiments. The dashboard and MCP handler now checks explicit teams and team-level rollup nodes before looking up a repository.

Baseline creation and comparisons now reject deadline-driven results for either released purpose and any SQL sample. The final comparison also binds candidate validation and rejection evidence. The broad run (excluding the dedicated UI and SQL directories) had 5,572 passes, 169 skips, two failures and one error. Two tests required local loopback and one ran before the scope fix. All three passed together on the current branch. Separate benchmark checks passed 46 tests and the study passed two evidence checks.

Stage 30 stays in progress. Engineering owns forecast and input optimization, full-size repeat trials, SQL persistence, multi-shift recovery and both authenticated display clocks. Source owners must verify real field mappings and consistent cuts internally. No live feeds or scheduling policies changed.

## Dedicated development repository · December 13, 2026

Continue in [FOCUS Ad Astra 6.3](https://github.com/JaredVogler2/FOCUS_Ad_Astra6.3) on `main`. The [working goals](GOALS.md), [report index](../reports/README.md) and [repository guide](../../../README.md) summarize the checkpoint. The original specification and application retain their relative paths. This remains an active build.

### Published performance in Chromium and SQL Server · December 14

[The signed-in lead and manager screens](../../evidence/30/board_time/README.md) showed **44 crew assignments in 1.424 s** and **50 aircraft in 3.241 s** from navigation. From the data cut, those screens were verified at 296.420 s and 453.339 s. This synthetic cycle covered 11,588 released jobs, including 1,646 dated shortages. The full-density deadline remains open. Eight proofs passed, with no violations or required skips. Forecast costs and crew decisions reconcile to both previous SQL trials.

[120 signed-in visits](../../evidence/30/browser_overlap/README.md) across three methods used the same synthetic history, 375,000 outcomes, 50 aircraft lines, ten teams, 84 dates and 250 team-shifts. The selected score-first design reuses one idle connection within each request. In 20 visits it required 55 connections, down from 210. The median first grade took 0.693 s, matched 50 rows 1.617 s, reload 0.332 s and next page 0.154 s. The ten cold attempts topped out at 0.967 s and 2.035 s for grade and rows. All scores, page IDs, totals and revisions matched. The browser experiment with overlapping requests delayed the median score to 1.182 s. It remains outside the installed dashboard. Production traffic and consecutive shifts at full density still need measurement.

[SQL membership and paging](../../evidence/30/filter_sql/README.md) keep all attempts of each selected job. Four filtered API reads fell from 11.768–17.564 s to 0.936–1.852 s. IE's repeat query preserves its 14-date window and 50-job limit. The same byte-exact scope and evaluation joins apply to the fallback stream. Reference 11 lines 374–375 omit the already implemented page parameters and unexplained MUST option in [the registry](../../focus/web/operations.py#L719) and [input contract](../../focus/web/input_contract.py#L60). The performance controls retain their API behavior. A same-version projection repair can leave a cached result until the next clock minute.

[Two successive source snapshots](../../evidence/30/write_sql/README.md) passed 35-table digests, retained the first cut and added no writes on replay. The private writer hint stays experimental. [Crew placement](../../evidence/30/ledger_fast/README.md) avoided 79,181 transfer searches with unchanged decisions. [Canonical grouping](../../evidence/30/publication_frame/README.md) lowered isolated parser CPU but slowed two whole-reader cases. [Gridiron replay](../../evidence/25/REPORT.md) verifies the historical policy separately from the active demonstration. The new browser and SQL coverage keeps the full-density pre-shift gate open.

### Dashboard response, order changes and shift grading · December 14

[Dashboard readings](../../evidence/30/dashboard_speed/README.md) now separate first useful data, detail readiness and navigation. Cold Chromium p95 was 0.631 s to a quarter grade and 0.964 s to 50 of 7,500 historical groups. The demo lead board has only four actions on six aircraft. [Duplicate opens](../../evidence/30/dashboard_speed/BURST.md) by the same authorized manager shared work and reduced median four-session completion from 1.509 s to 0.360 s. SQL Server [first quarter reads](../../evidence/30/dashboard_sql/README.md) across 8,280 team-shifts dropped from 5.072 to 3.354 s at the median, with exact response parity. [Default job paging](../../evidence/30/dashboard_jobs/README.md) moved full totals and page selection into SQL. The first 50 job and aircraft groups over 375,000 rows took 1.469 s versus 13.309 s. Verify distinct users, network, cold worker, diagnostic-rich data and the entire 50-aircraft lead board under realistic concurrency. Filtered detail still scans all selected rows. The proposed p95 targets of two seconds to first useful data and one second for navigation remain open.

[Versioned local orders](../../evidence/30/refresh_next/README.md) retain a complete baseline and accept authenticated changes. The 50-aircraft exchange used 94.66% fewer bytes. Median full import was 17.633 s versus 1.164 s for application and confirmation of a delta. Independent producer generation took 8.007 s separately. The retained SQLite history is an opt-in experiment. Production needs a source cursor, confirmed scope, deletes and late corrections, a durable runner store and an adapter to the admission path. [Bulk copy](../../evidence/30/bcp_sql/README.md) was unsafe without text safeguards and slower with them. [Incumbent decoding](../../evidence/30/incumbent_decode/README.md) now binds its schema per document.

The owner selected 60/40 as the [v2 demonstration](PERFORMANCE_GRADING.md) and automatic verified relief with no manual queue. Retain v1 only as an isolated historical control. The 33% estimate measures original promises touched by count. Record IE flow and labor comparisons, send dependency issues to both ME and IE and route the other reported causes to the relevant support inboxes. Searching, lost parts and mechanic damage remain unexcused. A wrong eTRAC association requires a verified reassignment to newly blocked work. A SQL absence correction changed the same shift from 32.9 to 49.0 and back. The separate signed three-shift fixture pooled to 51.7, including Tuesday's 01:15 completion on Monday's S3.

Stage 30 continues. These trials do not establish the full CS722 cutoff-to-publication goal. Product engineering owns the scaled run and dashboard qualification. Data owners must confirm real change-feed semantics, access and attribution before workplace verification.

### Earlier comparison of throughput and adherence · December 14

[A-91 and A-92](DECISIONS.md) recorded the earlier 80/20 demonstration, superseded by A-93. The [interactive comparison](../../evidence/30/grade_examples/shift-score.html) shows seven outcomes with each of five weight splits from the application scorer. The [study](../../evidence/30/weights_next/README.md) reproduced all 558 original team-shift results. Only two of 271 graded shifts changed with the alternative weights. We also priced 5,011 possible work bundles in 144 synthetic shared-inspection fleets, froze the best full-window plan, then tested three losses of mechanic capacity per fleet. Among highest-scoring options chosen with equal tie probability, 75/25 and 70/30 averaged $5,608.97 and $5,614.80 above the reduced-window minimum, compared with $6,006.00 at 80/20. They gave the same modeled cost in 416 of 432 windows. Omitting just one fleet can swap their mean ranking. Recommend 70/30 in a parallel trial, retaining 75/25 for comparison. None resolve equal-effort criticality.

[Two fresh SQL Server trials](../../evidence/30/double_sql/README.md) on 50 aircraft reached the lead at 379.641 and 419.597 s and manager at 630.347 and 689.377 s. Both placed 23,176 forecast jobs on 899 distinct synthetic workers. Each executable plan placed 14,452 jobs and retained 8,724 holds. Ten lines used model-rate estimates. All 50 conditional outcomes reconciled exactly to published source terms, timing and readback. Zero violations and zero required skips across 16 distinct validation records. No incoming commitments. Same-key replay after interruption took 10.248 s and left the audit unchanged. Cleanup now removes each resident worker's private directories on exit. Offline checks treat plan IDs as scope-specific and compare the remaining SQL results exactly.

[Historical job pages](../../evidence/30/job_pages/README.md) support navigation beyond 50 authorized rows. A generated 375,000-pair stream peaked at 28,816 KiB RSS for generation and folding. [Sharing evidence](../../evidence/30/edge_sql/README.md) saved 47.7% of dependency JSON but increased median SQL time. Kept the existing writer. [Binding the assignment and duty readers once per batch](../../evidence/30/plan_decode/README.md) reduced candidate decode CPU by 24.6–36.9% in four smaller comparisons. The larger SQL runs preceded this optimization. Validate it through SQL next.

Local checks passed across 590 evidence and pipeline cases, 191 decoder, publication and audit cases, 31 Chromium cases and 13 scoring study and example cases. Suites overlap. The separate responsive check verified 140 example scores across four widths. Ruff, import boundaries, all three policy checks and web preflight passed. The first role cleanup tests exposed two errors which were fixed before the repeat. A first recovery comparison included different scoped plan IDs. It now verifies distinct identities and exact equality of published line data.

Stage 30 stays open. This is 11.3% of the full CS722 release count. Full-volume acquisition alone took 1,140.253 s in the earlier extended trial. Full-density publication, mixed progress and protected commitments over shifts, live systems and formal grading approval remain open.

### Frozen priorities and repeat SQL verification · December 14

[A-90](DECISIONS.md) keeps the formula fixed while plans change. The [shift audit](../../evidence/30/binding_next/README.md) replayed 372 evaluations on two synthetic 50-aircraft floors. Replacing earlier labels with the last observed priority would mislabel 75 units. The [performance view](../../evidence/30/priority_view/README.md) now identifies unexplained MUST misses even under an A. The management link opens the displayed production day. Filtering to affected jobs leaves the pooled result intact. No dispatch or grading rule changed.

The [opt-in staging trial](../../evidence/30/stage_sql/README.md) read and compared 229,344,942 bytes twice on a fresh restricted SQL instance. Lead and manager displays took 287.007 and 442.989 s. Independent readback matched the earlier cold and recovery pair across both purposes. Eight validation inventories, zero violations or required skips, 3,185 frozen units. Single cut and no inherited commitments. Both first passes ran over the internal allowance. The worker retained more memory. This test did not repeat the recovery injection.

Local verification passed 177 targeted tests with one SQL case deselected, 520 evidence and regression tests, 28 browser tests, six viewport checks, lint, imports, policy verification and web preflight. The initial stager unit fixture had an inconsistent source run identity. Correcting that fixture left the rejection check in place. The restricted Chromium launch failed before setup and the permitted browser run passed. Stage 30 remains open. Full-volume SQL publication, repeated shifts with commitments, long-range evidence and physical ownership still need work. All data synthetic.

### Fleet grading with typed completion events · December 14

[Three comparisons](../../evidence/30/credit_next/README.md) replayed 364,138 events against 375,000 frozen units on 50 synthetic aircraft. Median time fell from 26.730 to 17.145 s, including event resolution, credit and review, diagnostics and scoring. All six runs returned the same evidence and grades. Peak process memory was 1,206,228 KiB on the revised path. The evaluator now builds facts once, indexes claim membership and handles uncontested final completions directly. It still runs separately from the scheduler. The test excludes data loading, durable history and publication. A-88 and D-27 are unchanged.

For one staggered aircraft, [all 24 SQL readbacks](../../evidence/30/typed_sql/README.md) passed across two OPENJSON shapes and two batch limits. Keep the existing writer. The [offline two-cut study](../../evidence/30/edge_next/README.md) reconstructed 22,387 dependency rows using 97.16% fewer raw JSON bytes. All 16,444 revised records required new source evidence. SQL speed and recovery with this representation are untested.

Local checks passed 206 scoring and history tests, 25 lifecycle tests including six added boundary cases, 24 SQL integration cases and 506 evidence and regression tests. The expanded evidence suite initially stopped during collection on a duplicate test module name. Renaming the new module resolved it. No live data. Stage 30 remains open. The 204,675-job cut still needs cold and repeat source-to-dashboard runs within the shift budget.

### Management grade, SQL history and recovery at 11,588 jobs · December 14

The [shift review workbook](../reports/FOCUS-Shift-Review.xlsx) contains the two cycle times, 50 aircraft and seven separate historical selections. Workbook checks reproduced the inventory, delivery times, prices and quarter totals. The disposable source-replica suite passed all 135 selected cases in five groups, including the SQL-only obligation test. The evidence suite passed 458 tests and the separate history, access and commitment group passed 65 file tests. Chromium passed 14 browser tests after a restricted launch failed before setup.

The [management dashboard](../../evidence/30/grade_view/README.md) leads with one pooled demonstration grade and allows drilldown into excuses and ownership. In [a quarter of synthetic SQL history](../../evidence/30/grade_sql/README.md), the first manager grade took 3.783 s across 8,280 team-shifts. Three cached repeats had a 41 ms median. A corrected shift changed from 75.1 to 71.7. The authorized lead could read its own quarter, with both neighboring-team requests denied. Fourteen browser tests and 16 layout checks passed. Physical position and building scopes still need historical mappings.

[Two fresh publications on the same SQL instance](../../evidence/30/repeat_sql/README.md) reached a lead at 343.620 and 274.821 s and a manager at 562.861 and 450.575 s. The repeat interrupted signing after acceptance and replayed every step with unchanged audited evidence. All four first passes exceeded the 15 s internal allowance. Both manager displays met the 900 s target for this reduced cut. Each forecast placed 11,588 jobs on 50 aircraft. Across both plans in both runs, the 16 independent checks had no violations or required skips. There were no incoming commitments. Independent SQL readback checked crews, latest releases, due dates, rates and minute-based pricing in fractional cents. There were 28 late conditional finishes and $6,774,996.32 in projected penalties. The executable subset retained 40 unknown finishes.

[Retain economic redispatch](../../evidence/30/feasible_next/README.md) for the $115,937.58 forecast improvement over the first feasible pass in this case. A [shared QA test](../../evidence/30/points_next/REBOOK.md) repaired only changed rows and the reservations they displaced. It matched 145 full inspection solves. Fixed slot prices alone reversed 352 comparisons. A [small staging trial](../../evidence/30/stager_next/README.md) avoided redundant reconstruction during a second file load. Both experiments are offline.

**Stage 30 stays open.** The 50-aircraft SQL profile represents 5.66% of the released CS722 volume. Full-density acquisition alone took 1,140.253 s with an extended lease in the earlier trial. Prioritize reducing projection write and reconstruction time, then rerun the full workload including inherited assignments. No live, approved labor-grade or production-memory claim.

### Scoring scale and larger SQL cycle · December 14

[One score across 50 aircraft](../../evidence/30/points_next/SCALE.md) used 375,000 resolved synthetic units in a median 2.108 seconds. Updating 3,713 corrections took 0.171 seconds. Every update matched the full recount. A separate [mixed-progress experiment](../../evidence/30/points_next/CHECKPOINTS.md) identified 89 ranking reversals from erasing verified partial work. The [offline comparison](../../evidence/30/points_next/checkpoints.html) covers 145 outcomes. Three certified prices suffice to preserve economic order in this bounded test, but rounding hid 330 execution differences. A-88 keeps ordinary evaluation separate from scheduling and leaves the D-27 demonstration unchanged.

[One 11,588-job SQL cycle](../../evidence/30/denser_sql/README.md) finished a lead board in 273.147 seconds and a manager view in 446.470 seconds. The executable plan held 3,203 jobs. All 11,588 jobs had a conditional forecast. Both decision hashes matched the earlier file study, with no violations or required skips. The signer preserved 93 goals and 3,185 units. The [source recovery study](../../evidence/30/seal_sql/README.md) preserved the prior cut through three interruptions and rechecked 35 tables after restart. [Crew coverage accounting](../../evidence/30/placement_next/README.md) saved 9.1% of median placement CPU in a separate study.

**Stage 30 stays open.** The larger SQL run reached 5.66% of full CS722 volume. It did not repeat or interrupt a signer. No full-density end-to-end deadline, live operation, approved economic grade or production event reconciliation is established. Next measure and reduce acquisition and publication costs, repeat the larger run with recovery and check that scoring evidence survives rolling changes.

### Overlap in the source step · December 14

[Four synthetic SQL trials](../../evidence/30/parallel_sql/README.md) on 4,688 jobs matched the snapshot identity, projection manifest and seven acknowledged readiness batches. Running the writer concurrently with preparation cut the paired elapsed mean from 5.837 to 3.998 s. The study rolled back all four attempts, confirmed the source stayed open and committed normally afterward. All 30,732 gap ordinals and values matched through end of stream. Ten checks include cancellation and concurrent errors. No default change.

**Stage 30 stays open.** Next test the commit barrier under ordinary acquisition and failure recovery. Recheck contention and working memory at higher density. Additional work on projection transfer, repeated reconstruction, planning and independent validation remains necessary to reach the target.

### Grading two shifts on the same aircraft and checking sequential SQL cuts · December 14

[Two shifts on 50 deliveries](../../evidence/30/points_next/RECURRING.md) preserved all 1,533 strict cost comparisons across 57 feasible histories. Adding forecasts above a common baseline reversed 174. Averaging exact shift scores reversed 114. [Compare the job shares](../../evidence/30/points_next/CREDIT.md). Allowing both jobs in a dependent pair to share their joint contribution raised the prerequisite's share from 0.9 to 19.5 on the full plan. The total remained 100. All 798 offline browser checks passed. This extends the bounded A-87 study. D-27 remains the recorded demonstration. Supervisor review, uncertain costs, simultaneous external changes and mixed progress still need trials.

[Consecutive SQL inputs](../../evidence/30/reuse_sql/README.md) reconciled all 4,688 then 4,876 released jobs on one aircraft. Each point-in-time version passed all 35 reporting table checks, including a second read of the earlier version. The initial pending pipeline prevented the second trigger as designed. The final experiment used explicit terminal failures of the downstream steps to end each acquisition-only run. Reusing 26,162 rows increased mean combined writing from 5.193 to 5.688 s. Retain direct writes.

[Qualification coverage and the native sweep](../../evidence/30/solver_next/README.md) reduced median forecast placement CPU 29.1% for a 30-team case. Both purposes retained all assignments, economics and independent checks. [Evidence reference validation](../../evidence/30/admit_next/README.md) preserved content hashes and reduced reference CPU 45.2%. Across admission the change was inconclusive. All 347 focused and integration checks, 195 native tests and six native comparison solves passed. The separate points rerun passed all 85 cases. Ruff, import boundaries, web preflight and three policy checks passed.

**Stage 30 stays open.** The 1,140.253 s CS722 source diagnostic under an extended lease remains the full-volume reference. Next measure overlapping readiness-gap storage with snapshot preparation and reduce repeated admission and verification. Preserve the scope lock, complete readback, conditional late placements and source recovery. Test cold, repeat and recovery through signed publication and authorized views with the ordinary lease.

### Verified full SQL input, shared mechanics and period scoring · December 14

[Full CS722 input](../../evidence/30/storage_sql/CAPACITY.md) passed acquisition, stored verification and replay in a disposable SQL Server instance. All 204,675 released jobs, 445,949 phases and 930,452 edges matched the census. First acquisition took 1,140.253 seconds with a test-only extension to the SQL lease. No plan or dashboard was produced. The agent used a new container per series, PAGE compression, accelerated recovery and checkpoints. The earlier failed attempt remains in the archive. A benchmark observer failure now stops and reaps its worker.

[Five-aircraft compression](../../evidence/30/storage_sql/README.md) reduced used pages by 42.6% at 8.4 s more elapsed time and equal worker RSS. [Ordered insert and table lock](../../evidence/30/index_next/README.md) measurements, [break-aware walks](../../evidence/30/slot_next/README.md) and [tuple encoding](../../evidence/30/cut_next/README.md) include timing controls and limits. The crew change matched every decision and independent final check across eight reduced solves.

[Try the shared crew](../../evidence/30/points_next/crew.html). All 1,783 unequal-cost comparisons across three travel assumptions favored the lower forecast penalty. [Period pooling](../../evidence/30/points_next/PERIOD.md) avoided the 11,323 reversals from averaging two independent delivery groups. A repeated delivery, changed cost assumption or unproved independence requires review. D-27 remains the stored demonstration.

The focused integration, scoring and evidence suite passed 246 tests. The protocol-3 parity run passed 195 native tests and six paired solves. Ruff, import rules, all policy checks and web preflight passed.

**Stage 30 stays open.** Next measure a fresh cut assembled from checked changes and previously verified input, ensuring full parity, complete recovery and fallback. The extended diagnostic does not satisfy the normal pre-shift lease. Preserve commitments and complete all independent checks before publication. Repeat cold, recovery and warm cycles at full density through both authorized displays.

### Two teams, SQL recovery and placement cost · December 14

The [two-team study](../../evidence/30/points_next/JOINT.md) tested 30 feasible choices on a shared 50-aircraft QA calendar. The joint score preferred lower conditional cost in all 423 unequal-cost pairs. A team's share of the joint result moved the wrong way once. Use shares only to explain contributions. Of 60 frozen team evaluations, 44 remained comparable, 12 needed planning review and four changed order. The [offline view](../../evidence/30/points_next/joint.html) passed 210 scenario and width checks. This extends A-87. D-27 remains the only stored demonstration. Compare substitute work with supervisor evidence and test movable crews before any pilot.

[Two SQL Server trials](../../evidence/30/recovery_next/README.md) on five full-density synthetic aircraft interrupted the final snapshot write. Each recovered all 21,376 released jobs and verified 280,140 reporting rows without duplicating source gaps. The shorter gap representation used 28.5% less JSON than repeating the same ID. Both recoveries took about 199 s including the failed step. Accelerated recovery reduced sampled log allocation in this fixture. The three indexed reads together were within 2% of the binary reads on average in each trial.

[Immediate booking](../../evidence/30/immediate_next/README.md) saved 6.9% of median forecast placement CPU on two reduced fixtures. [Collection tests](../../evidence/30/collection_next/README.md) on 5,794 and 11,588 jobs reduced CPU in disposable scheduling workers. All 16 runs matched their corresponding decisions and checks. Keep collection changes experimental. Local checks passed for the 352-case combined verification run, 75 additional scoring tests and 30 disposable SQL repository and snapshot tests. The native suite passed 195 tests and six paired comparisons of final plans. The prior GitHub push 7d1b4d7 passed both workflows.

**Stage 30 stays open.** The full-density pre-shift target still needs less preparation work, adequate SQL log and data space, independent validation and both authorized views with recovery. Test the measured improvements together under those conditions. Neither the five-aircraft source timers nor the reduced 50-aircraft solver timers constitute a full cycle. Workplace data and approval remain with the owner.

### Verification under changing assumptions · December 14

Verified the [live export](dashboard/choice-live.json) from `2cacc8f` at seven widths. The [uncertainty experiment](../../evidence/30/points_next/DECISION.md#what-if-the-pre-shift-assumptions-change) repriced 40 combinations after 50 single-line readiness changes. All 50 retained the best plan. Seven changed at least one partial comparison. If all 50 scenarios are included in a conservative review, only six choices remain unaffected in every comparison. Withhold an unstable comparison rather than repricing prior work for a change outside the team's control. Stored scoring remains D-27. The full-volume deadline and wider pilot remain open.

### Fleet choices and score incentives · December 14

The [single-score experiment](../../evidence/30/points_next/DECISION.md) covers 1,515 small combinations and 40 choices competing for QA across 50 aircraft. No economic ordering reversed in either fixture. Keeping the original scoring intervals removed 58 adverse effects from excusal. A fixed price per job fails when order preferences reverse. The [preview](dashboard/README.md#explore-fleet-points) divides each result into job contributions and passed all 40 choices at seven widths. GitHub reported one policy registry failure on ee1abf3. Routed both keys through the registered readers and confirmed the nine-example export is identical. All 141 targeted policy and grading tests and 153 archive and dashboard tests passed locally.

Independent validation of the [unrestricted replay](../../evidence/30/points_next/RESCUE.md) confirmed a 5.48% lower conditional penalty on the 728-job synthetic stress cut. The comparison withholds economic grading. D-27 remains the only stored demonstration. Stage 30 stays open for live-data checks, cross-team attribution, the substitution policy and full-volume pre-shift performance.

### Team scoring, coverage and repeated work · December 14

[Team points lab](https://focus-ad-astra.vercel.app/#points) is hosted as a public synthetic preview. The verified export has nine scenarios at seven widths. No official policy changed. The [186-record replay](../../evidence/30/points_next/README.md) had 89 demonstration scores, no off-plan completions and a 68.4% MUST share. Protect stops and review the handoff definitions before any pilot. Only 48 scored records had complete line exposure.

A [read-only scheduling experiment](../../evidence/30/tail_next/README.md) added 671 conditional job estimates across four shifts, preserving all prior bookings and known finishes. Continuous forecast coverage rose from 28 to 48 aircraft. One aircraft remained unpriced at each incomplete cut because of undated parts. The extra estimates were never issued.

[Three reduced SQL cycles](../../evidence/30/board_next/README.md#three-reduced-cycles-with-a-resident-app-process) scoped input reuse to a single app worker per cut. Lead time was 123–132 seconds and both plans were displayed within 186–205 seconds, with 24 distinct clean validation records. [Rust fragment validation](../../evidence/30/fragment_next/README.md) reduced one lifetime-sized generic document read from 107 to 50 seconds. [UTC text reuse](../../evidence/30/times_next/README.md) reduced validator hash CPU on 800 jobs. [Writing through a temporary heap](../../evidence/30/set_insert/README.md) had no consistent advantage. Keep the direct path.

**Stage 30 stays open.** The [full CS722 SQL run](../../evidence/30/board_next/README.md#full-cs722-deadline) had 204,675 jobs. It timed out during acquisition and shared free disk reached zero. No published result. Further full runs require adequate spare database and log space, cheaper input preparation, verified readback and faster placement. Complete the ordered synthetic coverage and speed checks before stage 31. The owner controls production inputs and approvals.

### Checked lead assignments before the forecast · December 14

The [control and CS722 SQL trials](../../evidence/30/board_next/README.md) both reached verified lead and manager views in cold, signer recovery and repeat samples. With CS722 at position 2 and 80% of potential rework in the final two positions, all 2,897 released jobs had conditional placements. In 131.294–149.998 s a lead saw 14 ready and 22 waiting assignments for eight mechanics. Managers saw 50 lines in 197.255–217.228 s. Each sample had eight validation records with complete inventory, zero violations and zero required skips. Recovery and replay preserved 906 frozen units. The [Shift readiness preview](dashboard/README.md#check-shift-readiness) contains aggregate results only. These are separate initial cuts, about 1.4% of full released volume, without incoming commitments or an individual tool feed. SQL and synthetic clocks still differ.

Separate experiments reduced median CPU for [ranking and placement](../../evidence/30/rank_next/README.md) by 13.5% and [unpacking two frames](../../evidence/30/window_next/README.md) by 20.4%. The [binary source study](../../evidence/30/binary_next/README.md) verified full parameter lengths and hashes. It exposed an 8,000-byte default driver boundary. Explicit large binding is opt-in. Stored long Unicode fields now use strict UTF-16LE decoding. The two reduced trials had different profiles and host load. Only a full timing trial can establish the effect on the 900 s goal.

### Shorter planning windows under CS722 disruptions · December 14

The [CS722 comparison](../../evidence/30/horizon/README.md#cs722-and-shorter-windows) reran all five reduced scenarios with three horizons for both plan purposes. All 30 plans passed independent validation. The first shift held steady for a fixed scenario. Fourteen days retained seven conditional finishes per scenario, 21 days retained 14 and the full forecast retained all 50. The 14-day limit changed shared starts within the first three dates in all five forecasts. Keep short windows as views. Full-density time to publication remains open. The complete five-scenario study and the six-shift audit were also reproduced on the pushed app code.

### CS722, six pre-shift cuts and timing · December 14

The owner confirmed CS722 at position 2. [The new experiment](../../evidence/30/horizon/CS722.md) varies repair arrivals independently of baseline work. At an illustrative 80% for positions 2 and 3, 204,675 jobs were visible at the full-density cut. No new full-density schedule was timed for this distribution. Five reduced, independently checked 50-aircraft forecasts covered all released work. Adding 60 repairs changed the crew on 275 shared first-shift phases. A separate [six-shift simulation](../../evidence/30/horizon/SHIFTS.md) retained a finish for only 28 aircraft across all cuts. All 12 plan decisions and the audit of 497 frozen units reproduced. Prior starts that became infeasible and new undated holds remain visible. Compare comparable lines, track lost finishes and preserve original shift goals.

The [risk dashboard](https://focus-ad-astra.vercel.app/#risk) is a verified public synthetic export covering these separate studies. The published page matched the generated bytes. Seven live Chromium widths and 98 local role and layout checks passed. The [scale report](SCALE_REPORT.md) and technical README distinguish short views from a truncated solve, SQL versus file timings, the [two-plan concurrency test](../../evidence/30/horizon/PARALLEL.md), [crew selection](../../evidence/30/crew_next/README.md) and [database insert experiments](../../evidence/30/transport_next/README.md).

The [third reduced SQL trial](../../evidence/30/dated/README.md#sql-trial-with-rust-and-verified-input-reuse) verified display and recovery at 3,040 jobs in 196.006–239.011 s. All three earlier full-density SQL attempts still missed 900 s during acquisition. A [local producer trial](../../evidence/30/delta_next/README.md) applied updates and removals as well as arrivals and reduced bytes for the master exchange by 94.66%. The full current list still requires independent confirmation. Tests cover 473 targeted checks, 116 native tests and six paired plan comparisons, plus the producer and CI checks. See STATUS.json for individual command scopes. The next engineering work is verified full-scale input reuse, faster global placement and complete conditional coverage across changing shifts. The workplace controls production inputs, runner timing, tooling coverage and deployment approval.

### SQL acquisition and independent validation · December 13

The [third full SQL attempt](../../evidence/30/dated/README.md#where-the-third-full-sql-run-stopped) on `00ac3a6` timed out before completing the input transaction. The new observer retained 444.324 s in source steps, 196.655 s through the storage manifest check and 257.932 s in reporting rows. SQL acknowledged 1,057,445 rows. No promotion or display followed. The 15-minute target remains open. The next SQL work is to measure bounded batch preparation and transfer against the reference.

The [technical README](../../../README.md#optimizations-and-measured-effects) covers the measured CPU changes to admission, dense reads and candidate assembly. [Opt-in Rust dispatch](NATIVE_DECISION.md#disposable-sql-benchmark) is available for disposable SQL studies. Paired scheduling and validation share one authenticated reconstruction only within a single app invocation. They retain independent leases, committed candidate readback and separate checks. 315 targeted checks passed with the optional SQL receipt case skipped, 38 new reuse tests passed and 15 deadline checks passed. Real SQL recovery and display for paired steps still need verification. Production access and qualification remain external.

### All released jobs forecast at 50 aircraft · December 13

[Full synthetic forecast](../../evidence/30/dated/README.md#full-density) at `9e36c37` covered all 214,697 released orders. Both final validators reconciled all jobs with zero violations and zero required skips. Forecast used 2,852 named crew and priced 33 late aircraft at $12,533,252.70. Tool overlap and incoming commitments had no cases in this first cut. File worker 5,199.561 s including setup, peak RSS 6,154 MiB. [Two full-density cold SQL starts](../../evidence/30/dated/README.md#sql-deadline-at-full-density) missed 900 s before scheduling. The second retained 615.499 s through source completion with no completed storage checkpoint. The runner now records a sample failure before cleanup can override it.

[Full fleet](https://focus-ad-astra.vercel.app/#fleet) on Vercel matches the audited HTML byte for byte. Chromium verified the two live fleet links. The [local copy](dashboard/hosted-browser.json) passed seven full-fleet widths and 98 persona and viewport checks. All 357 focused tests passed, including SQL receipt replay, interrupted cleanup, price recomputation, eTRAC changes, input checks and dashboard exports. First improve SQL admission, storage and repeated processing of unchanged data. The full-volume recovery, display, real-world constraints and production environment remain unverified.

### Dense SQL binding · December 13

[Eight synthetic pairs](../../evidence/30/bind_next/README.md) reproduced all ten JSON batches. Direct schema-ordered values on five tables reduced median preparation CPU by 16.4%. The 160 focused tests include schema and scope drift, malformed values, limits and write counts. The 50-aircraft SQL Server trials at earlier revisions excluded this change.

### SQL source interruption evidence · December 13

Isolated source workers now checkpoint completed acquisition intervals in a private directory. A timed-out process can report the last known step without inferring admission or exposing raw worker output. The [archived SQL breakdown](../../evidence/30/dated/README.md#what-costs-time-in-acquisition) verifies 90,514 pool memberships, ten JSON batches and 26,479,962 bytes in every reduced 50-aircraft sample. Their insertion took 12.545–23.766 s. The 900 s dated SQL test already in progress uses the older benchmark runner.

### Repeated SQL trial and changing eTRAC dates · December 13

[Six separately scoped SQL cycles](../../evidence/30/dated/README.md#repeat-after-optimization) at reduced volume matched all 12 decisions and 48 proofs. The dashboard now compares the timings. The second cold run regressed by 28.733 seconds while recovery and warm runs improved. A [three-shift case](../../evidence/30/dated/shift_changes.md) tests revised delivery, actual receipt, constrained repair, six publications and immutable goals. The [full dated executable](../../evidence/30/dated/50/executable.json) passed independent checks with complete inventory after 2,752.662 seconds of measured intervals. End-to-end acceptance at 214,697 jobs remains open.

### Published dated trial · December 13

The [50-aircraft SQL study](../../evidence/30/dated/README.md#published-50-aircraft-study) matched the file study on all six decisions and 24 validation receipts. All 3,040 released jobs had forecasts and 741 executable holds remained. Manager displays took 288.217, 343.077 and 307.940 seconds. Recovery preserved 92 goals and 1,074 units. See [the timing panel](https://focus-ad-astra.vercel.app/#forecast) under **SQL timing & recovery**. The [full-volume cut](../../evidence/30/dated/50/replay.json) required 1,881.247 s just to promote and verify the source before scheduling.

Separate trials cover [initial Rust writes](../../evidence/30/encode_next/README.md), [projection digests](../../evidence/30/manifest_next/README.md), [source metadata and readiness gaps](../../evidence/30/ingest_next/README.md) and [publication proof groups](../../evidence/30/receipt_next/README.md). Both original benchmarks started before these changes. Measure their effects on the same SQL workload before attributing any overall speed change.

### Dated forecasts and public design preview · December 13

The [hosted synthetic dashboard](https://focus-ad-astra.vercel.app/#forecast) matched the sanitized export. Seven forecast widths and 98 role and layout combinations passed. [All 3,040 released jobs](../../evidence/30/dated/README.md) received conditional placements on 50 reduced-volume aircraft. The [SQL control](../../evidence/30/dated/pipeline/1/python.md) forecast all 4,688 jobs on one aircraft with cold, recovery and warm displays in 227.320, 330.579 and 273.210 s. It preserved the 555 frozen units and 12 goals. At full 50-aircraft density [input persistence alone had yet to finish](../../evidence/30/dated/50/acquisition.json) after the display deadline.

The [page persistence](../../evidence/30/storage_next/README.md) and [bounded crew searches](../../evidence/30/solve_next/README.md) kept the same outputs. Some whole-transaction and overloaded booking timings regressed. The [technical README](../../../README.md#technical-optimization-and-performance) reports the measurements separately.

### Stage 30 in progress on December 13

[Both plans validated on 50 aircraft](../../evidence/30/staggered/README.md#both-plans-validated-on-50-aircraft) at `9c1b912`. The complete worker took 4,550.856 s including fixture generation, with 6,030 MiB peak RSS. The executable scheduled 70,143 jobs and the forecast placed 202,805 conditionally out of 214,697 released. Both passed independent FINAL with zero violations and no required checks skipped. Conditional late cost across 45 priced finishes was $10,788,023.06. Five other finishes remain unknown. Both first passes exceeded budget, with the solver off and improvement moves disabled. The remaining deadline test includes SQL, publication, authorized display and recovery.

The [date-range measurements](../../../README.md#performance-reporting-and-the-dashboard) cover a team shift, building day and week, position and building quarters and 400 custom days. All 12 checks passed on the [SQLite prototype](dashboard/ranges/README.md). Warm medians ranged from 0.126 to 156.623 ms over these scopes. Application grading and browser timing remain separate.

[Technical README](../../../README.md#technical-optimization-and-performance) compares the SQL and browser runs, file-backed planning, storage, scheduling and historical reporting. The [application guide](../../README.md#technical-optimization-and-performance) includes a [receipt check](../../evidence/30/check_performance.py). A fresh 4,688-job repeat matched both plan hashes and all five reporting cases matched the reference. All 67 selected tests passed.

[Released-work replay](../../evidence/30/staggered/50/replay.json) verified 214,697 jobs across 50 aircraft. The [executable plan](../../evidence/30/staggered/50/executable.json) passed FINAL with complete inventory and zero violations or required skips. Input promotion and replay consumed 1,933.050 of 2,609.991 seconds through executable validation. Rust performed 215,268 start sweeps. The 900-second target was missed before scheduling. The later forecast result appears above. SQL publication and display at this density remain open.

[Released order generation](../../evidence/30/staggered/README.md#selecting-inputs-before-scheduling) matched all 214,697 source tasks and their original indices in the synthetic selection trial. The 25,697 written repairs also matched independently. All 79 targeted checks passed. This changes fixture setup only. [The separate sealed stress run](../../evidence/30/production/50/python.aa2143e.failure.json) reached the 7,000-second process limit during the forecast after validating the executable plan. No full-density forecast or publication claim.

[D-39 successive shifts](../../evidence/30/staggered/README.md#six-shifts-with-new-work) covered 50 lines and 750–785 released orders. Six pre-shift cuts produced 12 validated plans. The audit reconciled 186 team-shift records, 536 goal units and the three observed additions from floor defects. Station loads now appear at the accepted cutoff on Aircraft Detail. Two-plan tests covered the later of predecessor completion and station load after a new order entered between cuts. Separate [source seal](../../evidence/30/fixture_seal/README.md) and [decoder](../../evidence/30/fixture_decode/README.md) trials reduced fixture read CPU. Neither changes SQL persistence.

[One full-density line in SQL Server](../../evidence/30/staggered/pipeline/1/python.md) reached a restricted browser in 289.679–367.088 seconds over three cuts, including signer recovery. The [214,697-job fleet](../../evidence/30/staggered/50/admitted.json) passed promotion on the synthetic file journal in 1,345.636 seconds. The 900-second goal was missed before scheduling. Independent replay and scheduling are separate work. The 50-aircraft SQL-to-display and production proofs remain open.

[D-39 staggered releases](../../evidence/30/staggered/README.md) now use source presence for planning and aircraft-specific load dates as earliest starts. The simulated month lead is configurable. The first 50-line cut had 214,697 visible jobs and 72,947 at or past load, with no completions assumed. Both purposes passed FINAL for a reduced 3,040-job 50-line run and a full-sized single line. The [upper-volume sealed executable](../../evidence/30/production/50/executable.json) also passed FINAL in 4,458.811 seconds before publication. The independent forecast diagnostic timed out after both placement passes. Keep the 900-second gate open.

The [optional Rust benchmark](NATIVE_DECISION.md#opt-in-benchmark) records actual component usage and leaves operational dispatch in Python. The combined checks passed 352 tests with one optional skip, plus four Chromium display checks and eight dashboard checks. A 197-test run included the single policy owner fix for PNET freshness. All timings are synthetic.

The [sealed 375,000-job source](../../evidence/30/production/50/replay.json) passed independent replay at 2,974.459 seconds before scheduling. [Page checks](../../evidence/30/page_speed/README.md) and [bounded JSON reads](../../evidence/30/reader_speed/README.md) improved in separate samples. The [owner's example](../../evidence/30/pnet_reuse/README.md#finish-to-start-at-the-exact-minute) passed on models 9 and 10 in both plan types. The independent validator rejects a one-minute overlap. The GitLab producer check now exercises the Python exchange and revision confirmation with synthetic inputs. The [fully activated shift filter](../../evidence/30/saturated/README.md) preserved 2,000 candidate sequences. A combined 469-test suite passed with the optional Rust wheel installed.

[Full-density admission](../../evidence/30/production/50/admitted.json) passed promotion on synthetic inputs in 2,002.323 seconds before replay. A [separate neutral forecast](../../evidence/30/decoder/README.md#intermediate-forecast) placed 546,352 phases. The 900-second target is still open. The pure encoder and corrected plan-store test double passed both previously failing checks and a 242-test combined run. [A slower ledger trial](../../evidence/30/mixed_shift/README.md) remains isolated.

[Minor-model dependency export](../../evidence/30/pnet_export/README.md), [pre-shift verification](../../evidence/30/pnet_reuse/README.md) and [within-run reuse](../../evidence/30/template_reuse/README.md) preserve `FINISH <= START` and same-line job identity. Local export of 294,941 synthetic rows took 104.606 seconds. Five simulated checks of an unchanged generation had a median 229.51 ms. A changed lag failed admission on a disposable SQL replica. The combined suite passed 284 tests and nine separate SQL tests. Another 154 placement checks cover [outgoing travel](../../evidence/30/outgoing/README.md). The authorized external loader, real change coverage and live times remain unverified.

[Framed plans](PERFORMANCE.md#large-candidate-and-publication-records) passed a 221-test combined check and nine separate disposable SQL Server tests. Older plans remain readable. [Crew selection](../../evidence/30/placement/README.md) matched all 33,057 proposed choices or denials on two synthetic aircraft. The [typed loader trial](../../evidence/30/hydration/README.md) and [Rust dictionary restore trial](../../evidence/30/restore/README.md) match the reference on their samples. No full-density publication timing or Rust dispatch claim follows from these trials.

[Admission measurements](../../evidence/30/admission/README.md) now cover bounded reuse of exact source timestamps, qualification clock policy and dependency state. All 158 focused tests passed and one dense aircraft matched the original admission and snapshot hashes. Median CPU fell 8.2% with overlapping ranges.

The [375,000-job executable](../../evidence/30/decoder/README.md#executable-final) completed independent FINAL on an unsealed synthetic cut. All jobs accounted for, zero violations and zero required skips, 2,835 named people, 90,456 scheduled jobs. At 2,485.968 seconds before publication it misses 900 seconds. Forty finishes are unknown. A [second full reader](../../evidence/30/staging50/README.md#specialized-typed-reader) reduced hydration to 670.634 seconds with identical hashes. Both experiments leave the end-to-end gate open.

The first [complete standalone staging read](../../evidence/30/staging50/README.md) for 375,000 jobs finished at 3.25 GiB peak RSS. Hydration took 1,054.691 seconds. The shift window remains missed. [Publication V2](PERFORMANCE.md#graph-references-in-the-published-plan) binds the original graph by count and digest, verified through two SQL fixture cuts. The [forecast document study](../../evidence/30/artifact/README.md) identifies a separate size risk for both candidate and publication.

The [optional Rust sweep](../../evidence/30/native/PLANS.md) now matches the full plan and retained proofs in six synthetic pairings. GitHub and GitLab have a dedicated synthetic test gate that requires the wheel. Runtime results are mixed. The production path remains Python. [Graph construction, typed reads and serialization](PERFORMANCE.md#component-measurements) now have bounded comparisons. The revised 4 GiB staging trial crossed the earlier failure on block 32. The 50-aircraft neutral executable pass placed 194,585 phases and deferred 391,580 in 541.915 seconds. These are intermediate decisions, pending economic redispatch and validation.

The [complete synthetic source](../../evidence/30/decoder/README.md) reached the scheduler on 50 aircraft at 867.554 seconds from the first pull. The 900 second target was missed before the first placement. Full-density FINAL, sealed replay and publication remain open. The [staging test](../../evidence/30/staging50/README.md) reached its original 4 GiB limit at block 32. Census streaming and [bounded verification](../../evidence/30/blocks/README.md) lower peak memory. The [Rust start sweep](../../evidence/30/native/SWEEP.md) passes differential operations in isolation.

Six large V3 projection tables now stream rows. The [one-aircraft control](../../evidence/30/REPORT.md#fixture-memory-and-schedule-controls) retained the same 93,541-row proof with 64.1% fewer peak traced bytes during composition and hashing. Fixture snapshots at least 8 MiB use a checked gzip file. All eight disposable SQL Server tests passed, along with 93 focused tests. Randomized ledger controls agree across 1,800 Python operations. Native ledger parity and full-fleet memory and timing remain open.

The [full 50-aircraft snapshot](../../evidence/30/snapshot50/README.md) now fits the 512 MiB cap at 374.87 MiB. Two encoders agree and all 47 blocks reconstruct. The earlier representation exceeded the limit at block 44. SQL recovery, frozen-plan coverage for missing evaluations, scoped performance reporting, crew parity and the reduced scoring study passed their focused tests. Stage 30 remains in progress pending the full pre-shift path.

The [375,000-job fixture attempt](../../evidence/30/REPORT.md#fifty-aircraft-at-full-density) stopped before scheduling with `PAYLOAD_TOO_LARGE` at 859.462 seconds from the first pull. Its receipt is retained. Compact readback rows, staged release, and the [isolated Rust codec](NATIVE_DECISION.md) are under evaluation. The 50-aircraft dense schedule and display remain unverified.

The [larger template fleets](../../evidence/30/REPORT.md#larger-template-fleets) passed all twelve plan checks through 300 aircraft at 14 jobs each. Dense fixture storage now pages projections. Hash and clock caches have bounded scope. The full-density 50-aircraft run is a separate measurement.

The [five-aircraft trial](../../evidence/30/REPORT.md#five-aircraft-at-full-density) accounted for all 37,500 jobs, with zero violations or required skips across both plans. At 860.984 seconds before SQL publication or browser display, the Python fixture missed the speed needed to scale. The storage and SQL recovery checks cover V1 and V2. The [simulation](../../evidence/30/simulation/trial.json) repeated six shifts identically, and the [scoring lab](../../evidence/30/scoring_lab/README.md) retained the approved rule. The 50-aircraft performance gate, native decision and full studies remain open.

The [scale report](../../evidence/30/REPORT.md) includes a full-density SQL pull through publication and authorized Chromium display for one synthetic aircraft with 7,500 jobs. Cold, interrupted and repeat runs took 279.993, 276.926 and 279.831 seconds. Both plan fingerprints repeated and the independent checks recorded zero violations and zero required skips. The receipt retains search budget and acquisition clock warnings. The [50-aircraft result](../../evidence/26/fleet/README.md) still covers only 5,000 jobs. The [scale gate](../../../prompts/30_SIMULATION_SCALE_PERFORMANCE.md) remains open for 325,000–375,000 jobs.

### Stage 29 fixture verified on December 13

The [digital twin, scenarios and explanations](../../evidence/29/REPORT.md) passed the synthetic trial with six aircraft. Eighteen checks reconciled the closed shift. Two scenario validations left the published plan, commitments and performance evidence intact. SQL Server roles separated the evaluator, app and display reads. No live provider was enabled.


### Stage 28 fixture verified on December 13

[Eight league views](../../evidence/28/REPORT.md) passed 64 authenticated browser visits, 15 serializer and API tests, 22 league browser tests and eight operational UI regressions. The restricted SQL reader matched all 11 file-backed operations for one synthetic week. A prior dashboard CI check mistook a serializer call for a second policy reader. The scoring module now returns the exact pair of policy weights. All 42 scoring and rollup tests passed, along with 97 registry, access, import and game regressions.


### Stage 27 fixture verified on December 13

[Operational views](../../evidence/27/REPORT.md) passed the 25-test gate, 220 authenticated browser visits, the 24-view seven-state test and separate workflow checks. The 122 captures and computed contrast results use the six-aircraft demo. A fresh demo now grades the closed shift in separate evaluator processes. Replaying it did not append duplicate evaluations. Use `serve --closed-demo` to align the fixture clock with that evidence.

### Stage 26 fixture verified on December 13

The [authenticated dashboard and API](../../evidence/26/REPORT.md) passed 133 focused checks including 14 Chromium cases and an additional 20 SQL role and publication tests on a disposable SQL Server 2022 instance. All 42 reads across 11 personas returned expected results without a forbidden planning-artifact read. The separate replica reconciled eight stored team assignments, verified a later evaluation, expired old dispatch decisions and tested commands. Changes to the CLI catalog and fixture pointer tests reflect the expanded operation set and the new display indexes.

[Two full synthetic pre-shift runs](../../evidence/26/fleet/README.md) started at the earlier of cut or pull. Chromium showed all 50 aircraft to the manager at 243.040929 seconds cold and 203.609069 seconds with interrupted publication and recovery. The team lead saw 36 checked assignments with named crews and reasons at 240.941515 and 201.710692 seconds. The comparisons matched decisions and independently verified published costs, goals and signatures. This is a **5,000-job** result, with 2,354 historical completions, 2,644 scheduled jobs and two held. Both executions used synthetic rosters, no incumbent, and zero improvement moves. The [manifest optimization](../../evidence/26/projection/README.md) saved 30.59% median CPU in a separate encoding test.

The production-density target still needs compact bounded input, candidate and publication storage, coordinated replay, a suitable staffing horizon and two measured full-density runs. The [specification review](SPEC_CONFLICTS.md) and [stage 26 decisions](DECISIONS.md) describe current boundaries. No company environment has been tested.

## Build resumed on 2026-12-12

The post-review instruction to incorporate the findings is recorded in [A-13 to A-16](DECISIONS.md).
See the [build plan](BUILD_PLAN.md) and [application setup](../../README.md).
Read earlier statements about the pause and absence of code as the history of stage 00.

A [completed synthetic season](../../evidence/25/REPORT.md) recorded 31 played games and two held for uncertain evidence. Corrected Week 8 results updated the standings through Week 10 and preserved the original revisions. [Seven SQL integration checks and the upgrade through version 11](../../evidence/25/sql-checks.txt) passed. The separate [50,000-game calibration](../../evidence/25/calibration.md) passed. Gridiron has no effect on manufacturing decisions or the scheduling clock.

[Weekly team game](../../evidence/24/REPORT.md) compares six synthetic teams over a separate 12-week history. It carries forward ratings for a week with no planned work and withholds them if an input is missing or minutes fail reconciliation. The restricted SQL reader matched all nine input views before and after a correction. League results never drive manufacturing decisions.

In the [offline dashboard](../../docs/execution/dashboard/index.html), choose **Recognition → Team game** as the building director. Select Week 8 and switch between Original and Revised to see a late completion restore 60 planned minutes. [The browser test](../../docs/execution/dashboard/game-browser.json) verified eight weeks at seven widths including the revision. It made no network requests. The role selector demonstrates the interface only.

[Weekly readback](../../evidence/24/parity.json) matched every rating and receipt in weeks 1–6. Only Steel differed in weeks 7–8, as expected from the deliberate discrepancy in its file history. The [retention test](../../evidence/24/store.json) removed 3,028 synthetic player records and preserved all six team ratings and their 30 measures.

A [single synthetic pull](../../evidence/20/pull/README.md) captured and checked 2,225,310 rows, including all 375,000 jobs, in 182.538 seconds after optimization and a JSON depth correction, down from 302.642 seconds. All 46 dataset receipts matched. Two [5,000-job plans](../../evidence/20/dynamic/README.md) tested a change in fleet membership. Each produced 48 delivery forecasts and two blocked aircraft. The full cut still exceeds the V1 snapshot limit before scheduling.

Two [fixture benchmarks](../../evidence/20/fixture_speed/README.md) reduced CPU time to prepare 23,714 projection rows by 71–82%. The stored bytes and verification hashes matched in both runs. SQL timing needs a separate test.

A [standalone compression test](../../evidence/20/sections/README.md) reconstructed a 114.25 MB aircraft section from 7.16 MB. The isolated reader peaked at 78,252 KiB. Serial processing of 50 similar sections could consume the entire 900-second allowance. This format remains experimental.

[Fleet observation replay](../../evidence/21/fleet/README.md) tracked all 14 units on 12 aircraft during the first shift. The final repeat admitted zero duplicate credits. [Snapshot replay](../../evidence/20/replay_optimization/README.md) on one 7,500-job aircraft fell from 26.69 to 13.46 seconds and peak memory dropped by about 120 MiB. [Hashing 20,000 synthetic assignments](../../evidence/20/candidate_hash/README.md) used 49,260 KiB at peak, down from 214,876 KiB. These isolated measurements exclude full-fleet scheduling and display.

[Position ownership](../../evidence/22/ownership/README.md) reconciled jobs split across stations and a mid-shift transfer using synthetic assignments. A [four-year worker](../../evidence/22/long_range/README.md) covered 140,256 team-shifts in four windows with 40,032 KiB peak process memory. The [direct encoding experiment](../../evidence/20/direct/README.md) recovered all 114,237,609 bytes from a 6,766,576-byte representation on one aircraft. All three remain isolated experiments.

[The full-density storage trial](../../evidence/20/scale/README.md) packed **375,000 jobs on 50 aircraft** in 322.89 MiB. Reconstructing each line verified every original byte. Of these jobs, 755 were blocked and stayed visible. All aircraft had a daily rate, including 16 clearly marked minor-model estimates. The two workers took 951.76 seconds including a 62.17-second stagger. They processed separate synthetic captures before any global solve. The 900-second target remains open.

[Reusing qualification checks](../../evidence/20/hotpath/README.md) cut the scheduler’s qualification table from 4.38 MB to 0.88 MB in a 7,500-job overload test. The repeat used 7% less solve CPU. The first timing pair had competing work. Both pairs returned identical schedules and all 15 required validation groups passed. The roster covered 2,146 jobs and left 5,354 deferred, so delivery remains unknown.

[The calendar and staffing trial](../../evidence/20/horizon/README.md) found that the calendar ended before 49 deadlines. Adding five explicit synthetic work dates cleared those warnings without changing due dates. Three ordinary dense aircraft alone needed 1,544,340 mechanic minutes. The entire extended roster could supply at most 678,840. Keep this case for overload testing. A representative shift also needs a mix of completed, started and remaining work and a dated roster.

### Stage 24 producer checks on December 13

[The six prerequisite checks](../../evidence/24/preflight/README.md) now pass. Version 10 removed 26 broad permissions and added three column-specific permissions. The scoped retention test created separate preview and apply receipts. SQL Server 2022 installed the schema from scratch, repeated all ten migrations on a second database, preserved the earlier manifest digests and passed 79 migration cases. A fresh projection matched all 56,021 rows. The weekly game and its access-controlled cards still need independent checks. These are synthetic checks only.

### Stage 23 fixture verified on December 13

[Team recognition](../../evidence/23/REPORT.md) now follows a committed evaluation. A failed writer left the grade and plan intact. Replaying after recovery appended only missing events. The signed 800-job plan credited 14 units on 12 aircraft in its first shift. A late void reduced 249.6 points to 228.8. The frozen plan and original evidence remained readable. [SQL and file results](../../evidence/23/sql.json) matched for the same 09:40 cut. All seven disposable SQL tests passed, along with 172 targeted checks outside the SQL server and the supplemental missing-lineage tests. The [preview](dashboard/README.md) links team awards to the shift results. Personal ratings remain off. The demonstration policy and offline UI confer no production authority.

The [stage 24](../../../prompts/24_GRIDIRON_DOMAIN_AND_RATINGS.md) dependency check found two gaps. The application matrix in schema/roles.yaml lines 89–90 still grants table-wide writes in breach of [RSG-03](spec_conflicts/detail/RSG.md#rsg-03). GRIDIRON_PLAYER_EVIDENCE exists at schema/tables/03_focus_control.yaml line 281, but focus/retention.py line 18 omits it and the installed procedure lacks preview and a durable receipt. Apply the [P25-11](spec_conflicts/detail/P25.md#p25-11) and [R12b-01](spec_conflicts/detail/R12b.md#r12b-01) producer corrections before league reads. The full-density fleet timing and authorized web delivery remain open.

### Stage 22 fixture verified on December 13

[Team performance and job outcomes](../../evidence/22/REPORT.md) now use one exact formula and an append-only ledger. The six-aircraft plan credited 242 of 1,008 expected minutes. An unresolved sequence event withheld one team result and the combined score. [A 09:40 pre-shift SQL cut](../../evidence/22/sql.json) matched the file baseline at the same time. The separate [800-job fleet check](../../evidence/22/fleet.json) matched all 14 scheduled tier and outcome records on 12 aircraft, with no grade written during the shift and no duplicate after closing. [Shift results](dashboard/README.md) lets a reviewer inspect both dated examples.

[Streaming reads](../../evidence/22/range/README.md) reduced peak process RSS for 38,400 synthetic team-shifts to 36,600 KiB. Aggregation took 5.104 seconds, excluding generation and SQL. A first rehearsal properly detected the superseded retention procedure. A fresh disposable installation passed migration 9, source discovery and 19 targeted integration cases. The broader suite passed 3,220 tests and skipped 45. Its sole failure detected a projection receipt from the previous schema. A fresh SQL Server 2022 [projection receipt](../../evidence/22/sql-1.json) matches all 56,021 rows across seven tables after migration 9, with zero residual rows after rollback. All 22 projection tests passed on rerun. OD-16, production team and position mapping, live timings, authorized display and dense fleet admission remain open.

The 900-second 375,000-job objective still requires a compact, replayable source format.

### Stage 21 fixture verified on December 13

[Three observation cuts](../../evidence/21/REPORT.md) reconciled 15 rows across eight feeds on one pre-shift plan. Nine rows were already known, five were new and one invalid report was quarantined. Two units earned 242 standard person-minutes. One independently reviewed miss was excused. Six submitted claims remain for review. [Shift evidence](dashboard/README.md) displays this archive by team. The SQL comparison holds planning time fixed at 09:40 UTC. Using 10:00 in the separate file demo changes whether one amendment is eligible. Coverage and clock rules remain independent of the pre-shift schedule. Live producers (OD-15), reviewer mapping (OD-17) and production load checks remain open.

### Stage 20 fixture verified on December 13

[Two fresh synthetic SQL databases](../../evidence/20/fleet/README.md) returned matching decisions for 50 aircraft, 800 jobs and 105 named workers. Verified executable projections took 44.269 and 67.410 seconds, and both projections took 76.007 and 112.025 seconds. The [pipeline report](../../evidence/20/REPORT.md) separates the cut-to-finalize window from the 900-second target through an authorized display. Full-density scheduling, display and production integration remain open. The [lossless packing trial](../../evidence/20/packing/README.md) restored a 114.24 MB snapshot from 6.77 MB. A second offline test preserved all 2,421,251 IDs in a 375,000-job projection. The [dashboard](dashboard/README.md) includes the two SQL receipts and each line’s projected cost. Verification covered the third-attempt crash, alerts after intake failures and seven-table parity. [CI templates](../../ops/schedules.md) are disabled.

### Stage 19 fixture verified on December 13

[Three publications](../../evidence/19/fleet/README.md) cover 50 aircraft, 800 jobs, 105 named workers and two shifts with one absence and a qualified substitute. Initial and repaired executable publications took 93.702 and 79.702 seconds including verification. All 1,416 prior segments were accounted for. Four separate dispatch checks passed. See [publication and dispatch](../../evidence/19/REPORT.md) for SQL role boundaries, recovery after eight interruptions, current source denials, signature checks and preserved goals. Two cuts on the SQL replica resolved the pending prior-plan checks from stage 18. The seventh migration verified and retried cleanly.

[Capacity measurements](../../evidence/19/manifest/CAPACITY.md) show that the upper workload still exceeds the snapshot format's limit. Operational verification needs the actual production distribution of open work, tooling evidence, authorized display, source transport and cold and repeat timing.

The [role dashboard brief](ROLE_DASHBOARDS.md) adds the owner's requirements for scoped production and support queues, explanations and fast historical comparisons to the build. The [interactive preview](dashboard/README.md) passed 98 layout checks across 14 roles. The [historical query trial](dashboard/ranges/README.md) tests 375,000 synthetic jobs over four years. They are independent of the running application. The web shell still fails closed pending a trusted display verification result. The operational dashboard gates still depend on observation, grading and authorization.

### Stage 18 fixture verified on December 13

[Independent validation](../../evidence/18/REPORT.md) rejected all 49 altered cases. Both CLI clients checked a two-shift repair with all 15 required groups active and identical receipts. [Two-shift fleet trials](../../evidence/18/fleet/README.md) preserved the decisions across 12 cuts on 50 aircraft. The first shift placed 800 jobs. The second kept all 50 estimates with an inspector absent or with a verified substitute for the absent mechanic. Without the substitute 88 jobs were deferred.

[One 7,500-job cut](../../evidence/18/volume/README.md) took 107.922 seconds through a fresh recheck. The file journal and its verified reconstruction accounted for 74.794 seconds. [The 51, 100 and 150 aircraft tests](../../evidence/18/scale/README.md) use a smaller template per line. These are synthetic results.

Next follow [stage 19](../../../prompts/19_PUBLICATION_AND_DISPATCH.md). Still open are verified publication, reliable dispatch, two consecutive SQL cuts with a signed prior plan, frozen goals, performance scoring, [inspection-only carryover](../../evidence/18/HANDOFF.md) and the 375,000-job timing objective through authorized display.

### Stage 17 fixture verified on December 13

[Plan repair and search budgets](../../evidence/17/REPORT.md) passed the 47-test gate, 64 related tests and 15 worker checks. The local regression run during integration passed 2,601 tests with 30 skips. Targeted tests covered subsequent receipt safeguards. All 86 budget and control runs passed the 11 current checks. DEC-34 remains open.

[Two shifts on 50 aircraft](../../evidence/17/fleet/README.md) covered 800 jobs across four positions. The inspector case kept all 50 finishes. A mechanic absence deferred 88 jobs. [One extra qualified alternate](../../evidence/17/fleet/Contingency.md) restored all 50 estimates. The third-shift handoff still needs explicit evidence for inspection-only work. [Reuse of availability calculations](../../evidence/17/reuse/README.md) preserved decisions in two trials on one 7,500-job aircraft. Rebuilding and verifying inputs took longer than the optimized solve.

Next follow [stage 18](../../../prompts/18_INDEPENDENT_VALIDATOR.md). The complete independent checks, publication, display, frozen goals and 375,000-job end-to-end target remain open. All runs are synthetic.

### Stage 16 fixture verified on December 13

[Commitments and delivery changes](../../evidence/16/REPORT.md) recovered seven prior assignments in a new process. Three kept the original crew and start, one kept its start with another crew. The remaining outcomes explain unsafe timing, merged work and work beyond day two. Forecast history survived replay and interrupted writes on a disposable SQL Server 2022. The local suite passed 2,520 tests with 30 skips. The separate database run passed all 12 delivery cases and 149 SQL tests.

[Two 50-aircraft runs](../../evidence/16/positions/README.md) covered 6,000 jobs in 65.926 and 70.955 seconds through first-pass validation. All aircraft still had unfinished work. The [profiling experiment](../../evidence/16/profiling/README.md) tested temporary caches on a single large aircraft. The production engine still uses the original calculations. The current synthetic repair pool cannot complete the full stress load. A representative capacity and horizon trial, more efficient snapshot storage and complete cut-to-display evidence remain open.

Next follow [stage 17](../../../prompts/17_PLAN_REPAIR_AND_SEARCH_BUDGET.md) for plan repair and search budgets. Full independent checks, acceptance, dispatch, actuals, grading and production testing remain open. Only synthetic sources were used.

### Stage 15 fixture verified on December 13

[Whole-fleet scheduling](../../evidence/15/REPORT.md) runs separate executable and forecast plans. The 50 × 14 worker exercised economic redispatch, candidate storage and validation, twice with identical decisions. Synthetic exposure on the 40 known finishes fell from $842,017.45 to $204,160.71, with ten unknowns unchanged. The size sweep reached 300 template aircraft. Core checks cover V1–V9 plus inventory and lineage. No tool-demand source. No production or publication claim.

[D-37 and D-38](../../evidence/15/volume/REPORT.md) use four working dates per position and 4,500 baseline tasks plus 3,000 distinct repairs per line. All 375,000 tasks and 920,494 hard links passed real census and topology with every repair open. All interior baseline jobs have two to five predecessors and two to five successors. A hold on one line blocked only its own downstream job in the two-aircraft scheduler test. The prior stress fixture separately checked 1,250,000 links. One 7,500-open-task aircraft took 63.069 seconds through candidate validation on the new network. The [four-position sample](../../evidence/15/positions/README.md) dispatched 786 jobs on 50 aircraft twice. These separate experiments do not yet prove the 900-second target.

Next implement the accepted incumbent path and delivery commitments. The 512 MiB raw snapshot bound and the cost of replay require more scaling work before the full volume can be processed. Independent release checks, production inputs, controlled publication, recovery, authorized display and grading remain open.

### D-36 operator pricing revision on December 13

[Model estimates](../../evidence/14/d36/REPORT.md) now fill absent airline and minor-model pairs, including QR and TK 787-10. All 36 combinations have rates. The exact operator rows and admission revision 7 remain reproducible. Revision 8 stores estimates separately as assumptions. A fresh disposable SQL Server query and readback preserved the full rational amount. The mixed 50-aircraft synthetic register uses 40 exact pairs and ten estimates.

### Stage 14 fixture verified on December 13

[Delivery pricing](../../evidence/14/REPORT.md) resolves exact operator and model rates at the same cut as work and roster evidence. Two repeated cost checks retained every line and reproduced the output bytes. With hypothetical releases on 50 aircraft, 48 finishes were known, one conditional and one unknown. The unknown crew demand on 1306 precludes a cost despite a known rate. The owner comparison preferred $51,350 to $114,000 unless a commitment was lost. Offline tests passed 2,052 with 26 skipped. SQL Server replayed four migrations and passed 149 repository and 72 integration tests.

Next, choose placements across the whole fleet, including economic redispatch A44. Independent validation, publication, access, performance reporting, recovery and 900-second timing remain unverified. OD-06 and OD-12 require workplace rate authority.

### Stage 13 fixture verified on December 13

[Named crews and shared resources](../../evidence/13/REPORT.md) use the scheduled roster without waiting for clock marks. A shared ledger processed 414 fixed-time bookings for 143 jobs across 48 aircraft in a 50-aircraft, 151-job cut. One completed job and seven blocked jobs account for the rest. A repeated probe reproduced all duties, including 96 person-transfers. This exercise did not choose the start times. Offline tests passed 1,940 with 25 skipped. SQL Server 2022 replayed three migrations and passed 149 repository and 71 integration tests.

Next, implement exact late-cost evaluation, including the treatment of unresolved rates and dates. Full scheduler placement, independent validation, delivery, performance and complete cycle timing are pending. Real roster and transfer evidence are workplace checks.

### Stage 12 fixture verified on December 13

[Inspection, crew demand and release gates](../../evidence/12/REPORT.md) now enter the same snapshot as the roster and dependency graph. A 50-aircraft trial expanded 870,100 phases in 42.16 seconds and checked the model in 4.93 seconds with zero issues. This measures those two steps only. All 12 work tables matched the sealed manifest. The offline suite passed 1,802 tests with 25 skips. Disposable SQL Server passed 147 repository tests and 71 further integration tests. In a separate test a one-minute error rejected the run before snapshot creation.

Next, implement the cross-shift duty ledger, finite crew selection, transport time, utilization and protected inspector holds. A33 has its demand half only. OD-03 hold and inspector pool authority and the provisional missing-buyoff rule remain open. No executable plan or complete-cycle timing yet.

### Stage 11 fixture verified on December 13

[Dependencies, repairs and part releases](../../evidence/11/REPORT.md) carry conditional work and receipt evidence through downstream jobs. The 50-line repeat processed 375,050 jobs and 1,499,450 dependencies in 21.25 seconds before encoding. Repeated dependency data fell from 1,248,486,351 to 44,998,644 bytes with every link checked. The 100- and 150-line trials isolated the same single affected aircraft. 1,676 offline tests passed with 24 skips. All 13 SQL scripts, 147 repository tests and 66 further integration tests passed on disposable SQL Server 2022.

Next, derive inspection work and phase endpoints for each job. Replace the SQL test's temporary parent flags and verify every node and dependency. Real concurrency, repair classification and receipt evidence require workplace verification. The fleet timing excludes placement, validation, publication and display.

### Stage 10 fixture verified on December 13

[Calendars, station dates and roster capacity](../../evidence/10/REPORT.md) now enter the same snapshot. The six-aircraft pre-shift test included 69 shifts, 384 pools and 2,790 membership rows. A later observation test had two fewer memberships. Both SQL projection variants matched the file store. 1,476 offline tests passed with 22 skipped. The disposable SQL Server 2022 trial passed all 13 scripts, 147 repository tests and 60 further integration tests. [The 50-aircraft calendar trial](../../evidence/10/SCALE.md) measured a year of per-line dates. The 900-second complete workflow remains unverified.

Next, build the dependency network, rework and part releases. OD-04 real shifts, breaks and overtime, OD-05 station-date interpretation and OD-10 roster inputs remain workplace checks.

### Stage 09 fixture verified on December 13

[Simultaneous crew and duration](../../evidence/09/REPORT.md) now feed the admitted snapshot. Seventeen jobs have time and crew estimates. One was complete and one remains blocked. All nine SQL rework groups matched Python. Damaging one episode blocked promotion and retry after repair succeeded. The same SQL pass exercised 13 scripts, 147 repository tests and 56 further tests. The [synthetic benchmark](../../evidence/09/SCALE.md) checked 375,050 indexed lookups per path in 0.40 to 0.60 seconds. No placement or publication is included.

Next, use line calendars to build shifts and resolve roster availability on the cut itself. Check due dates against calendar coverage. OD-02 and OD-08 producer verification, live execution and the 900-second full-cycle test remain open.

### Stage 08 fixture verified on December 13

[Individual qualifications](../../evidence/08/REPORT.md) now block the job with unknown requirements, preserve affirmative waivers, and check each person's credentials across the full work interval. All 342 Python and SQL shift comparisons matched across 19 demo jobs. Seven roles used test-only slots. 1,300 offline tests passed with 20 SQL-only tests skipped. The disposable instance passed all 13 scripts, 147 repository tests and 50 further integration cases. Two [candidate checks](../../evidence/08/HOLDING_SCALE.md) measured 375,050 calls in 2.645 and 2.530 seconds. This is a component measurement.

Next, determine simultaneous crew count, flow time, and rework P75 from completed episodes. No role fixture count enters the scheduler. OD-09 requirement census, OD-10 assigned rosters and applicability rules still need live verification. The full scheduling and accepted-display target remains open.

### Stage 07 fixture verified on December 13

[Real roster capacity](../../evidence/07/REPORT.md) follows the owner's December 13 clarification. Policy revision 2 admits effective real assignments without an attendance-day requirement. At 05:40, eight admitted mechanics permit six activations and zero confirmed presences. At the independent 06:00 cut, one absence reduced the cap to five. Both projections passed on SQL Server. The 1,194 offline tests and separate 147 repository and 42 integration tests passed. Team inference matched all 21 columns for 12 records. The two cutoff results are separate tests, never a second operating run.

[Workforce scaling](../../evidence/07/POOL_SCALE.md) measured 1.5492 seconds median for 375,050 census rows, 990 people and 90 days on synthetic shifts. The full 900-second run is outstanding. The technical assignment source and roster still require owner-side live verification. The earlier storage measurements remain relevant. The next stage verifies individual qualifications, full crew coverage and qualification intervals. Calendar integration follows in stage 10.

### Stage 06 fixture verified on December 13

[Input cut, admission and recovery](../../evidence/06/REPORT.md) passed 1,098 offline tests with 11 SQL-only tests skipped, 13 SQL scripts, 147 paired repository tests and 27 acquisition, snapshot, source and economics cases with the disposable SQL harness. A second acquisition kept the same snapshot and version. Seven unknown producer clocks and one unprobed team inference feed block an executable plan. All 35 operational projections await later providers. See [compression measurements](../../evidence/06/COMPRESSION.md) for bounded exact string reuse and SQL storage results. No enterprise sources, hosted jobs, or released schedules.

Next in stage 07, calculate mechanic team evidence on this same cut, then build attendance and leave rules, real and forecast-only capacity and the workforce projection tests. Keep the 240-second acquisition and 900-second first-pull-to-screen tests open. The full scheduler, independent validator, publication, operational UI and grading remain ahead.

### Stage 05 fixture verified on December 13

The [inventory report](../../evidence/05/REPORT.md) covers 45 planning inputs, 53 queries and 52 matched contracts, including deliberate drift, a concurrent batch replacement, exact text semantics and one disposition per job. All 985 offline, 147 repository and seven SQL source tests passed. The fixture reconciles six aircraft and 19 jobs. The scale test generated and reconciled 375,050 jobs in 6.12 seconds. It measured the in-memory census only. Live discovery and hosted CI remain untested.

The next step in stage 06 is to admit one immutable, replayable run with a consistent source cut, per-input readiness, economics provenance, and verified projections before moving the current head. The full through-delivery scheduler, independent constraint validation and pre-shift publication still need to be built. The 900-second goal remains open.

### Stage 04 fixture verified on December 13

[Storage and recovery](../../evidence/04/PERSISTENCE.md) covers the final disposable SQL Server build, durable fixture and SQL repositories, application role corrections, and per-scenario web storage. The clean run passed 12 SQL scripts, 147 repository and migration tests and 857 offline tests. The installer applied 305 managed objects with identical catalog metadata and guarded recovery. No live installation, hosted jobs, signed operational display or planner run.

The compressed 50-aircraft **storage** profile verified 2,801,050 projected rows. The total before rollback was 351.87 seconds, with 266.53 seconds for writes. The 240-second acquisition allocation and 50,000 disposition rows/s target remain missed. Keep those findings open for stages 20 and 30. All earlier failures are retained in the register. Next in stage 05, read the complete uncapped inventory and reconcile each job at the cut.

#### Earlier stage 04 measurements

**12 December 2026 · Scheduling priority.** The [delivery plan](SCHEDULING_DELIVERY.md) records the confirmed CS744 plus two calendar days rule and the milestones for a planner-usable schedule. The [candidate storage test](../../evidence/04/ASSIGNMENTS.md) calculated a one-shift scenario with two named mechanics and an inspector per job. The pair gained $1,212.82 in modeled controllable cost. The 50-aircraft scenario placed 50 final jobs. In the disrupted scenario 45 fit, two lacked parts and three lacked capacity. All five unknown costs remained visible. The test uses fixed crews and slots and cannot publish. Full scheduling, all 33 groups, throughput and grading remain unverified.

Two fresh SQL Server 2022 containers passed the 12 scripts, returned the same assignment digests and rolled back the trial rows. All 706 Python tests passed. The fixture-only migration preview found 299 declared objects from 27 files and kept 31 source tables external. [Preview](../../evidence/04/migration-dry-run.json) and [tests](../../evidence/04/assignment-tests.txt). No live database or hosted CI jobs were used.

[Development guide](SYNTHETIC_DEVELOPMENT.md) and [SQL rehearsal](../../evidence/04/REHEARSAL.md). On December 12 the offline and final SQL 50-aircraft replays matched across 2,801,050 projected rows. Local generation, write and readback took 350.37 seconds before rollback. Writes alone took 259.81 seconds, against a 240-second acquisition and admission allowance. See the test report for timing limits. The first 4 GiB SQL run timed out during rollback. A fresh connection confirmed cleanup. The repeat used a 10 GiB SQL limit and a longer test-client timeout. These measurements cover storage only. The [earlier test](../../evidence/04/REPORT.md) of a single 100,000-row table reached 24,242 rows/s against the 50,000 engineering goal.

The earlier storage run passed 661 Python tests and all 12 SQL scripts locally. The 12-role check matched the generated grants. The two-feed shift replay preserved the plan and 200-minute goal while retaining a late start, both completion revisions and a temporary inspection hold. GitLab commands were checked locally. No company infrastructure, hosted jobs, operational scheduling or official grading was used for this rehearsal.

**Historical action list from December 12.** Apply the reviewed migration in a disposable database, verify its ledger and catalog, then test restart, rollback and durable paired repositories. Re-test database growth, commit, rollback and recovery at identical volume. Resolve the signer discrepancies P04-12 and Q03-04 with the schema owner before publication. The platform team owns trust verification, job isolation and the workplace trial. Keep the live path disabled. The stage 05 source contracts and stage 06 six-aircraft input follow these gates.

### Stage 03 fixture verified

[Web host report](../../evidence/03/REPORT.md). A real local Waitress process returned live and correctly refused readiness with no source or plan. 509 tests and the browser flow at four widths passed. Settings, test personas, role checks and APIs use fixture inputs. The public registry has three operations and the 286 remaining rule consumers are tracked. The UI is a readiness view only.

### Stage 02 fixture verified

[Domain report](../../evidence/02/REPORT.md). 149 domain tests passed, 380 total. A04 and A90 identity checks, the golden digest, DST examples and pure import passed. The 50-line identity test does not measure scheduling performance. Future stages own the remaining snapshot sections, service implementations and the actual plan and evaluation runs. The Python reference precedes any Rust wheel.

### Stage 01 fixture verified

[Foundation report](../../evidence/01/REPORT.md). The 231 tests, schema and economics checks, independent policies, restricted JSON round trip and 12 disposable SQL smoke scripts passed. Three CI files were added, including the A-05 parent wrapper outside the application. The originals in the specification remain unchanged. A-15 makes ODBC optional. A-16 permits Rust after parity and profiling. Live dependencies belong to the owners in the [build plan](BUILD_PLAN.md). No full-fleet or workplace measurement has been taken.

## Stage 00 archive (2026-12-12) — performance and grading review

- The owner confirmed [one pre-shift production cycle ready at shift start](PERFORMANCE_GRADING.md). Keep [intraday changes](PERFORMANCE_GRADING.md#capture-the-changes-that-explain-a-miss) separate from scheduling, dispatch authorization and final grading. The existing design covers custom periods through 400 days. Live policy, roles and feed readiness remain open.
- Reviewed [all 33 constraint groups](CONSTRAINT_OPTIMIZATION.md) and added [six findings](END_TO_END_PERFORMANCE.md). Checked 1,478 reports in 104 units. All have second readings. The 1,418 surviving reports have 2,728 matching primary quotes, 24 within one line, and 108 recorded absences. The [register](SPEC_CONFLICTS.md) has 865 standing entries (10 owner, 601 behavior, 254 editorial), 63 refuted and 83 impossible gates or tests. Rounds 6 and 7 reconciled SS-01 with Y01-04. All eight final rulings in this follow-up were saved correctly.
- Ran all twelve SQL smoke tests and [synthetic experiments](../../evidence/00/performance/README.md). Writing and verifying 1,258,325 synthetic edges took 138.96 s with JSON and 166.37 s with ODBC. Reproduced two cleanup failures, a team-inference race, two intraday collection gaps and two qualification and search counterexamples. No live timings or application runs.
- [GitLab and Python](GITLAB_DATA_PIPELINE.md) is the preferred transfer route. In a fresh job process with no `pyodbc`, a restricted login verified 5,000 JSON rows with `pymssql` and rolled back to zero. `teradatasql` imported. No company or GitLab access tested.
- Next work after owner release is to instrument every handoff and compare component timings with full cut-to-ready runs under identical constraints. The [owner list](OWNER_REVIEW.md) covers the existing release decision. A-07 remains in force. No specification or application changes.

## Earlier review (2026-12-12) — initial register delivered

- Completed [the register](SPEC_CONFLICTS.md) and the [consolidated owner list](OWNER_REVIEW.md). Recovered the
  missing report inputs, confirmed SM-01/P15-18 was already settled, reconciled the six other cases, and added
  [SR-01](spec_conflicts/detail/SR.md#sr-01) on the rounding of elapsed time. No specification changes or application code.
- Checked 1,472 reports in 102 units. All have second readings. The 1,412 surviving reports had 2,716 matching primary quotes
  (24 within one line) and 108 recorded absences. After folding and judgment, 859 entries stand (10 for the owner, 595 behavior, 254 editorial) and 63
  were refuted. There are 83 gates or tests that cannot pass as written. Rounds 4 and 5 checked 41 and 6 linked
  cases respectively. None remain to reconcile. [Evidence and limits](spec_conflicts/out/consistency/POST_SQ.md)
  cover the missing summaries and the 16 notes on applying corrections.
- The [timing review](OPTIMIZER_TIMING_REVIEW.md) finds 900 seconds budgeted through validation at 50 aircraft and
  1,080 through acceptance before additional waits. No measured optimizer run yet. D-28 and the A-07 pause remain in force.
- Next, the owner chooses whether to release stage 01 under the proposed readings and defaults or to authorize
  specific corrections first. Record the answer verbatim and dated in `OWNER_REQUIREMENTS.md` and `DECISIONS.md`.

## Previous session (2026-12-11)

- Done:
  - Closed the gate of stage 00 (`evidence/00/REPORT.md` section 5): the five register files, the twelve self-check
    answers, the owner's requirements verbatim, the list of what was read.
  - Reconciled the owner's brief of 2026-12-04 with the specification, sentence by sentence
    (`BRIEF_RECONCILIATION.md`): 199 findings, of which 95 differ from the specification (6 direct conflicts,
    15 differences from an earlier dated owner decision, 27 things the specification does not contain, 14 where the
    brief is stricter, 33 where the specification is stricter) and 104 are covered; 52 questions for the owner, each
    with the default in force.
  - Restarted the check of the specification against itself (owner ruling A-07) under decision A-08: 101 units of
    reading (every stage prompt, reference page, schema file, SQL file and SQL test, plus cross-cutting censuses);
    every finding is saved to disk when made, its two quotes are checked by program against the cited lines, a second
    independent reader tries to refute it, and the findings that need the owner or change behavior get a final
    judgment.
  - Recorded the owner's ruling A-07 and the economics addendum of 2026-12-04 verbatim (`OWNER_REQUIREMENTS.md`
    Part 3) and decision A-08 (`DECISIONS.md`).
  - Answered the economics addendum (`BRIEF_ADDENDUM_2026-12-04_ECONOMICS.md`): the specification already defines the
    table of economics per line number (`focus.SnapshotAircraftEconomics`, one row per aircraft per run, from the
    owner's rate table by airline and minor model); the repository holds the owner's rate table (94 rates, 63
    operators), the 12-code customer list and the earlier ticket-revenue file; it lacks the real line-to-customer
    mapping (company data), rates for Qatar Airways 787-10 and Turkish Airlines 787-10 (90 of 509 open orders), and
    contract terms. The owner's decision of 2026-11-11 (D-31) stays in force; five open items BA-1…BA-5 below.
- Measured: (commands, timings, counts)
  - `BRIEF_RECONCILIATION.md`: 727 citations of specification lines checked by program — every cited file exists and
    every line range is inside its file.
  - Economics addendum: every figure in it is recomputed from `fixtures/economics/` by
    `evidence/00/economics_addendum/recheck.py` (exit 0; output `recheck.out`) and `spread.py` (output `spread.out`).
  - No specification file is changed: `git diff --stat d6ba4aa HEAD -- . ':!focus-app'` is empty.
  - Baseline of the specification (unchanged since 2026-12-04): `python tools/schema_tool.py check` →
    `OK: 186 tables, 2304 columns`; `tools/verify_sql_server.sh` on SQL Server 2022 `16.0.4325.4` exit 0, SQL test
    files 01–12 passed (`evidence/00/baseline_verify_sql_server.log`).
- Blocked (on whom): **the build is paused by the owner's ruling of 2026-12-04 (A-07): no application code and no
  stage 01 until the owner has the complete, verified list of the specification's internal differences and releases the
  build.** On the owner: the release, and the answers below (each has a default, so none of them blocks by itself).
- Interrupted: the checking run of 2026-12-04 stopped when the build session reached its weekly usage limit. The 65
  findings it had written down were kept and re-checked by program (all 65 quotes stand); what its readers had found
  but not yet written down was lost and is read again. The restarted check saves every finding to disk as it is made.
## Open questions for the owner (id, question, default in force)

See [the combined decision list](OWNER_REVIEW.md) for current choices and defaults. **(1) The owner's brief of 2026-12-04 against the specification** — 52 questions in
[`BRIEF_RECONCILIATION.md`](BRIEF_RECONCILIATION.md), section "Questions for the owner". The first twenty change what
is built and are repeated here (BR-nn is question nn of that section); questions 21–37 are meanings of source data
that keep live work out of the plan until answered, 38–50 are operating choices with a working default, 51–52 are
sizes of the synthetic data sets. **(2) Differences inside the specification itself** that only the owner can settle —
listed in section 2 of [`SPEC_CONFLICTS.md`](SPEC_CONFLICTS.md) with the two additional rulings shown for attention. **(3) The economics
addendum of 2026-12-04** — five items BA-1…BA-5 from
[`BRIEF_ADDENDUM_2026-12-04_ECONOMICS.md`](BRIEF_ADDENDUM_2026-12-04_ECONOMICS.md) section 8, repeated after the
BR rows. Until a question is answered the default named is in force and is recorded as a default, not as an owner
decision.

| id | question | default in force |
| --- | --- | --- |
| BR-01 | Fleet size. Today's brief says "limited to 50, oldest to most recent aircraft"; your decision of 2026-11-11 (D-32) is recorded as "a dynamic 50 aircraft only depending on what tasks are open" and is built as no limit. When more than 50 aircraft have open tasks (the live source showed 150 on 2026-10-27), should the run schedule all of them or only 50, and if 50, the 50 lowest line numbers with open tasks? | All aircraft with open work are scheduled (D-32). |
| BR-02 | Cycles. When the PNet contains a cycle, should the scheduler break it for that run (relax one chosen dependency and report it to IE), or keep the jobs in the cycle and everything behind them out of the plan until IE fixes the table? | No dependency is relaxed; the jobs in the cycle are quarantined and their successors blocked, with a report. |
| BR-03 | Time limit. Today's brief says the full process "should take no longer than 15 minutes"; your decision of 2026-11-10 (D-28) says "ready to go within 20 minutes". Is the limit now 15 minutes, or does 20 stand with 15 as the engineering goal? | 20 minutes is the limit; the build is engineered to and reported against 15 as well. |
| BR-04 | Run start. Should each run start 30 minutes before the shift (05:30, 14:00, 22:30), as the brief says twice, or 20 minutes before (05:40, 14:10, 22:40), as the specification sets? | 20 minutes before each shift. |
| BR-05 | Wrong jobs. Your example (planned 1,2,3,4; worked 1,3 and four other equal jobs) grades 90.0 under the 80% extra-work rate you set on 2026-11-10 (D-27), where the brief suggests about 600 of 1000. Do you keep 80% for all extra work, or should extra work that replaced a missed planned job earn less (open items OD-21(c), proposed 30% beside a missed gating job, and DEC-33)? | 80% for all verified extra work (D-27); job tiers are stored and reported only. |
| BR-06 | Points per job. Your decision of 2026-11-10 (D-29) makes criticality one value per aircraft, shared by all its jobs and reported only; today's brief describes "a column of point values per job" where a predecessor of many jobs is higher than its successors. Do you want a per-job value shown on the lead's list, and if so based on the number of jobs downstream or on the longest remaining chain of work behind it? | No per-job points; the aircraft's criticality label is shown on each action (D-29). |
| BR-07 | Should criticality or such a per-job value weight a team's grade (open item DEC-31), or stay display only? | Reported only; no grade reads it. |
| BR-08 | Supplier assistance. When a job needs supplier or vendor support, must the scheduler book a limited supplier resource or hold the job until a supplier date, or only show a flag on the job, and what do the two columns of data set 5 hold? | Supplier assistance is not captured and the scheduler ignores it. |
| BR-09 | Who builds and runs the loader that copies the Teradata and Oracle data into the SQL Server staging tables: the company data team (as the specification assumes) or this build? | The company data team; FOCUS reads SQL Server only. |
| BR-10 | Are PNet rows that are not flagged hard (about two thirds of the live table) real constraints the scheduler must obey, and do your 3–6 and 50+ successor figures count them? | Only rows flagged hard are enforced; the others are kept for explanation. |
| BR-11 | Do you want a fleet-wide Daily Plan view (all aircraft, all teams, one date, with text search and the booked crew) added to the 24 specified views, full for managers and limited to own teams for leads? | Not in the specification; recommended as a labeled addition, built only on your yes. |
| BR-12 | For the lead's week-ahead view, is it acceptable that days 4 to 7 are shown as provisional (the scheduler may move them at any run), or should the defended window be widened from 3 days? | One date per request, no week view; commitments defended 3 days ahead. |
| BR-13 | Should the lead's main screen list the shift's missed jobs with a button to give the reason, or is it acceptable that reasons are entered on the separate Shift Performance screen? | P27-09 recommends Shift Performance. |
| BR-14 | Should a lead be able to flag, before the shift, a planned job they know cannot run as scheduled, as an advisory note to IE and planners that does not change the plan by itself? | No such entry exists; the lead files a reason after the miss. |
| BR-15 | Should a mechanic see only the jobs the plan assigned to them (as specified), or also every open job of their own team and shift that they are certified to work? | Assigned duties and own certificates only. |
| BR-16 | For the specification owner: which worker stores IE reviews, the app worker (as the database grants say) or the evaluator worker (as the API and pipeline pages say), and is the standard-revision field 64 or 160 characters? | R11a-01 and R11a-03 recommend the app worker and 64 characters. Confirm before the stage 26 command. |
| BR-17 | Should the detailed rows of past plans and past data snapshots stay query-ready for longer than 30 and 14 days (for example 400 days, or for good) for analytics, chatbot and agent use, or be rebuilt on demand, and must rebuilt rows be readable again through the dashboards and API? | Plan rows 30 days (D-24 with a fixture-default period), snapshot rows 14 days; as written a rebuilt plan would not be readable again. |
| BR-18 | Does the 90-day deletion of the per-job detail behind each score (your decision D-25 of 2026-11-02) still stand now that history is to be retained for analytics and agents? | Deleted after 90 days once the compact job record exists (D-25). |
| BR-19 | May FOCUS delete material that never became an accepted plan (unaccepted candidates and stages after 90 days, source rows of unaccepted runs after 400 days), or must everything be kept? | Nothing outside the four existing purge kinds is deleted. |
| BR-20 | Is it acceptable that delivery dates, late cost and criticality (the forecast) reach the dashboard after the time limit, as long as the shift's work plan is inside it? | Work plan inside the window; forecast after it (D-22, D-28). |
| BA-1 | We read your note of 4 December as describing the late penalty as seats × price per customer, the revenue of a full aircraft. On 11 November you chose the "airline economic proxy" column of your rate table. In that table the proxy is about one sixth (16.6% to 17.9%) of the expected daily ticket sales. Was the note describing how a figure was arrived at, or do you want the daily penalty changed? | The 11 November figure: $39,010.36 to $84,372.07 per aircraft per late day, by airline and minor model. |
| BA-2 | Only if you want a change: which figure? (a) the earlier daily ticket revenue, (b) the expected daily ticket sales in your 11 November table, (c) the revenue of one full flight (about $115,000–$256,000 at the recorded load factors, or $133,000–$303,000 with every seat sold). And is it charged for every day an aircraft is late, pro rata by the minute as today, or once per late aircraft? | Not applicable while BA-1 keeps D-31. |
| BA-3 | Besides the daily rate, do you want the per-aircraft table to show seats, fares and ticket revenue, for information only? | As specified, the per-aircraft table shows the daily rate, due, cost state and the reason when unknown; with the proposed addition G-A1 it also shows customer, minor model and airline. No seats or fares. |
| BA-4 | Your rate table has no row for Qatar Airways 787-10 or Turkish Airlines 787-10 (90 of 509 open orders). Can you supply the two rates or a rule? (Same as register Q11, `docs/reference/04_DECISIONS_AND_LESSONS.md:518`, and question 37 of `focus-app/docs/execution/BRIEF_RECONCILIATION.md:211`.) | Unpriced and listed every run; cost shown as unknown, never zero. |
| BA-5 | The Air Canada 787-10 row of your table says "Planned layout; verify before use". Is it confirmed? It prices 14 open orders. | Used as is. |

## Deviations from the specification (none without an entry in DECISIONS.md)

| Deviation | Decision | Decided by |
| --- | --- | --- |
| The application root is the folder `focus-app/` inside the specification repository's working tree (prompt 01 line 41: "Never write into the specification repository"). No specification file is edited. | A-01 | Owner, 2026-12-04 |
| One file is created outside `focus-app/`: `.github/workflows/focus-app-ci.yml` at the repository root, so that GitHub runs the application's CI (added in stage 01). | A-05 | Owner, 2026-12-04 |
| `policy_id = "POL-" + content_sha`, semantic hash without `revision` — the schema and registry page reading, not prompt 01's (conflict SC-01). | A-04 | Owner, 2026-12-04 |
| `STATUS.json` carries `spec_repository_commit` and the alias `spec_repository_sha` (two prompts name the field differently, SC-02). | A-03 | Engineering |
| The owner selected a dedicated repository for the entire working project. In the destination the original root README is preserved as SPECIFICATION.md. A new root README and GitLab include point to the application. | A-51 | Owner, 2026-12-13 |
| Active demonstration now uses 60/40, sequence charge on pre-relief B, automatic verified relief and role-specific feedback. V1 is available separately. | A-93–A-96 | Owner selected the split and no manual review. Application implementation protects the result when E increases. |
| Additional historical pagination controls and the unexplained MUST filter in the current operation registry extend the parameter list in reference 11 lines 374–375. Existing callers retain their defaults. | A-98, A-99 | Engineering |
