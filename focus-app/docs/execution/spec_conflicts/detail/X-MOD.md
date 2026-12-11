# X-MOD — application modules and files across stages

Checked: read completely. Findings recorded: 25 (confirmed 22, confirmed in part 2, refuted 1, not yet second-read 0).

**What was read:** Census script tools/census/X-MOD.py (env SC_SPEC, re-runnable) over prompts, prompts/README, docs/reference, 00_SCHEMA_GUIDE, AGENTS/README/CLAUDE, schema, sql/programmability, sql/tests, sql/seed, fixtures/policies, fixtures/economics, tools, .github: 1884 path/module occurrences, 494 distinct identities, 268 created by some stage; candidates 133 in 116 groups (MULTI_CREATOR 37, ARCH_STAGE 14, NOT_CREATED 23, NOT_IN_ARCH 19, ARCH_NOT_CREATED 12, NEAR_DUP 10, ATTRIB_STAGE 2, FUNC_MODULE 16). All groups read. Extra manual checks: header Produces vs Deliverables per prompt; architecture module map §3 vs every prompt's deliverables; stage-20 inputs list and step-handler table vs the creating stages; page 10 worker handler table vs prompt 29. 25 findings recorded; about 83 candidate groups dropped (extensions declared as such, e.g. focus/cli, repositories, orchestration, workers, data/sql, mcp/catalog, web/views; test/evidence files created in Tests/Gate sections; MCP method names tools/call, tools/list; package directories created by prompt 01's skeleton; function-name homonyms in different modules; consistent relative paths such as static/js/*.js and manifest.yml).

**Not covered:** Function-signature consistency beyond module entry points used across stages (only the stage-20 consumer lists and page-10 worker handlers were checked); .github/workflows paths are not in the census root list (checked by hand for ci.yml/live-pipeline.yml).

<a id="x-mod-01"></a>
## X-MOD-01 — focus/engine/max/optimizer/urgency.py is a deliverable of both stage 14 and stage 15, and the architecture map assigns it to stages 15 and 17

*editorial — two parts of the build would not fit together (names, fields, codes, formats)*

- **A** [`prompts/14_ECONOMIC_OBJECTIVE.md:72`](../../../../../prompts/14_ECONOMIC_OBJECTIVE.md#L72): `` | `focus/engine/max/optimizer/urgency.py` | `COD_STEP_MINUTES = 360`, `COD_DECAY` (generated, pinned integer table), `OpenClock`, `cost_of_delay(ctx, registry, seed, weights) -> dict[str, int]`, `long_waits(decode, focus=40)` | ``
- **B** [`prompts/15_WHOLE_FLEET_SCHEDULER.md:95`](../../../../../prompts/15_WHOLE_FLEET_SCHEDULER.md#L95): `` - `urgency.py` — `OpenClock`, `cost_of_delay`, `long_waits` exactly as `05_ECONOMIC_OBJECTIVE.md` §6 ``
  - also (A) [`prompts/14_ECONOMIC_OBJECTIVE.md:6`](../../../../../prompts/14_ECONOMIC_OBJECTIVE.md#L6): `` `focus/engine/max/optimizer/comparator.py`, `focus/engine/max/optimizer/urgency.py`, the S07 economics projection, ``
  - also (B) [`prompts/15_WHOLE_FLEET_SCHEDULER.md:4-5`](../../../../../prompts/15_WHOLE_FLEET_SCHEDULER.md#L4): `` `focus/engine/max/optimizer/{greedy,urgency, ``
  - also (B) [`docs/reference/02_ARCHITECTURE.md:72`](../../../../../docs/reference/02_ARCHITECTURE.md#L72): `` | `focus/engine/max/optimizer/` (`orchestrator`, `greedy`, `urgency`, `repair`, `continuity`, `neighborhoods`, `solver`) | ``
- **What depends on it:** Which stage writes urgency.py and owns tests/unit/test_urgency.py (both gates run it): stage 14 builds it and stage 15 must only import it (as prompt 15 line 109 does for comparator.py), or stage 15 writes it again; an implementer following both writes the module twice or re-opens a finished stage-14 file. Prompt 15 does not say 'from stage 14' for urgency as it does for the comparator.
- **If the wrong side is built:** Stage 15 rewrites or reopens a finished stage-14 module and duplicates its test, risking two divergent cost-of-delay tables.
- **Recommended reading:** reading A (prompts/14_ECONOMIC_OBJECTIVE.md). Same-rank prompts; the topic owner page 05 §13 (line 282) and registry page 03 (lines 163-164, 247-250) tie urgency to the economic objective of stage 14; stage 15 should import it as it does the comparator.
- **Smallest correction:** prompts/15_WHOLE_FLEET_SCHEDULER.md line 4: '{greedy,urgency,' -> '{greedy,'; line 95: '- `urgency.py` — `OpenClock`, `cost_of_delay`, `long_waits` exactly as ...' -> '- `urgency.py` — built in stage 14 (prompt 14 §6.7); imported here, never a second copy (...)'; docs/reference/02_ARCHITECTURE.md line 72 stage column '15, 17' -> '14 (urgency, comparator), 15, 17'.
- **Second reader:** Prompt 14 header (line 6), deliverables (line 72), §6.7 (line 385) and gate (line 572, test_urgency.py) build urgency.py; prompt 15 header (lines 4-5) lists urgency among its produced modules, line 95 restates its contract, line 372/426 list test_urgency.py as its own test. Unlike comparator (line 109), prompt 15 never says 'from stage 14'. Page 05 line 282 lists urgency.py as an economic interface. Not resolved in 04 §9.
- related: P14-15, P15-08

<a id="x-mod-11"></a>
## X-MOD-11 — Prompt 16 says stage 15 provides the comparator, but stage 14 builds comparator.py (prompt 15 imports it from stage 14); the architecture map also puts the comparator under stages 15/17

*editorial — no effect on what is built*

- **A** [`prompts/16_COMMITMENTS.md:3`](../../../../../prompts/16_COMMITMENTS.md#L3): `15 (decoder and comparator)`
- **B** [`prompts/14_ECONOMIC_OBJECTIVE.md:6`](../../../../../prompts/14_ECONOMIC_OBJECTIVE.md#L6): `` `focus/engine/max/optimizer/comparator.py`, `focus/engine/max/optimizer/urgency.py`, the S07 economics projection, ``
  - also (B) [`prompts/15_WHOLE_FLEET_SCHEDULER.md:109`](../../../../../prompts/15_WHOLE_FLEET_SCHEDULER.md#L109): `` `key_levels`, `evaluate_key`, `improved_level` and `better` from stage 14's `comparator.py`; never a second copy), ``
  - also (A) [`docs/reference/02_ARCHITECTURE.md:72`](../../../../../docs/reference/02_ARCHITECTURE.md#L72): `optional CP-SAT probes, comparator | 15, 17 |`
- **What depends on it:** Only the stated dependency; the module and its owner (stage 14) are unambiguous in prompts 14 and 15.
- **If the wrong side is built:** Only the stated dependency is wrong; no different build.
- **Recommended reading:** reading B (prompts/14_ECONOMIC_OBJECTIVE.md). The building prompt 14 and the consumer prompt 15 agree on stage 14.
- **Smallest correction:** prompts/16_COMMITMENTS.md line 3: '14 (economics), 15 (decoder and comparator)' -> '14 (economics, comparator), 15 (decoder)'; docs/reference/02_ARCHITECTURE.md line 72: add `comparator` (stage 14) to the module list.
- **Second reader:** Prompt 16 line 3 says stage 15 provides the comparator; prompt 14 lines 6 and 71 build comparator.py and prompt 15 line 109 imports it from stage 14. Architecture line 72 names 'comparator' as a responsibility of the 15/17 optimizer row without the module.

<a id="x-mod-12"></a>
## X-MOD-12 — The architecture map assigns focus/engine/model.py to stage 13 only, while stage 15 builds EngineContext in it (prompt 13 itself says 'built by stage 15')

*editorial — no effect on what is built; third reading: stands*

- **A** [`docs/reference/02_ARCHITECTURE.md:70`](../../../../../docs/reference/02_ARCHITECTURE.md#L70): `` | `focus/engine/ledger.py`, `travel.py`, `crew_selection.py`, `model.py` | Per-person duty ledger, transfers, capacity, activation cap, crew choice | 13 | ``
- **B** [`prompts/15_WHOLE_FLEET_SCHEDULER.md:51`](../../../../../prompts/15_WHOLE_FLEET_SCHEDULER.md#L51): `` ### 4.1 `focus/engine/model.py` — `EngineContext` ``
  - also (B) [`prompts/13_DUTY_LEDGER_AND_CREW_SELECTION.md:124`](../../../../../prompts/13_DUTY_LEDGER_AND_CREW_SELECTION.md#L124): `` ### 4.4 `EngineContext` helpers (in `focus/engine/model.py`, built by stage 15 from the snapshot) ``
  - also (A) [`prompts/13_DUTY_LEDGER_AND_CREW_SELECTION.md:4-5`](../../../../../prompts/13_DUTY_LEDGER_AND_CREW_SELECTION.md#L4): `the crew/duty parts of`
- **What depends on it:** Which stage owns EngineContext.build; no observable output changes.
- **If the wrong side is built:** None observable; ownership of EngineContext.build is clear from the prompts.
- **Recommended reading:** reading B (prompts/15_WHOLE_FLEET_SCHEDULER.md). Both building prompts agree; the map is a summary.
- **Smallest correction:** docs/reference/02_ARCHITECTURE.md line 70: stage column '13' -> '13, 15 (`model.py` EngineContext)'.
- **Second reader:** Architecture line 70 assigns model.py to stage 13 only; prompt 13 header (lines 4-5) produces only 'the crew/duty parts of' model.py and line 124 says EngineContext is 'built by stage 15'; prompt 15 §4.1 (line 51) builds EngineContext. The map's stage column is stale.
- **Third reader:** 02 l.70 assigns model.py to stage 13 only; prompt 13 l.4-5 produces only 'the crew/duty parts of' model.py and l.124 says EngineContext is 'built by stage 15'; prompt 15 §4.1 (l.51) builds EngineContext there. The page's stage column is incomplete. Recommendation label changed from B to BOTH_COMPATIBLE: the page (higher rank) is not wrong that stage 13 contributes to model.py, it only omits stage 15, so adding 15 aligns both.

<a id="x-mod-13"></a>
## X-MOD-13 — Constraint page names the virtual-pool snapshot builder beside focus/simulation/, but the only snapshot builder is focus/data/snapshot_builder.py

*editorial — no effect on what is built; third reading: stands; a reference points at nothing*

The constraints page names the program file that builds planning snapshots for the virtual support pools in a way that points to the simulation folder. The stage that builds that file puts it in the data folder. Nothing in operation changes. A builder might create a stray, unused file.

- **A** [`docs/reference/06_SCHEDULING_CONSTRAINTS.md:312`](../../../../../docs/reference/06_SCHEDULING_CONSTRAINTS.md#L312): `` - **Authority.** `focus/simulation/pools.py`, `snapshot_builder.py`. ``
- **B** [`prompts/06_SOURCE_RUNS_AND_SNAPSHOTS.md:4`](../../../../../prompts/06_SOURCE_RUNS_AND_SNAPSHOTS.md#L4): `` `focus/data/acquisition.py`, `focus/data/freshness.py`, `focus/data/readiness.py`, `focus/data/snapshot_builder.py`, ``
- **What depends on it:** Read as a sibling of focus/simulation/pools.py the name points to a module no stage builds; nothing changes if read as focus/data/snapshot_builder.py.
- **If the wrong side is built:** An implementer may create an unused focus/simulation/snapshot_builder.py.
- **Recommended reading:** reading B (prompts/06_SOURCE_RUNS_AND_SNAPSHOTS.md). Prompt 06 (the stage that builds the file) and the architecture map place the snapshot builder in focus/data/.
- **Smallest correction:** docs/reference/06_SCHEDULING_CONSTRAINTS.md line 312: '`focus/simulation/pools.py`, `snapshot_builder.py`' -> '`focus/simulation/pools.py`, `focus/data/snapshot_builder.py`'
- **Second reader:** Page 06 line 312 lists `focus/simulation/pools.py`, `snapshot_builder.py` as sibling names; the only snapshot builder is focus/data/snapshot_builder.py (prompt 06 line 4, architecture line 64); no file references focus/simulation/snapshot_builder.py.
- **Third reader:** 06 line 312 lists the bare name `snapshot_builder.py` right after `focus/simulation/pools.py`, so it reads as focus/simulation/snapshot_builder.py. The only snapshot builder is focus/data/snapshot_builder.py, which prompt 06 line 4 builds. No stage creates a simulation snapshot builder. The path is wrong, not just missing.

<a id="x-mod-14"></a>
## X-MOD-14 — Stage 01 must write app.py as 'app = create_app()' calling serve, but create_app and serve are only built in stage 03

*behavior — two parts of the build would not fit together (names, fields, codes, formats); confirmed in part; third reading: stands in part; a gate or test cannot pass as written*

The first build stage is told to create the application's start file so that it builds the web application and can start the server. But the piece that builds the web application, and the server command, only arrive two stages later. The first stage can still pass its checks with a temporary placeholder, but nothing says so, and both stages claim the same file. Only the instructions need to say which stage writes the real file.

- **A** [`prompts/01_PROGRAM_SETUP_AND_POLICY_REGISTRY.md:50`](../../../../../prompts/01_PROGRAM_SETUP_AND_POLICY_REGISTRY.md#L50): `app.py # app = create_app() — import-safe; guarded __main__ calls the serve command`
- **B** [`prompts/03_RUNTIME_HOST_AND_SECURITY.md:55`](../../../../../prompts/03_RUNTIME_HOST_AND_SECURITY.md#L55): `` | `app.py` (repository root of the application) | `from focus.web.app import create_app`; `app = create_app()` (WSGI object); ``
  - also (A) [`prompts/01_PROGRAM_SETUP_AND_POLICY_REGISTRY.md:192`](../../../../../prompts/01_PROGRAM_SETUP_AND_POLICY_REGISTRY.md#L192): `` Run `python -X importtime -c "import focus, app, focus.cli"` in a subprocess with: ``
  - also (B) [`prompts/03_RUNTIME_HOST_AND_SECURITY.md:70`](../../../../../prompts/03_RUNTIME_HOST_AND_SECURITY.md#L70): `` | `focus/cli.py` (extend) | `serve --bind --port`, `preflight --role R [--probe-sql]`, `mcp-stdio [--persona P]`. | ``
- **What depends on it:** Whether stage 01's gate (A02 import check `import focus, app, focus.cli`) can pass: at stage 01 there is no focus.web.app.create_app and no serve command, so app.py either fails to import or stage 01 invents a placeholder create_app that stage 03 must replace; both stages list app.py as their own deliverable.
- **If the wrong side is built:** Stage 01 invents an ad-hoc create_app that stage 03 must replace. Or app.py fails to import at stage 01 and the A02 import gate fails.
- **Recommended reading:** reading B (prompts/03_RUNTIME_HOST_AND_SECURITY.md). Architecture page 02 line 81 (rank 5) assigns focus/web (the app factory) to stage 03, and prompt 03 lines 55, 60 and 70 build app.py, create_app and serve. Prompt 03 is the prompt of the stage that builds the thing.
- **Smallest correction:** prompts/01_PROGRAM_SETUP_AND_POLICY_REGISTRY.md line 50: 'app.py # app = create_app() — import-safe; guarded __main__ calls the serve command' -> 'app.py # placeholder: import-safe minimal WSGI callable; stage 03 replaces it (create_app, serve)'.
- **Second reader:** The CANNOT_PASS claim does not hold strictly: stage 01 already writes groundwork versions of modules stage 03 completes (focus/config.py is in both prompt 01 line 52 and prompt 03 line 56), so stage 01 can write app.py with a placeholder create_app and the guarded __main__ is not executed on import; the import check (prompt 01 line 192) can pass. What stands: prompt 01 line 50 requires 'app = create_app()' without saying where create_app comes from at stage 01 (focus/web/app.py is a stage-03 deliverable, prompt 03 line 60), and both prompts list app.py as their own deliverable.
- **Third reader:** The claim that stage 01 cannot pass does not hold. Stage 01 already writes groundwork versions of modules that stage 03 completes (focus/config.py is in prompt 01 line 52 and in prompt 03 line 56). The guarded __main__ is not executed on import, so stage 01 can write an import-safe app.py with a placeholder factory, and the import check 'import focus, app, focus.cli' (prompt 01 line 192) passes. What stands: prompt 01 line 50 requires 'app = create_app()' and a serve command, but says nowhere where create_app comes from at stage 01 (prompt 01 has no other mention of create_app or serve). create_app is built in focus/web/app.py by stage 03 (prompt 03 line 60; architecture 02 line 81 assigns focus/web to stage 03), and serve too (prompt 03 line 70). Both prompts list app.py as their own deliverable. This agrees with the second reader.

<a id="x-mod-15"></a>
## X-MOD-15 — The architecture module map places deterministic ids, UTC minutes and exact money in focus/domain.py, codec.py and contracts/, but stage 02 builds them as focus/ids.py, timebase.py and money.py; the map also omits about forty modules the prompts create

*editorial — no effect on what is built; third reading: stands in part*

- **A** [`docs/reference/02_ARCHITECTURE.md:58`](../../../../../docs/reference/02_ARCHITECTURE.md#L58): `` | `focus/domain.py`, `focus/codec.py`, `focus/contracts/` | Frozen contracts, deterministic ids, UTC minutes, exact money, canonical JSON, hashing | 02 | ``
- **B** [`prompts/02_CANONICAL_DOMAIN.md:3-4`](../../../../../prompts/02_CANONICAL_DOMAIN.md#L3): `` Produces: `focus/domain.py`, `focus/ids.py`, `focus/timebase.py`, `focus/money.py`, ``
  - also (A) [`prompts/03_RUNTIME_HOST_AND_SECURITY.md:43`](../../../../../prompts/03_RUNTIME_HOST_AND_SECURITY.md#L43): `` From stage 02: `focus/domain.py` (frozen contracts, deterministic ids `PREFIX-<sha256>`, aware UTC), `focus/codec.py` ``
  - also (A) [`docs/reference/02_ARCHITECTURE.md:75`](../../../../../docs/reference/02_ARCHITECTURE.md#L75): `` | `focus/publication/` (`serializer`, `signing`, `service`, `projections`, `dispatch`) | ``
  - also (B) [`prompts/19_PUBLICATION_AND_DISPATCH.md:3`](../../../../../prompts/19_PUBLICATION_AND_DISPATCH.md#L3): `` `focus/publication/{serializer,signing,goals,projections,service,dispatch,repository}.py` ``
- **What depends on it:** Where a later stage looks for the id/time/money authority (D-02 one rule authority per concern); nothing computed changes. Modules created by prompts but absent from the §3 map although their row lists the package's modules: focus/ids, timebase, money, reasons (02); clock, preflight, web/envelope (03); data/sourcetime (05); data/team_inference, data/pools, data/workforce_projection (07); data/eligibility_projection (08); data/work_projection (09-12); optimizer/comparator (14); engine/projections (15); optimizer/planning (17); publication/goals, publication/repository, valuation/priority (19); data/sql_observations (21); performance/diagnostics, web/performance_api (22); gridiron/contracts, identity, policy, roster, serializers, data/sql_gridiron, data/fixture_gridiron (24); web/pagination, read_model_guard, schema, views, data/read_models (26); web/api_gridiron, serializers_gridiron (28); data/production_fixture, data/fullscale_fixture, web/sim_api (30). Recomputed by tools/census/X-MOD.py.
- **If the wrong side is built:** A later stage may look for the id/time/money authority in domain.py; nothing computed changes.
- **Recommended reading:** reading B (prompts/02_CANONICAL_DOMAIN.md). The building prompts define the files; the map row is a summary.
- **Smallest correction:** docs/reference/02_ARCHITECTURE.md line 58: '| `focus/domain.py`, `focus/codec.py`, `focus/contracts/` |' -> '| `focus/domain.py`, `ids.py`, `timebase.py`, `money.py`, `reasons.py`, `focus/codec.py`, `focus/contracts/` |'; add the other modules the prompts create to their rows (e.g. line 75 `goals`; line 72 `comparator` (14), `planning` (17)).
- **Second reader:** Architecture line 58 attributes ids, UTC minutes and money to domain.py/codec.py/contracts/, while prompt 02 lines 3-4 build focus/ids.py, timebase.py, money.py, reasons.py; line 75 omits publication/goals and repository that prompt 19 line 3 produces. The map's module lists are stale summaries; packages are all present.
- **Third reader:** What stands: 02 l.58 attributes deterministic ids, UTC minutes and exact money to domain.py, codec.py and contracts/, while prompt 02 l.3-4 (and its gate l.245) builds them in ids.py, timebase.py, money.py and reasons.py besides domain.py, codec.py and contracts/. What does not stand as a contradiction: the 'about forty further modules' the map does not list is an omission, not a conflict (the map lists packages, all present). Overturn of the recommendation label: the earlier readers chose the prompt over the page, but the authority order puts the page above the prompt; the page names modules that prompt 02 does build and does not forbid others, so both stand once the row lists the four extra modules. The Gridiron import boundary (02 l.91-92, 12 l.67-69) is a separate entry (P02-28).
- reported 2 times (X-MOD-15, P02-35); related: P02-33, P02-34, P03-19

<a id="x-mod-16"></a>
## X-MOD-16 — Prompt 19's header produces focus/publication/repository.py, but its Deliverables never define it and the architecture page puts PublicationRepository in focus/data/repositories.py

*editorial — two parts of the build would not fit together (names, fields, codes, formats); confirmed in part*

- **A** [`prompts/19_PUBLICATION_AND_DISPATCH.md:3`](../../../../../prompts/19_PUBLICATION_AND_DISPATCH.md#L3): `` `focus/publication/{serializer,signing,goals,projections,service,dispatch,repository}.py` ``
- **B** [`docs/reference/02_ARCHITECTURE.md:198-199`](../../../../../docs/reference/02_ARCHITECTURE.md#L198): `` `SnapshotRepository`, `PlanRepository`, `PublicationRepository`, `CommitmentRepository`, `ObservationRepository`, ``
  - also (B) [`docs/reference/02_ARCHITECTURE.md:75`](../../../../../docs/reference/02_ARCHITECTURE.md#L75): `` | `focus/publication/` (`serializer`, `signing`, `service`, `projections`, `dispatch`) | ``
- **What depends on it:** Whether a module focus/publication/repository.py exists (and what other code imports for publication persistence) or the publication repository is the PublicationRepository interface of focus/data/repositories.py implemented by SqlStore/FixtureStore; the prompt-19 Deliverables table (lines 40-50) has no row for repository.py, so its contents are undefined.
- **If the wrong side is built:** An implementer invents an undefined module or splits publication persistence across two places.
- **Recommended reading:** reading B (docs/reference/02_ARCHITECTURE.md). Architecture page (rank 5) fixes the repository protocol in focus/data/repositories.py; prompt 19's own deliverables never define the extra module.
- **Smallest correction:** prompts/19_PUBLICATION_AND_DISPATCH.md line 3: '{serializer,signing,goals,projections,service,dispatch,repository}.py' -> '{serializer,signing,goals,projections,service,dispatch}.py' plus 'the `PublicationRepository` methods of `focus/data/repositories.py`'.
- **Second reader:** Prompt 19 header line 3 produces focus/publication/repository.py, and grep shows no other mention of it in prompt 19 (deliverables, contracts, tests) or anywhere else; that undefined module stands. The claimed contradiction with architecture lines 198-199 is weaker: a publication-local module could coexist with the PublicationRepository interface in focus/data/repositories.py, but its contents are nowhere specified.
- related: P04-03, P19-24, SJ-11

<a id="x-mod-21"></a>
## X-MOD-21 — Stage 20 calls record_delivery_observations(plan) from stage 19; stage 16 builds the operation as DeliveryCommitments.record_accepted_plan

*behavior — two parts of the build would not fit together (names, fields, codes, formats); third reading: stands*

After the forecast plan is accepted, the system records each aircraft's projected delivery date so it can follow how delivery promises move over time. The pipeline stage calls this step by a name and an owner that no other stage builds. The stage that actually builds it uses another name and needs the per-aircraft dates passed in. Left uncorrected, the pipeline would call something that does not exist, or a second recorder would be written beside the real one and could record each aircraft twice.

- **A** [`prompts/20_PRESHIFT_PIPELINE.md:40-41`](../../../../../prompts/20_PRESHIFT_PIPELINE.md#L40): `` `recover(key)`, `record_delivery_observations(plan)` and `dispatch_check(plan, assignment)`. ``
- **B** [`prompts/16_COMMITMENTS.md:70`](../../../../../prompts/16_COMMITMENTS.md#L70): `def record_accepted_plan(self, plan_id, projections: Mapping[line, date | None], *, rejected=False, safety_alerts=None)`
- **What depends on it:** The name, owner stage and arguments of the call sign_accept_forecast makes after finalize (prompt 20 line 192): a stage-19 record_delivery_observations(plan) that no stage defines, or stage 16's record_accepted_plan with the per-aircraft projections.
- **If the wrong side is built:** The forecast sign step calls a non-existent function, or a second delivery-recording path is written beside stage 16's, risking double observations and two retry policies.
- **Recommended reading:** reading B (prompts/16_COMMITMENTS.md). Among prompts, the stage that builds the thing wins: stage 16 builds DeliveryCommitments and names the call in its hand-off. Prompt 19 rule 10 and page 02 step 7 (rank 5) only require the recording on the signer path after finalize, which is consistent with B.
- **Smallest correction:** prompts/20_PRESHIFT_PIPELINE.md line 41: '`record_delivery_observations(plan)`' -> 'stage 16's `DeliveryCommitments.record_accepted_plan(plan_id, projections)`'; line 193: 'also calls `record_delivery_observations(plan_id)` after finalize (51420 → re-read and re-derive, ≤ 3 attempts) and `usp_RecordDeliveryReceipt`' -> 'also calls `DeliveryCommitments.record_accepted_plan(plan_id, projections)` after finalize (it re-reads and re-derives on 51420, ≤ 3 attempts, and writes the `DeliveryReceipt`)'
- **Second reader:** record_delivery_observations exists only in prompt 20 (lines 41, 193). Stage 16 builds DeliveryCommitments.record_accepted_plan(plan_id, projections, *, rejected, safety_alerts) -> DeliveryReceipt (prompts/16 line 70, §6.4 line 200, with the ≤3-attempt retry and the receipt), and its hand-off (line 356) says stage 19 calls record_accepted_plan on the signer path after each accepted FORECAST plan. Prompt 20 attributes the operation to stage 19 under another name and with only the plan argument.
- **Third reader:** Prompt 20 lines 41 and 193 attribute record_delivery_observations(plan) to stage 19. The name exists nowhere else. Stage 16 builds the operation as DeliveryCommitments.record_accepted_plan(plan_id, projections, *, rejected, safety_alerts) -> DeliveryReceipt (prompt 16 line 70, section 6.4 line 200, which already holds the 51420 retry and the receipt). Its hand-off (line 356) says stage 19 calls record_accepted_plan on the signer path after each accepted FORECAST plan. Prompt 19 rule 10 (line 91) assigns the recording to the signer path without naming a new function. So prompt 20 names a function and an owner that do not exist.
- related: P20-14, P20-17

<a id="x-mod-24"></a>
## X-MOD-24 — The stage-20 gridiron_week step calls run_closed_weeks(as_of) (and its input list says gridiron_week(week)); stage 25 and page 12 define run_closed_weeks(as_of, services)

*behavior — two parts of the build would not fit together (names, fields, codes, formats)*

- **A** [`prompts/20_PRESHIFT_PIPELINE.md:197`](../../../../../prompts/20_PRESHIFT_PIPELINE.md#L197): `` | `gridiron_week` | `focus.gridiron.worker.run_closed_weeks(as_of)` | ``
- **B** [`prompts/25_GRIDIRON_SIMULATION_AND_LEAGUE.md:50`](../../../../../prompts/25_GRIDIRON_SIMULATION_AND_LEAGUE.md#L50): `` `run_closed_weeks(as_of: datetime, services: Services) -> GridironReceipt` ``
  - also (B) [`docs/reference/12_GRIDIRON.md:53`](../../../../../docs/reference/12_GRIDIRON.md#L53): `` `run_closed_weeks(as_of, services) -> GridironReceipt` (pipeline step `gridiron_week`) ``
  - also (NEITHER) [`prompts/20_PRESHIFT_PIPELINE.md:43`](../../../../../prompts/20_PRESHIFT_PIPELINE.md#L43): `` stage 24/25 provides `gridiron_week(week)` later ``
- **What depends on it:** The call signature the step registry uses for the Gridiron weekly worker (with or without the Services argument; by as_of or by week).
- **If the wrong side is built:** The step registry wired in stage 20 passes the wrong arguments; stage 25 must rewire it or fails with a TypeError.
- **Recommended reading:** reading B (prompts/25_GRIDIRON_SIMULATION_AND_LEAGUE.md). Page 12 owns Gridiron (rank 5) and agrees with building stage 25.
- **Smallest correction:** prompts/20_PRESHIFT_PIPELINE.md line 197: '`focus.gridiron.worker.run_closed_weeks(as_of)`' -> '`focus.gridiron.worker.run_closed_weeks(as_of, services)`'; line 43: 'stage 24/25 provides `gridiron_week(week)` later' -> 'stage 25 provides `focus.gridiron.worker.run_closed_weeks(as_of, services)` for step `gridiron_week` later'.
- **Second reader:** Prompt 25 lines 50 and 219 and page 12 lines 53 and 565 define run_closed_weeks(as_of, services) -> GridironReceipt; prompt 20 line 197 calls run_closed_weeks(as_of) without services and line 43 names the provided callable gridiron_week(week) (by week). Prompt 25 line 52 replaces the stage-20 no-op with run_closed_weeks, so the registry must use the page-12 signature.
- reported 2 times (X-MOD-24, P25-05); related: P20-20, P20-21, Q08-08

<a id="x-mod-25"></a>
## X-MOD-25 — The worker handlers for scenario, twin build and explanation have different function names in the pipeline page and in stage 29

*behavior — two parts of the build would not fit together (names, fields, codes, formats); final judgment: stands*

The operations page lists, for each kind of background job, the exact function that runs it. For the what-if scenario, the twin build and the explanation jobs it names three functions that the stage which builds them never creates; that stage creates functions with other names. Nothing changes for the plant, but a job dispatcher wired from the operations page would fail to start these three kinds of job until someone renames or wraps the functions.

- **A** [`docs/reference/10_PIPELINE_AND_OPERATIONS.md:149`](../../../../../docs/reference/10_PIPELINE_AND_OPERATIONS.md#L149): `` | `scenario` | app worker | `focus.analytics.scenarios:worker_scenario` ``
- **B** [`prompts/29_TWIN_SCENARIOS_EXPLANATIONS.md:59`](../../../../../prompts/29_TWIN_SCENARIOS_EXPLANATIONS.md#L59): `` `run_scenario(services, run: WorkerRun) -> ScenarioResult` ``
  - also (A) [`docs/reference/10_PIPELINE_AND_OPERATIONS.md:151`](../../../../../docs/reference/10_PIPELINE_AND_OPERATIONS.md#L151): `` | `explanation` | app worker | `focus.explanations.pipeline:worker_explanation` | provider timeouts | ``
  - also (B) [`prompts/29_TWIN_SCENARIOS_EXPLANATIONS.md:61`](../../../../../prompts/29_TWIN_SCENARIOS_EXPLANATIONS.md#L61): `` `explain(services, run) -> ExplanationRecord` ``
  - also (A) [`docs/reference/10_PIPELINE_AND_OPERATIONS.md:150`](../../../../../docs/reference/10_PIPELINE_AND_OPERATIONS.md#L150): `` | `twin_build` | evaluator worker | `focus.analytics.twin:worker_twin_build` ``
- **What depends on it:** The module:function strings registered in the WorkerKind registry (focus/workers.py) for the scenario, explanation and twin_build kinds; a registry built from page 10 points at functions stage 29 never defines.
- **If the wrong side is built:** The worker registry points at `worker_scenario`, `worker_twin_build` and `worker_explanation`, which stage 29 never defines: the three kinds fail at import, or each stage invents its own handler names and the handler table of page 10 is silently wrong.
- **Recommended reading:** reading A (docs/reference/10_PIPELINE_AND_OPERATIONS.md). Page 10 (rank 5) is normative for the worker model and its handler table and outranks prompt 29 (rank 7); pages 10 and 12 and prompt 25 use the same worker_* naming for the Gridiron kind.
- **Smallest correction:** prompts/29_TWIN_SCENARIOS_EXPLANATIONS.md line 58: after 'writer `store_twin(result)`' add '; worker entry point `worker_twin_build(services, run: WorkerRun) -> dict` (calls `build_twin` and `store_twin`)'; line 59: after '`run_scenario(services, run: WorkerRun) -> ScenarioResult`' add ', worker entry point `worker_scenario(services, run: WorkerRun) -> dict` (calls `run_scenario`)'; line 61: after '`explain(services, run) -> ExplanationRecord`' add ', worker entry point `worker_explanation(services, run: WorkerRun) -> dict` (calls `explain`)'; line 63: 'Worker kinds `twin_build` (evaluator role), `scenario` (app role), `explanation` (app role)' -> 'Worker kinds `twin_build` (evaluator role), `scenario` (app role), `explanation` (app role), registered with the handlers of `10` §5 (`worker_twin_build`, `worker_scenario`, `worker_explanation`)'.
- **Second reader:** Page 10 §5 (lines 149-151) registers handlers focus.analytics.scenarios:worker_scenario, focus.analytics.twin:worker_twin_build and focus.explanations.pipeline:worker_explanation; prompt 29 lines 58, 59, 61 define build_twin(repos, clock, policy, *, scope_key), run_scenario(services, run) and explain(services, run), and no worker_* names (grep finds them only on page 10). Prompt 29 line 63 registers the kinds but not the handler strings. A registry built from page 10 would point at functions stage 29 never builds.
- **Final judgment:** docs/reference/10 lines 149-151 fix the registered handlers of the worker kinds as `focus.analytics.scenarios:worker_scenario`, `focus.analytics.twin:worker_twin_build` and `focus.explanations.pipeline:worker_explanation`. prompts/29 lines 58, 59, 61 deliver `build_twin(repos, clock, policy, *, scope_key)`, `run_scenario(services, run: WorkerRun)` and `explain(services, run)`, and line 63 registers the three kinds without naming a handler; the worker_* names appear in no prompt (searched the whole specification; only page 12 line 53 and prompts/25 line 50 carry `worker_rebuild_week`, which agree with page 10). The second reader of P29-07 called it editorial because wrappers are not forbidden; I do not follow that: `run_scenario(services, run)` and `explain(services, run)` have exactly the handler signature, so stage 29 as written registers those names, and the registry of stage 20 (`WorkerKind`, prompts/20 line 52) built from page 10 imports names that do not exist. A name other code depends on differs, which is a behavior difference.
- reported 2 times (X-MOD-25, P29-07); related: P29-17, R10-26, SK-03, Y03-06, Y03-20

## Reports folded into another entry

- X-MOD-02 — focus/engine/max/optimizer/solver.py (optional CP-SAT stage) is a deliverable of both stage 15 and stage 30 → see [P15-07](P15.md#p15-07)
- X-MOD-03 — tools/calibrate_scores.py and tools/right_work_score.py are deliverables of both stage 22 and stage 30 → see [P22-19](P22.md#p22-19)
- X-MOD-04 — focus/retention.py is assigned to stages 20 and 31 and is called by the stage-20 retention step, but no stage creates it; stage 25 only adds kinds to it → see [P20-23](P20.md#p20-23)
- X-MOD-05 — Prompt 03 says the policy bundles live in config/policies/<id>.json; prompt 01 and the registry page put them in fixtures/policies/ → see [P01-10](P01.md#p01-10)
- X-MOD-06 — Prompt 03 lists focus/policy.py among the inputs from stage 02, but stage 01 builds it → see [P03-03](P03.md#p03-03)
- X-MOD-07 — The architecture page defines Services(settings, clock, repositories, policies); prompt 03 defines Services(settings, clock, policy, repositories) and prompt 29 reads services.policy → see [P03-19](P03.md#p03-19)
- X-MOD-08 — Stage 00 creates the application root and its execution register, but stage 01 says to create the application in an empty directory and re-lists the same register files as its own deliverables → see [P00-02](P00.md#p00-02)
- X-MOD-09 — Stage 00 and stage 01 give different structures for PROGRESS.md and different homes for the owner requirements and self-check answers → see [P00-01](P00.md#p00-01)
- X-MOD-10 — Stage 00 and stage 01 define different columns for docs/execution/DECISIONS.md → see [X-TEST-16](X-TEST.md#x-test-16)
- X-MOD-18 — Stage 20 relies on stage 06 providing acquire(...) -> SourceRunResult and admit(run_id); stage 06 builds one acquire_admit(request, deps) -> AcquireResult → see [P06-07](P06.md#p06-07)
- X-MOD-19 — Stage 20 relies on MaxOptimizer.schedule(snapshot, purpose, planning, incumbent, budget) -> CandidateResult; stages 15 and 17 define MaxOptimizer.run and plan(ctx, services, *, purpose, requested_mode → see [P17-01](P17.md#p17-01)
- X-MOD-20 — Stage 20 relies on publish(candidate, until="readback"\|"accepted") -> PublicationResult; stage 19 defines Publisher.publish(candidate_id, purpose, idempotency_key) -> PublishResult → see [P19-05](P19.md#p19-05)
- X-MOD-22 — The stage-20 collect_observations step calls focus.performance.actuals.collect(mode, as_of); stage 21 defines collect_observations() in that module → see [P21-06](P21.md#p21-06)
- X-MOD-23 — The stage-20 evaluate step calls focus.performance.score.evaluate_closed(as_of), which stage 22 never defines (its score.py offers evaluate_shift and evaluate_all(services, as_of)) → see [P20-20](P20.md#p20-20)

## Did not stand (not counted)

- X-MOD-17 — ops/schedules.md is a deliverable of both stage 20 and stage 31. *Why it does not stand:* Both deliverable rows describe the same file with agreeing content (plan/evaluate crons in America/New_York plus DST procedure/check). Stage 31 is the release stage that assembles operations documents and its gate LG-13 (prompts/31 line 383) checks schedules in America/New_York; listing a file stage 20 already created as a release deliverable means it must exist/be complete at release, not that it is written differently. No reading makes the two rows demand different content, and no gate fails if stage 31 finds the file present and verifies it. Duplication of ownership, not a contradiction; nothing observable changes.
