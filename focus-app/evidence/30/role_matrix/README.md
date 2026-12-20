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

## Clean browser run

At [802f0c7](https://github.com/JaredVogler2/FOCUS_Ad_Astra6.3/commit/802f0c73b33d392552ad0ad8f6c8697cbe63adc6), all [212 tests in 22 modules](tests.json) passed without errors or skips in 1,321.32 seconds of pytest time. The [95 role and view combinations](visits.json) each produced the same digest, state, keyboard result and applicable fact count at 375, 390, 820 and 1280 px in iOS and Classic. All 760 visits passed with zero horizontal overflow. Focus moved to a visible first control on 736 visits and remained on the heading on 24 visits without a control.

| Signed-in visits | Ready | Unknown | Blocked | Empty | Total |
| --- | ---: | ---: | ---: | ---: | ---: |
| FOCUS | 416 | 112 | 88 | 16 | 632 |
| Gridiron player | 56 | 0 | 8 | 0 | 64 |
| Gridiron team lead | 48 | 0 | 16 | 0 | 64 |

The 112 blocked visits include withheld economics, restricted personal views and gated leaderboards. Empty and unknown remain distinct. The 68 [rollup tests](../../../tests/ui/test_pooled.py) include eight checks of the early summary during a delayed job response, 16 access losses, 24 changes to the underlying result, eight cancellations and eight detail retries. Four more [parity cases](../../../tests/ui/test_layout_parity.py) compare delayed rows once the requests settle. The view-state test runs through two entry points. Count the 1,400 distinct combinations once. This browser run covers synthetic loopback sessions. It cannot verify GovCloud identities, a hardware device, a screen reader, or elapsed time from the first pull to the 135,000-job displays.

To regenerate restricted evidence, point `reducer` at this directory's [receipt.py](receipt.py) and run from the clean test checkout's `focus-app/`. The output directory must be new.

```sh
PYTHONPATH="$PWD" python "$reducer" "$out/ui-verified.xml" "$out/ui-safe"
```

[Receipt tests](test_visit_receipt.py) check the file links, totals, exclusion of extra fields, and rejection of missing, duplicated, failed, unrecognized or inconsistent visits. An initial lint check requested a literal dictionary in the test. After that correction lint and all 14 tests passed.
