# Stage 21 observation storage

These checks use the synthetic manufacturing example. They do not establish the existence, rights, clock quality or completeness of any company feed.

## SQL and file stores

The existing version 8 schema, observation procedures and grant matrix support this stage. There is no schema upgrade or additional privilege. The evaluator reads all eight landing feeds on one SQL snapshot connection. Ingestion uses the scope's append-only observations, independent of the publication head. SQL rejects cross-scope graph references. The file journal applies the same admission and duplicate checks to the scoped facts.

| Evidence | Stored representation |
| --- | --- |
| Lifecycle, reported or derived events | `focus.Event` via `usp_AppendEvents` |
| Attendance and certificate changes | Separate feeds on `focus.Event` via the same procedure. These are person facts, never phase lifecycle or completion credit. |
| Actual intervals, defect evidence and sequence violations | Separate procedures `usp_AppendActualIntervals`, `usp_AppendDefectEvidence` and `usp_AppendSequenceViolations` |
| Amendments, claims, decisions | `usp_RecordAmendment`, `usp_RecordClaim`, `usp_RecordExcusalDecision` with explicit original or amendment unit membership |
| Run, coverage, quarantine | `usp_RecordObservationRun` moves the observation head last. The run and `observations.collected` event commit together. |

Batch procedures check base64 payloads against SHA-256. Single-record procedures receive canonical raw bytes. The content hash excludes the ingestion or detection clock. Replays preserve the first clock and return duplicate counts. A conflicting source revision is returned for quarantine. The repository compares stored digests before invoking any single-record write, under the same transaction as the goal version check. A replay does not require a fresh command version. A zero-baseline amendment records an empty goal linked to the finalized plan and leaves the signer's original goal set unchanged.

A failed collection may leave already-admitted evidence in place. Coverage advances only when the run receipt commits. A retry can safely resubmit those keys. SQL history reads filter the scope, requested fact types and knowledge interval before decoding payloads. An optional lower bound is exclusive and the upper bound is inclusive. The current SQL review queue uses `vClaimReviewQueue`. Historical requests rebuild the state from claims and decisions available at the requested instant. For operator pages SQL counts matching keys and joins at most the requested number of payloads, with a default of 100 and a maximum of 500 each for pending claims and reported blockers. Counts can still require scanning the eligible keys. The application verifies the payload hashes on the returned page only. This bounds the number of payloads transferred and decoded per page. It does not establish a latency bound for long histories.

The collector and full performance context still request all facts known for a scope at the evaluation instant. Restricting SQL reviewer pages does not bound those full replays. For longer reporting ranges, use incremental projections with retained evidence for independent replay and a measured memory budget.

The fixture journal reads a full per-scope revision and retains previous revisions. It is for small replay experiments. Its memory and disk costs do not establish limits for a long-running production history.

## Clarifications to the version 8 descriptions

The correction register resolves the following wording. These notes accompany the existing generated metadata until the next schema regeneration.

- **Y11-01** Only missing, uncertified or stale required evidence withholds the official result. Defects, attendance and certificate changes are optional.
- **Y11-02 and P21-02** An unknown phase, an impossible evidence clock, an amendment outside the shift, and a conflicting revision are distinct refusals. Relevant codes include `UNKNOWN_PHASE`, `OBSERVED_BEFORE_RECORDED`, `EFFECTIVE_AFTER_RECORDED`, `SHIFT_NOT_STARTED`, `SHIFT_ENDED`, `PLAN_NOT_OF_RECORD` and `REVISION_CONTENT_CONFLICT`.
- **Y11-04 and P21-04** Feed claim and decision identities include an empty revision. Producer revisions use new source keys linked to the prior record. Automatic claims use a revision number. Event identities use the exact feed, source key and revision.
- **Y11-07** Rework origin must cite defect-origin evidence. An admitted rework classification with a cited originating team or a defect-evidence record can supply that evidence. Precedence and the executing team cannot establish origin.
- **Q05-01, Q05-02 and P21-03** Batch and single-record transport differ as described above. The decision procedure rejects a second appeal of the same decision. Claim effectiveness is checked by application admission and again under the goal write lock.
- **Q05-11** Observation collection runs as the evaluator. Source-worker access for schema discovery remains unchanged.

## Reproduction

The file exercise in [test_observations_sql.py](../../tests/integration/test_observations_sql.py) publishes a synthetic executable plan and verifies evidence storage, amendments, claims, decisions, review queue state, scoped reads and rollback. The disposable SQL job loads `manufacturing_demo` and then runs `python -m tools.load_observation_replica` once. With the disposable SQL test environment configured, run `python -m pytest -q -s tests/integration/test_observation_replica.py tests/integration/test_observations_sql.py tests/sql/test_observation_store.py`. The restricted evaluator reader and append calls use separate connections under the same principal. The comparison in [test_observations_sql.py](../../tests/integration/test_observations_sql.py) runs two checks.

1. Publish independent synthetic plans from the file and SQL sources using the same 09:40 UTC planning cut on 26 October 2026. Collect at 20:00 UTC through all eight feeds. Require identical per-feed receipts and quarantines and identical history counts. The SQL principal must be a member of `focus_evaluator`.
2. Copy the signed file plan before collection. Replace only the input reader on the copy with the restricted SQL reader. Require equal full run receipts and every history record, including identities and clocks.

The planning instant matters. At the default 10:00 UTC file cut, phase `DEMO-1302-B2` fell outside the first shift's original goal. The `B2-EXTRA` amendment could then be admitted. Repeating the file publication at the SQL receipt's 09:40 UTC cut put this phase inside the first shift's goal, so the same amendment was quarantined as `ALREADY_IN_GOAL`. Both cuts rejected a reported completion that the producer had incorrectly marked as verified. Keeping the planning cut explicit prevents the two schedules from confounding the comparison of the observation readers.

## SQL procedure checks

The `test_observation_storage_guards` case covers X-TEST-18 on a separate published plan under the evaluator role. Invalid calls deliberately bypass application admission to require SQL Server's native error number. Successful writes use the repository.

| Acceptance case | Assertions |
| --- | --- |
| A121 | Reject an outside-goal unit (51512), self-review (51522), unrelated approved unit (51526), general review of plan churn (51524) and an unflagged exception (51527). Decided claims leave the queue. |
| A122 | Compare stored event, claim, decision and amendment bytes with canonical UTF-8 and independently hash the result. Sending UTF-16LE under the UTF-8 digest fails with 51505, 51514, 51519 and 51536 respectively. |
| A124 | Seven feed receipts fail with 51504 and leave no header. All eight watermarks stop at the cut. An identical replay preserves the version and a backward move fails with 51503. |
| A125 | Store two original decisions on different claims of the same goal, then one appeal. A second appeal of the same decision fails with 51529. |
