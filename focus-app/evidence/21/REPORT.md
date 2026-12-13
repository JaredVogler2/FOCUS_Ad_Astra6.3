# Stage 21 · Which work was done and what held up the rest?

**Synthetic evidence · December 13, 2026**

One published manufacturing demo plan received three observation pulls. The scheduler ran only before the shift. At 20:00 UTC, two of the 17 original and added units had verified completions. One other unit was excused by a reviewer. The 14 remaining misses included work awaiting review. This fixture deliberately supplies sparse evidence. It cannot estimate how a real team performs.

[Open the dashboard](../../docs/execution/dashboard/README.md) and choose **Shift evidence**. [Team totals](observation.json), [three receipts and original obligation](receipt.json), [outstanding reviews](review.json), [SQL comparison](sql.json) and [storage and access notes](sql-notes.md) are saved alongside this report.

![Shift evidence from the three-pull example](../../docs/execution/dashboard/observation.png)

## Work and reasons

All figures below are exact standard person-minutes. A reviewer can excuse a missed unit. That work remains unfinished. Neither a mechanic report nor an automatically proposed explanation supplies completion credit.

| Team | Frozen | Added | Earned | Excused | Submitted claims awaiting review |
| --- | ---: | ---: | ---: | ---: | --- |
| PROD-A | 550 | 180 | 240 | 240 | One skill shortage for a manager |
| PROD-B | 408 | 0 | 2 | 0 | Two cross-team dependencies for IE |
| QA | 110 | 0 | 0 | 0 | Three cross-team dependencies for IE |
| Total | 1,068 | 180 | 242 | 240 | Six reviews |

The signed goal for PROD-A still has four units. B2 became a fifth unit through an authorized amendment. The reported B1 completion earned nothing. The independent approval for a late part applied to that miss. A verified segment on aircraft 1303 earned two minutes. Its sequence issue had insufficient evidence to classify the decision to start. Keep that uncertainty in any later score. Claims can overlap and their counts cannot be subtracted from missed units.

## Admission, recovery and SQL

The eight inputs cover lifecycle events, labor intervals, defects, attendance changes, credentials, amendments, disruption claims and decisions. The 10:00 UTC plan and the 09:40 UTC comparison are different experiments on the same synthetic production day.

| Pull at UTC | Visible | New | Previously admitted | Quarantined |
| --- | ---: | ---: | ---: | ---: |
| 13:00 | 9 | 9 | 0 | 0 |
| 20:00 | 15 | 5 | 9 | 1 |
| 20:05 | 15 | 0 | 14 | 1 |

A repeat at exactly 20:00 returned the same receipt. A forced interruption just before committing coverage preserved the previous head. Its retry found the already appended facts, advanced the head once and preserved all nine claims, one decision and one sequence violation. A different payload with the same event key and revision stayed in quarantine. Pulling at 20:05 did not advance the producers' 20:00 watermark.

The cross-store exercise uses a **09:40 UTC** planning cutoff for both file and SQL. Both frozen goals already contain B2, so the correct result is 13 admitted and two quarantined. The second refusal is `ALREADY_IN_GOAL`. The same-plan test switches only the input reader and compares every receipt, quarantine and fact. The separate SQL publication uses another scope, so identifiers differ. Compare counts and feed receipts across those publications. The restricted evaluator reads all eight feeds in one snapshot transaction.

## Acceptance

| Case | Expected | Observed |
| --- | --- | --- |
| A26 | Check all relevant hard predecessors at the observed start or finish. Preserve unknowns and charge each planned unit at most once. | FS, SS, FF, lag and AND fixtures retained exact incomplete leaves. One unclassified trigger on line 1303. Two triggers on two units affected 15 minutes once. Voiding the interval removed the charge and kept history. |
| A54 | Preserve eight causes, five normally eligible. Require independent approval. | Self-review, invalid roles, conflicting appeals and an altered taxonomy were refused. Two approvals on one unit counted once. Six open submissions in the example. |
| A55 | Derive defect origin only from explicit evidence and never excuse overruns automatically. | Reversed dependency direction did not change origin. At 2.9 and 3.1 times standard the overrun was a proposal only. |
| A56 | Require verified output. A missing task and a cancellation cannot silently earn work. | Invalid verified report quarantined. Reopened or voided work lost credit, cancellation kept original effort and disappearance stayed unknown. |
| A82 | Freeze the latest finalized plan available at each shift start. Keep amendments separate. | At 05:55, 14:40 and 22:50 the selected plans were first, first and third. A late-only plan was flagged. Four PROD-A units stayed frozen after one addition. |
| A83 | Use half-open regular windows ahead of overlapping overtime. | A regular shift received the overlapping completion once. An early completed phase was separated from an early partial segment. |
| A99 | Read every feed at one cutoff, reject malformed clocks at the feed level, gate coverage, preserve the prior head on interruption. | Eight feeds checked. Missing observation times rejected across all eight. Replay, crash recovery, changed revision and stale watermark cases passed. |
| A121 | Enforce independent authority, claim membership, separate plan-churn review and explicit exceptions in SQL. | Native procedures refused 51512, 51522, 51526, 51524 and 51527. |
| A122 | Preserve canonical UTF-8 bytes and reject a different encoding under the original digest. | Event, claim, decision and amendment payloads rehashed exactly. UTF-16LE failed with 51505, 51514, 51519 and 51536. |
| A124 | Require eight receipts, a forward-moving head and capped coverage. | Seven receipts failed with 51504, a backward move failed with 51503, replay kept the version and all eight watermarks were bounded. |
| A125 | Store independent original decisions and allow only one superseding appeal per decision. | Two originals and one appeal persisted. SQL refused a second appeal with 51529. |
| A128 | New work takes PLAN tier with reason AMENDMENT. | Amendment kept the original tiered units and added one whole phase. Crew delays breaking simultaneous starts were refused. |

## Reproduce

From `focus-app` after [installation](../../README.md), use a clean local environment with the demo scenario. The replay creates a temporary runtime and launches the CLI in separate processes. The [SQL rehearsal](../../tools/rehearse_sql.sh) starts a disposable SQL Server 2022, checks the existing schema and migration, tests least privilege, loads the demo and observation producers, and removes its container on exit. No existing database URL is required.

```sh
python -m evidence.21.replay --out /tmp/focus-observations
python -m pytest -q tests/unit/test_lifecycle.py tests/unit/test_disruption.py tests/unit/test_amendments.py tests/integration/test_observations.py tests/integration/test_lifecycle_excusals.py tests/unit/test_actuals.py tests/integration/test_observation_commands.py tests/integration/test_goal_registry.py tests/integration/test_addition_proposals.py tests/integration/test_pipeline_evaluate.py tests/unit/test_policy_registry.py tests/integration/test_observations_sql.py --tb=short
bash tools/rehearse_sql.sh 1
python docs/execution/dashboard/check.py --screenshots /tmp/focus-dash-21
```

The focused suite passed 184 tests and skipped three SQL cases in the file environment. The separate disposable job passed all seven selected observation and amendment tests, including the added native procedure checks. It also passed 170 SQL repository tests, 90 integration tests and 16 pipeline parameter cases. The [browser check](browser.json) covered 98 persona and width combinations, plus team evidence and fleet drilldowns with zero network requests. The measured history loop uses a separate illustrative data set. It excludes database time, transfer and rendering.

## Limits and next gate

* The collector re-reads the offered feed window and checks revisions. SQL review pages cap returned rows. Historical attribution still revisits the scope's evidence and reconstructs relevant sealed inputs. This does not establish a memory ceiling or a long-history service level. A future deployment needs bounded incremental replay with correction handling. Historical plans under an unavailable policy fail closed.
* A missing tool routes to LSCC. A missing or late part or kit routes to LSCC and Supply chain. Predecessor reports require a specific same-aircraft job for Industrial engineering. The durable worker accepts these reports under a scoped role. The offline dashboard demonstrations do not send reports to external services.
* No grade was calculated in this stage. [Stage 22](../../../prompts/22_SCORING_AND_ROLLUPS.md) owns the formula, revisions, pooled history and data retention. Producer certification and clocks (OD-15) and live reviewer identities (OD-17) remain **blocked_live**. The full-density 50-aircraft scheduling and authorized display timing gate remains open.
