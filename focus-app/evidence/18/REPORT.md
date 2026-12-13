# Independent validation of scheduling decisions

December 13, 2026 · Stage 18 · Synthetic data only

**All 49 deliberately altered cases were refused on the applicable paths.** A fresh check of the saved executable plan covered 15 required groups, including 21 prior commitments. Both command line clients produced identical output with zero violations and zero required skips. No authorization to sign, accept or dispatch follows from this test.

## Acceptance results

| Case | Expected | Observed |
| --- | --- | --- |
| A26 | Keep the incoming edge for in-progress work. Refuse early continuation, dropped predecessors and restarting from full duration. | V2 reported PRECEDENCE_VIOLATION and PREDECESSOR_UNRESOLVED. V1 detected the extra work. |
| A38 | Reject the ninth distinct person from ten eligible people at 85% utilization. | The isolated crew substitution preserved time, qualifications and duty. V8 still reported ACTIVATION_CAP. [Search rejection tests](../../tests/integration/test_path_rejection.py) cover rollback. |
| A47 | Require every applicable check independently. Block missing evidence and prove each failure can stop publication. | All 49 cases blocked. Missing incumbent evidence alone produced one required skip with zero violations. A failed snapshot digest stopped all other checks. |
| A48 | Reject changes to crew, root edge, zone, station or load, offset and source hash on both byte paths. | All six were detected after serialization and on altered copies of staged bytes. Original bytes and heads were unchanged. Signing and finalization are stage 19. |
| A64 | Reject a virtual support worker in an executable plan even when its synthetic flag is false. | A real forecast support assignment supplied the virtual identity. V5 found SYNTHETIC_IN_EXECUTABLE from the source. [Pool tests](../../tests/unit/test_validation_core.py) also cover a spoofed cap. |

## How the check works

The validator uses the sealed snapshot, policy, proposed assignments and the current authorized incumbent independently of the optimizer. It reconstructs durations, typed dependencies, working dates, shift rules, credentials, duty, transfers, utilization and parts. Separate checks cover inventory, source identity, control station evidence, commitments, delivery prices and whether the plan is usable for its declared purpose. The [import test](../../tests/unit/test_validation_coverage.py) loads the validation package in a clean process and fails if it loads the scheduling engine.

Search uses 14 required groups. Only the final comparison with the prior plan is excluded at that point. Both repair paths, the drift comparison and retained search candidates must pass the applicable checks. A search candidate cannot be published. Detached and readback validations add a sixteenth group that binds the serialized content to the expected candidate and source. READBACK also binds the stage ID. A second receipt under the same identity cannot replace earlier evidence. A failed fresh check always blocks use, even when an earlier valid receipt exists.

[Dispatch tests](../../tests/integration/test_validation_dispatch.py) use a newer synthetic admission. They include revocations, stale sources, remaining-interval eligibility, missing predecessor release, inspection holds, overtime, travel and competing reservations. A dispatch receipt identifies the assignment and current source run. The publication service still needs to verify acceptance, locate the latest authorized source and record blocked action requests. A changed verdict with a previously used receipt identity must block use until a new source run is available.

## Replayed executable plan

The [two-shift capture](cut.json) loaded a prior fixture head. The [repair result](run.json) accounts for 19 jobs on six aircraft. Nine are scheduled, nine blocked and one verified complete. The [CLI](valid.json) and [standalone tool](again.json) both returned receipt `VAL-401fae31f8c1e056fde9511b579157897d930ccf06e3845ba0054854938b32ee`. The SHA-256 of each saved output, including the final newline, is `6f5c89106a831dd1aa17a696d7b069557cced138bcbc31915224bb056349849f`. The unit suite separately checks canonical receipt equality. Timers stay outside the proof. New solves can have distinct timing fields and candidate IDs.

| Group | Items | Result |
| --- | ---: | --- |
| E_CAPABILITY | 21 | CHECKED |
| E_COMMITMENT | 21 | CHECKED |
| E_CS | 4 | CHECKED |
| E_ECONOMICS | 6 | CHECKED |
| E_INVENTORY | 19 | CHECKED |
| E_LINEAGE | 1 | CHECKED |
| V1 | 21 | CHECKED |
| V2 | 35 | CHECKED |
| V3 | 16 | CHECKED |
| V4 | 21 | CHECKED |
| V5 | 21 | CHECKED |
| V6 | 32 | CHECKED |
| V7 | 13 | CHECKED |
| V8 | 360 | CHECKED |
| V9 | 2 | CHECKED |

V6 checked people. This fixture has no tool inventory feed, so tool contention has no evidence here. An unknown finish keeps its penalty unknown. The economics tests change an exact fractional cost, a completion, the minor model and the estimate provenance. The validator re-derives the late minutes and cost from aircraft terms and the last verified release. The [pricing evidence](../14/d36/REPORT.md) covers operator and same-model fallback.

## Mutation results

A match means that every listed expected check and code appeared. The [complete results](corpus.json) include all other findings on each path. A dash marks a wire-only test. Final-only checks first run after the search. The duplicate-person case fails decoding at the wire boundary. Corrupted compressed input fails at retrieval. Each other candidate mutation has a freshly computed candidate ID and checksum. The commitment fixture reserves five eligible team members for a ten-minute interval at the new cut. The protected assignment then really moves. The test falsely labels it kept and separately removes its outcome.

CLI here means the stored-candidate command handler using a verified batch input. It reads each candidate and the accepted prior head from storage. The demo above invokes both entry points in separate processes without a shared input. For the damaged-source tests the harness substitutes a bad in-memory station fact or payload. It also corrupts and restores a disposable file's compressed input for the CLI rejection. Stages always contain the original checked bytes. The negative readback tests feed altered copies to the validator and check the stored original again.

| Case | Expected | PATH | FINAL | CLI | DETACHED | READBACK |
| --- | --- | --- | --- | --- | --- | --- |
| A48-detached-crew | E_ARTIFACT/CREW_MISMATCH | — | — | — | Match | Match |
| A48-detached-offset | E_ARTIFACT/CS_LINEAGE_MISMATCH | — | — | — | Match | Match |
| A48-detached-root | E_ARTIFACT/GRAPH_LINEAGE_MISMATCH | — | — | — | Match | Match |
| A48-detached-source_hash | E_ARTIFACT/SOURCE_HASH_MISMATCH | — | — | — | Match | Match |
| A48-detached-station_load | E_ARTIFACT/CS_LINEAGE_MISMATCH | — | — | — | Match | Match |
| A48-detached-timezone | E_ARTIFACT/TIMEZONE_MISMATCH | — | — | — | Match | Match |
| E-capability-conditional | E_CAPABILITY/CONDITIONAL_IN_EXECUTABLE | Match | Match | Match | Match | Match |
| E-commitment-misreported | E_COMMITMENT/COMMITMENT_MISREPORTED | E_ECONOMICS/ECONOMICS_MISMATCH | Match | Match | Match | Match |
| E-commitment-missing | E_COMMITMENT/COMMITMENT_RESULT_MISSING | Final only | Match | Match | Match | Match |
| E-cs-forged | E_CS/CS_RAW_FIELD_MISMATCH | Match | Match | Match | Match | Match |
| E-economics-completion | E_ECONOMICS/COMPLETION_MISMATCH | Match | Match | Match | Match | Match |
| E-economics-cost | E_ECONOMICS/ECONOMICS_MISMATCH | Match | Match | Match | Match | Match |
| E-inventory-blocked | E_INVENTORY/SCHEDULED_NOT_ADMITTED | Match | Match | Match | Match | Match |
| E-inventory-missing | E_INVENTORY/INVENTORY_MISSING | Match | Match | Match | Match | Match |
| E-lineage-hash | E_LINEAGE/SNAPSHOT_HASH_MISMATCH | Match | Match | SNAPSHOT_REBUILD_MISMATCH | Match | Match |
| E-lineage-policy | E_LINEAGE/POLICY_MISMATCH | Match | Match | Match | Match | Match |
| E-lineage-proof | E_LINEAGE/UNTRUTHFUL_PROOF | Match | Match | Match | Match | Match |
| E-lineage-snapshot | E_LINEAGE/SNAPSHOT_MISMATCH | Match | Match | Match | Match | Match |
| V1-estimate | V1/ESTIMATE_MISMATCH + V1/WORK_NOT_CONSERVED | Match | Match | Match | Match | Match |
| V1-identity | V1/IDENTITY_MISMATCH | Match | Match | Match | Match | Match |
| V1-restart-fiction | V1/WORK_NOT_CONSERVED | Match | Match | Match | Match | Match |
| V1-unknown-phase | V1/UNKNOWN_PHASE | Match | Match | Match | Match | Match |
| V1-work | V1/WORK_NOT_CONSERVED | Match | Match | Match | Match | Match |
| V2-and-release | V2/PRECEDENCE_VIOLATION | Match | Match | Match | Match | Match |
| V2-in-progress-before-predecessor | V2/PRECEDENCE_VIOLATION | Match | Match | Match | Match | Match |
| V2-omitted-predecessor | V2/PREDECESSOR_UNRESOLVED | Match | Match | Match | Match | Match |
| V3-bounds | V3/OUTSIDE_CALENDAR_BOUNDS | Match | Match | Match | Match | Match |
| V3-s3-rule | V3/S3_NONWORKING | Match | Match | Match | Match | Match |
| V3-weekend | V3/NONWORKING_DAY | Match | Match | Match | Match | Match |
| V4-backdate | V4/BEFORE_CUTOFF | Match | Match | Match | Match | Match |
| V4-break | V4/SEGMENT_OUTSIDE_SHIFT_WINDOWS | Match | Match | Match | Match | Match |
| V4-no-start | V4/NO_START_CUTOFF | Match | Match | Match | Match | Match |
| V4-ot-misreported | V4/OT_MISREPORTED | Match | Match | Match | Match | Match |
| V5-duplicate | V5/CREW_DUPLICATE_PERSON | Match | Match | ARTIFACT_UNDECODABLE/CREW_DUPLICATE_PERSON | E_ARTIFACT/ARTIFACT_UNDECODABLE | E_ARTIFACT/ARTIFACT_UNDECODABLE |
| V5-loan | V5/NOT_POOL_MEMBER | Match | Match | Match | Match | Match |
| V5-pool-key | V5/POOL_KEY_MISMATCH | Match | Match | Match | Match | Match |
| V5-qa-pool | V5/NOT_POOL_MEMBER + V5/ROLE_MISMATCH | Match | Match | Match | Match | Match |
| V5-role | V5/ROLE_MISMATCH | Match | Match | Match | Match | Match |
| V5-roster | V5/CANDIDATE_ONLY_ROSTER | Match | Match | Match | Match | Match |
| V5-short | V5/CREW_SIZE_MISMATCH | Match | Match | Match | Match | Match |
| V5-synthetic | V5/SYNTHETIC_IN_EXECUTABLE | Match | Match | Match | Match | Match |
| V5-unqualified-forged-evidence | V5/NOT_QUALIFIED + V5/CERT_EVIDENCE_FORGED | Match | Match | Match | Match | Match |
| V6-carry-in | V6/PERSON_OVERLAP | Match | Match | Match | Match | Match |
| V6-overlap | V6/PERSON_OVERLAP | Match | Match | Match | Match | Match |
| V7-cap | V7/OUTSIDE_ADMITTED_WINDOW | Match | Match | Match | Match | Match |
| V7-transfer | V7/TRANSFER_MISSING | Match | Match | Match | Match | Match |
| V8-cap | V8/ACTIVATION_CAP | Match | Match | Match | Match | Match |
| V9-forecast-floor | V9/BEFORE_PART_FLOOR + V9/PART_CONDITIONAL_UNLABELLED | Match | Match | Match | Match | Match |
| V9-part-executable | V9/PART_NOT_RECEIVED | Match | Match | Match | Match | Match |

## Database checks

A disposable SQL Server 2022 applied and verified all six migrations. The [worker and stage evidence](readback.json) includes a 19-job scheduling run and a separate pair of valid private stages. Both byte paths rejected 45 changed copies and two damaged input cases. The database also refused READBACK without its stage ID. No plan was published. The SQL run passed 149 repository tests, 79 source and scheduling tests with four deselected, and 23 delivery tests with one skip. The separate [storage rehearsal](sql-1.json) matched the [file result](parity.json) on all 56,021 rows across seven tables.

The fixture replay writes an invalid activation result under a separate candidate ID, queries its violation rows and confirms that it has no stage. SQL readback tests use an isolated disposable replica and an administrative test login. Six synthetic source adaptations support the mutation cases. No production identity or live SQL was used. The two prior-commitment mutations use an accepted file fixture. Their two-cut SQL equivalent needs the stage 19 publication service and a signed prior plan.

The metadata-only [sixth migration](../../sql/migrations/0006_validation_descriptions.sql) updates the validation ID recipe and example codes. Reconstructing upgrades preserves the original checksums. No table layout or grants changed.

## Timing and remaining scope

- [50 aircraft over two shifts](fleet/README.md) covered 800 jobs. Twelve individual cut trials took 12.140 to 30.371 seconds each through validation. About 69% of aggregate time was input generation, capture, admission and verified replay. A qualified substitute restored all 50 known aircraft finishes after an absence. The case without a substitute deferred 88 jobs and kept eight finishes unknown.
- [51, 100 and 150 aircraft](scale/README.md) used 14 jobs per aircraft. Fresh validation took 0.188 to 0.730 seconds across both purposes and peaked at 272.7 MiB for the entire largest process. The receipts matched repeat checks. V2 and V9 shared a topological traversal.
- [One interwoven aircraft](volume/README.md) with 7,500 open jobs took 107.922 seconds through a fresh 1.730-second recheck. The planner scheduled 2,146 jobs and deferred 5,354. These timings predate the final ranking checks and removal of duplicate decompression. [Storage limits](volume/Storage.md) explain why this format cannot admit the upper workload. Overflows now stop before sealing and preserve the last admitted cut.
- The [375,000-job measurement](../15/volume/REPORT.md) covers inventory and dependencies. The 900-second test still requires full scheduling, publication, recovery and an authorized display on that workload. The [inspection handoff](HANDOFF.md) still needs additional source evidence.

## Reproduction

Run inside `focus-app` with the locked project environment. The replay command takes a new output directory, validates the archived evidence and recalculates all 49 cases. See the linked studies for separate measurement scripts. The database command creates and destroys a local disposable SQL Server 2022 container.

```bash
python -m pytest -q tests/integration/test_validator_mutations.py tests/unit/test_validation_coverage.py
python -m evidence.18.replay --out "$(mktemp -d)/trial"
python -m evidence.18.fleet.verify
python -m pytest -q --tb=short tests/integration/test_candidate_decode.py tests/integration/test_validation_*.py tests/integration/test_path_rejection.py tests/unit/test_validation_core.py tests/unit/test_plan_projection.py
python -m pytest -q --tb=short tests/integration/test_migration_plan.py
python -m pytest -q --tb=short tests/integration/test_scale.py
bash tools/rehearse_sql.sh 1 > /tmp/s18-sql.json
python -m evidence.04.rehearse --aircraft 1 > /tmp/s18-file.json
python -m evidence.04.compare_rehearsals /tmp/s18-file.json /tmp/s18-sql.json
```

The gate passed 12 tests. The broader validation, migration, scale, policy and storage checks passed 322. The full local regression run passed 2,774 tests with 32 skips. A separate run covered the final size limits, capture integrity and SQL comparison fixture. These suites overlap. The fresh replay reproduced the expected findings for every archived case.
