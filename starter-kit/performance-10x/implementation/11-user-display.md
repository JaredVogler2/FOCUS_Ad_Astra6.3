# 11 · Render the manager’s fleet before secondary panels finish

[Implementation rules](README.md) · [Original review](../11-user-display.md)

Implement progressive rendering for the authenticated management view. In `focus-app/focus/web/static/js/views/management.js`, `render` currently waits on a single `Promise.all` covering fleet, objective, gaps, capacity and an optional business-unit rollup. A slow secondary response delays every aircraft row. Keep the complete fleet and its warning states together.

## Split the rendering lifecycle

In `focus-app/focus/web/static/js/workspace.js`, allow a view to return an optional post-mount function. Invoke it only after the existing route token and address checks and `swap(container)`. Leave other views unchanged. Capture the navigation token, hash, abort signal and destination element in a closure. Observe all deferred promise failures without turning a failed panel into a failed primary view.

In management, await the authorized fleet response first. Preserve `present`, full metrics, outcome purpose, cutoff, coverage warnings, money permissions, all expected rows and burndown. Create stable, labeled panel slots in their original visual order. Reserve space to avoid scroll jumps. Return no callback when the primary view is unavailable.

```text
render fleet and panel slots into detached view
after successful mount
    queue objective, gaps and capacity in fixed order
    enqueue rollup only for existing all-team scope
    run at most two panel reads concurrently
    on each settlement
        discard if aborted, superseded or disconnected
        check identifiers appropriate for this panel
        place verified content or explicit panel error into its own slot
```

Reuse `optional`, `comparePlan` and `supplement` in `focus-app/focus/web/static/js/views/fleet-widgets.js`. Preserve stale-plan handling for objective and capacity. Keep historical rollup periods distinct from current plan identity. On denied access suppress privileged content and refresh authorization as appropriate. Keep a missing forecast or unknown finish visible. Never infer readiness from panel completion.

## Cost and lifetime

Between shifts retain static assets only. Each navigation uses fresh authorized context as required by the existing session flow and scoped endpoint checks. Retain no response across navigation, user change or publication turnover. Drawing N aircraft remains O(N). The primary dependency shrinks from the slowest of up to five responses to fleet alone. If delaying all secondary fetches slows full completion, compare an arm that starts authorized requests eagerly and defers only their rendering. Measure whether delayed secondary calls extend overall completion.

## Verify and decide

Run from `focus-app/` with Chromium available.

```sh
python -m pytest -q tests/integration/test_plan_views.py tests/ui/test_management_views.py tests/ui/test_early_team_board.py
```

Add Playwright tests withholding each supplement until all fleet rows are drawable. Release responses out of order, abort navigation, switch roles, publish a replacement and return a forbidden panel. Assert exact visible aircraft, costs, warning states, accessibility, focus and final panels in both layouts. Compare first complete fleet frame, last panel, team-lead timings and both end-to-end clocks with matched network delay and concurrent users. Require faster validated fleet rows without slower full completion or lost checks. Restore the original render path via the experiment switch on regression.
