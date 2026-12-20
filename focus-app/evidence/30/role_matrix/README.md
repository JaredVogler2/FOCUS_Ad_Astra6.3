# Signed-in role and state checks

These tests run with synthetic data on loopback in Chromium with reduced motion and a 900 px viewport height. The [role catalog](../../../tests/ui/check_workflows.py) pairs the 11 FOCUS identities with their workflows. It checks scope, identity, inbox access, withheld economics, browser errors, external requests, layout facts, contrast and keyboard focus. [Gridiron](../../../tests/ui/gridiron_matrix.py) uses the published demonstration season with player and team lead identities. Each role opens each league view. The leaderboards remain gated and a lead starts at the roster link on the personal page.

The [state matrix](../../../tests/ui/test_states.py) serves controlled envelopes to the real renderers. It covers ready, loading, empty, stale, blocked, unknown and error responses for each of 25 views. The [rollup checks](../../../tests/ui/test_pooled.py) exercise the early summary, delayed jobs, loss of access, revised inputs, retry and cancellation. The [parity reader](../../../tests/ui/test_layout_parity.py) holds real requests until each summary is visible and compares complete rows after release. No fixed sleeps synchronize these checks. A width or skin alone does not verify a physical device or assistive technology.

## Development observations

On a test worktree based on `dd9dd28`, the FOCUS visit matrix and delayed parity passed (two tests, 632 role visits). Both league identities and the state suite passed (19 tests, 128 league checks and 1,400 view/state combinations). The first expanded period test run failed collection due to an indented import. After correction, all 72 selected period checks passed. These intermediate results precede the final test change that opens each Gridiron page at its target width, verifies its session and logs a restricted evidence record in JUnit. Lint passed and 212 UI tests collected. The fresh suite is required to verify the final revision.

From a clean checkout with the locked verification environment and its Chromium binary, start a private report outside the checkout.

```sh
PYTHONDONTWRITEBYTECODE=1 PYTHONHASHSEED=2136 python -m pytest -q -s --tb=short -p no:cacheprovider tests/ui --junitxml="$out/ui-verified.xml"
```

Keep raw reports and server logs private. The suite properties include the synthetic role, route, layout, width, measured state, overflow, keyboard result and fact digest. They exclude personal identifiers, request payloads, credentials and exception details.
