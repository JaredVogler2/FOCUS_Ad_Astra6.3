# Kiro GovCloud handoff for FOCUS

**Status on December 20, 2026** · Synthetic evidence only. Oracle, Teradata, internal SQL Server, private replay and every live gate remain unverified here. These are proposed responsibilities. The internal project owner names an accountable person for each step before using its result.

## 1. Establish the boundary

The **project owner and security lead** confirm the approved GovCloud account, region, Kiro profile, workspace trust, retention policy, allowed context, internal runner, protected repository and exact commit. Check the commit and lock files against the reviewed source. Use the [setup guide](../guides/FOCUS-Kiro-GovCloud.md) for the synthetic exercise. An enterprise login alone grants no database access.

The **data steward** assigns read-only access for a specified purpose, cut and reporting replica or retained generation. Keep row data, personal identifiers, database names, queries, secrets, private plans and mappings out of public Git, CI logs, tickets and model prompts. Keep private evidence in an access-controlled internal store with retention and erasure rules. Give Kiro only approved requirements, synthetic examples, contract identifiers and cleared aggregates. Kiro may assist design and tests. Operational scheduling, eligibility, validation and dispatch run deterministically in FOCUS.

## 2. Map both upstream systems

The **integration lead** opens [discovery](01-discovery.md) and generates the blank [contract worksheet](../../focus-app/tools/govcloud_mapping.py) in a private directory outside the checkout. In `focus-app/` use the approved pinned environment. The generator reads only the repository registry, never opens a connection and refuses to overwrite a file.

```sh
python -m pytest -q tests/unit/test_govcloud_mapping.py
python -m tools.govcloud_mapping "$PRIVATE_REVIEW/new-contracts.json"
```

Record the commit and worksheet contract hash. The inventory contains 30 source datasets, 15 planning landing datasets, one internal derivation and eight observation feeds. Review all 521 projected fields. Keep contract metadata unchanged. Fill the private copy's origin, accountable owner and evidence references. Review each key, scope predicate, grain, join cardinality, type, precision, unit, timezone, missing value behavior, revision key, coverage and fallback. Annotate field status as verified, ambiguous, unavailable or untested. A verified entry needs dated evidence, test, expected and observed values and reviewer. A null contract clock or type conversion is a question for the data steward. No dataset is assigned to Oracle or Teradata by assumption. Trace `team_inference` to approved inputs and derivation version inside FOCUS.

| Owner | Work in the approved environment | Required proof or stop |
| --- | --- | --- |
| Oracle DBA and producer | Follow the [Oracle review](04-oracle-technical-review.md). Document empty string handling, CHAR padding, NUMBER precision, timezones, materialization lag and upstream batch boundaries. Use an approved consistent read or authorized common SCN for compatible reads. | Prove the generation was complete and knowable at cutoff. Expired undo or mixed versions require a new coherent export. A maximum timestamp or ORA_ROWSCN alone cannot certify removals. |
| Teradata DBA and producer | Identify the system of record, snapshot or journal owner, complete load IDs, transaction boundaries, primary and business keys, decimal scale, character set, case and trailing spaces, duplicates and session timezone. Test the approved `teradatasql` build on the internal runner with bounded aggregate reads. | Require repeatable generation counts and digests by partition, correction and delete coverage, and a read-consistent export. A fast or locking-relaxed query alone cannot prove completeness. When history is unavailable, arrange prospective immutable captures. |
| Integration lead and SQL Server DBA | Map both sources to the [registered contract](../../docs/reference/09_DATA_SOURCES.md#5-the-staging-contract-what-the-company-provides). Use the [protected Python and JSON route](../../focus-app/docs/execution/GITLAB_DATA_PIPELINE.md) where approved. Keep upstream credentials with producers. Bind a common business cut to independently identified source generations. | Cross-system clocks and revision numbers are unrelated until the producer proves alignment. Reconcile typed values, counts, keys, duplicates and source digests before atomic handoff. Reject a mixed generation. Use service authentication and verified TLS. |
| Planning, quality, materials and workforce | Reconcile open lines, all released baseline orders and written repairs, completed anchors, local dependency endpoints, simultaneous qualified crews, overtime, absences, shared QA, travel, parts and inspection branches. Include every aircraft entering or leaving scope. | Missing receipt, held material and [unverified inspection handoff](../../focus-app/evidence/18/HANDOFF.md) remain explicit. An estimate cannot clear a hold. A future event or an earlier event recorded late cannot alter an older cut. |
| Finance and planning | Verify CS744 planned unload, end of the local day two days later, exact late minutes and approved rates. Reconcile rational cents before rounding for display. | Apply [A-46](../../focus-app/docs/execution/DECISIONS.md) only to eligible missing pairs using the distinct-operator same-model mean. Label its authority, table hash and count. Preserve absent dates, unresolved contradictions and missing evidence as unknown. Proxy exposure is separate from contract liability. |
| Performance owner and employee privacy lead | Map the eight [post-plan feeds](../../docs/reference/09_DATA_SOURCES.md#7-observation-feeds-post-plan-evidence-for-scoring). Verify revisions, coverage, reviewer separation and amendments against the accepted shift. | Missing required feeds yield unknown evaluations. Use canonical pooled score components. Keep v1 replayable and v2 demonstration separate from an approved live policy. Check Gridiron consent, scoped cards, erasure and retained team history. |

## 3. Replay privately before any live decision

1. The **data steward** selects a completed shift with a material change and shared QA. Seal the facts known by cutoff separately from later realized outcomes. If no reliable historical cut exists, the producer starts approved prospective captures and gives the earliest defensible evaluation date. Do not backfill assumptions.
2. The **replay lead** runs [the offline replay brief](02-replay.md) on the approved internal runner in an isolated store without publishing, signing real plans, dispatching or scheduling recurring jobs. Pin the commit, policy hashes, environment, data generations, timezone rules, worker and engine versions, roster and accepted commitments. Reconcile each attempt to an independent full current census. Preserve partial failures and unknowns.
3. The **planner and validator** compare the reconstructable planner plan, incumbent and offline challenger. Freeze first-shift decisions including intentional idle time and use the same continuation through delivery. Verify inventory, blocked reasons, protections, shared resources and all required checks independently. Require zero violations and zero required skips. Only executable work can enter a current dispatch check. No conditional forecast supplies work.
4. The **performance engineer** compares full rebuild, incremental inputs and incremental inputs with unchanged derived rows on matched quiet and high-change cuts. Include old-clock corrections, deletes, departures, arrivals, stale bases and interrupted transfers. Reconcile with the complete source and invalidate any row with an unproven dependency. Fall back to a verified full refresh or stop. Preserve the previous accepted head. Charge any fallback needed during a normal shift to that cycle.
5. The **test lead** records retrieval, conversion, queue, transfer, admission, solve, validation, write, readback, signing, acceptance, projection and signed-in rendering where authorized. For a normal shift measure from the earlier of the first pull and cutoff to the first verified usable lead board. Report the 900-second target, 20-minute operational window, forecast duration and cumulative completion, and signed-in manager time separately. Record initial and exceptional recovery separately. Offline display and publication gates stay unmeasured. Use [deterministic replay](../codex/03-deterministic-replay.md), unchanged decisions for speed-only work and at least five alternating matched pairs per primary case beyond measured noise. Assess 10× independently on both displays. Retain the incumbent pending review.
6. The **owner** signs the private scorecard or names each blocker with owner and next test. Confirm whether 2,000/day refers to releases, starts, completions after QA or another measure. It remains unconfirmed. The synthetic 135,000-job, 50-aircraft primary, 120,000 and 150,000 bounds and 200,000 stress case are benchmark assumptions. Never restrict a real inventory to them.

## 4. Collect approvals separately

All [live gates](../../docs/reference/10_PIPELINE_AND_OPERATIONS.md#8-deployment) below are **blocked_live here**. These are the receipts for the internal owner to obtain under separate authority. A fixture pass or this handoff cannot authorize release.

| Gate | Proposed owner | Private evidence to record |
| --- | --- | --- |
| LG-01 | DBA | Collision review and protected installer session record |
| LG-02 | Data engineering and DBA | Non-production SQL repository, schema, transactions, recovery and parity tests |
| LG-03 | IAM lead and DBA | One login per role, effective grants and explicit denial tests |
| LG-04 | Key custodian | Signer-only key access, separation and rotation rehearsal |
| LG-05 | Release operator | Non-production stage, readback, sign, accept, read model, finalize and interrupted replay receipts |
| LG-06 | Workforce and source owners | Approved feeds, cadences, readiness, OD-02 through OD-14 dispositions and residual gaps |
| LG-07 | Evaluation producer lead | OD-15 observation coverage, correction and credit-window checks |
| LG-08 | Performance policy owner | OD-16 signed scoring revision, effective cut and independent canonical replay |
| LG-09 | Review governance | OD-17 reviewer authority, scope and conflict tests |
| LG-10 | Identity administrator | Each host's identity provider, grants, revocation and stale-session proof |
| LG-11 | Platform release manager | Reviewed hash and separately authorized Connect then Tanzu receipts, rollback and health evidence |
| LG-12 | Independent reviewer | Bound version, data, policy, plan and validation hashes independently verified |
| LG-13 | CI administrator | Protected refs, runners, environments, isolated identities and approval controls |
| OPT-01 through OPT-03 | Solver owner, AI governance and integration lead respectively | Separate decisions for CP-SAT, BCAI and MCP, with isolation evidence. No AI scheduling. |
| OPT-04 through OPT-06 | Finance, employee privacy and scoring council respectively | Separate approvals for additional economic curves, player cards and scoring lab proposals. No implicit activation. |

Follow the governed sequence of shadow evaluation, separately approved pilot for at least four weeks with unused scores, calibration of bands and budgets, then a distinct production decision. Keep a protected receipt for every decision with owner, date, exact revision, supporting evidence, limitations and rollback criteria. Nothing in this guide invokes that sequence.
