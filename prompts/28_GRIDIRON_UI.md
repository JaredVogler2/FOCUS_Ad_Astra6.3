# Prompt 28 — Gridiron III: cards, gamecenter and standings UI

> Stage 28 of 31 · **Needs:** 25 (frozen ratings, games, standings, awards), 26 (operation registry, envelope, scope,
> shell), 27 (widgets, charts, browser matrix, contrast harness) · **Produces:** the read-only `/api/v1/gridiron/*`
> operations, the eight `gridiron-*` views in both FOCUS layouts (league, schedule, standings, team card with receipts,
> gamecenter with an accessible field replay, gated player and leaders views, about), the scoped `.gridiron` theme with
> verified contrast for every color and jersey, and the UI evidence · **Requirement IDs:** C61, C62, C65 · **Acceptance
> cases:** A92, A95 (and the proposed A108 in `docs/reference/12_GRIDIRON.md` §16)

## 1. Why this stage matters

This is where people meet Gridiron, so this is where its promises are either kept or broken in public. A team must be
able to open its card and trace every attribute rating to the canonical FOCUS minutes and jobs behind it; a fan must be
able to replay any game play by play, by mouse, keyboard or screen reader; nobody may see another person's card or an
individual leaderboard; nothing may ever read as a performance score; and every color — including each franchise's
jersey number on its own color — must be readable. The prototype loaded external fonts, carried company-branded color
tokens, shipped a jersey ink below AA, printed a template placeholder literally, mislabeled a week value as an average,
drew every offense attacking the same way, sorted the box score in the browser with its own formula, leaked future weeks
into player history, and kept autoplay running under reduced motion (L-56, C-22, C-33…C-43). This stage builds the
read-only API and the views from frozen rows only, inside the FOCUS shell, with the same tests every FOCUS view passes.

## 2. Read first (exact files and sections in this repository)

| Read | Why |
| --- | --- |
| `docs/reference/12_GRIDIRON.md` §1 (G3, G8–G11), §3.4, §13, §14, §16 | Vocabulary, gates and visibility, operations and `data` shapes, views, tokens, contrast table, field, behavior, cases |
| `docs/reference/11_UI_AND_API.md` §3 (grants, scope), §4 (registry), §5 (envelope, errors, pagination), §9 (tokens, shells, breakpoints), §10 (data states), §11 (workspace, view registry) | The shell and contracts Gridiron plugs into |
| `prompts/26_WEB_SHELL_AND_API.md` §4–§6 and `prompts/27_OPERATIONAL_DASHBOARDS.md` §4–§6, §9, §11 | Registry, serializers, read models, view modules, widgets, browser matrix, contrast harness, evidence layout |
| `docs/sql/14_gridiron.md` and `sql/programmability/08_gridiron.sql` (read views) | The rows the API serves |
| `docs/reference/13_ACCEPTANCE_CATALOG.md` — C62, C65, A69, A92, A95 | Cases |
| `docs/reference/03_POLICY_REGISTRY.md` §4a (`gridiron.player_cards.*`, `gridiron.individual_leaderboard.enabled`, `gridiron.forbidden_terms`, `gridiron.contrast_min_*`) | Gates and thresholds |

## 3. Inputs you can rely on (from earlier stages)

- **Stage 25:** for the `gridiron_demo` season: weeks through `CLOSED`, head rating runs (with week 8 at revision 2),
  fixtures and current results (`SIMULATED` and `RATING_UNKNOWN`), lineup slots, plays, box statistics, standings
  through every week, awards; `vLeagueWeek`, `vCurrentGameResult`, `vCurrentFranchiseRating`.
- **Stage 24:** `focus/gridiron/cards.py` (`team_card`, `player_card`, `player_card_gate`, `GAME_ONLY`), franchise
  colors with computed `InkHex`, avatars and synthetic players with call-sign aliases, demo personas `gr-player`,
  `gr-lead`.
- **Stage 26:** `focus/web/operations.py` registry, envelope helpers, scope-before-fetch, signed cursors, `views.py`
  `view_registry(settings)`, `/api/v1/context` with `gridiron{enabled, player_cards}`, the shell and hash routing.
- **Stage 27:** `views/widgets.js` (metric card, table, state card, badge, pickers), `charts.js`, `focus.css`,
  `tests/ui/check_workflows.py` (Playwright on the pre-installed Chromium), `tests/ui/test_contrast.py`.

## 4. Deliverables (exact names)

| Path | Contents |
| --- | --- |
| `focus/web/api_gridiron.py` | Registers the 11 read operations of `12_GRIDIRON.md` §13 (`get_gridiron_context`, `get_gridiron_standings`, `get_gridiron_schedule`, `get_gridiron_game`, `list_gridiron_plays`, `get_gridiron_team_card`, `get_gridiron_receipts`, `get_gridiron_player_card`, `get_gridiron_me`, `get_gridiron_leaders`, `get_gridiron_attributes`) with paths, grants (any FOCUS read grant), JSON Schemas (`additionalProperties: false`), `data_schema`, `read_models`, `mcp_tool = False`, `success_status = 200`; imported by the registry only when Gridiron is enabled. |
| `focus/web/serializers_gridiron.py` | One function per operation from rows to `data`; adds `authority`, `official_employment_grade`, `policy_status`, `league_mode`, `week{…}`; decimals as strings, unknown as `null`; server ordering (standings rank, `DisplayOrder`, play number, week). |
| `focus/data/read_models.py` (`GridironReadModels` methods) + SQL/fixture implementations | Explicit-column queries over the read views and `gridiron` tables of §7; never a `vCanonical*` view, never `SELECT *`. |
| `focus/web/views.py` (extend) | `GRIDIRON_VIEWS` = `gridiron-league`, `gridiron-schedule`, `gridiron-standings`, `gridiron-team`, `gridiron-game`, `gridiron-player`, `gridiron-leaders`, `gridiron-about` (group "Gridiron"; icon text "GR"); added by `view_registry(settings)` only when `FOCUS_GRIDIRON_ENABLED` and `gridiron.enabled`. |
| `focus/web/static/js/views/gridiron-<view>.js` × 8 | `export async function render(host, params, api)` per view (§6.4). |
| `focus/web/static/js/views/gridiron-common.js` | `teamChip`, `ratingDial` (overall with offense/defense), `attributeBar`, `statusBadge` (text + icon, never color only), `receiptTable`, `provenanceFooter`, `governanceLine`, `notPlayedCard`, `revisedChip`, `fmtRating` (string → display, `null` → "—" with `aria-label="unknown"`). |
| `focus/web/static/js/views/gridiron-field.js` | `renderField(svg, game, play, opts)` (§6.5), `Replay` controller (§6.6), text-only replay list. |
| `focus/web/static/css/gridiron.css` | `.gridiron` scope with the `--gr-*` tokens of `12_GRIDIRON.md` §14.2; both layouts; breakpoints of `11_UI_AND_API.md` §9.3; reduced motion. |
| `tests/integration/test_api_gridiron.py`, `tests/ui/test_gridiron_views.py`, `tests/ui/test_gridiron_contrast.py`, `tests/ui/test_gridiron_field.py`, `tests/unit/test_gridiron_serializers.py`, extensions of `tests/ui/check_workflows.py` and `tests/ui/test_contrast.py` | §9 |
| `evidence/28/` | `check_workflows.json` (Gridiron views × layouts × widths), screenshots, contrast report, `REPORT.md` |

## 5. Rules (normative)

1. MUST register every Gridiron route through the one operation registry; MUST NOT add a route outside it; every
   operation is `GET`, read-only, and not an MCP tool. (C61)
2. MUST serve only frozen rows through the read views and tables of §7; MUST NOT call the engine, the rating code or any
   `vCanonical*` view on a request; a week that is not frozen returns `status: unknown` with `WEEK_NOT_FROZEN`. (C61)
3. MUST put `authority: "GAME_ONLY"`, `official_employment_grade: false`, `policy_status` and `league_mode` in every
   `data`, and show the governance line "Gridiron · game only · <policy status> · <league mode> · not an employment
   evaluation" in every view footer. (C61)
4. MUST NOT use the words in `gridiron.forbidden_terms` in any key, label, tooltip, alt text, aria name or message;
   football totals are "points", ratings are "team rating", "offense rating", "defense rating", "attribute rating",
   "fit"; MUST NOT place a Gridiron figure in the same tile as a FOCUS score. (C61)
5. MUST answer every player endpoint through `player_card_gate`: `blocked` with `PLAYER_CARDS_DISABLED` in live mode
   while OD-19 is open, `NOT_ENROLLED` for players without an effective opt-in, `404 PLAYER_NOT_FOUND` when the caller is
   neither the player nor a team lead of the player's team. Fixture mode shows synthetic players only. (C62, A92)
6. MUST answer `get_gridiron_leaders` with `blocked` `INDIVIDUAL_LEADERBOARD_DISABLED` while
   `gridiron.individual_leaderboard.enabled = false`; MUST NOT show any cross-team individual ranking anywhere. (C62, A92)
7. MUST show team summaries (status, overall/offense/defense rating) league-wide but attribute details, measure receipts
   and feed receipts only to callers whose team scope covers the franchise (or broad grants); others see
   `DETAIL_OUT_OF_SCOPE` in place of the details. (C62)
8. MUST limit every history (team ratings, player ratings, results) to weeks ≤ the selected week. (C62)
9. MUST render `null` as "—" with an accessible "unknown" name and the reasons with their next action; MUST NOT render 0,
   an empty cell meaning 0, or a placeholder number for unknown; neutral shows "No planned work this week — ratings
   carried forward"; `RATING_UNKNOWN` shows "Not played — ratings withheld for <team> (<reason>)". (C63, A93)
10. MUST let the server order and compute everything (standings, box statistics, plays, award winners, counts); the
    browser formats and lays out only. (C61, C-22)
11. MUST derive every count shown (weeks, games, franchises, playoff slots) from the API; no number is hard-coded in the
    views. (C-37)
12. MUST render with `var(--font)` / `var(--mono)` and the `--gr-*` tokens inside `.gridiron`; MUST NOT request any
    external font, script, image, style or analytics endpoint; MUST NOT carry a company name or brand token. (C65, C-33,
    C-34)
13. MUST meet WCAG 2.2 AA against the colors actually rendered: text ≥ 4.5:1 (large ≥ 3:1), meaningful graphics and UI
    boundaries ≥ 3:1; jersey numbers and any text on a franchise color use `InkHex`; every team swatch, dot and tile has a
    2 px `--gr-ink` outline; a team color is never the only carrier of meaning. (C65, A95)
14. MUST draw the field per `12_GRIDIRON.md` §14.3 with the offense attacking toward the opponent's end zone (mirrored for
    the away offense) and an `aria-label` naming offense, defense, down, distance and spot; the text play list is the
    equivalent content. (C65, C-43)
15. MUST keep replay autoplay off under `prefers-reduced-motion: reduce`, announce the current play through a polite live
    region, offer a text-only replay mode, and support keyboard stepping (←/→), play/pause (Space) and restart (Home).
    (C65)
16. MUST use native `<details>`/`<summary>` for drilldowns and accessible dialogs (focus trapped, Escape and scrim close,
    focus returned); all targets ≥ 44 × 44 px on touch layouts. (C65)
17. MUST render every Gridiron view in the iOS and Classic layouts at 375, 390, 820 and 1,280 px without horizontal page
    scroll, with identical data in both layouts. (C65, A69, A108)
18. MUST label values exactly ("week team rating", never "average" for a week value); MUST render templates through the
    tested helper so no literal `${` reaches the page. (C-41, C-42)
19. MUST show revisions: a result or rating revised after a FOCUS correction carries "revised from revision n" with a link
    to the earlier revision; earlier revisions remain viewable. (C63)
20. MUST show the provenance footer in the gamecenter: engine version, seed, play-log hash, lineup hash, rating run and
    revision; and in the team card: rating run, revision, `ReconciliationSha` and the canonical status consumed. (C64)
21. MUST hide the Gridiron views, routes and nav group entirely when Gridiron is disabled, leaving every other view and
    response byte-identical. (C61, A91)

## 6. Algorithms and data flow

### 6.1 Request flow

```text
GET /api/v1/gridiron/franchises/{id}?week=7
→ registry → auth/scope (stage 26) → handler → GridironReadModels (explicit columns) → serializers_gridiron.team_card
→ envelope {status, policy_id, as_of_utc, data{authority, official_employment_grade, policy_status, league_mode, week, …}, reasons}
```

### 6.2 Team card serializer

```python
def team_card(ctx, franchise_id, week_number):
    wk = rm.league_week(ctx.league_id, week_number) or not_found("WEEK_NOT_FOUND")
    if wk.state in ("UPCOMING", "OPEN"): return envelope(status="unknown", reasons=[reason("WEEK_NOT_FROZEN")])
    fr = rm.franchise_rating(wk.current_rating_run_id, franchise_id) or not_found("FRANCHISE_NOT_FOUND")
    data = {**GAME_ONLY, "policy_status": wk.policy_status, "league_mode": wk.league_mode, "week": week_block(wk),
            "summary": {"status": fr.status, "overall": dec(fr.overall), "offense": dec(fr.offense),
                        "defense": dec(fr.defense), "canonical_status": fr.canonical_status, "reasons": split(fr.reason_codes)},
            "history": rm.franchise_history(franchise_id, through_week=week_number),          # ≤ selected week
            "roster": rm.roster_aliases(wk.season_id, franchise_id, week_number)}             # alias, position, kind
    if in_team_scope(ctx, fr.focus_team):
        data["attributes"] = [attribute_block(a) for a in rm.franchise_attributes(wk.current_rating_run_id, franchise_id)]
        data["receipts_ref"] = f"/api/v1/gridiron/franchises/{franchise_id}/receipts?week={week_number}"
    else:
        data["attributes"] = None; add_reason("DETAIL_OUT_OF_SCOPE")
    status = "unknown" if fr.status == "UNKNOWN" else "ready"
    return envelope(status=status, data=data, reasons=reasons_for(fr))
```

`attribute_block` returns `{code, name, measure, status, weight, raw, sample, sample_unit, prior, rating, reason}`
(weights as strings, unavailable attributes with `rating: null` and their reason).

### 6.3 Player card gate

```python
def get_player_card(ctx, player_id, week):
    if (r := player_card_gate(ctx.league, ctx.policy, ctx.settings)) is not None:  # GRIDIRON_DISABLED | PLAYER_CARDS_DISABLED
        return envelope(status="blocked", reasons=[reason(r)])
    p = rm.player(player_id)
    if p is None or not (ctx.person_token == p.identity_token_hash or is_team_lead_of(ctx, p.franchise_team(week))):
        raise NotFound("PLAYER_NOT_FOUND")                                        # same answer as a missing player
    if p.status_at(week) == "EXCLUDED": return envelope(status="blocked", reasons=[reason("NOT_ENROLLED")])
    return envelope(status="ready", data=player_block(p, week))                  # history ≤ week
```

### 6.4 Views

| View | Layout and widgets |
| --- | --- |
| `gridiron-league` | Hero (season · week · state chips · mode · policy status), "This week" fixture cards (result, not-played card, revised chip, link to gamecenter), standings snapshot (top rows + link), team ratings table (rank by overall as returned, status badge, chip), playoff picture (seeds), governance line |
| `gridiron-schedule` | Week sections (phase, state), fixture rows with result or "Not played"; counts from the API |
| `gridiron-standings` | Table: rank, team chip, played, W, L, T, NP, PF, PA, diff (sign shown as text "+12"/"−4", color only reinforcing), league points, win % ("—" at 0 played), seed; tie-break note |
| `gridiron-team` | Rating dial (overall + offense/defense), status and reasons, 8 attribute bars (status badge, weight, prior → rating with delta text, reason for neutral/unknown/unavailable), per-measure receipt table (measure, numerator label = value, denominator label = value, unit, raw as %, sample, source object, rows, digest prefix), feed receipt table, history line chart (`charts.js`, ≤ week, values table), roster by alias/position/kind, lineup of the week, method box ("Ratings come from this team's canonical FOCUS facts for the week, pooled; not a score; not an employment evaluation") |
| `gridiron-game` | Result header (teams, points, final/overtime/tiebreak text), field replay (§6.5–6.6), play list (number, quarter, clock, down & distance, description; click/Enter jumps), box statistics (server order; tabs Offense/Defense/Special), lineups (alias, position, jersey, avatar/person label, two-way flag), provenance footer |
| `gridiron-player` | Gate result first; when allowed: overall (or provisional/excluded state), attribute bars, position fits table, history ≤ week, privacy note "visible only to you and your team lead" |
| `gridiron-leaders` | Blocked card while the flag is off; when on: alias, team chip, MVP points, games — football statistics only |
| `gridiron-about` | Attribute catalog from `get_gridiron_attributes` (code, name, measure, formula text, weight, availability, reason), status legend, data sources, governance |

### 6.5 Field geometry (SVG `viewBox 0 0 1000 525`)

```text
dir = +1 if possession is home else −1                     # home end zone drawn at x 0..100, away at 900..1000
x(y) = 100 + 8·y if dir == +1 else 900 − 8·y                # y = yard line from the offense's own goal line
LOS x = clamp(x(yard_line), 120, 880); first-down x = x(min(100, yard_line + distance)) (none on tries/kickoffs)
offense marker x = clamp(LOS − dir·Δ, 110, 890) with Δ: QB 58, RB 96, WR 14, TE 20, OL 4 (− (i % 3)·4); y from the slot table
defense marker x = clamp(LOS + dir·Δ, 110, 890) with Δ: DL 22, LB 58, DB 100 (+ (i % 2)·4); y = 75 + (i·36) % 385
ball path: quadratic from LOS to x(end_yard_line) (same perspective), dashed; active markers r 19, others r 14
```

Each marker is `<g role="img" aria-label="<alias>, <position>, <team short name>">` with the halo, the franchise fill,
the white stroke and the jersey number in `InkHex`. End zones carry the short name in `InkHex`. Yard numbers are drawn at
full opacity; decorative stripes and the watermark are `aria-hidden`.

### 6.6 Replay controller

```text
state: index (0..n−1), playing (bool); reduced = matchMedia('(prefers-reduced-motion: reduce)').matches
play():  if reduced → do nothing but focus the "Next play" button and announce "Autoplay is off (reduced motion)"
         else every 750 ms index += 1 until n − 1
render(index): field + caption "Play i of n · Qq · m:ss" + live region (aria-live=polite) "<description>"
keys: ← previous, → next, Space play/pause, Home restart; buttons have accessible names; Escape closes dialogs and pauses
text mode: <ol> of every play (description, quarter, clock, points after); toggled by "Text replay"
```

### 6.7 Contrast verification

`relative_luminance` and `contrast_ratio` per WCAG 2.x. Static: every `--gr-*` foreground/background pair of
`12_GRIDIRON.md` §14.2, every franchise color with its `InkHex` (≥ `gridiron.contrast_min_text`), every swatch outline
against its background (≥ `gridiron.contrast_min_graphics`), field elements against both turf stripes. Dynamic (Playwright,
every Gridiron view × layout × width): for each visible text node inside `.gridiron`, the computed color against the
effective background (walk ancestors, composite alpha) ≥ 4.5 (≥ 3 for ≥ 24 px or ≥ 18.66 px bold); for each input,
button and focus ring boundary ≥ 3. Failures list selector, colors and ratio.

## 7. SQL Server objects (read side; `focus_app_reader`)

| Object | Serves |
| --- | --- |
| `gridiron.vLeagueWeek` | Context, week blocks, gates (`PlayerCardsEnabled`, `PublicIndividualLeaderboards`, policy status) |
| `gridiron.Franchise`, `gridiron.SeasonFranchise` | Names, short names, colors, inks |
| `gridiron.vCurrentFranchiseRating`, `gridiron.FranchiseAttribute`, `gridiron.MeasureReceipt` (SubjectKind `FRANCHISE`), `gridiron.FeedReceipt`, `gridiron.RatingRun` | Team cards, receipts, history, revisions |
| `gridiron.Fixture`, `gridiron.vCurrentGameResult`, `gridiron.GameResult` (all revisions), `gridiron.LineupSlot`, `gridiron.Play`, `gridiron.BoxStat` | Schedule, gamecenter, plays (keyset by `PlayNumber`) |
| `gridiron.StandingRow`, `gridiron.Award` | Standings, playoff picture, awards |
| `gridiron.Player`, `gridiron.RosterEntry`, `gridiron.Enrollment`, `gridiron.PlayerRating`, `gridiron.PlayerAttribute`, `gridiron.PlayerPositionFit` | Aliases and positions; player cards only behind the gate |

Never: `gridiron.vCanonical*`, `gridiron.vEvaluateWatermark`, any `focus` payload column. Docs:
[`docs/sql/14_gridiron.md`](../docs/sql/14_gridiron.md).

## 8. Failure behavior and reason codes

| Situation | Response |
| --- | --- |
| Gridiron disabled | Routes and views absent (404 for a direct call); the context reports `gridiron.enabled = false` |
| Live league not confirmed | `blocked` `GRIDIRON_LIVE_NOT_CONFIRMED` on every Gridiron operation |
| Week not frozen | `unknown` `WEEK_NOT_FROZEN` with the expected cutoff |
| Franchise `UNKNOWN` | `unknown` with its reasons (e.g. `RECONCILIATION_FAILED:R1`, `DEFECT_FEED_NOT_CERTIFIED`, `SHIFTS_NOT_SCORED: 1 of 14`) and next actions; summary values `null` |
| Franchise `NEUTRAL` | `ready`; summary values present; reason `NO_PLANNED_WORK` shown as information |
| Details outside team scope | `ready` with `attributes: null` and `DETAIL_OUT_OF_SCOPE` |
| Player gate closed | `blocked` `PLAYER_CARDS_DISABLED` / `NOT_ENROLLED`; not visible → 404 `PLAYER_NOT_FOUND` |
| Leaderboard flag off | `blocked` `INDIVIDUAL_LEADERBOARD_DISABLED` |
| No fixtures in a week | `empty` (certified empty, e.g. a bye-only week) |
| Unknown ids | 404 `FRANCHISE_NOT_FOUND`, `FIXTURE_NOT_FOUND`, `WEEK_NOT_FOUND`, `PLAYER_NOT_FOUND`; bad query 400 `INVALID_PARAMETER` |

Each reason carries `next_action` text, e.g. `DEFECT_FEED_NOT_CERTIFIED` → "The defect-evidence producer must certify the
feed for this week (OD-15); ratings appear on the next run."

## 9. Tests to write

| Test | GIVEN / WHEN / THEN | Case |
| --- | --- | --- |
| `test_gridiron_operations_registered` | Registry, OpenAPI and routes agree; 11 GET operations; none is an MCP tool; disabled Gridiron → no routes, other responses byte-identical | A91 |
| `test_game_only_fields_everywhere` | Every Gridiron response has `authority = GAME_ONLY`, `official_employment_grade = false`, `policy_status`, `league_mode` | A101 |
| `test_ui_vocabulary` | Crawl every Gridiron view in both layouts → no forbidden term in text, attributes, aria names or titles | A101 |
| `test_player_cards_blocked_live` | Live mode, OD-19 open → player and me endpoints `blocked` `PLAYER_CARDS_DISABLED`; team cards `ready` | A92 |
| `test_player_card_visibility_fixture` | `gr-player` sees own card; `gr-lead` sees Riveters cards; another subject → 404; an opted-out player → `NOT_ENROLLED` | A92 |
| `test_no_individual_leaderboard` | Leaders `blocked`; no view or response ranks individuals across teams | A92 |
| `test_team_detail_scope` | A reader without the Riveters team in scope → summary only, `DETAIL_OUT_OF_SCOPE`; a team lead of Riveters → attributes and receipts | A92 |
| `test_history_not_after_selected_week` | Week 5 requested → no history row after week 5 for team or player | — |
| `test_unknown_neutral_notplayed_render` | Volt week 6 → "—" and reasons, not 0; Torque week 4 → neutral text; Volt's fixture → not-played card; NP column counts it | A93 |
| `test_revised_results_visible` | Week 8 fixture → "revised from revision 1" chip; revision 1 reachable; play log of an unchanged pair identical | A107 |
| `test_receipts_match_card` | Team card attribute raw values equal the receipts endpoint numerator/denominator; reconciliation checks listed | A109 |
| `test_server_ordering_only` | Shuffle rows in the fixture read model → rendered order follows `DisplayOrder`/rank, never client sorting; no client-side arithmetic beyond formatting | — |
| `test_counts_derived` | A five-franchise league fixture → schedule, hero and standings show 5 franchises and derived game counts | — |
| `test_labels_and_templates` | No rendered HTML contains `${`; the week value is labeled "week team rating" | — |
| `test_gridiron_contrast_tokens_and_jerseys` | Static pairs of §14.2 and every franchise color with `InkHex` meet the thresholds; Wing uses `#000000` (4.95); Flight swatches have the outline | A95 |
| `test_gridiron_contrast_rendered` | Playwright: every text node and UI boundary in every Gridiron view × layout × width meets AA against the rendered colors | A95 |
| `test_no_external_requests` | Route interception during the whole matrix → zero requests outside the app origin; no `@import` or remote `url()` in `gridiron.css` | A95 |
| `test_field_orientation_and_aria` | Home possession draws LOS at 100 + 8y; away at 900 − 8y; markers have accessible names; SVG label names offense, defense, down, distance, spot | — |
| `test_replay_keyboard_and_reduced_motion` | ←/→/Space/Home work; live region announces each play; with reduced motion autoplay never advances; text replay lists every play | A108 |
| `test_dialogs_and_details` | Dialog traps focus, closes on Escape and scrim, returns focus; drilldowns are `<details>` | A108 |
| `test_gridiron_browser_matrix` | 8 views × iOS/Classic × 375/390/820/1,280 px → states render, no horizontal page scroll, identical data across layouts, no console errors | A69, A108 |

## 10. Lessons from the first build (what went wrong and what to do instead)

- **External fonts** (`@import` of two web fonts) and **company-branded tokens** in a public repository (C-33, C-34). →
  System font stack; `--gr-aviation-*` neutral tokens; a test blocks any external request.
- **Jersey ink measured 4.20:1 on the Wing color** while the test computed against pure black (C-36). → Ink chosen and
  stored per franchise; every check uses the ink actually rendered; swatches outlined.
- **"TEAM OVR · WEEK ${data.week}" printed literally** and **"AVG RATING" labeled a week value** (C-41, C-42). → One
  tested render helper; exact labels.
- **Every offense drawn attacking left to right** (C-43). → Mirrored by possession and end zone.
- **The box score sorted in the browser by a second "impact" formula** (C-22) and **future weeks leaked into player
  history** (C-38). → Server order only; history ≤ selected week.
- **Hard-coded counts** ("10 / 30 / 4 / 1", "six franchises") (C-37). → Derived from the API.
- **No focus trap, scrim click ignored, autoplay ignoring reduced motion, no text replay, plays not announced.** →
  Accessible dialogs, reduced-motion respect, text replay, polite live region.
- **Any opted-in player's full evidence was public and an MVP race was always on** (C-24, C-25). → Gate and visibility
  rules; leaderboard blocked.

## 11. Acceptance gate

```bash
python -m pytest -q tests/unit/test_gridiron_serializers.py tests/integration/test_api_gridiron.py
python -m pytest -q tests/ui/test_gridiron_views.py tests/ui/test_gridiron_contrast.py tests/ui/test_gridiron_field.py
python tests/ui/check_workflows.py --views gridiron --layouts ios,classic --widths 375,390,820,1280 --out evidence/28/
python -m pytest -q tests/ui/test_contrast.py tests/ui/test_views.py      # FOCUS views still pass with Gridiron enabled
```

Evidence in `evidence/28/`: `check_workflows.json` (zero failures), screenshots of all eight Gridiron views at 390 and
1,280 px in both layouts plus the gamecenter and team card at 375 and 820 px, the static and rendered contrast reports
(every franchise listed with its ink and ratio), the network-interception log (zero external requests), and `REPORT.md`
with A92, A95 and the proposed A108 observed (expected vs observed). Set stage 28 to `fixture_verified` in
`docs/execution/STATUS.json` only with zero failures.

## 12. Do not

- Do not compute, rank, sort or derive anything in the browser that the API did not return.
- Do not show 0, an empty cell or a guess for unknown; do not hide unknown franchises or not-played games.
- Do not show a player card to anyone but the player and their team lead, and never in live mode while OD-19 is open.
- Do not build an individual leaderboard, MVP race or cross-team person comparison.
- Do not load any external resource, use a company name or brand token, or rely on color alone.
- Do not call any Gridiron number a score or grade, or place it next to a FOCUS score.
- Do not let autoplay run under reduced motion.

## 13. Hand-off to the next stage

Stage 29 needs nothing from Gridiron (the twin and scenarios never read it). Stage 30 includes the Gridiron views in its
performance budget (team card and gamecenter first render) and may reuse the calibration timings. Stage 31 re-runs the
full browser matrix including the Gridiron views, the contrast reports and A91–A95 (plus the confirmed proposed cases)
as part of final acceptance, and lists OD-19, the proposed OD-20 and DEC-31/32 on the go-live register as owner
decisions that keep player cards, the live league and the unavailable attributes off.
