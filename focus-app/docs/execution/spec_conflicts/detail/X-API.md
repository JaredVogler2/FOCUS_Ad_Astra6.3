# X-API — API operations, MCP tools and UI views

Checked: read completely. Findings recorded: 23 (confirmed 18, confirmed in part 5, refuted 0, not yet second-read 0).

**What was read:** Census script tools/census/X-API.py (666 occurrences, 224 distinct identities: operations, /api/v1 paths, view ids, HTTP-status codes, MCP resources, counts, worker kinds) over the whole specification except generated files; 16 candidates in 6 groups all read. Manual full read of 11_UI_AND_API.md, 12_GRIDIRON.md §3.4/§11-14, prompts 03, 26, 27, 28, 29; targeted reads of 10 §4-5 and health, 20 (API stubs, workers, hand-off), 22/23 (performance/recognition operations), 15 §5.2-5.3, 05 §8-9, 02 §7, 13 A161-A170/A92, schema YAML for WorkerRun, EvaluationHead, DispatchCheck, AdditionProposal, TwinBuild, TwinCell, Explanation, Scenario, IEReview, DisruptionClaim, ExcusalDecision, roles.yaml app reader, sql/tests/04_grants_test.sql, policy bundle api.* keys. Per-view reads 11 §12-13 vs prompt 27 §6 compared mechanically (identical except one drill-down).

**Not covered:** Field-by-field comparison of every data key of 11 §7 against the SQL column names of each read model (only spot checks); /api/v1/sim/* operations (prompt 30 gives no list to compare); preflight role list differences between prompt 03 §6.6 and 10 §6 (CLI, outside this unit, noted only).

<a id="x-api-07"></a>
## X-API-07 — Prompt 20 says stage 27 renders an operator view from GET /pipeline-runs/{id} and GET /source-runs/{id}, but neither 11 §11.3/§12-13 nor prompt 27 has such a view; no view reads those operations.

*behavior — two parts of the build would not fit together (names, fields, codes, formats); something referred to is not there*

- **A** [`prompts/20_PRESHIFT_PIPELINE.md:382-383`](../../../../../prompts/20_PRESHIFT_PIPELINE.md#L382): `Stage 27 renders the operator view from`
- **B** [`prompts/27_OPERATIONAL_DASHBOARDS.md`](../../../../../prompts/27_OPERATIONAL_DASHBOARDS.md): *(not there — grep -n 'pipeline-runs/\|source-runs\|operator' in prompts/27 and in docs/reference/11_UI_AND_API.md §11-13: the 24 view ids (prompt 27 line 49, 11 lines 496-502) include no operator view; only the objective panel reads the list /pipeline-runs (11 line 650); /pipeline-runs/{pipeline_id}, /source-runs and /source-runs/{source_run_id} are read by no view)*
  - also (A) [`prompts/20_PRESHIFT_PIPELINE.md:54`](../../../../../prompts/20_PRESHIFT_PIPELINE.md#L54): `UI in stage 27`
  - also (A) [`docs/reference/10_PIPELINE_AND_OPERATIONS.md:139`](../../../../../docs/reference/10_PIPELINE_AND_OPERATIONS.md#L139): `summarized in the operator dashboard`
- **What depends on it:** Whether stage 27 builds a 25th view (operator / pipeline status) and adds it to the view registry and the browser matrix (whose counts are fixed at 24), or the operations stay API-only.
- **If the wrong side is built:** Stage 27 either builds a 25th view (breaking the 24-view count and browser matrix) or leaves stage 20's hand-off unmet.
- **Recommended reading:** reading B (prompts/27_OPERATIONAL_DASHBOARDS.md). 11 (rank 5) owns the view registry and prompt 27 is the building stage; prompt 20's hand-off is the outlier.
- **Smallest correction:** prompts/20 lines 382-383 'Stage 27 renders the operator view from `GET /api/v1/pipeline-runs/{id}` and `GET /api/v1/source-runs/{id}`.' -> 'Stage 27's Objective & Readiness view shows the window history from `GET /api/v1/pipeline-runs`; the per-run operations stay API-only.'; line 54 'UI in stage 27' -> 'API only'; 10 line 139 'operator dashboard' -> 'Objective & Readiness view'.
- **Second reader:** Prompt 20 lines 382-383 (and line 54 'UI in stage 27') say stage 27 renders an operator view from GET /pipeline-runs/{id} and /source-runs/{id}; prompt 27 has only the Objective & Readiness view reading the list /pipeline-runs (line 259), and 11 §11.3 (lines 488-503) fixes 24 FOCUS views with no operator view. Stage 20 says the thing exists in stage 27 and stage 27 does not contain it.
- related: P27-09

<a id="x-api-11"></a>
## X-API-11 — Lead with no team scope on a team view: NO_TEAM_SCOPE (page 11 §12.1, prompt 27) vs AGGREGATES_ONLY (scope resolver)

*behavior — two parts of the build would not fit together (names, fields, codes, formats); confirmed in part; third reading: stands in part*

A team lead who has not been assigned any team cannot see team screens either way. The places disagree only on which explanation message is shown: 'no team scope' or 'aggregates only'. One sentence defining when each applies removes the mismatch between the screen test and the access rule.

- **A** [`prompts/26_WEB_SHELL_AND_API.md:276`](../../../../../prompts/26_WEB_SHELL_AND_API.md#L276): `` | No team scope for a team view | `blocked`, `NO_TEAM_SCOPE`. | ``
- **B** [`prompts/26_WEB_SHELL_AND_API.md:277`](../../../../../prompts/26_WEB_SHELL_AND_API.md#L277): `` `blocked`, `AGGREGATES_ONLY` on team/person views ``
  - also (A) [`docs/reference/11_UI_AND_API.md:522`](../../../../../docs/reference/11_UI_AND_API.md#L522): `` **States:** blocked `NO_TEAM_SCOPE` ``
  - also (A) [`prompts/27_OPERATIONAL_DASHBOARDS.md:107`](../../../../../prompts/27_OPERATIONAL_DASHBOARDS.md#L107): `` a lead without team scope sees blocked `NO_TEAM_SCOPE` ``
  - also (B) [`docs/reference/11_UI_AND_API.md:142`](../../../../../docs/reference/11_UI_AND_API.md#L142): `` aggregates only (`AGGREGATES_ONLY`) ``
  - also (B) [`prompts/03_RUNTIME_HOST_AND_SECURITY.md:201`](../../../../../prompts/03_RUNTIME_HOST_AND_SECURITY.md#L201): `scopes.get(subject) or scopes.get(bare_user) or AGGREGATES_ONLY`
- **What depends on it:** The reason code (and REASON_TEXT) a team lead without a scopes entry receives on Team Lead, Shift Book, Turnover and My Day; test_team_lead_view asserts NO_TEAM_SCOPE while the scope resolver yields AGGREGATES_ONLY for exactly that caller.
- **If the wrong side is built:** test_team_lead_view expects NO_TEAM_SCOPE while the resolver yields AGGREGATES_ONLY for the same persona; the test fails or the code special-cases the persona.
- **Recommended reading:** both readings can stand together once the wording is aligned. Page 11 §3.2 (owner of identity and scope) defines the no-entry case as AGGREGATES_ONLY; NO_TEAM_SCOPE can be kept for a scope entry without teams; no access changes.
- **Smallest correction:** prompts/26_WEB_SHELL_AND_API.md l.276: 'No team scope for a team view' -> 'Scope entry without teams (e.g. person only) on a team view'; docs/reference/11_UI_AND_API.md l.522: 'blocked `NO_TEAM_SCOPE`' -> 'blocked `NO_TEAM_SCOPE` (scope entry without teams) or `AGGREGATES_ONLY` (no scope entry)'; prompts/27_OPERATIONAL_DASHBOARDS.md l.107: 'a lead without team scope sees blocked `NO_TEAM_SCOPE`' -> 'a lead whose scope entry has no teams sees blocked `NO_TEAM_SCOPE`; a lead with no scope entry sees `AGGREGATES_ONLY`'.
- **Second reader:** The two rows of prompt 26 (lines 276-277) can describe different callers: a subject with a scopes entry that has no teams (e.g. person only) vs a subject with no scopes entry, which prompt 03 line 201 and 11 line 141-142 resolve to AGGREGATES_ONLY. Both codes are in REASON_TEXT (prompt 27 line 296). What stands: neither 11 nor the prompts define which case NO_TEAM_SCOPE covers, and 11 line 522 / prompt 27 line 107 assert NO_TEAM_SCOPE for 'a lead without team scope', which for a lead with no scopes entry is exactly the AGGREGATES_ONLY caller. Access is blocked either way; only the reason code differs.
- **Third reader:** What stands: page 11 §3.2 (l.141-142) and prompt 03 l.201 resolve a non-broad caller with no scope entry to AGGREGATES_ONLY, yet page 11 l.522 and prompt 27 l.107 assert blocked NO_TEAM_SCOPE for 'a lead without team scope' - for a lead with no scope entry that is exactly the AGGREGATES_ONLY caller, and nothing defines which case NO_TEAM_SCOPE covers. What does not stand: the two rows of prompt 26 (l.276-277) can describe different callers (a scope entry without teams, e.g. person only, vs no scope entry). Access is blocked either way; only the reason code shown differs. Agree with the second reader.

<a id="x-api-14"></a>
## X-API-14 — Prompt 26 lists Gridiron views when the setting alone is on; prompt 28 and page 12 require the setting and the policy switch

*editorial — no effect on what is built; confirmed in part; final judgment: stands in part*

The instructions for the web shell say the Gridiron pages appear in the navigation whenever the Gridiron setting is on. The instructions for the Gridiron pages themselves, and the Gridiron reference page, say they appear only when both the setting and the policy switch are on. The later stage rewrites that part, so the finished product follows the stricter rule either way; the earlier sentence is simply out of date and should be made to match.

- **A** [`prompts/26_WEB_SHELL_AND_API.md:63`](../../../../../prompts/26_WEB_SHELL_AND_API.md#L63): `` `view_registry(settings)` (adds Gridiron views when `FOCUS_GRIDIRON_ENABLED`) ``
- **B** [`prompts/28_GRIDIRON_UI.md:53`](../../../../../prompts/28_GRIDIRON_UI.md#L53): `` added by `view_registry(settings)` only when `FOCUS_GRIDIRON_ENABLED` and `gridiron.enabled` ``
  - also (A) [`prompts/26_WEB_SHELL_AND_API.md:247`](../../../../../prompts/26_WEB_SHELL_AND_API.md#L247): `` Gridiron views only when `FOCUS_GRIDIRON_ENABLED`) ``
  - also (B) [`docs/reference/12_GRIDIRON.md:144`](../../../../../docs/reference/12_GRIDIRON.md#L144): `` `FOCUS_GRIDIRON_ENABLED=true` and `gridiron.enabled = true` ``
- **What depends on it:** With the setting true and the policy flag false, the side nav and /api/v1/context data.views list the eight gridiron-* views (prompt 26) or not (prompt 28); the browser matrix includes or excludes them.
- **If the wrong side is built:** If prompt 26's sentence were kept and taken as the final rule, the navigation and the context's view list would show eight Gridiron views while the policy switch is off and the capabilities block says Gridiron is disabled.
- **Recommended reading:** reading B (prompts/28_GRIDIRON_UI.md). docs/reference/12_GRIDIRON.md section 14.1 and section 11.1 line 571 (rank 5) define enabled as both switches on; between the two prompts, prompt 28 is the prompt of the stage that builds the Gridiron views.
- **Smallest correction:** prompts/26_WEB_SHELL_AND_API.md line 63: '(adds Gridiron views when `FOCUS_GRIDIRON_ENABLED`)' -> '(hook for the Gridiron views, which stage 28 adds only when `FOCUS_GRIDIRON_ENABLED` and policy `gridiron.enabled` are both true)'; line 247: 'Gridiron views only when `FOCUS_GRIDIRON_ENABLED`' -> 'Gridiron views only when `FOCUS_GRIDIRON_ENABLED` and policy `gridiron.enabled`'.
- **Second reader:** prompt 26 lines 63 and 247 add Gridiron views when FOCUS_GRIDIRON_ENABLED alone; prompt 28 line 53 only when the setting and policy gridiron.enabled; 12 line 144 requires both for Gridiron to be enabled. prompt 26 line 249 even takes capabilities.gridiron.enabled from policy, so with the setting on and the policy off the view list and capabilities would disagree.
- **Final judgment:** Checked prompts/26 lines 63 and 244-249, prompts/28 lines 53 and 111-112, docs/reference/12_GRIDIRON.md lines 144, 571, 682, prompts/03 line 117. What stands: prompt 26 states the condition for listing the Gridiron views as the setting FOCUS_GRIDIRON_ENABLED alone, while prompt 28 (the stage that builds those views) and page 12 (section 14.1 with section 11.1: disabled when either switch is off) require the setting and the policy key gridiron.enabled. What does not stand: a difference in the built product. Stage 26 has no Gridiron views to add (GRIDIRON_VIEWS is a stage-28 deliverable, prompts/28 line 53), and prompt 28 marks focus/web/views.py as '(extend)' and replaces the condition, so following both prompts in order gives the stage-28 behaviour; with the shipped bundle (gridiron.enabled = true) no stage-26 test differs. One second reader confirmed it as a behaviour-changing contradiction, the other refuted it entirely; it is a stale statement in prompt 26 that should be aligned, nothing more.
- reported 2 times (X-API-14, P28-09); related: X-API-15, X-POL-05

<a id="x-api-15"></a>
## X-API-15 — The web stage serves the list of permitted screens in the context reply, but the interface page's list of context reply fields has no such field

*behavior — two parts of the build would not fit together (names, fields, codes, formats); third reading: stands*

The web stage says the first thing each browser loads (the user's context) includes the list of screens that user may open, with restricted screens marked as withheld, and the navigation is built from it. The interface page's complete list of what that first reply contains has no such list. A builder following the page would leave it out (or the strict reply check would reject it), and the navigation and its test would break.

- **A** [`docs/reference/11_UI_AND_API.md:305`](../../../../../docs/reference/11_UI_AND_API.md#L305): `capabilities{forecast, executable_plan, dispatch, explanations{deterministic, provider}, solver, mcp, observations, economics, gridiron{enabled, player_cards}}, demo_personas[]`
- **B** [`prompts/26_WEB_SHELL_AND_API.md:63`](../../../../../prompts/26_WEB_SHELL_AND_API.md#L63): `` served to the client in `/api/v1/context` `data.views` ``
  - also (B) [`prompts/26_WEB_SHELL_AND_API.md:246`](../../../../../prompts/26_WEB_SHELL_AND_API.md#L246): `` `views`: `view_registry(settings)` filtered by grants ``
  - also (B) [`prompts/26_WEB_SHELL_AND_API.md:206`](../../../../../prompts/26_WEB_SHELL_AND_API.md#L206): `parseHash(location.hash, ctx.data.views)`
- **What depends on it:** The get_context data_schema (additionalProperties false in the registry) either rejects/omits views or carries it; the shell's routing and test_shell_routing ('both layouts load the same view list from context') depend on it.
- **If the wrong side is built:** get_context data_schema rejects or omits views; shell routing and test_shell_routing ('both layouts load the same view list from context') fail.
- **Recommended reading:** reading B (prompts/26_WEB_SHELL_AND_API.md). 11 is silent on how the client obtains the view list rather than forbidding it; prompt 26 (the stage that builds the shell and get_context) needs the key and its test depends on it; adding the key to 11's list is the smallest alignment.
- **Smallest correction:** docs/reference/11_UI_AND_API.md l.305: 'gridiron{enabled, player_cards}}, demo_personas[]' -> 'gridiron{enabled, player_cards}}, views[{id, group, label, withheld}] (registry filtered by grants), demo_personas[]'.
- **Second reader:** prompt 26 lines 63, 206 and 246-247 put the grant-filtered view registry in /api/v1/context data.views and route over it; 11 line 305 lists every get_context data key (including shift{}, capabilities, demo_personas) but no views, and the registry's data_schema is strict (prompt 26 lines 56-57). The prompt says the key exists and the list that must contain it does not.
- **Third reader:** Prompt 26 l.63, l.206 (parseHash over ctx.data.views) and l.246-247 (rule: views = view_registry filtered by grants) put the view registry in /api/v1/context data.views, and test_shell_routing (l.318-319) requires both layouts to load the same view list from context. 11 l.305 lists every get_context data key (choices, identity, scope, ..., capabilities, demo_personas) with no views key, and the registry's data_schema is strict (prompt 26 l.56: exact data_schema from 11). One place says the key exists; the closed list that must contain it does not. Not settled by 11 §11.2 (l.484), which loads /context first but does not say how the view list arrives.
- related: P26-18, X-API-14, X-API2-02

<a id="x-api-20"></a>
## X-API-20 — A what-if run whose baseline runs out of time ends with status TIMED_OUT, a value the stored scenario record does not allow

*behavior — two parts of the build would not fit together (names, fields, codes, formats); final judgment: stands; a gate or test cannot pass as written*

The instructions for what-if runs say a run whose baseline runs out of time ends with the status 'timed out'. The stored record of a what-if run allows only five statuses: queued, running, completed, failed, cancelled. Built as written, saving such a run would be refused by the database and the planner would see an error instead of a clear 'ran out of time' result.

- **A** [`prompts/29_TWIN_SCENARIOS_EXPLANATIONS.md:96`](../../../../../prompts/29_TWIN_SCENARIOS_EXPLANATIONS.md#L96): `` baseline that overruns ends `TIMED_OUT` without scheduling the changed copy ``
- **B** [`schema/tables/13_focus_analytics.yaml:143`](../../../../../schema/tables/13_focus_analytics.yaml#L143): `CK_Scenario_Status: "Status IN ('queued','running','completed','failed','cancelled')"`
  - also (A) [`prompts/29_TWIN_SCENARIOS_EXPLANATIONS.md:185`](../../../../../prompts/29_TWIN_SCENARIOS_EXPLANATIONS.md#L185): `ScenarioResult(status="TIMED_OUT"`
  - also (A) [`prompts/29_TWIN_SCENARIOS_EXPLANATIONS.md:257`](../../../../../prompts/29_TWIN_SCENARIOS_EXPLANATIONS.md#L257): `` | Baseline overruns budget | Scenario `TIMED_OUT`, no changed run. | ``
  - also (A) [`prompts/29_TWIN_SCENARIOS_EXPLANATIONS.md:187`](../../../../../prompts/29_TWIN_SCENARIOS_EXPLANATIONS.md#L187): `ScenarioResult(status="COMPLETED"`
- **What depends on it:** Storing a timed-out scenario violates CK_Scenario_Status (insert/update fails) unless it is mapped to failed with an error code; /scenarios and the Scenario view show TIMED_OUT or failed.
- **If the wrong side is built:** The scenario worker's final write violates the CHECK; the run ends in a database error, the scenario stays 'running' and the Scenario view never shows why.
- **Recommended reading:** reading B (schema/tables/13_focus_analytics.yaml). schema/tables/13_focus_analytics.yaml CK_Scenario_Status (rank 2, the only schema authority) outranks the prompt (rank 7). The prompt's own failure table already uses the pattern 'Run failed <CODE>' (line 256, RELEASE_CONFIRMED), and focus.WorkerRun.ErrorCode exists for the stable reason.
- **Smallest correction:** prompts/29_TWIN_SCENARIOS_EXPLANATIONS.md line 96: 'ends `TIMED_OUT` without scheduling the changed copy' -> 'ends `failed` with `WorkerRun.ErrorCode = TIMED_OUT` without scheduling the changed copy'; line 185: 'status="TIMED_OUT"' -> 'status="failed", error_code="TIMED_OUT"'; line 187: 'status="COMPLETED"' -> 'status="completed"'; line 257: 'Scenario `TIMED_OUT`, no changed run.' -> 'Scenario `failed`, `WorkerRun.ErrorCode = TIMED_OUT`, no changed run.'
- **Second reader:** Prompt 29 lines 96, 185, 257 end a scenario in TIMED_OUT and line 193 says 'the focus.Scenario row records status and result', so TIMED_OUT is meant for Scenario.Status; CK_Scenario_Status (13_focus_analytics.yaml line 143) allows only queued/running/completed/failed/cancelled. focus.Scenario has no ErrorCode column; focus.WorkerRun has ErrorCode (03_focus_control.yaml line 103, 'when Status = failed'). 'COMPLETED' (line 187) passes only under a case-insensitive collation and should be lowercase anyway.
- **Final judgment:** Same object and moment: the terminal status of a scenario whose baseline overruns its budget. prompts/29 lines 96, 185 and 257 end it TIMED_OUT (and line 187 ends a good run COMPLETED in capitals), and line 193 says the focus.Scenario row records the status. schema/tables/13_focus_analytics.yaml line 143 allows only queued, running, completed, failed, cancelled; focus.WorkerRun.Status has the same five (03_focus_control.yaml line 111) and requires an ErrorCode when failed (line 116). TIMED_OUT appears nowhere else in the specification (grep over schema, reference pages, SQL and policies), and no decision in 04 adds it. A reading in which TIMED_OUT lives only inside the result payload is possible but the prompt does not say so and gives no mapping to the five stored values, so the difference stands. P29-03 reports the same pair and is the same difference. Scenarios never reach a plan, so the matter is the stored status code, not the plan.
- reported 2 times (X-API-20, P29-03)

<a id="x-api-21"></a>
## X-API-21 — Asking for another team's page: one page says 'not found', the API page and two stage tests say 'forbidden, out of scope'

*behavior — changes who may see or do something; final judgment: stands*

The architecture page says a team or person outside what the caller may see is reported as not found. The page that defines the screens and the two stages that test it say that naming a team or person you are not allowed to see is refused as out of your scope, and only individual items such as a job or a goal are reported as not found. A team lead who asks for another team's view would get one answer or the other; the tests expect the refusal.

- **A** [`docs/reference/02_ARCHITECTURE.md:231`](../../../../../docs/reference/02_ARCHITECTURE.md#L231): `(a team or person outside the caller's server-owned scope is "not found")`
- **B** [`docs/reference/11_UI_AND_API.md:147`](../../../../../docs/reference/11_UI_AND_API.md#L147): `` parameters are checked against scope first: out of scope → 403 `OUT_OF_SCOPE` ``
  - also (B) [`prompts/26_WEB_SHELL_AND_API.md:293`](../../../../../prompts/26_WEB_SHELL_AND_API.md#L293): `` operation for PROD-A THEN 403 `OUT_OF_SCOPE` with zero repository reads ``
  - also (B) [`prompts/03_RUNTIME_HOST_AND_SECURITY.md:218`](../../../../../prompts/03_RUNTIME_HOST_AND_SECURITY.md#L218): `` (403 `OUT_OF_SCOPE`, 404 `NOT_FOUND`) ``
- **What depends on it:** GET /team-lead?team=PROD-A by a PROD-B lead returns 404 NOT_FOUND (02) or 403 OUT_OF_SCOPE (11, tests); also a person parameter (My Day) for another person.
- **If the wrong side is built:** Following 02, the out-of-scope team request returns 404 and the scope tests of stages 03 and 26 fail, or the tests are bent to fit.
- **Recommended reading:** reading B (docs/reference/11_UI_AND_API.md). D-17 in 04_DECISIONS_AND_LESSONS.md (rank 1) limits 'not found' to jobs and goals and checks team/person parameters separately; 11 owns the API scope rules and states the two answers; prompts 03 and 26 test 403.
- **Smallest correction:** docs/reference/02_ARCHITECTURE.md line 231: '(a team or person outside the caller's server-owned scope is "not found")' -> '(an explicit team or person parameter outside the caller's server-owned scope is refused 403 `OUT_OF_SCOPE`; a job, goal, plan unit or person record outside scope is "not found")'.
- **Second reader:** 02 line 231 makes a team or person outside scope 'not found'; 11 §3.3 lines 147-148 split explicit team/person parameters (403 OUT_OF_SCOPE) from resources (404), and prompts 03 line 218 and 26 line 293 test 403. D-17 (04 lines 134-136) checks explicit team/person parameters before any read and makes only 'a job or goal outside scope' not found, which supports 11.
- **Final judgment:** Same object and moment: the answer to a request that names a team (or person) outside the caller's scope. docs/reference/02_ARCHITECTURE.md line 231 says a team or person outside scope is 'not found'. docs/reference/11_UI_AND_API.md lines 147-148 split it: an explicit team or person parameter out of scope is 403 OUT_OF_SCOPE, a resource (job, goal, plan unit, person) out of scope is 404 identical to a missing one; prompts/03 line 218 and prompts/26 line 293 test 403. D-17 (docs/reference/04_DECISIONS_AND_LESSONS.md lines 134-136) makes the same split: explicit team/person parameters are checked against scope before any read, and only 'a job or goal outside scope is not found'. So 02's parenthesis overstates D-17 for the parameter case; for a person fetched as a resource 02 agrees with 11.

<a id="x-api-22"></a>
## X-API-22 — The index and prompt list say '17 views' for the UI page and stage 27, while page 11 and prompt 27 register 24 views (17 + 7 supplementary)

*editorial — no effect on what is built; confirmed in part; third reading: stands in part; a printed count is out of date*

The table of contents says the screens chapter covers 17 views, and the stage list says the dashboards stage builds 17 views. The screens chapter itself and the stage's own instructions say 24: the 17 operational views plus 7 supplementary ones. Nothing in the application changes; only the summary counts are short.

- **A** [`docs/reference/00_INDEX.md:20`](../../../../../docs/reference/00_INDEX.md#L20): `Design tokens, iOS/Classic shells, 17 views, API envelope, endpoints, commands`
- **B** [`docs/reference/11_UI_AND_API.md:492`](../../../../../docs/reference/11_UI_AND_API.md#L492): `The rebuild registers **24 FOCUS views — 17 operational + 7 supplementary**`
  - also (A) [`prompts/README.md:50`](../../../../../prompts/README.md#L50): `[Operational dashboards (17 views)](27_OPERATIONAL_DASHBOARDS.md)`
  - also (B) [`prompts/27_OPERATIONAL_DASHBOARDS.md:21`](../../../../../prompts/27_OPERATIONAL_DASHBOARDS.md#L21): `this stage reaches all 24 FOCUS views (17 + 7 supplementary)`
- **What depends on it:** Nothing observable; a reader of the index expects 17 views where the registry and browser matrix hold 24.
- **Recomputed:** 17 stated vs 24 registered (6 Operate + 8 Plan + 1 Perform + 2 Improve + 7 Supplementary)
- **If the wrong side is built:** A reader of the index may expect 17 registered views where the registry and the browser test matrix hold 24.
- **Recommended reading:** reading B (docs/reference/11_UI_AND_API.md). Page 11 owns the UI (00_INDEX) and reconciles the count in §11.3; prompt 27, the building stage, agrees.
- **Smallest correction:** docs/reference/00_INDEX.md line 20: '17 views' -> '24 views (17 operational + 7 supplementary)'; prompts/README.md line 50: '(17 views)' -> '(24 views: 17 operational + 7 supplementary)'.
- **Second reader:** 11 §12 is titled 'The 17 operational views' (line 505), so '17 views' in 00_INDEX line 20 and prompts/README line 50 is a defensible count of operational views, but stage 27 builds 24 (11 line 492; prompt 27 line 21). Stale/incomplete summary; nothing an implementer builds changes because prompt 27 states 24.
- **Third reader:** 11 §12 is titled 'The 17 operational views' (l.505), so '17 views' is a defensible count of operational views; but 11 §11.3 (l.492) and prompt 27 l.21 register and build 24 FOCUS views (17 operational + 7 supplementary). The index row for page 11 and the prompts/README label for stage 27 therefore undercount what the page defines and the stage builds. Stale summary count; prompt 27 states 24, so nothing built changes.
- related: X-API2-06

<a id="x-api-23"></a>
## X-API-23 — Prompt 03 and acceptance case A167 say every command creates a background run and answers 202, but cancelling a run answers 200 and creates none

*behavior — two parts of the build would not fit together (names, fields, codes, formats); third reading: stands*

The general rule for the web's commands is that each one is queued as a background job and answered 'accepted, queued'. Cancelling a run is the one command that does not queue anything: it marks the run for cancellation and answers 'done' at once, as the page that defines the commands says twice. A test built from the general rule would either fail on cancel or force cancel to create a pointless background job. No plan, score or cost changes.

- **A** [`docs/reference/13_ACCEPTANCE_CATALOG.md:275`](../../../../../docs/reference/13_ACCEPTANCE_CATALOG.md#L275): `(and every command) with payload decoders and provider calls patched to raise returns 202`
- **B** [`docs/reference/11_UI_AND_API.md:293`](../../../../../docs/reference/11_UI_AND_API.md#L293): `` finished → 409 `RUN_NOT_CANCELLABLE`. Returns 200. ``
  - also (A) [`prompts/03_RUNTIME_HOST_AND_SECURITY.md:148`](../../../../../prompts/03_RUNTIME_HOST_AND_SECURITY.md#L148): `` then insert one `focus.WorkerRun` and return 202 with ``
  - also (B) [`docs/reference/11_UI_AND_API.md:206`](../../../../../docs/reference/11_UI_AND_API.md#L206): `success_status: int # 200 for reads, 202 for commands (cancel_run: 200)`
  - also (B) [`prompts/26_WEB_SHELL_AND_API.md:183`](../../../../../prompts/26_WEB_SHELL_AND_API.md#L183): `` `cancel_run` returns 200 with `cancel_requested` ``
- **What depends on it:** A test written from A167 / prompt 03 rule 8 that posts every command and expects 202 plus a new WorkerRun fails on POST /runs/{run_id}/cancel, which updates CancelRequestedAtUtc and returns 200.
- **If the wrong side is built:** A registry check or test built from rule 8 / A167 forces cancel_run to insert a WorkerRun and return 202, or fails on it.
- **Recommended reading:** reading B (docs/reference/11_UI_AND_API.md). 11_UI_AND_API.md (rank 5, owner of the operations) states the cancel_run exception twice and prompt 26 builds it; the catalog case (rank 6) and prompt 03 (rank 7) lack the exception.
- **Smallest correction:** docs/reference/13_ACCEPTANCE_CATALOG.md line 275 '(and every command)' -> '(and every command except `cancel_run`, which returns 200 and queues nothing)'; prompts/03_RUNTIME_HOST_AND_SECURITY.md line 148 'then insert one `focus.WorkerRun` and return 202 with' -> 'then insert one `focus.WorkerRun` and return 202 (`cancel_run`: set `CancelRequestedAtUtc` or cancel the queued run and return 200) with'
- **Second reader:** Prompt 03 line 148 (rule 8) requires every POST command to insert one WorkerRun and return 202, yet the same stage registers cancel_run (prompt 03 line 62), which 11 line 293 and line 206 define as updating CancelRequestedAtUtc and returning 200; prompt 26 line 183 agrees with 11. A167 (13 line 275) says 'every command' returns 202 and queues a run.
- **Third reader:** Prompt 03 rule 8 (03:146-148) says a POST command MUST ... insert one focus.WorkerRun and return 202, and the same stage registers cancel_run (03:62); A167 (13:275) says 'every command' returns 202 and queues a run. 11_UI_AND_API.md:293 defines cancel_run as setting CancelRequestedAtUtc (or cancelling a queued run) and 'Returns 200', and 11:206 repeats 'cancel_run: 200'; prompt 26:183 agrees with 11. A test written from rule 8 or A167 that posts every command would fail on cancel_run. Agree with both earlier readers. Related P03-24 covers the same rule 8 vs cancel_run (plus idempotency) but not A167, so not marked same.
- related: P03-24, P03-26, WB-28, X-API2-04

## Reports folded into another entry

- X-API-01 — The maximum command budget is 600 s from the setting FOCUS_WORKER_MAX_BUDGET_SECONDS (11 §6, prompt 03) but 1800 s from the policy key api.command_budget_max_seconds (bundle, registry, 10, prompt 20). → see [P03-08](P03.md#p03-08)
- X-API-02 — A command budget above the maximum is refused with 422 INVALID_BODY (11 §6, prompt 03) but with 422 BUDGET_TOO_LARGE (10, prompt 20, registry), a code absent from the 11 §5.2 error list. → see [Y03-20](Y03.md#y03-20)
- X-API-03 — 11 §6 and prompt 03 accept a schedule-run budget as small as 0.1 s, but focus.WorkerRun.BudgetSeconds, where the budget is stored, is an int column. → see [R11a-13](R11a.md#r11a-13)
- X-API-04 — The revision stamp uses max EvaluationHead.Version for the scope (11 §5.4) but MAX(EvaluationHead.UpdatedAtUtc) (prompt 26 §6.7); the page's per-series maximum does not change when a lower-version ser → see [P26-03](P26.md#p26-03)
- X-API-05 — Prompt 26 and 11 §15 expect SQL error 229 when focus_app_reader selects each payload column, but the passing SQL test expects 230 (column permission) for the column-level payloads. → see [P26-02](P26.md#p26-02)
- X-API-06 — GET /api/v1/pipeline-runs/{pipeline_id} returns the status report of 10 §4 (steps[{name, owner, lease_until, output_sha, error, ...}], readiness_gaps, objective, criticality, search, outbox) per 10, b → see [R10-12](R10.md#r10-12)
- X-API-08 — 11 §16 (and 11 §2.3, prompt 29) still list focus.AdditionProposal, focus.TwinBuild, DispatchCheck.ShiftId/Team/Rank and PlanAssignment.StandardPersonMinutesDisplay/DurationBasis as requested and 'not  → see [P26-14](P26.md#p26-14)
- X-API-09 — The focus.WorkerRun.Kind list in the schema YAML omits the worker kinds disruption_claim, reported_observation, dispatch_check and twin_build that 11 §6, 10 §5 and prompt 29 enqueue. → see [Y03-06](Y03.md#y03-06)
- X-API-10 — MCP tools must equal every read operation (11 §8, prompt 26 test_mcp_catalog_complete, prompt 03), but the 11 Gridiron read operations, registered in the same registry and enabled by default, are neve → see [P26-21](P26.md#p26-21)
- X-API-12 — For a non-enrolled player requested by a caller who may not see the card, 12 §3.4 orders the enrollment check (blocked NOT_ENROLLED) before visibility (404 PLAYER_NOT_FOUND), while prompt 28's player- → see [P28-03](P28.md#p28-03)
- X-API-13 — With Gridiron disabled every Gridiron operation answers 200 blocked GRIDIRON_DISABLED per 12 §3.4/§13, but per prompt 28 the routes do not exist and a direct call is 404. → see [P28-06](P28.md#p28-06)
- X-API-16 — GET /health/ready reports checks{repository, policy, source_head, executable_plan_head, schema_version} and five reasons per 10, but checks with schema{version, matches} and forecast_plan_head and sev → see [R10-11](R10.md#r10-11)
- X-API-17 — 15 §5.2 puts the silently missed units of the swap watch in the Team Lead view, but 11 §12.8 and prompt 27 §6.8 show them in Shift Performance; the Team Lead view and /team-lead carry no units. → see [P27-09](P27.md#p27-09)
- X-API-18 — 15 §5.3 says plan_quality_alarm is an event in the pipeline status and the Objective & Readiness panel, but the status report fields (10 §4) and the operations that panel reads (11 §7.1-7.2, §13) carr → see [P27-10](P27.md#p27-10)
- X-API-19 — 11 §6 accepts standard_revision up to 160 characters for POST /ie-reviews, but focus.IEReview.StandardRevision is nvarchar(64). → see [R11a-03](R11a.md#r11a-03)
