# Digital twin, staffing scenarios and job explanations

**December 13, 2026 · Six synthetic aircraft · No production data or external provider**

A manager can [pin a shift result](screenshots/Twin-desktop.png), [test extra capacity](screenshots/Scenario-desktop.png) and see which aircraft would move. A lead can [inspect the evidence for a job's rank](screenshots/Explanation-desktop.png). The phone views show the [twin](screenshots/Twin-mobile.png), [scenario](screenshots/Scenario-mobile.png) and [explanation](screenshots/Explanation-mobile.png). The scenario screenshots show several changes together. The [reproducible trial](rehearsal.json) changes one thing, adding one synthetic mechanic to PROD-A for the first shift on October 26.

## Try the dashboard

From `focus-app` after [installation](../../README.md#install-from-this-directory), use a fresh local runtime. Keep the environment in each terminal pointed at the same directory.

```sh
export FOCUS_MODE=fixture
export FOCUS_RUNTIME_DIR="$(mktemp -d)"
python -m focus.cli demo-run
FOCUS_ROLE=evaluator python -m focus.cli twin --build
FOCUS_ROLE=web python -m focus.cli serve --closed-demo --bind 127.0.0.1 --port 5055
```

Open the [local dashboard](http://127.0.0.1:5055/dashboard#twin) as **Manager**. Select PROD-A, October 26, shift 1. Pin that revision to compare with a later correction. Run the following workers in separate terminals for queued requests. The evaluator refreshes the twin after a publication or change in performance evidence. The app handles scenarios and explanations.

```sh
FOCUS_ROLE=evaluator python -m focus.cli worker --role evaluator --loop --closed-demo
FOCUS_ROLE=app python -m focus.cli worker --role app --loop --closed-demo
```

Under **Scenario**, add capacity and inspect the two validation receipts, commitment counts, travel, overtime, delivery dates and cost deltas. As **Lead PROD-A**, open the team view, recheck dispatch readiness, select actions and request an explanation. A later readiness check can invalidate the ranking. Refresh the evidence before acting.

## Closed shift

| Measurement | Observed in the trial |
| --- | --- |
| Earned standard time | 242 minutes across three teams against 1,248 expected. PROD-A accounted for 240 against 730. These minutes alone do not determine the performance score. |
| Expected work | 1,068 original minutes plus 180 approved minutes for the closed shift |
| Executable plan across the displayed horizon | 1,713 standard person-minutes and 1,758 duty minutes with zero virtual duty |
| Conditional forecast | 2,238 standard person-minutes and 2,298 duty minutes including 90 virtual minutes |
| Inventory | 19 jobs with one unknown. A line's inventory describes its state at the cut. Date filters select effort in the requested shifts. |
| Reconciliation | 26 cells and 18 successful checks against plan, duty, evaluations and frozen recognition. Time passing changes the displayed station age without rewriting recognition. |

A missing build returns `TWIN_NOT_BUILT`. If a check fails the display withholds totals. An exact replay reuses the request. A revised team evaluation changes the build key even at the same observation cut. The earlier build stays available by key under the same scope rules. Publication and evaluation do not wait for this supplemental worker.

## Acceptance evidence

| Case | Observed behavior |
| --- | --- |
| A64 | Each applicable virtual support pool has ten distinct synthetic workers. Forging an executable crew with a virtual worker fails independent check V5. Forecast duty stays separate. |
| A65 | Both isolated candidates passed validation with zero violations and zero required skips. The [replay](replay.py) compares canonical publication bytes and revision identifiers before and after. It excludes only the additional validator receipts in the shared fixture slot. Cancellation, timeouts, a changed head, a mismatched census and actor revocation are tested. |
| A66 | Deterministic explanations preserve the server's action order. Mock and recorded responses for the same two actions validate against exact facts and produce the same response hash. The optional provider cannot change ranking or publish a plan. |
| A67 | Tests cover malformed output, instructions in facts, missing credentials, TLS errors and timeouts. A failure discards the entire response. The deterministic result remains available with a failure code. Live BCAI is disabled pending OD-18. |
| A167 | Authenticated posts return HTTP 202. Payload readers and provider calls were instrumented to fail during the request. The worker rechecks authority and the latest team dispatch before returning results. |
| A168 | Authenticated twin reads use stored display rows, including when payload decoders are disabled. Restricted teams see their own cells. Reconciliation failure suppresses numbers and a role without price access receives no prices. |

The [scenario change rules](../../focus/analytics/scenario_changes.py) allow virtual staffing, forecast arrival, duration statistic, daily rate, calendar day, travel time and task priority. A forecast change cannot edit a confirmed receipt. A cost difference is computed from both exact prorated values before rounding. Where either delivery remains unknown the difference stays unknown, with reasons. A what-if result has no publication path.

In the one-mechanic trial, both candidates kept 24 commitments and merged six. Their additional validation receipts were the only excluded data in the publication comparison. The [protected hashes](rehearsal.json) matched. On a four-CPU, 16 GiB runner, one attempt reached the 30-second solver cutoff while several test suites competed for CPU. A repeat with the same budget and fewer competing tests completed the scenario command in 29.597 seconds. The timing depends on load.

The 84 distinct analytics cases passed across the focused test runs, including the TLS test using a loopback listener. A separate regression selection passed 79 tests. The stale-data browser case originally suppressed reconciled results. After correction all 168 view states and the focused twin test passed. A stale envelope preserves independently checked values with a warning. Missing or failed reconciliation withholds the affected figures.

## Rejection checks

Each row groups test inputs that produce the same first failure. See the [validator cases](../../tests/unit/test_explanations.py) and [worker cases](../../tests/integration/test_explanation_worker.py).

| Inputs | Failure |
| --- | --- |
| Forged candidate, reason, evidence reference or entity, and a different order or subset of valid actions | `UNKNOWN_ID` |
| Rank 211, another action's rank, invented crew count in either order, added 15 cents, cost used as minutes, changed daily cost, changed numeric claim or numeric text | `UNGROUNDED_NUMBER` |
| Unsupported readiness, another job in prose, instruction to promote work, null replacing a known claim | `NARRATIVE_UNGROUNDED` |
| URL, HTML, newline, instruction override in a summary or in supplied evidence | `INJECTION_DETECTED` |
| Wrong unit or uncertainty, boolean replacing a number, decimal replacing an integer, unknown version, extra or duplicate fields, invalid encoding, trailing values, wrong container or length limit | `SCHEMA_INVALID` |
| NaN, positive or negative infinity | `NONFINITE` |
| Missing provider configuration or a slow loopback endpoint | `PROVIDER_UNAVAILABLE` or `TIMEOUT` |
| Live provider selected without approval | `BCAI_NOT_APPROVED` during preflight |

## Reproduce the checks

```sh
python -m evidence.29.replay > /tmp/focus-analytics.json
python -m pytest -q tests/unit/test_twin_reconciliation.py tests/unit/test_scenarios.py tests/unit/test_explanations.py
python -m pytest -q tests/integration/test_twin_scenarios.py tests/integration/test_explanation_worker.py tests/integration/test_analytics_views.py
python -m pytest -q tests/ui/test_analytics_ui.py tests/ui/test_views.py tests/ui/test_contrast.py
bash tools/verify_analytics_schema.sh
bash evidence/29/verify_sql.sh
```

The replay creates its own signed demo. It uses the requested 30-second budget for the two solves. Run it without competing benchmark loads. Its elapsed time includes command setup and readback. Identifiers derived from signing time can change between runs. Compare the two protection hashes within the same run.

The disposable SQL Server 2022 rehearsal uses separate roles and a local synthetic source. Both publication events converge on the same 18-cell build before the closed-shift evaluation. Only the evaluator can insert twin builds and cells among the four roles checked. A lead read a deterministic explanation without prices. Both scenario candidates validated and the source and published heads stayed fixed. Schema upgrade 12 adds the typed display payload. It refuses preexisting legacy builds that lack the required evidence. Versions 1–11 retain their recorded checksums.

The [50-aircraft test](../26/fleet/README.md) used 5,000 jobs. This dashboard trial does not establish timing at 325,000–375,000 jobs or readiness for live use.
