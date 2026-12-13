# Gridiron in the authenticated workspace

**December 13, 2026 · Synthetic data only**

The optional league shows what happened to a team's week when new evidence arrived. Open [Week 8](screenshots/gridiron-league-ios-1280.png), select [a team](screenshots/gridiron-team-classic-1280.png) and follow its earlier revision. The [replay](screenshots/gridiron-game-ios-1280.png) follows a specific game revision. The weekly worker owns all game results. Nothing in a game can change a dispatch decision, schedule objective, obligation, excusal or employment decision.

## Try the league

From `focus-app`, after [installation](../../README.md#install-from-this-directory), use the synthetic week history and a fresh scratch directory. This demonstration is independent of the six-aircraft or 50-aircraft manufacturing trials.

```sh
export FOCUS_MODE=fixture FOCUS_GRIDIRON_ENABLED=true
export FOCUS_RUNTIME_DIR="$(mktemp -d)"
export FOCUS_ROLE=gridiron
python -m focus.cli gridiron-league --setup fixtures/gridiron/demo_league.json
python -m focus.cli gridiron-week --closed --as-of 2026-10-22T12:00:00Z
python -m focus.cli gridiron-week --closed --rebuild --as-of 2026-10-23T12:00:00Z
python -m focus.cli gridiron-week --closed --as-of 2026-11-15T12:00:00Z
export FOCUS_ROLE=web
python -m focus.cli serve --bind 127.0.0.1 --port 5055
```

Sign in locally as **Gridiron player** and open the [league](http://127.0.0.1:5055/dashboard#gridiron-league?week=8) or the [Classic replay](http://127.0.0.1:5055/dashboard/classic#gridiron-game?week=8). Select **Gridiron team lead** to inspect authorized synthetic player links on the Riveters team. The optional routes disappear when the switch is off. A league with no frozen history shows an explanation. The automated review uses an injected 2026-11-15 12:00 UTC display clock. The normal demo server has its own fixture clock.

## Observations

| Case | Expected | Observed |
| --- | --- | --- |
| A91 | Isolate the game from production work | Eleven optional authenticated GETs appear in the app registry, routes and OpenAPI. The MCP catalog is unchanged. The baseline scheduling, evaluation and recognition exercises agree byte for byte with the package enabled, disabled and removed. |
| A92 | Restrict player evidence, team details and leaderboards | Self and scoped lead can open the Riveters player's card. Other subjects get the missing-player 404, even for an opted-out player. The opted-out player sees NOT_ENROLLED at the applicable cutoff. Other teams receive summaries with DETAIL_OUT_OF_SCOPE. No cross-team individual ranking is available. A synthetic policy test withheld the unconfirmed league and blocked individual cards in team-only mode. |
| A93 | Distinguish missing evidence, neutral weeks and unplayed games | Volt in Week 6 has no numeric rating. The game is withheld and counted in the not-played column. Torque in Week 4 shows the neutral carry-forward explanation. The six-team season has 33 fixtures, 31 played. A separately generated five-team league checks the bye and dynamic counts. |
| A95 | Readable colors, boundaries and jersey ink, local assets only | [43 static pairs and six jersey pairs](contrast_static.json) passed. Wing uses black at 4.945 to 1. [Rendered checks](contrast_rendered.json) covered 25,600 text samples, 1,416 control boundaries, 784 outlines and 3,112 focus samples. The [network log](network.json) reports 126 page requests and zero off-origin requests. |
| A101 | Mark every game reply and view | Ready, unknown and blocked data carry the game-only marker, false employment flag, policy status and mode. The browser scans text, labels, titles and alternative text for forbidden words and unexpanded templates. |
| A107 | Preserve the earlier view after corrections | Week 8 revision 1 remains reachable alongside revision 2. Earlier team cards show their own proofs. No selected Week 5 history contains a later week. An unchanged pairing retains the same play log. |
| A108 | Preserve replay access across input methods and motion preferences | Both directions of possession, accessible field names, text replay, keyboard stepping and restart, announcements, focus return and reduced-motion behavior passed. |
| A109 | Match team attributes to their underlying receipts | The 78 team, week and revision combinations were checked against recorded measures and six reconciliation checks per proof. |

The [browser matrix](check_workflows.json) covers eight views across two layouts at 375, 390, 820 and 1,280 pixels. All 64 visits passed without page overflow, console failures or layout data mismatches. The [40 screenshots](screenshots/) include both extra widths for Gamecenter and Team. These are automated Chromium checks. Native-device and assistive-technology review remains open.

## Repeat the checks

Run from the same environment after preparing the season above. The tests can also create a temporary season when the reuse setting is unset. The SQL command requires Docker and builds a separate disposable database.

```sh
export FOCUS_TEST_LEAGUE_DIR="$FOCUS_RUNTIME_DIR"
python -m pytest -q tests/unit/test_gridiron_serializers.py tests/integration/test_api_gridiron.py
python -m pytest -q tests/integration/test_gridiron_reads.py tests/integration/test_gridiron_games_api.py -m 'not sqlserver'
python -m pytest -q tests/ui/test_gridiron_views.py tests/ui/test_gridiron_contrast.py tests/ui/test_gridiron_field.py tests/ui/test_gridiron_card_views.py
python tests/ui/check_workflows.py --views gridiron --layouts ios,classic --widths 375,390,820,1280 --out evidence/28/
python -m pytest -q tests/ui/test_contrast.py tests/ui/test_views.py
python -m pytest -q tests/unit/test_score_properties.py tests/integration/test_performance_rollup.py
bash evidence/28/verify_sql.sh
```

The serializer and HTTP gate passed 15 tests. The league UI passed 22 and the existing operations views passed eight with the league enabled. The two scoring suites passed 42 tests after the dashboard began obtaining the exact formula weights from the scoring module in one call. The scoring formula is unchanged.

The [SQL harness](verify_sql.sh) installs the test database and publishes one synthetic week with the worker role. All 11 endpoints matched the file implementation for status, reasons and projected data under a restricted reader. The comparison excludes request metadata and session-bound cursors. Additional checks cover an unfrozen week, blocked receipts, a public team summary, exact scope and an inaccessible player. The full season browser matrix used local file storage.

The [specification corrections](../../docs/execution/spec_conflicts/corrections/prompts_28_GRIDIRON_UI_md.md) govern visibility before enrollment, earlier revisions, unknowns and game-only labels. Live league authorization and personal data decisions remain open under OD-20 and OD-19. The game has no bearing on the [15-minute fleet target](../26/fleet/README.md), which still requires a production-density synthetic run.
