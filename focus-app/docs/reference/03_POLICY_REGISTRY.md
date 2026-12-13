# 03 — Policy registry

> **Normative.** Every constant FOCUS uses lives in one of four versioned policy bundles under `fixtures/policies/`. This page
> mirrors those JSON files exactly (a test in stage 01 fails if they drift). Code reads numbers only from the active policy
> revision — never from a prompt, a document, an environment variable (except the `FOCUS_*` deployment settings in §7) or a
> literal in code.

## 1. Authority labels

| Label | Meaning | Live behavior |
| --- | --- | --- |
| `user_requirement` | Constant the user specified (S01/S09). Code never changes it; it is not re-approved. | Applies as is. |
| `owner_decision` | Live semantic the owner decided; ref names the decision and date. | Applies as is; changing it needs a new owner decision. |
| `manual_specified` | Value the specification fixes for the implementation. | Applies as is; a change is a reviewed specification change. |
| `fixture_default` | Explicit fixture/demonstration choice. Valid in fixture mode only; live mode needs a real source, labor or commercial authority. | Fixture/demo only. A live run may use it only after a real authority confirms it (record the confirmation as a new revision with a new authority label). |
| `demo_default` | Proposed demonstration grading/recognition default. Never an approved labor grade. | Demonstration only; never an official labor grade. |
| `open_decision` | Live semantic not yet decided. The fixture choice is recorded; in live mode the decision id is a readiness gap with the stated effect. | The fixture choice runs in fixture mode. In live mode the decision id is raised as a readiness gap (scope POLICY) with the effect in §5; the validator does not act on the label itself. |

## 2. Bundles, hashing and compatibility

| Bundle (file) | `policy_key` | Purpose | Keys | What its hash binds |
| --- | --- | --- | ---: | --- |
| `rebuild-v1.json` | `rebuild-v1` | ALL | 161 | Snapshots, candidates, validations, stages, accepted plans (`PolicySha`), incumbent compatibility |
| `shift-fixture-v1.json` | `rebuild-v1` | ALL | 16 | Merged into `rebuild-v1` before hashing (one planning hash) |
| `grading-demo-v1.json` | `grading-demo-v1` | GRADING | 51 | Evaluations, team-shift rows, recognition (`MIXED_POLICY` when rollups mix hashes) |
| `gridiron-v1.json` | `gridiron-v1` | GRIDIRON | 60 | Gridiron weekly ratings, games and cards |

**Total: 288 keys.**

Rules (stage 01 implements `focus/policy.py`; stage 04 stores each revision in `focus.Policy`):

1. A bundle file is `type: PolicyFile`, `schema_version: 2`; every value is `{value, unit, authority, ref}`; duplicate keys, unknown
   authority labels, missing required keys, non-finite numbers and floats where an exact ratio is meant (ratios are decimal strings)
   are refused (`POLICY_INVALID`, `POLICY_INCOMPLETE`).
2. `rebuild-v1` includes `shift-fixture-v1` as a part (same `policy_key`); parts are merged before hashing.
3. Two hashes per bundle: **semantic hash** = SHA-256 of canonical `{policy_key, scope, mode, purpose, values: {key: {value, unit,
   authority}}}`; **content hash** = SHA-256 of the canonical merged document (the root file with merged values plus a `parts` list of the part headers; refs, notes, open/decided decision text included; golden vectors in prompt 01 §6.6). The
   semantic hash is the `PolicySha` bound by plans and evaluations and decides incumbent compatibility; the content hash is the
   integrity check (`focus.Policy.ContentSha`) and names the revision: `PolicyId = POL-<content hash>`, so every revision has its own
   row, while `focus.Policy.SemanticSha` (no revision number inside) groups revisions that mean the same thing. Correcting a ref or a live-effect text is a new revision with a new content hash but
   the same semantic hash, so it neither invalidates the incumbent nor mixes evaluation policies. (The first build hashed values
   without refs, so text corrections were invisible; and it put grading inside the planning hash, so changing a grade band would
   have invalidated the incumbent and forced a full solve.)
4. The **planning**, **grading** and **Gridiron** bundles are independent: changing grading or Gridiron values never changes a plan's
   `PolicySha`. Frozen goals record both the planning `PolicyId` and the grading `PolicyId` used to freeze recognition values.
5. The only user-toggleable planning key is `duration.default_statistic` (P55 / MEAN / P75 / P90); a toggle creates a new revision
   (new id and hash) and a new snapshot/plan; issued goals and scores keep the policy they were made with.
6. Every value is consumed by exactly the module named in the tables (one rule authority per concern, D-02).

## 3. Planning bundle — `rebuild-v1` (with part `shift-fixture-v1`)

### `rebuild-v1.json` — Planning bundle (scheduling, validation, publication, pipeline)

| Key | Value | Unit | Authority | Ref | Meaning | Consumed by |
| --- | --- | --- | --- | --- | --- | --- |
| `scope.all_wip` | `true` | flag | `user_requirement` | S01, S09; D-32 | Every aircraft line with any non-complete job at the data cut is in scope; no fixed list, customer set or count. | `focus/data/scope.py` |
| `scope.fixed_line_cap` | `null` | aircraft | `user_requirement` | S01 | Never a fixed top-N cap (null = no cap). Any other value is refused at load. | `focus/data/scope.py` |
| `scope.default_basis` | `"ALL_WIP"` | enum | `user_requirement` | S01; D-32 | A narrower operational scope needs an explicit, source-backed scope receipt (focus_stage scope receipt), never an economics mapping. | `focus/data/scope.py` |
| `scope.status_classes` | `{"COMPLETE": "TERMINAL_COMPLETE", "AVAILABLE": "OPEN", "PLANNED": "OPEN", "IDLE": "OPEN", "IN WORK": "IN_PROGRESS", "PREVIEW": "OPEN_FORECAST_ONLY", "FORECASTED": "OPEN_FORECAST_ONLY", "ON HOLD": "BLOCKED_HOLD", "REVISIONHOLD": "BLOCKED_HOLD", "FAILPREVIEW": "BLOCKED_SOURCE", "UNRELEASED": "BLOCKED_UNRELEASED"}` | map | `open_decision` | OD-13 | Source SHOP_ORDER_STATUS -> class. Unknown statuses are quarantined with a reason, never dropped. | `focus/data/scope.py` |
| `commitment.enabled` | `true` | flag | `user_requirement` | S09, S12 | Incumbent task-commitment defense is on. | `focus/engine/commitments.py` |
| `commitment.horizon_calendar_days` | `3` | calendar days | `user_requirement` | S09, S12 | Defended day offsets 0, 1, 2 from the cutoff's local date; day 3+ is freely repacked. | `focus/engine/commitments.py` |
| `commitment.attempts` | `["EXACT_INCUMBENT", "SAME_SLOT_ALTERNATE_CREW"]` | list | `user_requirement` | S12 | Attempt 1 exact day/shift/start/full crew; attempt 2 same slot with an alternate full eligible crew. | `focus/engine/commitments.py` |
| `commitment.after_attempts` | `"MINIMAL_AUDITED_MOVE_OR_DEFER"` | enum | `manual_specified` | S12 | After both attempts fail: minimal audited time/slot move, else defer with a visible reason. | `focus/engine/commitments.py` |
| `forecast.hysteresis_days` | `2` | calendar days | `user_requirement` | S09, S12 | abs(projected − committed) < 2 days holds the committed delivery date. | `focus/engine/commitments.py` |
| `forecast.bad_news_days` | `7` | calendar days | `user_requirement` | S09, S12 | A worsening of >= 7 days changes the committed date immediately. | `focus/engine/commitments.py` |
| `forecast.confirmation_runs` | `2` | accepted runs | `manual_specified` | S09, S12 | Other changes need this many distinct accepted replans agreeing within the tolerance. | `focus/engine/commitments.py` |
| `forecast.tolerance_days` | `1` | calendar days | `manual_specified` | S09, S12 | Agreement tolerance between confirming replans. | `focus/engine/commitments.py` |
| `forecast.delivery_commitment_purpose` | `"FORECAST"` | enum | `open_decision` | OD-14 | Which accepted plan purpose feeds the per-aircraft committed delivery date. | `focus/engine/commitments.py` |
| `goals.obligation_days` | `1` | local days | `manual_specified` | S13 GOAL FREEZE | Frozen goals cover shifts starting on the cutoff's local date; the full horizon stays separate. | `focus/publication/serializer.py` |
| `dispatch.max_source_age_hours` | `24` | hours | `fixture_default` | S13 DISPATCH | Current facts older than this cannot release an action at dispatch time (SOURCE_STALE). | `focus/publication/dispatch.py` |
| `admission.max_source_age_hours` | `{"actual_labor": 36, "attendance_shift": 18, "availability_exceptions": 18, "buyoff_plan": 36, "carry_in": 18, "cday_op_plan": 240, "cert_course_map": 168, "clock_observations": 36, "cs_windows": 240, "dept_team_skill_ref": 168, "duration_episodes": 168, "etracs_active": 36, "etracs_history": 36, "flow_budget": 36, "holding_events": 18, "inspection_counts": 36, "inspection_holds": 48, "labor_shift": 36, "master_task_list": 36, "mechanic_certs": 48, "neo_graph_rework": 48, "ot_authorizations": 36, "part_events": 18, "people_directory": 168, "person_team_map": 36, "pnet_dag": 36, "requirement_alternatives": 48, "requirement_census": 48, "rework_classification": 36, "scope_receipt": 168, "shift_roster": 36, "soi_cert_requirements": 48, "work_progress": 18}` | hours by dataset | `fixture_default` | 09_DATA_SOURCES.md §2.4; first build S05 (18 WEB_APP datasets) | Freshness limit per dataset: age_hours = (cutoff - newest row clock) / 3600; row clock = LOAD_TIMESTAMP / SNAPSHOT_TS / LOAD_TS (WEB_APP) or ProducerReceipt.CoveredThroughUtc (focus_stage landing feeds). age > limit -> SOURCE_STALE; no readable clock -> SOURCE_CLOCK_UNKNOWN; both BLOCKS_EXECUTABLE (validator E_LINEAGE). Economics datasets and inspection_standards have no row clock and are not checked. The 15 landing-feed limits are placeholders until the producers' real cadences are agreed. | `focus/data/freshness.py` |
| `admission.max_capture_skew_minutes` | `30` | minutes | `fixture_default` | S05 step 5 | Every dataset of one run captured within this window, else CAPTURE_SKEW. | `focus/data/acquisition.py` |
| `admission.live_requires_stage_receipt` | `true` | flag | `manual_specified` | 10_PIPELINE_AND_OPERATIONS.md §9 (C1, C24) | A live acquisition must receive the staging loader's receipt; every staged dataset's extraction instant must equal the source run CutoffUtc (else CUTOFF_MISMATCH, run rejected). | `focus/data/acquisition.py` |
| `crew.rare_holders_max` | `2` | people | `fixture_default` | S11 SCARCITY | A role bundle held by at most this many pool members is rare; crew choice preserves its holders for ready work that needs it. | `focus/engine/crew_selection.py` |
| `crew.search_bound_combinations` | `2000` | combinations | `fixture_default` | S07 role matching step 4 | Bound on crew combinations tried per placement; an exhausted search returns no crew (unknown), never a relaxed crew. | `focus/engine/crew_selection.py` |
| `crew.match_max_nodes` | `20000` | nodes | `fixture_default` | 07_CERTIFICATION_AND_ELIGIBILITY §8.6; A245 | Search-node bound for filling a multi-slot crew with distinct qualified people (most-constrained first); exceeding it is `SEARCH_BOUND` (unknown), never a relaxed role. | `focus/eligibility.py` |
| `activation.fraction_numerator` | `85` | integer | `user_requirement` | S01, S09, S11 | Activation cap numerator: cap = floor(85·N/100). | `focus/engine/ledger.py` |
| `activation.fraction_denominator` | `100` | integer | `user_requirement` | S01, S09, S11 | Activation cap denominator. | `focus/engine/ledger.py` |
| `activation.minimum_one_exception` | `false` | flag | `manual_specified` | S09, S11 | No minimum-one exception: N=1 gives cap 0. | `focus/engine/ledger.py` |
| `activation.counted_duty_kinds` | `["WORK", "TRAVEL", "TOOL", "WAIT", "OTHER"]` | list | `fixture_default` | S11 | Duty kinds that activate a person in a pool-shift. | `focus/engine/ledger.py` |
| `travel.same_aircraft_minutes` | `0` | minutes | `fixture_default` | S09, S11 | Transfer between consecutive duties on the same aircraft. | `focus/engine/travel.py` |
| `travel.changed_aircraft_minutes` | `15` | minutes | `fixture_default` | S09, S11 | Transfer between consecutive duties on different aircraft (every crew member; A->B->A is two). | `focus/engine/travel.py` |
| `travel.allow_during_protected_windows` | `false` | flag | `manual_specified` | S11 | Travel may not occupy breaks, lunch or pre/post windows. | `focus/engine/travel.py` |
| `travel.unknown_origin_minutes` | `15` | minutes | `fixture_default` | S11 | After a duty with no known aircraft, the next aircraft needs a full changed-aircraft transfer. | `focus/engine/travel.py` |
| `travel.shift_start_origin` | `"MUSTER_AT_FIRST_ASSIGNMENT"` | enum | `open_decision` | OD-11 | Where a person is at shift start, for the first transfer. | `focus/engine/travel.py` |
| `tools.reservation_policy` | `"NONE_UNLESS_SOURCED"` | enum | `fixture_default` | S11 | Tool/cache capacity is reserved only when a sourced tool requirement exists; never assumed infinite. | `focus/engine/ledger.py` |
| `qa.total_ip_minutes` | `45` | minutes | `user_requirement` | S01, S09, S10 | In-process inspection: 45 minutes TOTAL across a job's sourced hold points (never 45 per hold). | `focus/data/inspections.py` |
| `qa.final_minutes` | `45` | minutes | `user_requirement` | S01, S09, S10 | Separate final inspection before successors (FS >=). | `focus/data/inspections.py` |
| `qa.ip_allocation` | `"SOURCED_HOLD_ALLOCATIONS"` | enum | `manual_specified` | S10 | IP minutes are allocated across sourced holds and must sum exactly to 45 (IP_HOLD_ALLOCATION_MISMATCH). | `focus/data/inspections.py` |
| `qa.unknown_hold_location` | `"BLOCK"` | enum | `manual_specified` | S10, P10 | A required IP hold with no sourced location blocks the job (IP_HOLD_UNKNOWN_LOCATION); no midpoint insertion. | `focus/data/inspections.py` |
| `qa.hold_location_source` | `"SUPPLEMENTAL_INSPECTION_HOLDS"` | enum | `open_decision` | OD-03 | Producer of IP hold locations, inspector roles and QA pool ownership. | `focus/data/inspections.py` |
| `qa.crew_during_ip` | `"RELEASE"` | enum | `fixture_default` | S10 | Production crew is released during IP holds (WAIT also supported). | `focus/data/inspections.py` |
| `qa.standard_includes_inspection_minutes` | `false` | flag | `fixture_default` | S10 | Whether flow standards embed inspection minutes (then carved once, never double-counted). | `focus/data/inspections.py` |
| `qa.inspector_team` | `"QA"` | team code | `fixture_default` | S10, S18 | Inspector pool team; production people are never inspectors. | `focus/data/workforce.py` |
| `qa.inspector_cert_groups` | `[["QA"]]` | AND/OR groups | `fixture_default` | S18 | Inspector requirement bundle. | `focus/eligibility.py` |
| `qa.other_buyoff_minutes` | `20` | minutes | `fixture_default` | S18 | Default parallel buyoff branch duration when the standards table has no PARALLEL_BRANCH row. | `focus/data/inspections.py` |
| `duration.default_statistic` | `"P75"` | enum | `user_requirement` | S01, S08, S09 | Consumed statistic for rework elapsed estimates; toggling creates a new policy revision. | `focus/data/durations.py` |
| `duration.available_statistics` | `["P50", "P55", "MEAN", "P75", "P90"]` | list | `user_requirement` | S01, S08 | Statistics persisted for every group. | `focus/data/duration_gauge.py` |
| `duration.minimum_fixture_sample` | `30` | episodes | `manual_specified` | S08, S09 | Minimum admitted completed episodes per group. | `focus/data/duration_gauge.py` |
| `duration.confidence_level` | `"0.90"` | probability | `fixture_default` | S08 | Order-statistic interval coverage reported for the consumed P75. | `focus/data/duration_gauge.py` |
| `duration.stale_after_days` | `365` | days | `fixture_default` | S08, P07 | Older cohorts are unavailable (DURATION_UNAVAILABLE), never a flat default. | `focus/data/durations.py` |
| `duration.rework_classes` | `["NC", "PU", "CI"]` | list | `user_requirement` | S01, S08 | Rework classes estimated by P75 elapsed. | `focus/data/durations.py` |
| `duration.group_fallback` | `["CLASS_TEAM", "CLASS"]` | list | `fixture_default` | S08 | Exact group -> approved broader groups -> unavailable. | `focus/data/durations.py` |
| `duration.total_mechanics_semantics` | `"SIMULTANEOUS"` | enum | `owner_decision` | OD-01 (owner, 2026-10-31) | TOTAL_MECHANICS is the number of mechanics that must be on the job at once. Any other value blocks every job (FLOW_SEMANTICS_<value>). | `focus/data/durations.py` |
| `duration.standard_effort_basis` | `"ELAPSED_TIMES_CREW"` | enum | `fixture_default` | S08 | Standard person effort = elapsed × simultaneous crew. | `focus/data/durations.py` |
| `duration.max_segment_minutes` | `240` | minutes | `fixture_default` | S08 | Longer work is split into chained segments that conserve elapsed and effort. | `focus/data/graph.py` |
| `duration.tick` | `"CEIL_MINUTE"` | enum | `manual_specified` | S08 | Quantize scheduling minutes by ceiling after estimation. | `focus/data/durations.py` |
| `duration.elapsed_episode_source` | `"DURATION_EPISODES_FEED"` | enum | `open_decision` | OD-02 | Producer of verified completed elapsed rework episodes. | `focus/data/durations.py` |
| `calendar.generation_selector` | `"SINGLE_ACTIVE_LOAD"` | enum | `fixture_default` | S05, S09 | One admitted active load generation per line. | `focus/calendar.py` |
| `calendar.working_statuses` | `["WORKING"]` | list | `manual_specified` | S09 | DAY_STATUS values that are workable. | `focus/calendar.py` |
| `calendar.nonworking_statuses` | `["WEEKEND", "NONWORKING"]` | list | `manual_specified` | S09 | DAY_STATUS values that are not workable (unknown values block the date). | `focus/calendar.py` |
| `calendar.coverage_check` | `true` | flag | `manual_specified` | D-30 | Admission reports CALENDAR_NO_DAYS_LEFT and CALENDAR_ENDS_BEFORE_DUE per line with open work. | `focus/calendar.py` |
| `calendar.extend_horizon` | `false` | flag | `manual_specified` | D-30, DEC-28 | FOCUS never adds a calendar day; the producer must cover past each due date. | `focus/calendar.py` |
| `cs.generation_selector` | `"SINGLE_ACTIVE_LOAD"` | enum | `fixture_default` | S09 | One active CS load per line; conflicting loads -> CS_LOAD_CONFLICT. | `focus/data/cs_windows.py` |
| `cs.date_mode` | `"RESOLVED"` | enum | `open_decision` | OD-05 | Whether CS_OP_LOAD/UNLOAD are already resolved dates (fixture) or offsets from reference positions. | `focus/data/cs_windows.py` |
| `cs.offset_day_basis` | `null` | enum | `open_decision` | OD-05 | Calendar- vs working-day basis of signed offsets (only for offset mode). | `focus/data/cs_windows.py` |
| `cs.date_instant` | `"LOCAL_MIDNIGHT"` | enum | `fixture_default` | S09 | Date-to-UTC convention for station dates (local midnight of the site zone). | `focus/data/cs_windows.py` |
| `cs.required_for_scheduling` | `true` | flag | `manual_specified` | S09 | A job without its station mapping is CS_WINDOW_GAP (not filled by the line calendar or a neighbor station). | `focus/data/cs_windows.py` |
| `cs.hard_latest` | `"NONE"` | enum | `manual_specified` | S09 | Station gates are recognition pressure, not hard latest bounds, unless policy says so. | `focus/data/cs_windows.py` |
| `due.basis` | `"CS_PLANNING_PROXY"` | enum | `owner_decision` | OD-06 (owner, 2026-11-02); D-31 | Delivery due = planned unload at the last control station plus the grace days. | `focus/economics/repository.py` |
| `due.proxy_station` | `"744"` | station | `owner_decision` | OD-06 (owner, 2026-11-02) | The last control station whose CS_OP_UNLOAD anchors the due date. | `focus/economics/repository.py` |
| `due.grace_days` | `2` | calendar days | `owner_decision` | OD-06; D-31 (owner, 2026-11-11: 'Lateness begins at 744 unload plus 2 days') | Added once to the CS744 unload date. Decoupled from the recognition key gate.proxy_grace_days (the first build reused that key). | `focus/data/cs_windows.py` (`due_instant`, the only implementation of the due rule; `focus/economics/repository.py` calls it) |
| `due.instant` | `"END_OF_LOCAL_DATE"` | enum | `owner_decision` | OD-06 (owner, 2026-11-02) | The due date is a whole local day; the due instant is the next local midnight; lateness begins the next minute. | `focus/economics/repository.py` |
| `rework.started_root_hold` | `"CONTINUATION"` | enum | `fixture_default` | S10 | Started root: CONTINUATION holds remaining root work for the rework release; CLOSURE holds only the root release. | `focus/data/graph.py` |
| `rework.classification_source` | `"SUPPLEMENTAL_CLASSIFICATION"` | enum | `open_decision` | OD-08 | Producer of NC/PU/CI class and root linkage. | `focus/data/graph.py` |
| `parts.date_only_floor` | `"END_OF_LOCAL_DATE"` | enum | `manual_specified` | S10 | Date-only ECD forecast floor = end of the local ECD date (next 00:00). | `focus/data/parts.py` |
| `parts.timestamp_floor` | `"CEIL_MINUTE"` | enum | `manual_specified` | S10 | Timestamp ETAs floor at the ceiling minute. | `focus/data/parts.py` |
| `parts.executable_requires_confirmed_receipt` | `true` | flag | `manual_specified` | S10, S13 | Executable placement needs a confirmed physical receipt; an ECD (even past) is never receipt. | `focus/data/parts.py` |
| `parts.unresolved_used_on` | `"LINE_CONDITIONAL_BLOCK_EXECUTABLE"` | enum | `fixture_default` | S10 | A shortage with blank/unresolvable USED_ON makes the line's affected scope conditional and blocks executable work. | `focus/data/parts.py` |
| `edges.relationship_map` | `{"FINISH <= START": "FS", "START <= START": "SS", "FINISH <= FINISH": "FF", "START <= FINISH": "SF", "CONCURRENT": "CONCURRENT", "NON-CONCURRENT": "NONCONCURRENT"}` | map | `manual_specified` | S10 | Raw PNET relationship text -> typed relation. | `focus/data/graph.py` |
| `edges.hard_flag_map` | `{"Y": "HARD", "N": "ADVISORY"}` | map | `manual_specified` | S10 | IS_HARD -> enforcement. | `focus/data/graph.py` |
| `edges.advisory_mandatory` | `false` | flag | `manual_specified` | S10 | Advisory edges are not enforced (safety gates are hard regardless). | `focus/data/graph.py` |
| `edges.concurrent_mode` | `"REQUIRED_OVERLAP"` | enum | `open_decision` | OD-07 | Meaning of hard CONCURRENT edges. | `focus/data/graph.py` |
| `edges.nonconcurrent_mode` | `"NO_OVERLAP"` | enum | `open_decision` | OD-07 | Meaning of hard NON-CONCURRENT edges. | `focus/data/graph.py` |
| `qualifications.accepted_date_forms` | `["YYYY/MM/DD", "YYYY-MM-DD", "YYYYMMDD"]` | list | `manual_specified` | S07 | Strictly parsed holding date encodings. | `focus/data/qualifications.py` |
| `qualifications.inclusive_expiry` | `true` | flag | `manual_specified` | S07 | Inclusive expiry converts to the next local midnight (exclusive valid_to). | `focus/data/qualifications.py` |
| `qualifications.perpetual_sentinel` | `"9999/12/31"` | date text | `fixture_default` | S07 | Explicit perpetual sentinel (no year-10000 arithmetic). | `focus/data/qualifications.py` |
| `qualifications.active_statuses` | `["ACTIVE", "CURRENT", "VALID"]` | list | `fixture_default` | S07 | Holding statuses that can qualify. | `focus/data/qualifications.py` |
| `qualifications.inactive_statuses` | `["EXPIRED", "REVOKED", "SUSPENDED", "INACTIVE"]` | list | `fixture_default` | S07 | Holding statuses that never qualify (unknown statuses never qualify either). | `focus/data/qualifications.py` |
| `qualifications.full_bundle_every_member` | `true` | flag | `manual_specified` | S07 | Every crew member individually holds the full applicable bundle (no union across people). | `focus/eligibility.py` |
| `qualifications.group_by_critical_process` | `false` | flag | `fixture_default` | S07 | OR alternatives must be explicit (requirement alternatives feed), never inferred from process grouping. | `focus/data/qualifications.py` |
| `qualifications.no_cert_census_source` | `"SUPPLEMENTAL_REQUIREMENT_CENSUS"` | enum | `open_decision` | OD-09 | Producer of affirmative 'no certification required' receipts. | `focus/data/qualifications.py` |
| `qualifications.projection_horizon_days` | `3` | calendar days | `fixture_default` | 07_CERTIFICATION_AND_ELIGIBILITY §7; A246 | Eligibility rows are projected for pools whose shift starts before cut + this horizon; a pool beyond it is never shown as "nobody qualified". | `focus/data/eligibility_projection.py` |
| `workforce.assignment_overrides_inference` | `true` | flag | `manual_specified` | S07 | An effective assignment overrides inferred home team at its exact instant. | `focus/data/workforce.py` |
| `workforce.inference_window_days` | `30` | days | `manual_specified` | S07 | Trailing window of admitted clock evidence for SQL team inference. | `queries/workforce/infer_mechanic_teams.sql` |
| `workforce.inference_stale_after_days` | `7` | days | `fixture_default` | S07 | Inference rows older than this (relative to a later cut) never decide a home team. | `focus/data/workforce.py` |
| `workforce.inference_tie_break` | `"TEAM_NAME_ASCENDING"` | enum | `manual_specified` | S07 | Deterministic plurality tie-break. | `queries/workforce/infer_mechanic_teams.sql` |
| `workforce.executable_availability_bases` | `["ATTENDANCE_CONFIRMED", "SCHEDULED_ROSTER"]` | list | `fixture_default` | S05, S07 | Availability bases admissible for executable crews. | `focus/data/workforce.py` |
| `workforce.forecast_availability_bases` | `["ATTENDANCE_CONFIRMED", "SCHEDULED_ROSTER", "INFERRED_NOMINAL", "SYNTHETIC"]` | list | `fixture_default` | S05, S07 | Availability bases admissible for forecast crews (labeled conditional). | `focus/data/workforce.py` |
| `workforce.assignment_attendance_feeds` | `"ASSIGNED_ROSTER_OPTIONAL_ATTENDANCE"` | enum | `open_decision` | OD-10 | D-35 sets pre-shift capacity from assigned real rosters. Known negatives exclude people. The live assignment source remains open. | `focus/data/workforce.py` |
| `support.virtual_teams` | `["MHE", "PSC", "TST"]` | list | `user_requirement` | S01, S07 | Non-production support teams that get virtual forecast pools. | `focus/simulation/pools.py` |
| `support.virtual_people_per_team_shift` | `10` | people | `user_requirement` | S01, S09 | Exactly 10 synthetic people per configured team and shift (forecast/scenario only). | `focus/simulation/pools.py` |
| `support.virtual_cert_union` | `true` | flag | `user_requirement` | S01, S07 | Virtual people hold the union of the team's required certifications. | `focus/simulation/pools.py` |
| `economics.rate_source` | `"AIRLINE_ECONOMIC_PROXY"` | enum | `owner_decision` | D-31 (owner, 2026-11-11) | The daily late-delivery rate is the owner's airline economic proxy per operator airline and minor model. | `focus/economics/rate_file.py` |
| `economics.rate_column` | `"daily_airline_economic_proxy_usd"` | column name | `owner_decision` | D-31 (owner, 2026-11-11) | The only column of the rate table FOCUS uses (fixtures/economics/airline_economic_proxy.csv). | `focus/economics/rate_file.py` |
| `economics.rate_authority_label` | `"ASSUMED"` | enum | `owner_decision` | D-31 | Planning-proxy rates are labeled ASSUMED, never contractual liability. | `focus/economics/repository.py` |
| `economics.selector_precedence` | `["AIRCRAFT_OVERRIDE", "CONTRACT", "CUSTOMER_MODEL"]` | list | `manual_specified` | S12 | Most specific effective term wins; ambiguity at one level leaves the aircraft unknown. | `focus/economics/repository.py` |
| `economics.penalty_curve` | `"LINEAR_DAILY"` | enum | `owner_decision` | S12; D-31 ('cost = daily rate × minutes late ÷ 1,440', unchanged) | Only supported curve; others are UNSUPPORTED, never silently linear. | `focus/economics/registry.py` |
| `economics.cap_policy` | `"EXPLICIT_ONLY"` | enum | `owner_decision` | S12; D-31 ('No cap on penalty costs') | A cap applies only when a term carries one explicitly; the scenario CapFraction is never applied silently. | `focus/economics/registry.py` |
| `economics.monetary_tolerance_cents` | `0` | cents | `manual_specified` | S12 | No monetary tolerance in the comparator. | `focus/engine/max/optimizer/orchestrator.py` |
| `economics.supported_currencies` | `["USD"]` | list | `fixture_default` | S12 | Other currencies are UNSUPPORTED. | `focus/economics/repository.py` |
| `economics.weight_horizon_days` | `1` | days | `manual_specified` | S12 | Priority weight = marginal penalty of this many more days at the projected completion. | `focus/economics/registry.py` |
| `economics.cod_step_minutes` | `360` | minutes | `manual_specified` | 05_ECONOMIC_OBJECTIVE.md §6 | Cost-of-delay decay step: one table step per 6 hours of slack (four steps divide urgency by e). | `focus/engine/max/optimizer/urgency.py` |
| `economics.cod_decay_table` | `"ROUND_EXP_MINUS_I_OVER_4_MILLIONTHS_I_0_TO_58"` | enum | `manual_specified` | 05_ECONOMIC_OBJECTIVE.md §6 | Integer decay table COD_DECAY[i] = round(exp(−i/4)·1,000,000), i = 0..58; beyond -> 0. | `focus/engine/max/optimizer/urgency.py` |
| `economics.contract_terms_source` | `"NONE_APPROVED"` | enum | `open_decision` | OD-12 | Approved contract terms, sale bases and booked-liability checkpoints for live aircraft. | `focus/economics/repository.py` |
| `objective.order` | `["FEASIBILITY", "COMMITMENT_DEFENSE", "CONTROLLABLE_COST", "NVA_MINUTES", "OT_AND_CHURN", "SCARCITY_AFFINITY_GATE"]` | list | `manual_specified` | S12; 05_ECONOMIC_OBJECTIVE.md §5; R-09 | Lexicographic comparator levels; must contain exactly these six. CONTROLLABLE_COST compares the unknown-cost aircraft count, then exact known dollars. | `focus/engine/max/optimizer/orchestrator.py` |
| `optimizer.seed` | `2601027` | integer | `manual_specified` | S18 | Deterministic search seed. | `focus/engine/max/optimizer/neighborhoods.py` |
| `optimizer.horizon` | `"CALENDAR_BOUNDS"` | enum | `manual_specified` | S09 | Placement horizon = admitted calendar bounds; no automatic extension. | `focus/engine/max/optimizer/greedy.py` |
| `optimizer.budget_seconds` | `30` | seconds | `fixture_default` | S18; DEC-34; X-07 | Fallback search budget for a purpose missing from optimizer.budget_seconds_by_purpose (the first build's single budget). | `focus/engine/max/optimizer/orchestrator.py` |
| `optimizer.budget_seconds_by_purpose` | `{"EXECUTABLE": 30, "FORECAST": 30}` | seconds by purpose | `fixture_default` | DEC-34; C66 | Wall budget of first pass + delay repair + neighbourhoods per plan purpose (snapshot load and validation excluded). Production values are DEC-34, chosen by the stage-17/30 budget study on several fleets; the EXECUTABLE value plus the measured load must fit pipeline.step_budget_seconds.schedule_executable, and the FORECAST search must end at least 10 minutes before the next scheduled cut. | `focus/engine/max/optimizer/orchestrator.py` |
| `optimizer.max_neighborhood_moves` | `400` | moves | `fixture_default` | S18; DEC-34 | Move bound of the neighbourhood search: the primary, repeatable stop (stop_reason MOVE_LIMIT). The wall-clock deadline is only a safety stop that labels the run not repeatable (DEADLINE). | `focus/engine/max/optimizer/neighborhoods.py` |
| `optimizer.max_repairs` | `20` | boosts | `fixture_default` | DEC-34; first build repair constructor default | Bounded delay-repair passes (boost moves on resource-deferred jobs) before the neighbourhood search; the deadline is checked before each. | `focus/engine/max/optimizer/repair.py` |
| `optimizer.first_pass_budget_share` | `"0.5"` | ratio (decimal string) | `fixture_default` | DEC-34; C66 | Share of the purpose's budget the first pass (neutral seed + economic redispatch) may use; above it the receipt and the pipeline status carry FIRST_PASS_OVER_BUDGET (a warning, never a reason to skip validation or shrink scope). | `focus/engine/max/optimizer/orchestrator.py` |
| `solver.enabled` | `false` | flag | `user_requirement` | S09 | Optional CP-SAT ordering stage off. | `focus/engine/max/optimizer/solver.py` |
| `solver.budget_seconds` | `20` | seconds | `fixture_default` | S12 | Relaxation solve wall limit. | `focus/engine/max/optimizer/solver.py` |
| `solver.max_probes` | `2` | decodes | `fixture_default` | S12 | Named decodes tried from one relaxation solution. | `focus/engine/max/optimizer/solver.py` |
| `solver.max_memory_mb` | `2048` | MB | `fixture_default` | S12 | Solver memory limit. | `focus/engine/max/optimizer/solver.py` |
| `solver.num_workers` | `1` | workers | `fixture_default` | S12 | One seeded worker keeps the solve reproducible. | `focus/engine/max/optimizer/solver.py` |
| `planning.default_mode` | `"auto"` | enum | `owner_decision` | D-22 (owner, 2026-11-01) | Pipelines repair the accepted plan between daily full solves (auto \| full \| repair). | `focus/engine/max/optimizer/planning.py` |
| `planning.full_solve_shifts` | `[1]` | shift numbers | `fixture_default` | D-22 | In auto mode a run planning one of these shifts gets a full solve; others repair. | `focus/engine/max/optimizer/planning.py` |
| `planning.cutoff_lead_minutes` | `60` | minutes | `fixture_default` | D-22; C3 | A run plans the shift that contains (cut + this lead): cut 05:40 → S1, 13:50 → S2, 22:20 → S3. Distinct from pipeline.cut_lead_before_shift_minutes (when the cut happens). | `focus/engine/max/optimizer/planning.py` |
| `planning.repair_max_incumbent_age_hours` | `12` | hours | `fixture_default` | D-22 | An incumbent whose cut is older than this gets a full solve instead of a repair. | `focus/engine/max/optimizer/planning.py` |
| `planning.drift_check` | `true` | flag | `fixture_default` | D-22 | Each scheduled full solve also decodes the repair and records how far it would have landed. | `focus/engine/max/optimizer/planning.py` |
| `pipeline.pre_shift_budget_minutes` | `20` | minutes | `owner_decision` | D-28 (owner, 2026-11-10) | Data cut -> accepted executable plan + its dashboard data within 20 minutes. | `focus/orchestration.py` |
| `pipeline.window_start` | `"SOURCE_RUN_CUTOFF"` | enum | `manual_specified` | D-28; 10_PIPELINE_AND_OPERATIONS.md §9 (C1) | The window clock starts at focus.SourceRun.CutoffUtc, which equals the staging loader's extraction instant. | `focus/orchestration.py` |
| `pipeline.window_end` | `"EXECUTABLE_FINALIZE_COMMIT"` | enum | `manual_specified` | D-28; R-05; C49 | The clock stops when focus.usp_FinalizePlanAcceptance commits for the EXECUTABLE plan: usp_AcceptPlan has written plan + goals, the read model equals its signed manifest, and PlanHead moved LAST. | `focus/orchestration.py` |
| `pipeline.cut_lead_before_shift_minutes` | `20` | minutes | `fixture_default` | D-26, D-28; first-build production crons 05:40/14:10/22:40 | The plan pipeline's data cut happens this many minutes before the target shift starts. | `focus/orchestration.py` |
| `pipeline.executable_first` | `true` | flag | `owner_decision` | D-22 (owner, 2026-11-01) | The executable plan is scheduled and accepted before the forecast; dispatch never waits for the forecast. | `focus/orchestration.py` |
| `pipeline.forecast_after` | `"EXECUTABLE_TERMINAL"` | enum | `manual_specified` | 10_PIPELINE_AND_OPERATIONS.md §9 (C23) | Forecast steps run after sign_accept_executable is terminal (completed, failed or blocked) and need only acquire_admit. | `focus/orchestration.py` |
| `pipeline.step_budget_seconds` | `{"stage_sources": 180, "acquire_admit": 240, "schedule_executable": 420, "validate_executable": 60, "stage_readback_executable": 120, "sign_accept_executable": 60}` | seconds per step | `fixture_default` | D-28; 10_PIPELINE_AND_OPERATIONS.md §2 | Per-step targets inside the 20-minute window (leaving >= 120 s margin); a step over its target is flagged OVER_STEP_BUDGET in the status. | `focus/orchestration.py` |
| `pipeline.late_risk_alert_minutes_before_shift` | `5` | minutes | `fixture_default` | D-26; first-build HANDOFF 'five minutes' | If the executable plan is not accepted this many minutes before the shift starts, the outbox emits pipeline.late_risk. | `focus/orchestration.py` |
| `pipeline.step_max_attempts` | `3` | attempts | `manual_specified` | first-build orchestration MAX_ATTEMPTS | After 3 attempts a step is EXHAUSTED; a new pipeline key is needed. | `focus/orchestration.py` |
| `pipeline.lease_seconds` | `900` | seconds | `fixture_default` | first-build orchestration | Step lease; an expired lease may be taken over after reconciling durable receipts. | `focus/orchestration.py` |
| `pipeline.evaluate_after_credit_deadline_minutes` | `5` | minutes | `fixture_default` | first-build crons 15:35/00:05/07:05 | The evaluate pipeline starts this long after a shift's credit deadline (wall end + authorized OT). | `focus/orchestration.py` |
| `publication.auto_accept` | `"OFF"` | enum | `open_decision` | DEC-11 | Who accepts the plan: OFF (an authorized person promotes sign_accept) or PROTECTED_AUTOMATIC (signer environment accepts only plans with clean FINAL + READBACK receipts). | `focus/publication/service.py` |
| `publication.signature_domain` | `"FOCUS_PLAN_V1"` | enum | `manual_specified` | S13; D-12 | HMAC-SHA256 domain separator for plan acceptance signatures. | `focus/publication/signing.py` |
| `publication.read_model_domain` | `"FOCUS_DISPLAY_V1"` | enum | `manual_specified` | D-23; R-05 | Domain separator for the signed plan read-model manifest. | `focus/publication/projections.py` |
| `publication.fixture_key_prefix` | `"TEST-"` | text | `manual_specified` | D-12 (C7 resolved) | Fixture signing key ids start with TEST-; such keys can never accept a LIVE plan (TEST_KEY_NOT_LIVE). | `focus/publication/signing.py` |
| `retention.plan_read_model_keep_days` | `30` | days | `fixture_default` | D-24; R-05 | Read-model rows of plans that are not a current head and not in the grace period are purged after this many days (rebuildable from the stage payload). | `focus/retention.py` |
| `retention.plan_read_model_grace_minutes` | `60` | minutes | `fixture_default` | D-24 | Every read model of a head that moved less than this ago is kept whole. | `focus/retention.py` |
| `retention.snapshot_projection_keep_days` | `14` | days | `fixture_default` | R-05 | Snapshot projection rows (S05–S07) of snapshots that are not the source head and not referenced by a current plan are purged after this many days. | `focus/retention.py` |
| `retention.unreferenced_source_rows_keep_days` | `400` | days | `fixture_default` | D-21 | Datasets of runs no accepted plan references may be deleted after this many days. | `focus/retention.py` |
| `retention.candidate_keep_days` | `90` | days | `fixture_default` | D-21 | Candidates never staged or accepted may be deleted after this many days. | `focus/retention.py` |
| `retention.worker_run_keep_days` | `400` | days | `fixture_default` | S17 | Worker runs not referenced by a plan, candidate, scenario or evaluation. | `focus/retention.py` |
| `retention.outbox_keep_days_after_delivery` | `400` | days | `fixture_default` | S17 | Delivered outbox events. | `focus/retention.py` |
| `retention.analytics_keep_days` | `90` | days | `fixture_default` | S16 | Twin cells, scenarios and explanations. | `focus/retention.py` |
| `retention.minimum_keep_days` | `30` | days | `manual_specified` | first-build migrations 004/005 | Purge procedures refuse any period shorter than this (RETENTION_TOO_SHORT). | `sql/programmability/09_retention.sql` |
| `llm.provider` | `"none"` | enum | `user_requirement` | S09 | Explanation provider; deterministic explanations always exist. | `focus/explanations/provider.py` |
| `explanations.bcai_approval` | `null` | approval ref | `open_decision` | OD-18 | Approved BCAI endpoint, credential and response contract. | `focus/explanations/provider.py` |
| `explanations.timeout_seconds` | `10` | seconds | `fixture_default` | S16 | Provider timeout per attempt. | `focus/explanations/provider.py` |
| `explanations.max_retries` | `1` | retries | `fixture_default` | S16 | Bounded retries after a timeout. | `focus/explanations/provider.py` |
| `explanations.max_candidates` | `20` | candidates | `fixture_default` | S16 | Candidates per explanation request. | `focus/explanations/pipeline.py` |
| `api.page_default` | `100` | rows | `manual_specified` | S15 | Default page size. | `focus/web/operations.py` |
| `api.page_max` | `500` | rows | `manual_specified` | S15 | Maximum page size. | `focus/web/operations.py` |
| `api.cache_entries` | `256` | entries | `fixture_default` | 11_UI_AND_API.md; prompt 26 rule 11 | Bounded LRU of read-model query results keyed by (operation, scope, normalized filters, revision stamp); never shared across scopes. | `focus/web/operations.py` |
| `api.command_budget_max_seconds` | `1800` | seconds | `fixture_default` | 10_PIPELINE_AND_OPERATIONS.md §9 (C15) | Upper bound for a command's budget_seconds; above it the command is refused with 422 BUDGET_TOO_LARGE (no silent clamp). | `focus/web/api.py` |

### `shift-fixture-v1.json` — Shift geometry part (merged into rebuild-v1; same hash)

| Key | Value | Unit | Authority | Ref | Meaning | Consumed by |
| --- | --- | --- | --- | --- | --- | --- |
| `shift.timezone` | `"America/New_York"` | IANA zone | `user_requirement` | S09 | Site zone; every local boundary is built in it and converted to UTC. | `focus/calendar.py` |
| `shift.date_label` | `"start_date"` | enum | `user_requirement` | S09 | A shift is labeled by its local start date (S3 by its 23:00 start date). | `focus/calendar.py` |
| `shift.numbers` | `[1, 2, 3]` | list | `user_requirement` | S01 | Three shifts. | `focus/calendar.py` |
| `shift.start_local` | `{"1": "06:00", "2": "14:30", "3": "23:00"}` | local time | `user_requirement` | S09 | Shift start wall times. | `focus/calendar.py` |
| `shift.wall_minutes` | `{"1": 510, "2": 510, "3": 420}` | minutes | `manual_specified` | S09 | Physical wall length of each shift. | `focus/calendar.py` |
| `shift.regular_minutes` | `{"1": 430, "2": 430, "3": 340}` | minutes | `user_requirement` | S09 | Regular duty budget per person per shift (never more than the open physical minutes). | `focus/calendar.py` |
| `shift.maximum_ot_minutes` | `60` | minutes | `user_requirement` | S01, S09 | At most 60 authorized overtime minutes per person per shift, counted once. | `focus/engine/ledger.py` |
| `shift.no_start_buffer_minutes` | `30` | minutes | `user_requirement` | S01, S09 | No new start after effective regular minutes − 30 (equality allowed). | `focus/calendar.py` |
| `shift.s3_nonworking_requires_next_working` | `true` | flag | `user_requirement` | S01, S09 | S3 on a nonworking date only when the same line's next date is working. | `focus/calendar.py` |
| `shift.protected_windows` | `{"1": [{"kind": "PRE", "offset": 0, "minutes": 15}, {"kind": "BREAK", "offset": 180, "minutes": 20}, {"kind": "LUNCH", "offset": 300, "minutes": 30}, {"kind": "POST", "offset": 495, "minutes": 15}], "2": [{"kind": "PRE", "offset": 0, "minutes": 15}, {"kind": "BREAK", "offset": 180, "minutes": 20}, {"kind": "LUNCH", "offset": 300, "minutes": 30}, {"kind": "POST", "offset": 495, "minutes": 15}], "3": [{"kind": "PRE", "offset": 0, "minutes": 15}, {"kind": "BREAK", "offset": 180, "minutes": 20}, {"kind": "LUNCH", "offset": 240, "minutes": 30}, {"kind": "POST", "offset": 405, "minutes": 15}]}` | wall minutes from shift start | `fixture_default` | S09; OD-04 | Fixture protected windows (offsets are local wall-clock minutes from shift start). | `focus/calendar.py` |
| `shift.ot_window` | `{"anchor": "WALL_END", "minutes": 60}` | map | `fixture_default` | S09; OD-04 | Fixture physical overtime interval after the wall end. | `focus/calendar.py` |
| `shift.ot_authorization_source` | `"OT_AUTHORIZATIONS_FEED"` | enum | `open_decision` | OD-04 | Producer of per-person overtime authorizations and the real break schedule. | `focus/data/workforce.py` |
| `shift.dst_regular_cap` | `"MIN_NOMINAL_AND_OPEN_PHYSICAL"` | enum | `fixture_default` | S09 | On DST days the regular budget is the smaller of nominal and actually open physical minutes. | `focus/calendar.py` |
| `shift.nonexistent_local_time` | `"SHIFT_FORWARD"` | enum | `fixture_default` | S09 | A local time skipped by DST shifts forward. | `focus/calendar.py` |
| `shift.ambiguous_local_time` | `"FIRST_OCCURRENCE"` | enum | `fixture_default` | S09 | An ambiguous local time resolves to its first occurrence. | `focus/calendar.py` |
| `shift.continuation_across_shifts` | `"SEGMENTED_PHASES"` | enum | `fixture_default` | S08, S09 | Work continuing across shifts is split into segmented phases. | `focus/data/graph.py` |

### Engine constants (deliberately not policy keys)

These numbers are part of the algorithm, not of the policy: changing one is a code change with a new
`CandidatePlan.AlgorithmVersion`, a new benchmark run (stage 30) and a review, never a policy edit. Stage 15 defines them;
the registry test fails if any of them appears as a policy key.

| Constant | Value | Module | Source |
| --- | --- | --- | --- |
| `COD_STEP_MINUTES` | 360 | `focus/engine/max/optimizer/urgency.py` | 05 §6 |
| `COD_DECAY[i]` | round(exp(−i/4)·10⁶) | `focus/engine/max/optimizer/urgency.py` | 05 §6 |
| `LONG_WAIT_MINUTES` | 480 | `focus/engine/max/optimizer/urgency.py` | 05 §6 |
| `LONG_WAIT_FOCUS` | 40 | `focus/engine/max/optimizer/urgency.py` | 05 §6 |
| `SPECULATION` | 3 (accepted sequence must equal the sequential one) | `focus/engine/max/optimizer/orchestrator.py` | prompt 15 R15.11 |
| `RESOURCE_REASONS` | NO_FEASIBLE_PLACEMENT, CREW_*, ACTIVATION_CAP, PERSON_OVERLAP, TRAVEL_INFEASIBLE, REGULAR_CAP, OT_CAP | `focus/engine/max/optimizer/repair.py` | prompt 15 §4 |

## 4. Grading bundle — `grading-demo-v1`

| Key | Value | Unit | Authority | Ref | Meaning | Consumed by |
| --- | --- | --- | --- | --- | --- | --- |
| `score.policy_status` | `"DEMONSTRATION"` | enum | `demo_default` | S14; OD-16 | Every score is a demonstration until the owner's approval reference exists. | `focus/performance/score.py` |
| `score.attainment_weight` | `"0.80"` | ratio | `owner_decision` | D-27 (owner, 2026-11-10) | Weight of output attainment A = min(1, (Cp + Uc)/D): an extra job earns 80% of the same planned work. | `focus/performance/score.py` |
| `score.adherence_weight` | `"0.20"` | ratio | `owner_decision` | D-27 (owner, 2026-11-10) | Weight of plan adherence H = min(1, Cp/D), earned only by planned work. | `focus/performance/score.py` |
| `score.oos_rate` | `"0.10"` | ratio | `demo_default` | S14 | Out-of-sequence charge = 10% of the affected planned minutes, once per unit. | `focus/performance/score.py` |
| `score.bands` | `[["A", 90], ["B", 80], ["C", 70], ["D", 60]]` | points | `demo_default` | S14; DEC-23 | Grade bands on the displayed one-decimal score; else F. To be set on pilot data. | `focus/performance/score.py` |
| `score.round_decimals` | `1` | decimals | `demo_default` | S14 | Displayed precision. | `focus/performance/score.py` |
| `score.rounding` | `"HALF_UP_ONCE_AFTER_SUMS"` | enum | `manual_specified` | S14 | Exact fractions throughout; round half-up once after every sum. | `focus/performance/score.py` |
| `score.shift_cap` | `100` | points | `owner_decision` | D-27 | A shift's own score stops at 100; extra minutes count when periods are pooled. | `focus/performance/score.py` |
| `score.policy_approval_ref` | `null` | approval ref | `open_decision` | OD-16 | Owner approval receipt that makes scores OFFICIAL. | `focus/performance/score.py` |
| `score.personal_grades_enabled` | `false` | flag | `manual_specified` | S14; OD-16 | Personal grades are disabled unless their own policy exists. | `focus/performance/score.py` |
| `score.approved_addition_raises_expected` | `true` | flag | `open_decision` | DEC-26 | Whether an approved emergency addition raises B (current rule) or is credited without raising expectation. | `focus/performance/score.py` |
| `disruption.causes` | `["LATE_PART", "CROSS_TEAM_PREDECESSOR", "SAME_TEAM_PREDECESSOR", "CAPACITY_SHORTAGE", "SKILL_SHORTAGE", "DURATION_OVERRUN", "REWORK_INJECTION", "PLAN_CHURN"]` | list | `user_requirement` | S01, S14 | Exactly eight causes (policy cannot redefine them). | `focus/performance/disruption.py` |
| `disruption.nominally_excusable` | `["LATE_PART", "CROSS_TEAM_PREDECESSOR", "CAPACITY_SHORTAGE", "SKILL_SHORTAGE", "REWORK_INJECTION"]` | list | `user_requirement` | S01, S14 | Exactly five nominally excusable causes. | `focus/performance/disruption.py` |
| `disruption.notes_required` | `["SAME_TEAM_PREDECESSOR", "DURATION_OVERRUN"]` | list | `manual_specified` | S14 | Causes whose submitted claims need notes. | `focus/performance/disruption.py` |
| `disruption.notes_min_chars` | `10` | characters | `demo_default` | S14 | Minimum notes length. | `focus/performance/disruption.py` |
| `disruption.separate_review` | `["PLAN_CHURN"]` | list | `manual_specified` | S14 | Causes reviewed on a separate track. | `focus/performance/disruption.py` |
| `disruption.reviewer_roles` | `["excusal_decider"]` | list | `manual_specified` | S15 | Server-granted roles that may decide claims. | `focus/performance/disruption.py` |
| `disruption.self_review_allowed` | `false` | flag | `manual_specified` | S14 (first build labeled it fixture_default) | A claimant never decides their own claim. | `focus/performance/disruption.py` |
| `disruption.overrun_auto_excuse` | `"NEVER"` | enum | `user_requirement` | S14 | No automatic 3× overrun excuse. | `focus/performance/disruption.py` |
| `disruption.reviewer_identity_mapping` | `null` | mapping ref | `open_decision` | OD-17 | Operator mapping of reviewer subjects to the excusal_decider grant. | `focus/web/security.py` |
| `lifecycle.cancel_after_verified_completion` | `"PRIOR_VERIFIED_COMPLETION_EARNS"` | enum | `fixture_default` | S14 | Verified completion before an administrative cancel still earns; cancel before completion earns nothing. | `focus/performance/lifecycle.py` |
| `lifecycle.reopen_after_completion` | `"REOPEN_REVOKES_UNTIL_REVERIFIED"` | enum | `fixture_default` | S14 | A reopen revokes credit until a new verified completion. | `focus/performance/lifecycle.py` |
| `observations.plan_of_record_rule` | `"LAST_EXECUTABLE_FINALIZED_AT_OR_BEFORE_SHIFT_START_ELSE_FIRST_FINALIZED_COVERING_DAY"` | enum | `owner_decision` | D-26 (owner, 2026-11-02); finalize reading is rebuild R-15 | A team-shift is judged against the last EXECUTABLE plan finalized (head moved, `focus.PlanHeadHistory.FinalizedAtUtc`) at or before its start; else the first finalized plan covering the day. | `focus/performance/lifecycle.py` |
| `observations.planned_credit_window` | `"SHIFT_WALL_PLUS_AUTHORIZED_OT"` | enum | `owner_decision` | D-26 (first build labeled it fixture_default) | A completion credits the goal whose shift window contains it, then the goal whose authorized OT window contains it. | `focus/performance/lifecycle.py` |
| `observations.early_credit` | `false` | flag | `owner_decision` | D-26 | Never early: work done before a goal's window is off-plan output where it happened. | `focus/performance/lifecycle.py` |
| `observations.done_before_shift` | `"EXCUSED_IN_E"` | enum | `owner_decision` | D-26 | A phase verified COMPLETED before its shift started is DONE_BEFORE_SHIFT: stays in B0, counts in E, never earned twice. | `focus/performance/lifecycle.py` |
| `observations.feeds` | `["lifecycle_events", "actual_intervals", "defect_evidence", "goal_amendments", "disruption_claims", "excusal_decisions", "attendance_evidence", "holding_evidence"]` | list | `manual_specified` | C69 | The eight observation feeds; each needs a producer receipt. | `focus/performance/actuals.py` |
| `observations.max_feed_age_hours` | `24` | hours | `fixture_default` | S14 | Collector freshness label for observation runs. | `focus/performance/actuals.py` |
| `observations.producers` | `null` | producer ref | `open_decision` | OD-15 | Approved live producers and receipts for the eight observation feeds. | `focus/performance/actuals.py` |
| `offplan.credit_rule` | `"ALL_EXCEPT_OOS_BY_CHOICE"` | enum | `owner_decision` | D-27 (owner, 2026-11-10) | Every verified off-plan completion is credited (Uc) except work the crew chose to start out of sequence; an unclassified violation makes the credit unknown. | `focus/performance/score.py` |
| `performance.evidence_retention_days` | `90` | days | `owner_decision` | D-25 (owner, 2026-11-02) | Per-unit evaluation evidence is purged after 90 days, only once the compact job record carries the current evaluation. | `focus/performance/details.py` |
| `performance.rollup_periods` | `["SHIFT", "DAY", "ISO_WEEK", "ROLLING_30_DAYS", "MONTH", "QUARTER", "YEAR", "CUSTOM"]` | list | `owner_decision` | D-25 | Periods any group can be rolled up over (pool components, apply the formula once). | `focus/performance/rollup.py` |
| `performance.rollup_max_custom_days` | `400` | days | `owner_decision` | D-25 | Longest custom rollup period. | `focus/performance/rollup.py` |
| `performance.team_target_score` | `80` | points | `demo_default` | D-25 | Target used in the team-spread view (teams at or above target). | `focus/performance/rollup.py` |
| `criticality.weights_scores` | `false` | flag | `open_decision` | DEC-31 | Whether criticality (D-29) weights team scores. | `focus/valuation/criticality.py` |
| `score.right_work_proposal` | `"NOT_ADOPTED"` | enum | `open_decision` | DEC-33 | Lower extra-work credit and priority tiers (report 12) — a tested tool outside focus/, not the score. | `tools/right_work_score.py` |
| `score.sp_part_b_adopted` | `[]` | list | `open_decision` | OD-21 | Proposals of `15` Part B the owner has adopted (`SP-B1`, `SP-B2`, `SP-B3`); empty = none. A revision that adds one also applies that item's adoption steps (`15` §6). | `tools/scoring_lab/environment.py` |
| `gate.weight` | `35` | percent | `user_requirement` | S01, S09, S14 | Behind-station recognition weight. | `focus/analytics/points.py` |
| `gate.cap_days` | `5` | days | `user_requirement` | S01, S09, S14 | Behind factor saturates after 5 days. | `focus/analytics/points.py` |
| `gate.proxy_grace_days` | `2` | days | `user_requirement` | S01, S09, S14 | Grace added once to a baseline proxy gate date (recognition only; the due date uses due.grace_days). | `focus/analytics/points.py` |
| `gate.date_basis` | `"ACTUAL_CS_GATE"` | enum | `fixture_default` | S09, S14 | actual_cs_gate \| baseline_proxy \| already_grace_adjusted_proxy. | `focus/analytics/points.py` |
| `recognition.base_divisor` | `5` | divisor | `demo_default` | S14 | Demo recognition base = frozen standard effort / 5. | `focus/analytics/points.py` |
| `xp.level_size` | `1000` | XP | `demo_default` | S14 | Level = 1 + floor(total verified XP / 1000). | `focus/analytics/progression.py` |
| `xp.offplan_earns` | `false` | flag | `manual_specified` | S14; D-27 (unchanged) | Off-plan output earns no XP (no unsafe farming). | `focus/analytics/points.py` |
| `xp.zero_value_events` | `["dependency_unlocked", "commitment_kept", "excusal_decided", "badge_earned"]` | list | `demo_default` | S14; D-33 | Recognition stream events that carry 0 XP (recognition, not points). Giving one a value is a new revision with a value key, recorded in the decisions register — never a code constant. | `focus/analytics/points.py` |
| `xp.inflation_alert_awards_per_team_week` | `40` | awards | `demo_default` | S14 | Award-inflation monitoring threshold. | `focus/analytics/progression.py` |
| `badges.steady_shift_run` | `3` | shifts | `demo_default` | S14 | SteadyShift: consecutive fully admitted positive-goal shifts. | `focus/analytics/progression.py` |
| `badges.steady_shift_min_score` | `"90"` | points | `demo_default` | S14 | SteadyShift minimum score. | `focus/analytics/progression.py` |
| `badges.firebreak_min_unlocked` | `3` | jobs | `demo_default` | S14 | Firebreak: distinct downstream jobs unlocked. | `focus/analytics/progression.py` |
| `badges.skill_steward_max_holders` | `2` | people | `demo_default` | S14 | SkillSteward scarce-role holder limit. | `focus/analytics/progression.py` |
| `recognition.monthly_tiebreak` | `"TEAM_ID_ASCENDING"` | enum | `demo_default` | S14 | MonthlyChampion tie-break. | `focus/analytics/progression.py` |

## 4a. Gridiron bundle — `gridiron-v1`

Governance, rating-model, lineup, simulation, worker and retention keys of Gridiron. Their normative meaning is
[`12_GRIDIRON.md`](12_GRIDIRON.md) (§3, §4, §6, §7, §9–§12, §15); stages 24, 25 and 28 consume them.

| Key | Value | Unit | Authority | Ref | Meaning | Consumed by |
| --- | --- | --- | --- | --- | --- | --- |
| `gridiron.enabled` | `true` | flag | `fixture_default` | C61 | The league runs as a consumer of canonical FOCUS facts (disabling it changes nothing in FOCUS). | `focus/gridiron/worker.py` |
| `gridiron.player_cards.enabled` | `false` | flag | `open_decision` | OD-19; C62 | Personal player cards in live mode. | `focus/gridiron/cards.py` |
| `gridiron.player_cards.fixture_synthetic_enabled` | `true` | flag | `fixture_default` | C62 | Fixture/demo mode shows player cards for synthetic people only. | `focus/gridiron/cards.py` |
| `gridiron.player_cards.opt_in_required` | `true` | flag | `manual_specified` | C62 | When enabled live, a person appears only after opting in; opted-out people are not rated at all. | `focus/gridiron/cards.py` |
| `gridiron.player_cards.visibility` | `"SELF_AND_OWN_TEAM_LEADS"` | enum | `manual_specified` | C62 | A person sees only their own card; leads see their team's. | `focus/gridiron/cards.py` |
| `gridiron.individual_leaderboard.enabled` | `false` | flag | `manual_specified` | C62 | No public individual leaderboard (MVP board off). | `focus/gridiron/league.py` |
| `gridiron.week_basis` | `"ISO_WEEK_OF_SHIFT_START_DATE"` | enum | `manual_specified` | C61 | A team-shift belongs to the ISO week of its shift start date. | `focus/gridiron/league.py` |
| `gridiron.week_close` | `"AFTER_LAST_CREDIT_DEADLINE_AND_EVALUATE"` | enum | `manual_specified` | C61 | A week closes after its last shift's credit deadline has passed and the evaluate step completed. | `focus/gridiron/worker.py` |
| `gridiron.neutral_week_rule` | `"NO_PLANNED_WORK_IS_NEUTRAL"` | enum | `manual_specified` | C63 | A team-week with no planned work is neutral (no rating change). | `focus/gridiron/ratings.py` |
| `gridiron.unknown_feed_rule` | `"MISSING_OR_UNCERTIFIED_FEED_MAKES_CARD_UNKNOWN"` | enum | `manual_specified` | C63 | Missing/uncertified inputs make the card unknown, never zero. | `focus/gridiron/ratings.py` |
| `gridiron.reconciliation` | `"FAIL_CLOSED"` | enum | `manual_specified` | C63 | A raw -> team reconciliation mismatch withholds the card (RECONCILIATION_FAILED). | `focus/gridiron/evidence.py` |
| `gridiron.seed_derivation` | `"SHA256_LEAGUE_SEASON_WEEK_MATCHUP_TO_SIGNED_BIGINT"` | enum | `manual_specified` | C64 | Game seed = SHA-256 of (league, season, week, matchup) reduced into the signed bigint range. | `focus/gridiron/sim.py` |
| `gridiron.forbidden_terms` | `["score", "grade"]` | list | `manual_specified` | C61 | Gridiron numbers are ratings/OVR/game results, never 'score' or 'grade'. | `focus/gridiron/cards.py` |
| `gridiron.labor_efficiency_measures` | `false` | flag | `open_decision` | DEC-32 | Labor-efficiency measures in ratings. | `focus/gridiron/ratings.py` |
| `gridiron.criticality_weighting` | `false` | flag | `open_decision` | DEC-31 | Criticality weighting in ratings. | `focus/gridiron/ratings.py` |
| `gridiron.contrast_min_text` | `"4.5"` | ratio | `manual_specified` | C65 | Minimum WCAG contrast for text, measured against the ink actually used. | `focus/web/static (tests)` |
| `gridiron.contrast_min_graphics` | `"3.0"` | ratio | `manual_specified` | C65 | Minimum WCAG contrast for large text and graphics. | `focus/web/static (tests)` |
| `gridiron.ratings.algorithm_version` | `"gridiron-ratings-1"` | enum | `manual_specified` | C61; 12_GRIDIRON §7 | Rating engine version written on every rating run. | `focus/gridiron/ratings.py` |
| `gridiron.ratings.initial` | `"70.0"` | rating | `demo_default` | C63; 12_GRIDIRON §7.1 | Attribute rating of a franchise with no earlier READY or NEUTRAL week in the season. | `focus/gridiron/ratings.py` |
| `gridiron.ratings.weekly_cap` | `"5.0"` | rating points | `demo_default` | C63; 12_GRIDIRON §7.1 | Largest change of one attribute rating in one week. | `focus/gridiron/ratings.py` |
| `gridiron.ratings.prior_weight` | `{"PLAYBOOK": "2400", "DRIVE": "2400", "DISCIPLINE": "2400", "BALL_SECURITY": "40", "COMEBACK": "600"}` | map | `demo_default` | C63; 12_GRIDIRON §6 | Shrinkage weight K of the prior per attribute, in the attribute's sample unit (spm; jobs for BALL_SECURITY). | `focus/gridiron/ratings.py` |
| `gridiron.ratings.rounding` | `"HALF_UP_0.1"` | enum | `manual_specified` | C63; 12_GRIDIRON §7.1 | Ratings are rounded once, half away from zero, to one decimal. | `focus/gridiron/ratings.py` |
| `gridiron.attributes.weights.overall` | `{"PLAYBOOK": "0.30", "DRIVE": "0.25", "DISCIPLINE": "0.20", "BALL_SECURITY": "0.15", "COMEBACK": "0.10", "SPEED": "0", "PLAYMAKING": "0", "TEAMWORK": "0"}` | map | `demo_default` | C61; 12_GRIDIRON §6, §7.2 | Overall rating weights; active weights sum to exactly 1; unavailable attributes weigh 0. | `focus/gridiron/ratings.py` |
| `gridiron.units.offense` | `{"PLAYBOOK": "0.50", "DRIVE": "0.35", "COMEBACK": "0.15"}` | map | `demo_default` | C61; 12_GRIDIRON §7.2 | Offense rating composition (sums to 1). | `focus/gridiron/ratings.py` |
| `gridiron.units.defense` | `{"DISCIPLINE": "0.50", "BALL_SECURITY": "0.50"}` | map | `demo_default` | C61; 12_GRIDIRON §7.2 | Defense rating composition (sums to 1). | `focus/gridiron/ratings.py` |
| `gridiron.attributes.unavailable` | `{"SPEED": "DEC-32", "PLAYMAKING": "DEC-31", "TEAMWORK": "NO_PRODUCER"}` | map | `manual_specified` | C61; DEC-31; DEC-32; 12_GRIDIRON §6 | Attributes that are not rated and why (status UNAVAILABLE, weight 0). | `focus/gridiron/ratings.py` |
| `gridiron.player.attributes` | `["PLAYBOOK", "DISCIPLINE", "COMEBACK"]` | list | `manual_specified` | C62; 12_GRIDIRON §7.5 | Attributes rated for a person player, only where player cards are allowed. | `focus/gridiron/ratings.py` |
| `gridiron.player.weights.overall` | `{"PLAYBOOK": "0.50", "DISCIPLINE": "0.30", "COMEBACK": "0.20"}` | map | `demo_default` | C62; 12_GRIDIRON §7.5 | Player overall rating weights (sum to 1). | `focus/gridiron/ratings.py` |
| `gridiron.player.prior_weight` | `"600"` | spm | `demo_default` | C62; 12_GRIDIRON §7.5 | Shrinkage weight of a player's prior. | `focus/gridiron/ratings.py` |
| `gridiron.player.min_shifts` | `3` | shifts | `demo_default` | C62; 12_GRIDIRON §7.5 | A player is READY only with at least this many distinct team-shifts in the week (else PROVISIONAL). | `focus/gridiron/ratings.py` |
| `gridiron.player.min_minutes` | `120` | spm | `demo_default` | C62; 12_GRIDIRON §7.5 | A player is READY only with at least this many standard person-minutes in the week. | `focus/gridiron/ratings.py` |
| `gridiron.positions.fit_weights` | `{"QB": {"PLAYBOOK": "0.50", "DISCIPLINE": "0.30", "COMEBACK": "0.20"}, "RB": {"PLAYBOOK": "0.40", "DISCIPLINE": "0.20", "COMEBACK": "0.40"}, "WR": {"PLAYBOOK": "0.45", "DISCIPLINE": "0.15", "COMEBACK": "0.40"}, "TE": {"PLAYBOOK": "0.40", "DISCIPLINE": "0.30", "COMEBACK": "0.30"}, "OL": {"PLAYBOOK": "0.35", "DISCIPLINE": "0.50", "COMEBACK": "0.15"}, "DL": {"PLAYBOOK": "0.30", "DISCIPLINE": "0.45", "COMEBACK": "0.25"}, "LB": {"PLAYBOOK": "0.35", "DISCIPLINE": "0.40", "COMEBACK": "0.25"}, "DB": {"PLAYBOOK": "0.35", "DISCIPLINE": "0.30", "COMEBACK": "0.35"}, "K": {"PLAYBOOK": "0.60", "DISCIPLINE": "0.40", "COMEBACK": "0"}, "P": {"PLAYBOOK": "0.50", "DISCIPLINE": "0.50", "COMEBACK": "0"}}` | map | `demo_default` | C62; 12_GRIDIRON §7.5 | Position fit weights over player attributes; each row sums to 1. | `focus/gridiron/ratings.py` |
| `gridiron.lineup.formation` | `{"OFFENSE": {"QB": 1, "RB": 1, "WR": 3, "TE": 1, "OL": 5}, "DEFENSE": {"DL": 4, "LB": 3, "DB": 4}, "SPECIAL": {"K": 1, "P": 1}}` | map | `manual_specified` | C64; 12_GRIDIRON §7.6 | Starting slots per side (24 per franchise; one avatar per slot). | `focus/gridiron/roster.py` |
| `gridiron.lineup.allow_two_way` | `"WHEN_SHORT"` | enum | `fixture_default` | C62; 12_GRIDIRON §7.6 | A person may start on both sides only when fewer than 24 READY players exist. | `focus/gridiron/roster.py` |
| `gridiron.lineup.min_ready_players` | `11` | players | `manual_specified` | C62; 12_GRIDIRON §7.6 | With fewer READY players the franchise fields its avatar squad (never a mixed squad). | `focus/gridiron/roster.py` |
| `gridiron.identity.token` | `"HMAC_SHA256_SCOPE_PERSON"` | enum | `manual_specified` | C62; 12_GRIDIRON §3.2 | Persons are stored only as HMAC-SHA256(key, scope \| person transport id); the key comes from FOCUS_GRIDIRON_IDENTITY_KEY_REF. | `focus/gridiron/identity.py` |
| `gridiron.privacy.alias_source` | `"GENERATED_CALL_SIGN"` | enum | `manual_specified` | C62; 12_GRIDIRON §3.2 | Player aliases are generated call signs, never typed. | `focus/gridiron/identity.py` |
| `gridiron.season.regular_weeks` | `10` | weeks | `fixture_default` | C61; 12_GRIDIRON §4 | Regular-season weeks of a new season. | `focus/gridiron/league.py` |
| `gridiron.season.playoff_franchises` | `4` | franchises | `fixture_default` | C64; 12_GRIDIRON §4 | Playoff franchises of a new season (0, 2 or 4). | `focus/gridiron/league.py` |
| `gridiron.season.rating_carryover` | `"RESET_TO_INITIAL"` | enum | `demo_default` | C63; 12_GRIDIRON §4 | Ratings restart from gridiron.ratings.initial each season. | `focus/gridiron/ratings.py` |
| `gridiron.week.evidence_lag_hours` | `48` | hours | `fixture_default` | C61; D-26; 12_GRIDIRON §4 | Evidence cutoff = week end + this lag; must exceed the longest shift plus authorized overtime. | `focus/gridiron/league.py` |
| `gridiron.revision.lookback_days` | `28` | days | `fixture_default` | C63; 12_GRIDIRON §11.3 | Late FOCUS corrections inside this window revise a frozen week; older ones are reported only. | `focus/gridiron/worker.py` |
| `gridiron.worker.lease_seconds` | `900` | seconds | `fixture_default` | C63; 12_GRIDIRON §11.2 | WeekRun lease length. | `focus/gridiron/worker.py` |
| `gridiron.worker.max_attempts` | `3` | attempts | `manual_specified` | C63; 12_GRIDIRON §11.2 | Attempts per WeekRun (CHECK-bounded at 3). | `focus/gridiron/worker.py` |
| `gridiron.sim.engine_version` | `"gridiron-sim-2"` | enum | `manual_specified` | C64; 12_GRIDIRON §9 | Simulation engine version stored with every game. | `focus/gridiron/sim.py` |
| `gridiron.sim.prng` | `"SPLITMIX64"` | enum | `manual_specified` | C64; 12_GRIDIRON §9.2 | Pseudo-random generator (rejection-sampled integers; no floats). | `focus/gridiron/sim.py` |
| `gridiron.sim.max_plays` | `400` | plays | `manual_specified` | C64; 12_GRIDIRON §9.5 | Guard: every game ends within this many plays. | `focus/gridiron/sim.py` |
| `gridiron.sim.overtime_rounds` | `3` | rounds | `demo_default` | C64; 12_GRIDIRON §9.5 | Untimed playoff overtime rounds before the higher seed advances. | `focus/gridiron/sim.py` |
| `gridiron.sim.regular_season_ties` | `true` | flag | `demo_default` | C64; 12_GRIDIRON §9.5 | Regular-season ties stand (no overtime). | `focus/gridiron/sim.py` |
| `gridiron.sim.adv_clamp_tenths` | `200` | tenths of a rating point | `demo_default` | C64; 12_GRIDIRON §9.3 | Bound of the league-centered offense-versus-defense advantage. | `focus/gridiron/sim.py` |
| `gridiron.sim.probabilities` | `{"sack": {"base": 62000, "per_tenth": -250, "min": 25000, "max": 150000}, "interception": {"base": 28000, "per_tenth": -100, "min": 10000, "max": 65000}, "completion": {"base": 610000, "per_tenth": 800, "min": 380000, "max": 820000}, "explosive": 140000, "field_goal": {"base": 680000, "per_yard": 10000, "pivot_yard": 72, "per_tenth": 500, "min": 200000, "max": 940000}, "pat": 940000, "two_point": {"base": 480000, "per_tenth": 400, "min": 300000, "max": 650000}, "fumble": 8000, "touchback": 600000, "pass_long": 580000, "pass_short": 430000, "pass_trailing": 700000, "pass_protect_lead": 250000}` | map | `demo_default` | C64; 12_GRIDIRON §9.4 | Event probabilities in integer parts per million (base + slope × advantage, clamped). | `focus/gridiron/sim.py` |
| `gridiron.sim.run_yards` | `{"mean_milli": 4500, "per_tenth_milli": 12, "sigma_milli": 4100, "min": -5, "max": 21}` | map | `demo_default` | C64; 12_GRIDIRON §9.4 | Run-yard distribution (Irwin–Hall normal approximation, clamped). | `focus/gridiron/sim.py` |
| `gridiron.sim.ranges` | `{"completion_yards": [1, 13], "explosive_bonus_yards": [6, 24], "sack_loss_yards": [2, 9], "interception_return_yards": [0, 22], "punt_yards": [33, 53], "kickoff_return_spot": [15, 40], "tick_seconds": {"run_complete_sack": [22, 38], "incomplete": [5, 9], "interception": [8, 16], "punt_field_goal": [5, 9], "kickoff_return": [4, 8]}}` | map | `demo_default` | C64; 12_GRIDIRON §9.4, §9.5 | Inclusive uniform integer ranges used by the engine. | `focus/gridiron/sim.py` |
| `gridiron.sim.decisions` | `{"go_for_it_max_distance": 1, "go_for_it_min_yard": 40, "field_goal_min_yard": 63, "kick_distance_offset": 17, "late_game_seconds": 300, "late_trailing_go_max": 8, "pass_trailing_min_margin": 9}` | map | `demo_default` | C64; 12_GRIDIRON §9.5 | Situational play-calling thresholds (yard lines from the offense's own goal line). | `focus/gridiron/sim.py` |
| `gridiron.sim.spots` | `{"kickoff": 35, "kickoff_touchback": 25, "punt_touchback": 20, "overtime_start": 25, "pat": 85, "two_point": 98}` | map | `manual_specified` | C64; 12_GRIDIRON §9.5 | Ball spots (yard line from the possession team's own goal line). | `focus/gridiron/sim.py` |
| `gridiron.sim.two_point_margins` | `[-10, -5, -2, 1, 5]` | list | `demo_default` | C64; 12_GRIDIRON §9.5 | Margins after a Q4 or overtime touchdown that call a two-point try. | `focus/gridiron/sim.py` |
| `gridiron.sim.attribution_tickets` | `{"pass_target": {"WR1": 2, "WR2": 2, "WR3": 1, "TE1": 1, "RB1": 1}, "pass_defender": {"DB": 2, "LB": 1}, "pass_rusher": {"DL": 2, "LB": 1}, "run_tackler": {"DL": 1, "LB": 2, "DB": 1}, "kick_returner": "WR3"}` | map | `demo_default` | C64; 12_GRIDIRON §9.6 | Weighted picks that credit plays to lineup slots (no effect on outcomes). | `focus/gridiron/sim.py` |
| `gridiron.awards.mvp_points_weights` | `{"pass_yds": "0.04", "pass_td": "4", "int_thrown": "-2", "rush_yds": "0.1", "rush_td": "6", "rec": "0.5", "rec_yds": "0.1", "rec_td": "6", "tackles": "1", "sacks": "3", "def_int": "4", "forced_fumbles": "3", "fg_made": "3", "xp_made": "1"}` | map | `demo_default` | C62; 12_GRIDIRON §10 | Football-statistics-only MVP points, used only when gridiron.individual_leaderboard.enabled is true. | `focus/gridiron/league.py` |
| `gridiron.retention.player_evidence_days` | `400` | days | `fixture_default` | C62; 12_GRIDIRON §12 | Person-player evidence is kept this long (erased at once on request). | `focus/retention.py` |
| `gridiron.retention.replay_days` | `800` | days | `fixture_default` | C64; 12_GRIDIRON §12 | Play-by-play rows of closed seasons are kept this long. | `focus/retention.py` |

## 5. Open decisions and their live effect

Every open decision is in a bundle's `open_decisions` list (OD-18 … OD-21 included — nothing is tracked only in prose).
In live mode each raises a readiness gap named by its id (`focus.ReadinessGap.GapCode = '<id>'`, `Scope = 'POLICY'`, `DecisionRef = '<id>'`)
plus the specific job-level codes stated. Decided: OD-01 (2026-10-31), OD-06 (2026-11-02).

| Decision | Topic | Keys | Fixture choice | Live effect (gap codes) |
| --- | --- | --- | --- | --- |
| DEC-11 | Who accepts the plan before each shift (manual promotion vs protected automatic acceptance) | `publication.auto_accept` | `"OFF"` | Gap DEC-11 (scope POLICY, INFO): sign_accept waits for an operator three times a day inside the 20-minute window; a missed promotion makes a late plan (D-26). |
| DEC-26 | Whether an approved emergency addition raises the expected work | `score.approved_addition_raises_expected` | `true` | Gap DEC-26 (INFO): current rule applies; an approved extra job done by a team that is behind can score below the same job done unapproved. |
| DEC-31 | Whether criticality weights team scores (and Gridiron ratings) | `criticality.weights_scores`, `gridiron.criticality_weighting` | `false` | Gap DEC-31 (INFO): criticality is reported only; scores stay in standard minutes. |
| DEC-32 | Labor efficiency / work-beyond-plan measures | `gridiron.labor_efficiency_measures` | `false` | Gap DEC-32 (INFO): no labor-efficiency measure is used; attributes that depend on one are unavailable. |
| DEC-33 | Right-work score proposal (lower extra credit, priority tiers) | `score.right_work_proposal` | `"NOT_ADOPTED"` | Gap DEC-33 (INFO): the decided 80% credit applies; the proposal is reported only. |
| OD-21 | Scoring proposals SP-B1 … SP-B3 (`15` §6) | `score.sp_part_b_adopted` | `[]` | Gap OD-21 (scope POLICY, INFO): none adopted; the taxonomy stays eight causes, no safety hold, no `capacity_recovered` event, D-27 unchanged; the proposals exist only in `tools/` and the scoring lab. |
| OD-02 | Elapsed-duration calibration from raw clock intervals | `duration.elapsed_episode_source` | `"DURATION_EPISODES_FEED"` | Gap OD-02 (scope POLICY): with no live producer, rework jobs have no P75 estimate (DURATION_UNAVAILABLE). FOCUS_ACTUAL_LABOR is person effort and is never used as elapsed. |
| OD-03 | QA hold locations, inspector roles and pool ownership | `qa.hold_location_source` | `"SUPPLEMENTAL_INSPECTION_HOLDS"` | Gap OD-03 (scope POLICY): with no live producer, every job with in-process inspections is blocked in every plan (IP_HOLD_UNKNOWN_LOCATION), not only executable plans. |
| OD-04 | Exact protected breaks, paid rest and overtime authorization | `shift.ot_authorization_source` | `"OT_AUTHORIZATIONS_FEED"` | Gap OD-04 (scope POLICY): without a labor-source OT authorization live OT is 0; fixture breaks are not live labor policy. |
| OD-05 | CS offsets, reference anchors and date basis | `cs.date_mode`, `cs.offset_day_basis` | `"RESOLVED"` | Gap OD-05 (scope POLICY): every live job carries CS_DATE_SEMANTICS_UNCONFIRMED and is kept out of executable plans; conflicting active loads give CS_LOAD_CONFLICT; unmapped rows CS_WINDOW_GAP. |
| OD-07 | CONCURRENT / NON-CONCURRENT relationship meaning | `edges.concurrent_mode`, `edges.nonconcurrent_mode` | `"REQUIRED_OVERLAP"` | Gap OD-07 (scope POLICY): both jobs of every hard CONCURRENT/NON-CONCURRENT edge are quarantined in live snapshots until the meaning is approved. |
| OD-08 | Rework NC/PU/CI classification and root linkage source | `rework.classification_source` | `"SUPPLEMENTAL_CLASSIFICATION"` | Gap OD-08 (scope POLICY): open IS_REWORK jobs without a class are blocked (REWORK_CLASS_UNKNOWN); unflagged rework uses the flow standard. |
| OD-09 | Affirmative no-certification requirement census | `qualifications.no_cert_census_source` | `"SUPPLEMENTAL_REQUIREMENT_CENSUS"` | Gap OD-09 (scope POLICY): jobs without positive requirement rows stay REQUIREMENTS_UNKNOWN and are blocked; absence of rows never means cert-free. |
| OD-10 | Live source for current effective assignments and shift rosters | `workforce.assignment_attendance_feeds` | `"ASSIGNED_ROSTER_OPTIONAL_ATTENDANCE"` | Gap OD-10 (scope POLICY, BLOCKS_EXECUTABLE): Verify live effective assignments and the real shift roster. Pre-shift attendance is optional. Inference alone cannot supply executable crew. |
| OD-11 | Shift-start travel origin | `travel.shift_start_origin` | `"MUSTER_AT_FIRST_ASSIGNMENT"` | Gap OD-11 (scope POLICY, INFO): the fixture muster rule is used for forecasts; executable plans use it only after the owner approves a location source or bounded policy. |
| OD-12 | Economics terms, caps and checkpoints | `economics.contract_terms_source` | `"NONE_APPROVED"` | Gap OD-12 (scope POLICY, INFO): only ASSUMED planning rates exist; actual contractual liability is unknown; booked-liability floors apply only when checkpoints are loaded. |
| OD-13 | Master SHOP_ORDER_STATUS semantics | `scope.status_classes` | `{"COMPLETE": "TERMINAL_COMPLETE", "AVAILABLE": "OPEN", "PLANNED": "OPEN", "IDLE": "OPEN", "IN WORK": "IN_PROGRESS", "…` | Gap OD-13 (scope POLICY) in every live snapshot; PREVIEW/FORECASTED stay forecast-only; any status not in the map is quarantined (STATUS_UNKNOWN). |
| OD-14 | Which accepted plan purpose drives delivery commitments | `forecast.delivery_commitment_purpose` | `"FORECAST"` | Gap OD-14 (scope POLICY, INFO): commitments derive from accepted FORECAST plans and are shown as planning commitments with raw risk, never contractual dates. |
| OD-15 | Live observation producers (lifecycle facts, actual intervals, claims, decisions, amendments, defect evidence) | `observations.producers` | `null` | Gap OD-15 (scope POLICY): live collection reports NOT_PROBED, so official evaluation stays UNKNOWN until producers and receipts exist. |
| OD-16 | Score policy approval and personal grades | `score.policy_approval_ref` | `null` | Gap OD-16 (scope POLICY, INFO): every evaluation status is demonstration, never official. |
| OD-17 | Excusal reviewer identity mapping | `disruption.reviewer_identity_mapping` | `null` | Gap OD-17 (scope POLICY): without the mapping no decision is admitted and relief stays zero. |
| OD-18 | Explanation provider (BCAI endpoint, credential, response contract) | `explanations.bcai_approval` | `null` | Gap OD-18 (scope POLICY, INFO): live explanations stay deterministic (provider none) until an approved https endpoint returns the focus-explain-v1 contract. |
| OD-19 | Gridiron personal player cards | `gridiron.player_cards.enabled` | `false` | Gap OD-19 (scope POLICY, INFO): player-card endpoints return PLAYER_CARDS_DISABLED in live mode; team cards only. |
| OD-20 | Confirm the live Gridiron team league | `gridiron.enabled` | `true` (fixture_default; live needs an `owner_decision` relabel) | Gap OD-20 (scope POLICY, INFO): the live gridiron_week step is not_due GRIDIRON_LIVE_NOT_CONFIRMED and Gridiron endpoints answer blocked; planning, scoring and publication are unaffected. |

**Open decisions carried as fixture or demonstration defaults.** These raise no POLICY gap (the capability works on the
default) but each is an open owner decision on the go-live register (`10_PIPELINE_AND_OPERATIONS.md` §8) and is shown in
every run that depends on it:

| Decision | Keys | Default in force | Live effect until decided |
| --- | --- | --- | --- |
| DEC-23 grade bands | `score.bands` | 90/80/70/60 (`demo_default`) | Grades are labeled DEMONSTRATION; no personnel use (OD-16); bands are set from pilot data. |
| DEC-34 production search budget | `optimizer.budget_seconds_by_purpose`, `optimizer.budget_seconds`, `optimizer.max_neighborhood_moves`, `optimizer.max_repairs`, `optimizer.first_pass_budget_share` | 30 s per purpose, 400 moves, 20 repairs, share 0.5 (`fixture_default`) | At 50 aircraft the first pass alone exceeds 30 s (first build: executable median 143 s, forecast 340 s), so receipts carry `FIRST_PASS_OVER_BUDGET` and the improvement search barely runs; validation and scope are never reduced. Production values come from the stage-17/30 budget study on several fleets (doubling rule, R17.8) and must fit `pipeline.step_budget_seconds.schedule_executable`. |
| DEC-35 unpriced aircraft | — (rate file content) | Unpriced aircraft listed, cost unknown | `cost_steering` = partial or none in the status report; never a borrowed or zero rate. |

## 6. Fixture-only values

90 values are `fixture_default` or `demo_default`. They make the synthetic demonstration complete; none is an approved live value.
Before a live run, each must be confirmed by its authority (a new revision relabels it `owner_decision` or `manual_specified` with the
confirmation reference) or the live run must treat the dependent capability as not ready. The live pilot checklist
(`10_PIPELINE_AND_OPERATIONS.md` §8) lists the confirmations by owner: labor (shift windows, OT, travel), production control
(calendar/CS generation selectors, freshness cadences), quality (QA pools, buyoff minutes), IE (duration fallbacks, segment size),
operations (retention periods, step budgets, search budgets — DEC-34) and HR/labor relations (grading bands — DEC-23, OD-16).

## 7. Deployment settings (`FOCUS_*` environment)

Settings are immutable, allowlisted and parsed once by `focus/config.py`. Any other `FOCUS_*` name is ignored and reported by
`preflight` (`settings.ignored`). Secrets are wrapped (never rendered, logged or returned). Deployment settings never change a
policy hash.

| Setting | Default | Meaning | Secret |
| --- | --- | --- | --- |
| `FOCUS_MODE` | fixture | fixture \| live. Fixture never falls back from live. | no |
| `FOCUS_ROLE` | web | The process role: web \| source \| app \| stager \| signer \| evaluator \| retention \| gridiron \| dispatcher \| installer. Preflight checks the credentials present match the role (e.g. signing material only for signer). | no |
| `FOCUS_APP_ROOT` | package parent | Application root directory. | no |
| `FOCUS_BIND / FOCUS_PORT` | 127.0.0.1 / 5055 (Tanzu: 0.0.0.0 / $PORT) | Serve address. | no |
| `FOCUS_SQL_DRIVER` | pyodbc | pyodbc (ODBC Driver 18, recommended: fast_executemany, integrated auth) \| pymssql (2.3+, proven against SQL-D-22D10090). | no |
| `FOCUS_SQL_HOST / FOCUS_SQL_DATABASE` | none / SHARED | SQL Server host and database (no production host is hard-coded). | no |
| `FOCUS_SQL_AUTH` | sql | sql \| integrated \| entra (Kerberos/AD or Entra ID where the platform supports it). | no |
| `FOCUS_SQL_USER / FOCUS_SQL_PASSWORD` | none | One login per role (§5 of the schema guide). Password is a secret. | password: yes |
| `FOCUS_SQL_ENCRYPT / FOCUS_SQL_TRUST_SERVER_CERTIFICATE` | true / false | TLS to SQL Server; trusting a self-signed certificate is allowed only for disposable test servers. | no |
| `FOCUS_SQL_READ_TIMEOUT_SECONDS / FOCUS_SQL_LOGIN_TIMEOUT_SECONDS` | 60 / 15 | Bounded timeouts (1..3600 / 1..600). | no |
| `FOCUS_SQL_PLACEMENT` | schemas | schemas \| webapp_prefix (docs/sql/00_SCHEMA_GUIDE.md §2). | no |
| `FOCUS_SOURCE_TIMEZONE_MAP_JSON` | {} (fixture) / {"*": "UTC"} (live) | Dataset -> IANA zone for naive source datetimes; missing -> SOURCE_TIMEZONE_POLICY_MISSING. | no |
| `FOCUS_POLICY_ID / FOCUS_GRADING_POLICY_ID / FOCUS_GRIDIRON_POLICY_ID` | rebuild-v1 / grading-demo-v1 / gridiron-v1 | Active bundles. | no |
| `FOCUS_SCENARIO_ID / FOCUS_RUNTIME_DIR` | manufacturing_demo / <app_root>/fixtures/runtime | Fixture runtime. | no |
| `FOCUS_SCOPE_KEY / FOCUS_SITE / FOCUS_PROGRAM` | SITE=DEMO;PROGRAM=787 / DEMO / 787 | Business scope, site label in shift ids, program. | no |
| `FOCUS_WORKER_BUDGET_SECONDS` | policy optimizer.budget_seconds_by_purpose[purpose] (fallback optimizer.budget_seconds) | Default budget of a command-started compute run; must be <= api.command_budget_max_seconds. | no |
| `FOCUS_SOLVER_ENABLED` | false | Deployment switch for the optional CP-SAT stage. | no |
| `FOCUS_NATIVE_CORE` | false | Use the optional native kernel when its wheel is installed and its protocol matches; otherwise the Python reference runs and the receipt says why. | no |
| `FOCUS_LLM_PROVIDER / FOCUS_BCAI_ENDPOINT / FOCUS_BCAI_CREDENTIAL_REF` | none / none / none | Explanation provider (mock/recorded fixture-only); BCAI needs an approved https endpoint and a credential reference. | credential ref: yes |
| `FOCUS_SESSION_SECRET` | ephemeral in fixture | >= 32 random bytes; live preflight fails when ephemeral. | yes |
| `FOCUS_SIGN_KEY_ID / FOCUS_SIGN_KEY_REF` | none | Signer role only (env:NAME or vcap:service/field); >= 32 bytes; TEST- ids refused live. | key ref: yes |
| `FOCUS_GRIDIRON_IDENTITY_KEY_REF` | none | Gridiron worker only (env:NAME or vcap:service/field): the HMAC key behind `gridiron.identity.token` person tokens; >= 32 bytes; never in a web process; rotating it re-tokenizes, never exposes a person id (12_GRIDIRON §3.2). | key ref: yes |
| `FOCUS_IDENTITY_PROVIDER` | fixture locally; posit_connect on Connect; trusted_header on Tanzu | fixture \| posit_connect \| trusted_header \| none. posit_connect is accepted only when platform detection says Posit Connect (C13 resolved). | no |
| `FOCUS_TRUSTED_USER_HEADER / FOCUS_TRUSTED_GROUPS_HEADER` | X-Forwarded-User / none | Headers set by the trusted SSO proxy (trusted_header only). | no |
| `FOCUS_GRANTS_JSON` | {subjects:{}, groups:{}, default:[], scopes:{}} | Server-owned grants and team/person scopes. | no |
| `FOCUS_MCP_ENABLED` | false | Expose the read-only MCP endpoint. | no |
| `FOCUS_PROXY_FIX` | 1 on Connect/Tanzu, else 0 | Werkzeug ProxyFix depth. | no |
| `FOCUS_INPROCESS_WORKER` | true only in fixture | Run a worker thread inside the web process — fixture only, and only for kinds that read no snapshot (C12 resolved). | no |
| `FOCUS_SQL_SERVICE_NAME / FOCUS_SECRETS_SERVICE_NAME` | focus-sql / focus-secrets | Tanzu user-provided services. | no |
| `FOCUS_MAX_CONTENT_LENGTH` | 1048576 | Request body limit (413 PAYLOAD_TOO_LARGE). | no |
| `FOCUS_SECURE_COOKIES` | true unless local | Session cookie Secure flag. | no |
| `FOCUS_LOG_LEVEL / FOCUS_LOG_FORMAT` | INFO / json | Structured logs (no personal data, no secrets). | no |
| `FOCUS_SIM_DB` | <app_root>/runtime/sim/fleet.db | Simulation database for the simulation dashboard (now allowlisted; C14 resolved). | no |
| `FOCUS_PIPELINE_KEY / FOCUS_PIPELINE_PART` | ci-<pipeline id> / plan | Pipeline idempotency key; part plan \| evaluate. | no |
| `FOCUS_STAGE_COMMAND / FOCUS_STAGE_RECEIPT` | none / ci-receipts/stage.json | Company staging loader command and its receipt path (source role, live). | no |
| `FOCUS_LIVE_VERIFY` | merged | merged (suites run on merge; live runs use protected refs only) \| full (suites in every live run). | no |
| `FOCUS_AUTO_ACCEPT` | false | Must be true AND publication.auto_accept != OFF for automatic acceptance (DEC-11); signer environment only. | no |

Removed from the first build: `FOCUS_DISPLAY_CACHE_MB` and `FOCUS_TWIN_FULL_LOAD` (the web reads indexed read models and precomputed
twin cells, R-05); `FOCUS_AUTO_SIGN` (replaced by `FOCUS_AUTO_ACCEPT` + `publication.auto_accept`).

## 8. Crosswalk — the first build's 164 keys

Every key of the first build's `rebuild-v1.json` (121), `shift_fixture.json` (15) and `grading-demo-v1.json` (28), and what the
rebuild does with it.

| First-build key | File | Value | Authority | Rebuild disposition |
| --- | --- | --- | --- | --- |
| `scope.all_wip` | rebuild-v1.json | `true` | `user_requirement` | Kept |
| `scope.fixed_line_cap` | rebuild-v1.json | `null` | `user_requirement` | Kept |
| `scope.status_classes` | rebuild-v1.json | `{"COMPLETE": "TERMINAL_COMPLETE", "AVAILABLE": "OPEN", "PLANNED": "OPEN", "IDLE": "OPEN", "IN WORK": "IN_PROGRESS", "…` | `open_decision` | Kept |
| `scope.default_basis` | rebuild-v1.json | `"ALL_WIP"` | `user_requirement` | Kept |
| `commitment.enabled` | rebuild-v1.json | `true` | `user_requirement` | Kept |
| `commitment.horizon_calendar_days` | rebuild-v1.json | `3` | `user_requirement` | Kept |
| `commitment.attempts` | rebuild-v1.json | `["EXACT_INCUMBENT", "SAME_SLOT_ALTERNATE_CREW"]` | `user_requirement` | Kept |
| `commitment.after_attempts` | rebuild-v1.json | `"MINIMAL_AUDITED_MOVE_OR_DEFER"` | `manual_specified` | Kept |
| `forecast.hysteresis_days` | rebuild-v1.json | `2` | `user_requirement` | Kept |
| `forecast.bad_news_days` | rebuild-v1.json | `7` | `user_requirement` | Kept |
| `forecast.confirmation_runs` | rebuild-v1.json | `2` | `manual_specified` | Kept |
| `forecast.tolerance_days` | rebuild-v1.json | `1` | `manual_specified` | Kept |
| `forecast.delivery_commitment_purpose` | rebuild-v1.json | `"FORECAST"` | `open_decision` | Kept |
| `goals.obligation_days` | rebuild-v1.json | `1` | `manual_specified` | Kept |
| `dispatch.max_source_age_hours` | rebuild-v1.json | `24` | `fixture_default` | Kept |
| `admission.max_source_age_hours` | rebuild-v1.json | `{"master_task_list": 36, "pnet_dag": 36, "flow_budget": 36, "buyoff_plan": 36, "inspection_counts": 36, "etracs_activ…` | `fixture_default` | Kept; 15 landing-feed datasets added from 09 §2.4 (18 h to 168 h, `fixture_default` placeholders until producer cadences are agreed); the 18 first-build limits unchanged. |
| `crew.rare_holders_max` | rebuild-v1.json | `2` | `fixture_default` | Kept |
| `admission.max_capture_skew_minutes` | rebuild-v1.json | `30` | `fixture_default` | Kept |
| `activation.fraction_numerator` | rebuild-v1.json | `85` | `user_requirement` | Kept |
| `activation.fraction_denominator` | rebuild-v1.json | `100` | `user_requirement` | Kept |
| `activation.minimum_one_exception` | rebuild-v1.json | `false` | `manual_specified` | Kept |
| `activation.counted_duty_kinds` | rebuild-v1.json | `["WORK", "TRAVEL", "TOOL", "WAIT", "OTHER"]` | `fixture_default` | Kept |
| `travel.same_aircraft_minutes` | rebuild-v1.json | `0` | `fixture_default` | Kept |
| `travel.changed_aircraft_minutes` | rebuild-v1.json | `15` | `fixture_default` | Kept |
| `travel.allow_during_protected_windows` | rebuild-v1.json | `false` | `manual_specified` | Kept |
| `travel.unknown_origin_minutes` | rebuild-v1.json | `15` | `fixture_default` | Kept |
| `travel.shift_start_origin` | rebuild-v1.json | `"MUSTER_AT_FIRST_ASSIGNMENT"` | `fixture_default` | Kept; authority now `open_decision` (OD-11). |
| `tools.reservation_policy` | rebuild-v1.json | `"NONE_UNLESS_SOURCED"` | `fixture_default` | Kept |
| `qa.total_ip_minutes` | rebuild-v1.json | `45` | `user_requirement` | Kept |
| `qa.final_minutes` | rebuild-v1.json | `45` | `user_requirement` | Kept |
| `qa.ip_allocation` | rebuild-v1.json | `"SOURCED_HOLD_ALLOCATIONS"` | `manual_specified` | Kept |
| `qa.unknown_hold_location` | rebuild-v1.json | `"BLOCK"` | `manual_specified` | Kept |
| `qa.crew_during_ip` | rebuild-v1.json | `"RELEASE"` | `fixture_default` | Kept |
| `qa.standard_includes_inspection_minutes` | rebuild-v1.json | `false` | `fixture_default` | Kept |
| `qa.inspector_team` | rebuild-v1.json | `"QA"` | `fixture_default` | Kept |
| `qa.inspector_cert_groups` | rebuild-v1.json | `[["QA"]]` | `fixture_default` | Kept |
| `qa.other_buyoff_minutes` | rebuild-v1.json | `20` | `fixture_default` | Kept |
| `duration.default_statistic` | rebuild-v1.json | `"P75"` | `user_requirement` | Kept |
| `duration.available_statistics` | rebuild-v1.json | `["P50", "P55", "MEAN", "P75", "P90"]` | `user_requirement` | Kept |
| `duration.minimum_fixture_sample` | rebuild-v1.json | `30` | `manual_specified` | Kept |
| `duration.confidence_level` | rebuild-v1.json | `"0.90"` | `fixture_default` | Kept |
| `duration.stale_after_days` | rebuild-v1.json | `365` | `fixture_default` | Kept |
| `duration.rework_classes` | rebuild-v1.json | `["NC", "PU", "CI"]` | `user_requirement` | Kept |
| `duration.group_fallback` | rebuild-v1.json | `["CLASS_TEAM", "CLASS"]` | `fixture_default` | Kept |
| `duration.total_mechanics_semantics` | rebuild-v1.json | `"SIMULTANEOUS"` | `owner_decision` | Kept |
| `duration.standard_effort_basis` | rebuild-v1.json | `"ELAPSED_TIMES_CREW"` | `fixture_default` | Kept |
| `duration.max_segment_minutes` | rebuild-v1.json | `240` | `fixture_default` | Kept |
| `duration.tick` | rebuild-v1.json | `"CEIL_MINUTE"` | `manual_specified` | Kept |
| `calendar.generation_selector` | rebuild-v1.json | `"SINGLE_ACTIVE_LOAD"` | `fixture_default` | Kept |
| `calendar.working_statuses` | rebuild-v1.json | `["WORKING"]` | `manual_specified` | Kept |
| `calendar.nonworking_statuses` | rebuild-v1.json | `["WEEKEND", "NONWORKING"]` | `manual_specified` | Kept |
| `cs.generation_selector` | rebuild-v1.json | `"SINGLE_ACTIVE_LOAD"` | `fixture_default` | Kept |
| `cs.date_mode` | rebuild-v1.json | `"RESOLVED"` | `open_decision` | Kept |
| `cs.offset_day_basis` | rebuild-v1.json | `null` | `open_decision` | Kept |
| `cs.date_instant` | rebuild-v1.json | `"LOCAL_MIDNIGHT"` | `fixture_default` | Kept |
| `cs.required_for_scheduling` | rebuild-v1.json | `true` | `manual_specified` | Kept |
| `cs.hard_latest` | rebuild-v1.json | `"NONE"` | `manual_specified` | Kept |
| `due.basis` | rebuild-v1.json | `"CS_PLANNING_PROXY"` | `owner_decision` | Kept |
| `due.proxy_station` | rebuild-v1.json | `"744"` | `owner_decision` | Kept |
| `due.proxy_date_basis` | rebuild-v1.json | `"BASELINE_PROXY"` | `owner_decision` | Replaced by `due.grace_days` = 2 (the first build reused the recognition key `gate.proxy_grace_days` for the due date). |
| `due.instant` | rebuild-v1.json | `"END_OF_LOCAL_DATE"` | `owner_decision` | Kept |
| `gate.weight` | rebuild-v1.json | `35` | `user_requirement` | Moved to `grading-demo-v1` (recognition, not scheduling). |
| `gate.cap_days` | rebuild-v1.json | `5` | `user_requirement` | Moved to `grading-demo-v1`. |
| `gate.proxy_grace_days` | rebuild-v1.json | `2` | `user_requirement` | Moved to `grading-demo-v1`; recognition only. |
| `gate.date_basis` | rebuild-v1.json | `"ACTUAL_CS_GATE"` | `fixture_default` | Moved to `grading-demo-v1`. |
| `rework.started_root_hold` | rebuild-v1.json | `"CONTINUATION"` | `fixture_default` | Kept |
| `parts.date_only_floor` | rebuild-v1.json | `"END_OF_LOCAL_DATE"` | `manual_specified` | Kept |
| `parts.timestamp_floor` | rebuild-v1.json | `"CEIL_MINUTE"` | `manual_specified` | Kept |
| `parts.executable_requires_confirmed_receipt` | rebuild-v1.json | `true` | `manual_specified` | Kept |
| `parts.unresolved_used_on` | rebuild-v1.json | `"LINE_CONDITIONAL_BLOCK_EXECUTABLE"` | `fixture_default` | Kept |
| `edges.relationship_map` | rebuild-v1.json | `{"FINISH <= START": "FS", "START <= START": "SS", "FINISH <= FINISH": "FF", "START <= FINISH": "SF", "CONCURRENT": "C…` | `manual_specified` | Kept |
| `edges.hard_flag_map` | rebuild-v1.json | `{"Y": "HARD", "N": "ADVISORY"}` | `manual_specified` | Kept |
| `edges.advisory_mandatory` | rebuild-v1.json | `false` | `manual_specified` | Kept |
| `edges.concurrent_mode` | rebuild-v1.json | `"REQUIRED_OVERLAP"` | `open_decision` | Kept |
| `edges.nonconcurrent_mode` | rebuild-v1.json | `"NO_OVERLAP"` | `open_decision` | Kept |
| `rework.started_root_mode` | rebuild-v1.json | `"HOLD_CONTINUATION"` | `fixture_default` | Merged into `rework.started_root_hold` (two keys expressed one rule). |
| `rework.classification_source` | rebuild-v1.json | `"SUPPLEMENTAL_CLASSIFICATION"` | `open_decision` | Kept |
| `qualifications.accepted_date_forms` | rebuild-v1.json | `["YYYY/MM/DD", "YYYY-MM-DD", "YYYYMMDD"]` | `manual_specified` | Kept |
| `qualifications.inclusive_expiry` | rebuild-v1.json | `true` | `manual_specified` | Kept |
| `qualifications.perpetual_sentinel` | rebuild-v1.json | `"9999/12/31"` | `fixture_default` | Kept |
| `qualifications.active_statuses` | rebuild-v1.json | `["ACTIVE", "CURRENT", "VALID"]` | `fixture_default` | Kept |
| `qualifications.inactive_statuses` | rebuild-v1.json | `["EXPIRED", "REVOKED", "SUSPENDED", "INACTIVE"]` | `fixture_default` | Kept |
| `qualifications.full_bundle_every_member` | rebuild-v1.json | `true` | `manual_specified` | Kept |
| `qualifications.group_by_critical_process` | rebuild-v1.json | `false` | `fixture_default` | Kept |
| `workforce.assignment_overrides_inference` | rebuild-v1.json | `true` | `manual_specified` | Kept |
| `workforce.inference_window_days` | rebuild-v1.json | `30` | `manual_specified` | Kept |
| `workforce.inference_stale_after_days` | rebuild-v1.json | `7` | `fixture_default` | Kept |
| `workforce.inference_tie_break` | rebuild-v1.json | `"TEAM_NAME_ASCENDING"` | `manual_specified` | Kept |
| `workforce.executable_availability_bases` | rebuild-v1.json | `["ATTENDANCE_CONFIRMED", "SCHEDULED_ROSTER"]` | `fixture_default` | Kept |
| `workforce.forecast_availability_bases` | rebuild-v1.json | `["ATTENDANCE_CONFIRMED", "SCHEDULED_ROSTER", "INFERRED_NOMINAL", "SYNTHETIC"]` | `fixture_default` | Kept |
| `support.virtual_teams` | rebuild-v1.json | `["MHE", "PSC", "TST"]` | `user_requirement` | Kept |
| `support.virtual_people_per_team_shift` | rebuild-v1.json | `10` | `user_requirement` | Kept |
| `support.virtual_cert_union` | rebuild-v1.json | `true` | `user_requirement` | Kept |
| `economics.selector_precedence` | rebuild-v1.json | `["AIRCRAFT_OVERRIDE", "CONTRACT", "CUSTOMER_MODEL"]` | `manual_specified` | Kept |
| `economics.penalty_curve` | rebuild-v1.json | `"LINEAR_DAILY"` | `fixture_default` | Kept; authority now `owner_decision` (D-31). |
| `economics.cap_policy` | rebuild-v1.json | `"EXPLICIT_ONLY"` | `manual_specified` | Kept; authority now `owner_decision` (D-31: no cap). |
| `economics.monetary_tolerance_cents` | rebuild-v1.json | `0` | `manual_specified` | Kept |
| `economics.supported_currencies` | rebuild-v1.json | `["USD"]` | `fixture_default` | Kept |
| `economics.weight_horizon_days` | rebuild-v1.json | `1` | `manual_specified` | Kept |
| `objective.order` | rebuild-v1.json | `["FEASIBILITY", "COMMITMENT_DEFENSE", "CONTROLLABLE_COST", "NVA_MINUTES", "OT_AND_CHURN", "SCARCITY_AFFINITY_GATE"]` | `manual_specified` | Kept |
| `optimizer.budget_seconds` | rebuild-v1.json | `30` | `manual_specified` | Kept as the fallback; authority now `fixture_default` (X-07); per-purpose values in the new `optimizer.budget_seconds_by_purpose` (DEC-34, C66). |
| `optimizer.seed` | rebuild-v1.json | `2601027` | `manual_specified` | Kept |
| `optimizer.max_neighborhood_moves` | rebuild-v1.json | `400` | `fixture_default` | Kept |
| `optimizer.horizon` | rebuild-v1.json | `"CALENDAR_BOUNDS"` | `manual_specified` | Kept |
| `solver.enabled` | rebuild-v1.json | `false` | `user_requirement` | Kept |
| `solver.budget_seconds` | rebuild-v1.json | `20` | `fixture_default` | Kept |
| `solver.max_probes` | rebuild-v1.json | `2` | `fixture_default` | Kept |
| `solver.max_memory_mb` | rebuild-v1.json | `2048` | `fixture_default` | Kept |
| `solver.num_workers` | rebuild-v1.json | `1` | `fixture_default` | Kept |
| `planning.default_mode` | rebuild-v1.json | `"auto"` | `fixture_default` | Kept; authority now `owner_decision` (D-22). |
| `planning.full_solve_shifts` | rebuild-v1.json | `[1]` | `fixture_default` | Kept |
| `planning.cutoff_lead_minutes` | rebuild-v1.json | `60` | `fixture_default` | Kept |
| `pipeline.pre_shift_budget_minutes` | rebuild-v1.json | `20` | `owner_decision` | Kept |
| `planning.repair_max_incumbent_age_hours` | rebuild-v1.json | `12` | `fixture_default` | Kept |
| `planning.drift_check` | rebuild-v1.json | `true` | `fixture_default` | Kept |
| `llm.provider` | rebuild-v1.json | `"none"` | `user_requirement` | Kept |
| `explanations.timeout_seconds` | rebuild-v1.json | `10` | `fixture_default` | Kept |
| `explanations.max_retries` | rebuild-v1.json | `1` | `fixture_default` | Kept |
| `explanations.max_candidates` | rebuild-v1.json | `20` | `fixture_default` | Kept |
| `api.page_default` | rebuild-v1.json | `100` | `manual_specified` | Kept |
| `api.page_max` | rebuild-v1.json | `500` | `manual_specified` | Kept |
| `shift.timezone` | shift_fixture.json | `"America/New_York"` | `user_requirement` | Kept |
| `shift.date_label` | shift_fixture.json | `"start_date"` | `user_requirement` | Kept |
| `shift.numbers` | shift_fixture.json | `[1, 2, 3]` | `user_requirement` | Kept |
| `shift.start_local` | shift_fixture.json | `{"1": "06:00", "2": "14:30", "3": "23:00"}` | `user_requirement` | Kept |
| `shift.wall_minutes` | shift_fixture.json | `{"1": 510, "2": 510, "3": 420}` | `manual_specified` | Kept |
| `shift.regular_minutes` | shift_fixture.json | `{"1": 430, "2": 430, "3": 340}` | `user_requirement` | Kept |
| `shift.maximum_ot_minutes` | shift_fixture.json | `60` | `user_requirement` | Kept |
| `shift.no_start_buffer_minutes` | shift_fixture.json | `30` | `user_requirement` | Kept |
| `shift.s3_nonworking_requires_next_working` | shift_fixture.json | `true` | `user_requirement` | Kept |
| `shift.protected_windows` | shift_fixture.json | `{"1": [{"kind": "PRE", "offset": 0, "minutes": 15}, {"kind": "BREAK", "offset": 180, "minutes": 20}, {"kind": "LUNCH"…` | `fixture_default` | Kept |
| `shift.ot_window` | shift_fixture.json | `{"anchor": "WALL_END", "minutes": 60}` | `fixture_default` | Kept |
| `shift.dst_regular_cap` | shift_fixture.json | `"MIN_NOMINAL_AND_OPEN_PHYSICAL"` | `fixture_default` | Kept |
| `shift.nonexistent_local_time` | shift_fixture.json | `"SHIFT_FORWARD"` | `fixture_default` | Kept |
| `shift.ambiguous_local_time` | shift_fixture.json | `"FIRST_OCCURRENCE"` | `fixture_default` | Kept |
| `shift.continuation_across_shifts` | shift_fixture.json | `"SEGMENTED_PHASES"` | `fixture_default` | Kept |
| `score.policy_status` | grading-demo-v1.json | `"DEMONSTRATION"` | `demo_default` | Kept |
| `score.attainment_weight` | grading-demo-v1.json | `"0.80"` | `owner_decision` | Kept |
| `score.adherence_weight` | grading-demo-v1.json | `"0.20"` | `owner_decision` | Kept |
| `score.oos_rate` | grading-demo-v1.json | `"0.10"` | `demo_default` | Kept |
| `score.bands` | grading-demo-v1.json | `[["A", 90], ["B", 80], ["C", 70], ["D", 60]]` | `demo_default` | Kept |
| `score.round_decimals` | grading-demo-v1.json | `1` | `demo_default` | Kept |
| `score.policy_approval_ref` | grading-demo-v1.json | `null` | `open_decision` | Kept |
| `score.personal_grades_enabled` | grading-demo-v1.json | `false` | `manual_specified` | Kept |
| `disruption.causes` | grading-demo-v1.json | `["LATE_PART", "CROSS_TEAM_PREDECESSOR", "SAME_TEAM_PREDECESSOR", "CAPACITY_SHORTAGE", "SKILL_SHORTAGE", "DURATION_OVE…` | `user_requirement` | Kept |
| `disruption.nominally_excusable` | grading-demo-v1.json | `["LATE_PART", "CROSS_TEAM_PREDECESSOR", "CAPACITY_SHORTAGE", "SKILL_SHORTAGE", "REWORK_INJECTION"]` | `user_requirement` | Kept |
| `disruption.notes_required` | grading-demo-v1.json | `["SAME_TEAM_PREDECESSOR", "DURATION_OVERRUN"]` | `manual_specified` | Kept |
| `disruption.separate_review` | grading-demo-v1.json | `["PLAN_CHURN"]` | `manual_specified` | Kept |
| `lifecycle.cancel_after_verified_completion` | grading-demo-v1.json | `"PRIOR_VERIFIED_COMPLETION_EARNS"` | `fixture_default` | Kept |
| `lifecycle.reopen_after_completion` | grading-demo-v1.json | `"REOPEN_REVOKES_UNTIL_REVERIFIED"` | `fixture_default` | Kept |
| `observations.planned_credit_window` | grading-demo-v1.json | `"SHIFT_WALL_PLUS_AUTHORIZED_OT"` | `fixture_default` | Kept in grading bundle; authority now `owner_decision` (D-26). |
| `observations.max_feed_age_hours` | grading-demo-v1.json | `24` | `fixture_default` | Kept |
| `disruption.notes_min_chars` | grading-demo-v1.json | `10` | `demo_default` | Kept |
| `disruption.reviewer_roles` | grading-demo-v1.json | `["excusal_decider"]` | `manual_specified` | Kept |
| `disruption.self_review_allowed` | grading-demo-v1.json | `false` | `fixture_default` | Kept; authority now `manual_specified` (a rule, not a demo choice). |
| `disruption.overrun_auto_excuse` | grading-demo-v1.json | `"NEVER"` | `user_requirement` | Kept |
| `xp.inflation_alert_awards_per_team_week` | grading-demo-v1.json | `40` | `demo_default` | Kept |
| `recognition.base_divisor` | grading-demo-v1.json | `5` | `demo_default` | Kept |
| `xp.level_size` | grading-demo-v1.json | `1000` | `demo_default` | Kept |
| `badges.steady_shift_run` | grading-demo-v1.json | `3` | `demo_default` | Kept |
| `badges.steady_shift_min_score` | grading-demo-v1.json | `"90"` | `demo_default` | Kept |
| `badges.firebreak_min_unlocked` | grading-demo-v1.json | `3` | `demo_default` | Kept |
| `badges.skill_steward_max_holders` | grading-demo-v1.json | `2` | `demo_default` | Kept |
| `recognition.monthly_tiebreak` | grading-demo-v1.json | `"TEAM_ID_ASCENDING"` | `demo_default` | Kept |

**New in the rebuild (126 keys):** `admission.live_requires_stage_receipt`, `crew.search_bound_combinations`, `qa.hold_location_source`, `duration.elapsed_episode_source`, `calendar.coverage_check`, `calendar.extend_horizon`, `due.grace_days`, `qualifications.no_cert_census_source`, `workforce.assignment_attendance_feeds`, `economics.rate_source`, `economics.rate_column`, `economics.rate_authority_label`, `economics.cod_step_minutes`, `economics.cod_decay_table`, `economics.contract_terms_source`, `optimizer.budget_seconds_by_purpose`, `optimizer.max_repairs`, `optimizer.first_pass_budget_share`, `pipeline.window_start`, `pipeline.window_end`, `pipeline.cut_lead_before_shift_minutes`, `pipeline.executable_first`, `pipeline.forecast_after`, `pipeline.step_budget_seconds`, `pipeline.late_risk_alert_minutes_before_shift`, `pipeline.step_max_attempts`, `pipeline.lease_seconds`, `pipeline.evaluate_after_credit_deadline_minutes`, `publication.auto_accept`, `publication.signature_domain`, `publication.read_model_domain`, `publication.fixture_key_prefix`, `retention.plan_read_model_keep_days`, `retention.plan_read_model_grace_minutes`, `retention.snapshot_projection_keep_days`, `retention.unreferenced_source_rows_keep_days`, `retention.candidate_keep_days`, `retention.worker_run_keep_days`, `retention.outbox_keep_days_after_delivery`, `retention.analytics_keep_days`, `retention.minimum_keep_days`, `explanations.bcai_approval`, `api.cache_entries`, `api.command_budget_max_seconds`, `shift.ot_authorization_source`, `score.rounding`, `score.shift_cap`, `score.approved_addition_raises_expected`, `disruption.reviewer_identity_mapping`, `observations.plan_of_record_rule`, `observations.early_credit`, `observations.done_before_shift`, `observations.feeds`, `observations.producers`, `offplan.credit_rule`, `performance.evidence_retention_days`, `performance.rollup_periods`, `performance.rollup_max_custom_days`, `performance.team_target_score`, `criticality.weights_scores`, `score.right_work_proposal`, `score.sp_part_b_adopted`, `xp.offplan_earns`, `gridiron.enabled`, `gridiron.player_cards.enabled`, `gridiron.player_cards.fixture_synthetic_enabled`, `gridiron.player_cards.opt_in_required`, `gridiron.player_cards.visibility`, `gridiron.individual_leaderboard.enabled`, `gridiron.week_basis`, `gridiron.week_close`, `gridiron.neutral_week_rule`, `gridiron.unknown_feed_rule`, `gridiron.reconciliation`, `gridiron.seed_derivation`, `gridiron.forbidden_terms`, `gridiron.labor_efficiency_measures`, `gridiron.criticality_weighting`, `gridiron.contrast_min_text`, `gridiron.contrast_min_graphics`, `gridiron.ratings.algorithm_version`, `gridiron.ratings.initial`, `gridiron.ratings.weekly_cap`, `gridiron.ratings.prior_weight`, `gridiron.ratings.rounding`, `gridiron.attributes.weights.overall`, `gridiron.units.offense`, `gridiron.units.defense`, `gridiron.attributes.unavailable`, `gridiron.player.attributes`, `gridiron.player.weights.overall`, `gridiron.player.prior_weight`, `gridiron.player.min_shifts`, `gridiron.player.min_minutes`, `gridiron.positions.fit_weights`, `gridiron.lineup.formation`, `gridiron.lineup.allow_two_way`, `gridiron.lineup.min_ready_players`, `gridiron.identity.token`, `gridiron.privacy.alias_source`, `gridiron.season.regular_weeks`, `gridiron.season.playoff_franchises`, `gridiron.season.rating_carryover`, `gridiron.week.evidence_lag_hours`, `gridiron.revision.lookback_days`, `gridiron.worker.lease_seconds`, `gridiron.worker.max_attempts`, `gridiron.sim.engine_version`, `gridiron.sim.prng`, `gridiron.sim.max_plays`, `gridiron.sim.overtime_rounds`, `gridiron.sim.regular_season_ties`, `gridiron.sim.adv_clamp_tenths`, `gridiron.sim.probabilities`, `gridiron.sim.run_yards`, `gridiron.sim.ranges`, `gridiron.sim.decisions`, `gridiron.sim.spots`, `gridiron.sim.two_point_margins`, `gridiron.sim.attribution_tickets`, `gridiron.awards.mvp_points_weights`, `gridiron.retention.player_evidence_days`, `gridiron.retention.replay_days`, `xp.zero_value_events`, `crew.match_max_nodes`, `qualifications.projection_horizon_days`.

## 9. Tests that keep this page true (stage 01)

- `tests/unit/test_policy_registry.py::test_registry_page_matches_bundles` — every key/value/unit/authority/ref in the bundle tables of §3, §4 and §4a equals the JSON (values are printed in full there; §5 and the §8 crosswalk abbreviate long values and are not compared).
- `::test_every_key_has_one_consumer_module_that_reads_it` — a static scan finds each key read in its named module and nowhere else for rules.
- `::test_open_decisions_raise_named_live_gaps` — a live-mode admission of the fixture raises one POLICY gap per open decision.
- `::test_grading_change_keeps_planning_hash` — editing a grading or Gridiron value leaves `rebuild-v1`'s semantic hash unchanged (A144).
- `::test_ref_edit_changes_content_hash_not_semantic_hash`.
- `::test_no_float_ratios_and_no_unknown_authorities`.
