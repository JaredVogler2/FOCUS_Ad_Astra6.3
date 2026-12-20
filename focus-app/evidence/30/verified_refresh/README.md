# Authenticated synthetic order refresh

Stage 30, brief 03. The experiment in [order_refresh.py](../../../tools/order_refresh.py) is limited to the fixture producer and local protected storage. No authority to issue stage receipts or change a live feed. Disable it by continuing the complete loader export.

The producer signs a complete census derived independently from the change file. This synthetic HMAC uses a separate private random key of at least 32 bytes. The in-memory key is never a FOCUS publication key. The loader supplies the expected scope, generation, cutoff and revision vector from a separate frozen view. Replaying a marker for a different view fails. The first access for this cut starts the clock if earlier than the cutoff. Capture completion, ordered schema fingerprint, lower and upper revisions, prior proof digest, edit digest and expected count and content are bound. Keep the producer confirmation outside this writable cache. The workplace loader must protect confirmations and credentials independently.

1. Use `confirm` with the current complete count and SHA-256. Do a full import with `refresh(..., full=...)` in a dedicated directory. Keep the returned base reference. A lookup by filename alone never authenticates an order list.
2. Record observations in producer revision order regardless of business date. Collapse to one net edit per line and order between verified revisions. Each before-image must match. Send explicit removals, including for a line leaving scope, only when backed by the full census. Keep completed anchors on open lines and all released future loads. Preserve reopenings and backdated corrections.
3. Use the next authenticated cut with `refresh(..., base=..., changes=..., full=...)`. A signed target for another frozen view or a regressing feed in the verified generation blocks use. If history, base, or edits fail verification, use a separate checked full import or fail closed when unavailable. Every accepted result receives a separate full readback. A retry after the database commit can recheck the target and finish linking the proof without reinserting edits. Prior cuts remain readable.
4. Verify all other external feeds in full in the same cut, then recompute team inference from its verified dependencies. The individual feed plan below is generated from the planning registry. A full read still requires stage or landing evidence, freshness and admission. Missing mappings, true source plans, revision guarantees, correction and delete semantics, independent producer timings, transfer rates and update volumes all remain unknown pending Kiro.

The master query joins every row on a line with unfinished work. Its binary status test, exact character ordering and the PNET query's null-aware binary sort are part of the comparison contract. Evaluate their physical plans on approved replicas before proposing indexes. No business-time watermark can replace observation order.

Run `python -m pytest -q tests/unit/test_order_refresh.py tests/unit/test_order_history.py tests/unit/test_order_delta.py`. All 94 checks passed. The [historical study](../refresh_next/README.md) predates authentication. Its component gains exclude full-source work and do not establish an endpoint speedup. Current verdict remains unverified.

## Private SQL capture

With a fixture SQL source, use [sql_capture.trial](../../../focus/data/sql_capture.py) around acquisition to write each checked canonical row once to a private gzip spool. The row clock and landing watermark retain separate meanings. Each sink closes on success, empty input, or failure. Spilling limits the in-memory spool, while the final database parameter, errors and readback still consume memory. Retained-row consumers and unsupported readers keep the original path. Independent journal authentication and all downstream checks still apply. Exit the context to return to ordinary capture.

From `focus-app/` with the locked dependencies, run

```sh
python -m pytest -q tests/unit/test_order_refresh.py tests/unit/test_order_history.py tests/unit/test_order_delta.py tests/unit/test_capture.py tests/unit/test_verified_capture.py tests/unit/test_source_encoding.py tests/unit/test_capture_once.py tests/unit/test_freshness.py tests/unit/test_sql_capture.py evidence/30/verified_refresh
bash evidence/30/verified_refresh/run.sh "$out/verified-refresh"
```

The 167 local checks passed. In the [exchange test](test_study.py), the dated fixture changes every prior timestamp. Authenticating 4,688 orders took 2,711,344 change bytes versus 2,099,120 full bytes. The two verified exports match byte for byte. This high-change case offers no transport saving. Rerun against an approved change distribution before making a transport choice.

The [study](study.py) verifies a complete synthetic producer exchange and then checks its census against an independently seeded disposable SQL source. It charges both operations. It measures neither an Oracle or Teradata transfer nor a published endpoint. The [runner](run.sh) runs the replica checks then restores between four arms in forward and reverse order. The private output directory includes restricted test logs. Share only reviewed measurements. Compare all feed summaries, inventory, stage times and process high-water memory. Keep both trials disabled pending SQL, decision and display comparisons.

## Planning feeds

| Dataset | Source grain or key columns | Clock | Read strategy |
| --- | --- | --- | --- |
| `master_task_list` | LINE_NUMBER, SHOP_ORDER_IDENTIFIER | LOAD_TIMESTAMP | Verified changes or full |
| `scope_receipt` | RowOrdinal | Producer coverage | Full |
| `pnet_dag` | PREDECESSOR_SOI, SUCCESSOR_SOI | LOAD_TIMESTAMP | Full |
| `neo_graph_rework` | LINE_NUMBER, CHILD_SOI | SNAPSHOT_TS | Full |
| `rework_classification` | LINE_NUMBER, CHILD_SOI | Producer coverage | Full |
| `flow_budget` | JOB_NUMBER, LINE_NUMBER | LOAD_TIMESTAMP | Full |
| `work_progress` | LINE_NUMBER, SOI | Producer coverage | Full |
| `cday_op_plan` | LINE_NUMBER, CALENDAR_DATE, LOAD_ID | LOAD_TS | Full |
| `cs_windows` | LINE_NUMBER, CONTROL_STATION, LOAD_ID | LOAD_TS | Full |
| `buyoff_plan` | SHOP_ORDER_IDENTIFIER, LINE_NUMBER | LOAD_TIMESTAMP | Full |
| `inspection_counts` | SHOP_ORDER_IDENTIFIER, LINE_NUMBER | LOAD_TIMESTAMP | Full |
| `inspection_standards` | INSPECTION_TYPE | No row clock | Full |
| `inspection_holds` | LINE_NUMBER, SOI, SEQUENCE | Producer coverage | Full |
| `etracs_active` | RECORD_ID | LOAD_TIMESTAMP | Full |
| `etracs_history` | RECORD_ID | LOAD_TIMESTAMP | Full |
| `part_events` | PART_EVENT_KEY | Producer coverage | Full |
| `clock_observations` | SOURCE_EVENT_KEY | Producer coverage | Full |
| `duration_episodes` | EPISODE_KEY | Producer coverage | Full |
| `actual_labor` | SHOP_ORDER_IDENTIFIER, LINE_NUMBER | LOAD_TIMESTAMP | Full |
| `labor_shift` | PRODUCTION_DAY, SHIFT_NUMBER, LINE_NUMBER, SOI, BEMS_ID | LOAD_TIMESTAMP | Full |
| `econ_mapping_revision` | MappingRevisionId | No row clock | Full |
| `econ_aircraft_mapping` | MappingRevisionId, LineNumber | No row clock | Full |
| `econ_scenario` | ScenarioRevisionId | No row clock | Full |
| `econ_contract_assignment` | AssignmentId | No row clock | Full |
| `econ_term` | TermId | No row clock | Full |
| `econ_original_sale_basis` | OriginalBasisId | No row clock | Full |
| `econ_liability_checkpoint` | CheckpointId | No row clock | Full |
| `econ_rate_table` | OperatorName, MinorModel | No row clock | Full |
| `econ_customer_operator` | CustomerCode | No row clock | Full |
| `soi_cert_requirements` | SOI_ID, LINE_NUMBER, CERT_CODE | SNAPSHOT_TS | Full |
| `cert_course_map` | CRITICAL_PROCESS_NAME, CERT_CODE | SNAPSHOT_TS | Full |
| `mechanic_certs` | BEMS_ID | SNAPSHOT_TS | Full |
| `cert_eligibility_matrix` | JOB_SOI, LINE_NUMBER, BEMS_ID | LOAD_TIMESTAMP | Full |
| `mech_team_inferred` | BEMS_ID, INFERRED_TEAM | LOAD_TIMESTAMP | Full |
| `dept_team_skill_ref` | ACCTG_DEPT_CD | LOAD_TIMESTAMP | Full |
| `person_team_map` | BEMS_ID, EFFECTIVE_FROM | LOAD_TIMESTAMP | Full |
| `attendance_shift` | PRODUCTION_DAY, SHIFT_NUMBER, BEMS_ID | LOAD_TIMESTAMP | Full |
| `team_inference` | PersonKey | No row clock | Recompute |
| `shift_roster` | PERSON_KEY, SHIFT_NUMBER, EFFECTIVE_FROM | Producer coverage | Full |
| `availability_exceptions` | EXCEPTION_KEY | Producer coverage | Full |
| `ot_authorizations` | TEAM, SHIFT_NUMBER, DATE_FROM | Producer coverage | Full |
| `requirement_census` | LINE_NUMBER, SOI_ID | Producer coverage | Full |
| `requirement_alternatives` | LINE_NUMBER, SOI_ID, GROUP_ID, CERT_CODE | Producer coverage | Full |
| `holding_events` | HOLDING_EVENT_KEY | Producer coverage | Full |
| `carry_in` | CARRY_IN_KEY | Producer coverage | Full |
| `people_directory` | PERSON_KEY | Producer coverage | Full |

## Rejected comparison from f9c9a32

Eight clean SQL trials on 20 December 2026 restored an installed disposable SQL Server 2022 database after 56 server checks and 140 replica test passes. All trials completed. Each charged the current producer exchange and the complete SQL source worker, including a verified snapshot. Prior exchange setup is separate. Each worker peaked at 581 MiB. The [review copy](varied.json) retains every field and original SHA-256, storing identical feed records once. [The tests](test_packet.py) reconstitute and verify each original file.

| Arm | First pass, seconds | Reverse pass, seconds |
| --- | ---: | ---: |
| Full exchange and ordinary capture | 53.955 | 54.747 |
| Changes only | 62.845 | 56.813 |
| Private spool only | 54.587 | 57.680 |
| Changes and private spool | 68.229 | 56.981 |

All arms agreed on the order digest, inventory, errors, freshness and 44 complete feed records. Two scoped feeds differed on both canonical content and compressed bytes. Each fresh scope had a new economic table identifier in `econ_rate_table` and `econ_customer_operator`. These runs are diagnostics. Do not discard these columns or compare speeds on unequal inputs.

For a new control, [match only the synthetic business scope](scope.py) after each complete empty restore. The SQL replica continues generating distinct logins and passwords, assigning roles and enforcing privileges independently. The context accepts only the two explicit fixture tags used here and by the adjacent admission study. Keep the original randomly scoped runner available.

```sh
bash evidence/30/verified_refresh/run.sh "$out/verified-matched" fixed
python -m evidence.30.verified_refresh.packet "$out/verified-matched" "$out/matched.json"
python -m pytest -q evidence/30/verified_refresh
```

## Matched results at c698d26

[All eight reports](matched.json) came from clean Linux workers with Python 3.12.14 on the same shared AMD EPYC 9V74 host with a four-vCPU quota, 16 GiB of RAM and a 4 GiB SQL Server 2022 limit. The seed was 2601027. From a clean install, 56 SQL checks and 140 selected replica tests passed before the restores. The [packet checks](test_packet.py) compare complete records including order digest, compressed bytes, schema, query, status, errors, rows and freshness. All 46 records matched in every arm. The instrumented spool took 39,023 rows through 24 datasets and wrote 257,874 compressed bytes with one spill per arm. Peak worker RSS was 580 MiB in all eight runs.

| Arm in order | Producer confirmation s | Exchange through export s | SQL capture s | Snapshot storage s | Full acquisition and admission s | Combined s |
| --- | ---: | ---: | ---: | ---: | ---: | ---: |
| Full | 0.480 | 1.283 | 10.255 | 34.019 | 67.178 | 68.461 |
| Changes | 0.810 | 2.380 | 10.190 | 50.072 | 98.605 | 100.985 |
| Spool | 0.983 | 2.154 | 13.904 | 43.017 | 88.221 | 90.375 |
| Both | 1.264 | 3.321 | 11.786 | 46.112 | 89.429 | 92.750 |
| Both | 0.583 | 2.345 | 9.389 | 41.388 | 81.477 | 83.822 |
| Spool | 0.418 | 1.502 | 6.906 | 44.668 | 77.697 | 79.200 |
| Changes | 0.601 | 2.382 | 11.575 | 45.575 | 82.272 | 84.654 |
| Full | 0.582 | 1.615 | 11.363 | 54.107 | 91.364 | 92.979 |

Confirmation is included in exchange. Capture and storage are included in acquisition. Combined adds exchange to acquisition. Prior-cut setup is separate in the packet and makes no target access. The synthetic producer performs an independent census and export before the SQL replica's existing acquisition. This comparison omits upstream network transfer, production writes, planning, publication and displays.

The edit exchange required 2,711,344 bytes versus 2,099,120 full bytes for 4,688 orders. History grew from 3,063,808 to 5,906,432 bytes. No alternative lowered median combined time or won both comparisons. The wide spread in storage alone precludes a small speed claim. Two repeats per mode cannot qualify any alternative for review. Continue the ordinary full route. The previous mismatched study remains excluded. Full downstream decision equivalence, larger controlled trials and private producer confirmation remain open.
