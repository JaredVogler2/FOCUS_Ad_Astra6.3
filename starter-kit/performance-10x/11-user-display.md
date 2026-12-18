# 11 · Reduce the time to correct, authorized rows

Follow the [shared review rules](README.md#rules-shared-by-all-prompts). Review only unless implementation is requested separately.

Follow the signed-in team-lead route and manager fleet route from context through the first drawable, fully checked result. Separate navigation latency from the time since first pull. Protect scope, role, revision and freshness before tuning queries.

## Inspect

- [Workspace boot and navigation](../../focus-app/focus/web/static/js/workspace.js#L194-L259) await context, route rendering and then swap the view. Identify the exact request chain, redundant calls and any secondary content delaying usable rows.
- [SQL choices and plan binding](../../focus-app/focus/data/read_models.py#L441-L490) select distinct teams, lines and shifts and request projection counts. Inspect actual plans and rows read for narrow and broad roles. Determine which calls occur on each route before optimizing.
- [Fleet view](../../focus-app/focus/web/plan_views.py#L478-L536) calls [dispositions](../../focus-app/focus/data/plan_reads.py#L307-L338), grouping release instants in SQL and aggregating by site day in Python. Trace the exact release-state and timezone rules.
- [Browser evidence](../../focus-app/evidence/30/board_time/README.md) measures matched rows. The [historical grade overlap study](../../focus-app/evidence/30/browser_overlap/README.md) tested another workflow. Do not substitute grade latency for schedule display.

## Design the experiment

1. Split navigation into authentication, context, selected plan binding, data queries, payload size, network, script execution, DOM update and next frame. Report API calls, SQL reads, CPU, transferred bytes, time to first valid row and time to the full expected row set. Include a new browser and a returning session.
2. Compare access plans for distinct choices, projection counts and fleet grouping. Evaluate one change at a time, such as indexes through the schema generator, a compact immutable per-plan site-day rollup or a role-scoped initial response. Charge new computation and storage to publication. Preserve independent integrity checks.
3. Reuse only demonstrably immutable data after authorization. Bind it to exact scope, grants, plan, source, timezone and revision. Recheck current dispatch state and denial on role revocation. Do not turn a prior plan, empty shell, spinner, placeholder or uncovered cost into a successful render.
4. Use authenticated Chromium with representative network latency and concurrent distinct users. Check fast route switches, aborted requests, publication during navigation, day boundaries and DST, state after projection repair, missing forecasts, a restricted lead and a manager. Verify visible data against independent expected IDs, ranks, reasons, outcomes and monetary permissions.

## Return

Show distributions for each role, cold and warm, with counts and failed observations. Report the net effect on the full clocks after charging any extra upstream work. Reject a faster first paint if valid results arrive later or expose unauthorized data.
