# 12 — Gridiron: the production football league (consumer only)

> **Normative.** Gridiron presents canonical FOCUS team facts as a football league: franchises (production teams),
> weekly team ratings, deterministic simulated games, standings, playoffs and cards. It is **game only**. It never
> computes, stores or shows a score or grade, it never changes anything FOCUS decides, and deleting it changes nothing
> in FOCUS (A91). Built by stages 24 (domain, evidence, ratings), 25 (simulation, league, weekly worker) and 28 (UI).
> Requirements C61–C65 (with C52, C54 for the canonical inputs); acceptance A91–A95 and the proposed A101–A110 (§16).
> Storage: [`docs/sql/14_gridiron.md`](../sql/14_gridiron.md) (generated from `schema/tables/14_gridiron.yaml`) and
> [`sql/programmability/08_gridiron.sql`](../../sql/programmability/08_gridiron.sql). Policy: bundle `gridiron-v1`
> (60 keys; [03 §4a](03_POLICY_REGISTRY.md), summarized in §15). Sources: the Gridiron prototype (5-category ratings,
> a seeded engine, a six-franchise synthetic league, 15 tests), the From_Nothing Gridiron documents and draft DDL, and
> the FOCUS rules; the 54 conflicts between them are resolved in §17.

## 1. What Gridiron is, and the rules that bind it

Gridiron turns each FOCUS production team into a **franchise**. Every ISO production week, the team's canonical
team-level facts — the pooled team-shift components FOCUS already computed with its one formula, the job records behind
them, producer-verified defect origins and behind-gate goal units — become five **attribute ratings** (0–100, one
decimal). The ratings drive a seeded, reproducible football game between franchises. Standings follow the games.

| # | Rule | Requirement |
| ---: | --- | --- |
| G1 | **Consumer only.** Gridiron reads canonical FOCUS facts through the `gridiron.vCanonical*` views (§5) and writes only `gridiron.*` tables. Nothing in the scheduler, validator, publication, dispatch, scoring, recognition, XP, eligibility or crew selection reads a Gridiron table, view, API or module. | C61 |
| G2 | **No second score.** Gridiron never re-derives B0, B, E, D, Cp, U, Uc or O, never calls a weighted formula of its own over them, and never pools by averaging. It obtains period components, statuses and ratios only from `focus.performance.score` (`pooled`, `period_reasons`, `status_and_score`, `ratios`). | C61, C52, C54 |
| G3 | **Vocabulary firewall.** Gridiron numbers are *ratings*, *fits*, *points* (football) and *awards*. The words in `gridiron.forbidden_terms` (`score`, `grade`) never appear in Gridiron identifiers, payload keys, UI copy or reason codes (allowlist in §2.3). Every payload carries `authority: "GAME_ONLY"` and `official_employment_grade: false`. A Gridiron figure is never placed in the same tile as a FOCUS score. | C61 |
| G4 | **Team ratings come from team facts.** A franchise rating is computed from pooled team-level measures (sum, then divide) — never as a mean of player ratings. Player ratings, when enabled, influence only who appears in the lineup and who is credited with plays; game outcomes depend only on franchise offense and defense ratings. | C61, C54 |
| G5 | **Neutral is not unknown is not zero.** No planned work → **neutral** (ratings carried forward unchanged). Missing, uncertified, unscored or unreconciled input → **unknown** (no ratings, reasons listed, games not played). Zero is only ever a validated value. | C63 |
| G6 | **Fail closed.** A raw → measure → attribute → franchise reconciliation mismatch withholds the card with `RECONCILIATION_FAILED`; it never publishes a guess. A Gridiron failure never blocks or alters a FOCUS step (`gridiron_week` runs after `evaluate` and nothing needs it). | C63 |
| G7 | **Deterministic and bounded.** Same frozen inputs + same seed → byte-identical play log. Seeds are derived (never wall-clock), fit `bigint`, and are stored with the engine version. Every game ends within `gridiron.sim.max_plays`. | C64 |
| G8 | **Personal data is policy-gated.** Live leagues use generated **avatars** (no link to any person). Person-attributed player cards exist only in fixture mode (synthetic people) or in a `LIVE_PERSONAL` league after the owner adopts OD-19 (§3). No public individual leaderboard (`gridiron.individual_leaderboard.enabled = false`). Opted-out or non-enrolled people are never rated. | C62 |
| G9 | **Accessible and self-contained.** WCAG 2.2 AA against the ink actually rendered, including every jersey; system fonts; no external font, script, image or request. | C65 |
| G10 | **Compute in workers, display in the web.** All rating, simulation and standings work runs in the weekly worker under role `gridiron`; GETs read frozen rows; the browser renders server-ordered data and computes nothing. | C61 |
| G11 | **Honest status.** Every output is labeled with the Gridiron policy status (`DEMONSTRATION` until an approved revision exists) and the league mode. Never claim a live league, an approval or an enrollment that did not happen. | C61, C62 |

Gridiron is not Arena. Arena (FOCUS recognition, stage 23) remains the canonical recognition surface; Gridiron awards
are `gridiron.Award` rows with no qualification effect, never shown as XP and never read by eligibility.

## 2. Placement, dependencies and the import boundary

### 2.1 Package layout

| Path | Contents | Stage |
| --- | --- | --- |
| `focus/gridiron/__init__.py` | Empty; importing it has no side effects. | 24 |
| `focus/gridiron/contracts.py` | Frozen dataclasses and enums of §3–§10 (`AttributeCode`, `MeasureCode`, `RatingStatus`, `FeedCode`, `CoverageStatus`, `LeagueMode`, `PlayerKind`, `WeekState`, `Phase`, `FranchiseRating`, `AttributeRating`, `MeasureReceipt`, `FeedReceipt`, `PlayerRating`, `Lineup`, `LineupSlot`, `Play`, `BoxLine`, `GameLog`, `StandingRow`, `Award`). | 24 |
| `focus/gridiron/policy.py` | `GridironPolicy.from_values(values: Mapping) -> GridironPolicy` (typed accessors for §15), `gridiron_policy_errors(policy) -> list[str]`. Receives the bundle values from the host; does not import `focus.policy`. | 24 |
| `focus/gridiron/identity.py` | `gridiron_id(prefix, *parts) -> str`, `identity_token(key, scope, person_id) -> bytes`, `call_sign(league_id, ordinal) -> str`, `avatar_alias(short_name, position, slot) -> str`, `avatar_jersey(position, slot) -> int`. | 24 |
| `focus/gridiron/evidence.py` | `collect_week_evidence(repo, league, week, policy) -> WeekEvidence` (feed receipts, canonical rows, coverage), `measure_receipts(evidence, franchise, policy) -> list[MeasureReceipt]`, `reconcile(evidence, receipts) -> Reconciliation`. | 24 |
| `focus/gridiron/ratings.py` | `ATTRIBUTES` (§6 catalog), `rate_week(evidence, priors, policy) -> RatingRunResult`, `rate_franchise(...)`, `update_rating(raw, n, k, prior, cap) -> Decimal`, `compose(ratings, weights) -> Decimal`, `rate_players(...)`, `position_fits(...)`. | 24 |
| `focus/gridiron/roster.py` | Enrollment and roster rules, `avatar_squad(franchise)`, `select_lineup(franchise, players, fits, policy) -> Lineup` (assignment of §7.6). | 24 |
| `focus/gridiron/league.py` | `create_league`, `create_season`, `week_windows(season, tz)`, `is_due(week, as_of, watermark, previous_closed, policy)` (stage 24); `round_robin(franchises, weeks)`, `playoff_fixtures(standings, phase)`, `build_standings(results, through_week)`, `awards_for_week(...)`, `mvp_points(box)` (stage 25). | 24, 25 |
| `focus/gridiron/sim.py` | `SplitMix64`, `game_seed(engine, league_id, season_id, week_number, slot) -> int`, `simulate_game(spec, home, away, home_lineup, away_lineup, sim_policy, seed) -> GameLog` (pure). | 25 |
| `focus/gridiron/worker.py` | `run_closed_weeks(as_of, services) -> GridironReceipt` (pipeline step `gridiron_week`), `process_week(...)`, `revise_week(...)`, `worker_rebuild_week(run)` (WorkerRun kind `gridiron_rebuild_week`). | 25 |
| `focus/gridiron/cards.py` | Read-side assembly for the API: team card, player card, gates (§3.4), vocabulary check, `GAME_ONLY` envelope fields. | 24, 28 |
| `focus/gridiron/serializers.py` | Canonical JSON of receipts, payloads, lineup proofs and play logs (via `focus.codec`). | 24 |
| `focus/data/repositories.py` (`GridironRepository`) + SQL and fixture implementations | Reads of the `gridiron.vCanonical*` and read views; writes of `gridiron.*` rows and procedure calls (§12). | 24, 25 |
| `focus/web/api_gridiron.py` | Operations of §13 registered in the one operation registry. | 28 |
| `focus/web/static/js/views/gridiron-<view>.js` (one module per view id of §14.1), `views/gridiron-common.js`, `views/gridiron-field.js`, `focus/web/static/css/gridiron.css` | The views of §14 (registered in `views/registry.js` and `focus/web/views.py`). | 28 |
| `tools/build_gridiron_demo.py` (outside `focus/`) | Builds the `gridiron_demo` canonical history by running FOCUS's own scoring on synthetic unit facts (§16.2). Never imported by `focus/`. | 24 |

CLI (lazy imports in `focus/cli.py`): `gridiron-league --setup <fixture.json>`, `gridiron-week --week YYYY-Www |
--closed [--rebuild] [--enqueue]`, `gridiron-replay --fixture GFX-… [--revision n]` (re-simulates from the stored seed and
inputs and compares `PlayLogSha`), `gridiron-calibrate --games 10000 --seed 2601027` (Monte Carlo report, §9.10).

### 2.2 Import boundary (AST test, `tools/check_imports.py`)

- `focus.gridiron.*` may import only the standard library, `focus.domain`, `focus.codec`, `focus.performance.score`
  (as `from focus.performance import score as canonical`), `focus.data.repositories` (protocol types) and its own
  modules.
- No module under `focus/` imports `focus.gridiron` except `focus/web/api_gridiron.py`, the pipeline step registry
  (`focus/orchestration.py`, step `gridiron_week`) and the lazy CLI handlers in `focus/cli.py`.
- `tools/build_gridiron_demo.py` may import FOCUS scoring and repositories; nothing imports it.
- A91 is checked by building the planning, validation, scoring, recognition and eligibility outputs of the fixtures twice
  — with `FOCUS_GRIDIRON_ENABLED=false` and with the `focus/gridiron` directory removed from a copy of the tree — and
  comparing bytes.

### 2.3 Vocabulary firewall (test `test_gridiron_vocabulary`)

Tokenize every identifier and payload key under `focus/gridiron/`, `focus/web/api_gridiron.py`, `views/gridiron-*.js`,
`gridiron.css`, the Gridiron templates and every JSON response of §13 (split on non-alphanumerics and camelCase), and
scan every user-visible string with a case-insensitive word-boundary match. Any token or word in
`gridiron.forbidden_terms` fails the build. The only allowed occurrences are the import line above and the FOCUS API
names `canonical.pooled`, `canonical.period_reasons`, `canonical.status_and_score` and `canonical.ratios`. Football totals are `points`
(`home_points`, `away_points`); the MVP measure is `mvp_points`. A second test fails if `focus/gridiron` contains
arithmetic over the names `B0`, `B`, `E`, `D`, `Cp`, `U`, `Uc`, `O` outside calls to `canonical.*`, or grade bands.

## 3. League modes, players, consent and visibility

### 3.1 Modes

| Mode (`gridiron.League.Mode`) | Allowed when | Players | Player cards | Person data read |
| --- | --- | --- | --- | --- |
| `FIXTURE` | `FOCUS_MODE=fixture` only | `SYNTHETIC_PERSON` (invented people of the fixture), `AVATAR` squads as fallback | Yes, synthetic people only (`gridiron.player_cards.fixture_synthetic_enabled`) | Synthetic crew rows of the fixture |
| `LIVE_TEAM` | `FOCUS_MODE=live` and `gridiron.enabled` confirmed for live (below) | `AVATAR` only | No (`PLAYER_CARDS_DISABLED`) | **None** — the crew and team-authority views are never queried |
| `LIVE_PERSONAL` | `LIVE_TEAM` conditions **and** every gate of §3.4 | `ENROLLED_PERSON` (opted in), `AVATAR` squads as fallback | Own card; leads of the player's own team | Crew rows of opted-in people only (consent filter first, §3.3) |

A league's mode is fixed when it is created (`gridiron-league --setup`); a league never changes mode. Live confirmation:
`gridiron.enabled` is `fixture_default`, so under [03 §1](03_POLICY_REGISTRY.md) a live run may use it only after a
live revision relabels it with a real authority (`owner_decision`). Until then the live `gridiron_week` step returns
`not_due` with `GRIDIRON_LIVE_NOT_CONFIRMED` and the API answers `blocked` with the same reason (decision OD-20 in
`04_DECISIONS_AND_LESSONS.md` tracks the confirmation; §18).

### 3.2 Player kinds and identity

| Kind | Identity stored | Alias | Notes |
| --- | --- | --- | --- |
| `AVATAR` | none (`IdentityTokenHash` NULL) | `<ShortName>-<Position><Slot>`, e.g. `RIV-WR2` | Exactly one avatar per lineup slot of §7.6 (24 per franchise), generated at league setup, reused every season; labeled "Avatar" everywhere. |
| `SYNTHETIC_PERSON` | `IdentityTokenHash` of the fixture person id | generated call sign | Fixture only. |
| `ENROLLED_PERSON` | `IdentityTokenHash` only | generated call sign | `LIVE_PERSONAL` only, after an effective `OPT_IN`. |

- `IdentityTokenHash = HMAC-SHA256(key, ScopeKey + "|" + FOCUS person transport id)`; the key comes from the secret
  reference `FOCUS_GRIDIRON_IDENTITY_KEY_REF` (fixture key `TEST-GRIDIRON-IDENTITY`). No BEMS id, name, FOCUS person id
  or team history is ever written to a `gridiron` table, log or payload.
- `PlayerId = GPL-sha256(league id | kind | identity)`; identity = franchise code + avatar ordinal for avatars, the token
  hex for persons.
- Aliases are **generated, never typed** (`gridiron.privacy.alias_source = GENERATED_CALL_SIGN`): `call_sign(league_id,
  ordinal)` combines adjective `ADJ[(ordinal + salt) % 24]` and noun `NOUN[(ordinal // 24 + salt) % 24]` from two fixed
  24-word lists in `identity.py` (`salt` = first byte of SHA-256(league id) mod 24), so 576 distinct aliases exist per
  league and `UX_GrPlayer_Alias` can never collide (fixes the prototype's duplicate aliases).
- Jersey numbers: avatars by position (`QB 7`, `RB 22`, `WR 11/12/13`, `TE 85`, `OL 70–74`, `DL 90–93`, `LB 50–52`,
  `DB 20/21/23/24`, `K 3`, `P 4`); persons by roster order within the franchise, skipping numbers in use.

### 3.3 Enrollment, rosters and consent

- `gridiron.Enrollment` is append-only: `OPT_IN` / `OPT_OUT` by the person themself (`Source = SELF`) or an
  administrator acting on the person's recorded request (`ADMIN_APPROVED`, with `ProofSha`). Nobody has an implicit
  default; the effective decision at an instant is the latest row with `EffectiveAtUtc` ≤ that instant.
- `gridiron.RosterEntry` (append-only; `usp_AddRosterEntry`, `usp_EndRosterEntry`): a player belongs to at most one
  franchise per week, only the franchise whose FOCUS team is the person's **effective team** in the current accepted
  executable plan's snapshot (`vCanonicalTeamAuthority`, `EffectiveBasis = EFFECTIVE_ASSIGNMENT`; fixtures may also use
  `INFERRED_NOMINAL`), proven by `MembershipReceiptSha = SHA-256(canonical {snapshot id, token hex, team, basis})`. No
  borrowing across franchises; a transfer ends the old entry (`TRANSFERRED`) and adds a new one from the next week.
- **Consent filter first.** In `FIXTURE` and `LIVE_PERSONAL` leagues the worker loads the set of effective-`OPT_IN`
  tokens of rostered players, then streams crew rows, computes each row's token in memory and drops non-matching rows
  immediately — before any measure is computed — without logging or persisting them. A rostered player whose effective
  decision is `OPT_OUT` gets a `PlayerRating` row with status `EXCLUDED` (`OPTED_OUT`) and no evidence; their roster entry
  ends with `OPTED_OUT`; retention may erase their earlier evidence at once (`usp_ErasePlayerEvidence`).

### 3.4 Gates and visibility

The player-card gate is open only when **all** hold; otherwise every player endpoint answers `blocked` with the first
failing reason:

1. `FOCUS_GRIDIRON_ENABLED=true` and `gridiron.enabled = true` (else `GRIDIRON_DISABLED`);
2. fixture mode with `gridiron.player_cards.fixture_synthetic_enabled = true` and a `FIXTURE` league, **or** a
   `LIVE_PERSONAL` league with: `gridiron.player_cards.enabled = true` labeled `owner_decision` (OD-19 adopted), the
   season's `gridiron.Policy.Status = APPROVED` with `ApprovalRef` and `PlayerCardsEnabled = 1`,
   `canonical.personal_grade_refusal(grading policy)` returning `None`, and `FOCUS_GRIDIRON_IDENTITY_KEY_REF`
   resolvable (else `PLAYER_CARDS_DISABLED`);
3. the requested player is enrolled and not `EXCLUDED` (else `NOT_ENROLLED`);
4. the caller is the player (caller's person token equals the player's token) or holds `team_lead` with the player's
   franchise team in scope (`gridiron.player_cards.visibility = SELF_AND_OWN_TEAM_LEADS`; else 404
   `PLAYER_NOT_FOUND`, identical to a missing player).

| Surface | Who sees it |
| --- | --- |
| League home, schedule, standings, games (results, lineups by alias, plays, box stats) | Any authenticated subject with a FOCUS grant in the scope |
| Team rating summary (overall/offense/defense rating and status) | Same |
| Team attribute ratings, measure receipts, feed receipts | Callers whose team scope includes the franchise's team, and broad grants (`manager`, `IE`, …); others get the summary with `DETAIL_OUT_OF_SCOPE` |
| Player card | §3.4 gate |
| Individual leaderboard (`mvp_points`) | Nobody while `gridiron.individual_leaderboard.enabled = false` (`INDIVIDUAL_LEADERBOARD_DISABLED`) |
| MCP | None: Gridiron operations are never MCP tools |

## 4. Seasons, weeks and the week state machine

- **League week = ISO production week.** A team-shift belongs to the ISO week of its `ProductionDay` (the shift
  start-date label; shift 3 belongs to its 23:00 start date) in the league's `SiteTimezone`
  (`gridiron.week_basis = ISO_WEEK_OF_SHIFT_START_DATE`). Playoff weeks are rated from their own ISO week's facts.
- `WeekStartUtc` = Monday 00:00 local as UTC; `WeekEndUtc` = the next Monday 00:00 local as UTC (DST-aware, so a week can
  be 167 or 169 hours); `EvidenceCutoffUtc = WeekEndUtc + gridiron.week.evidence_lag_hours` (48 h). Policy validation
  requires the lag to exceed the longest shift plus authorized overtime (S3 420 min + 60 min).
- Season: `StartIsoWeek`, `RegularWeeks` (`gridiron.season.regular_weeks`, demo 10), `PlayoffFranchises` 0, 2 or 4
  (demo 4), `FranchiseCount` ≥ 2. With 4: week `RegularWeeks + 1` is `SEMIFINAL`, `+2` is `FINAL`; with 2: `+1` is
  `FINAL`; with 0: no playoffs. Ratings reset to `gridiron.ratings.initial` at each season start
  (`gridiron.season.rating_carryover = RESET_TO_INITIAL`).

```text
UPCOMING ──(as_of ≥ WeekStartUtc)──▶ OPEN ──(due, §4.1; rating run FROZEN)──▶ RATING_FROZEN
RATING_FROZEN ──(every fixture has a current result on the head run)──▶ SIMULATED ──(standings rebuilt)──▶ CLOSED
late correction (RATING_FROZEN | SIMULATED | CLOSED, inside the lookback) ──usp_ReviseWeekRatings──▶ RATING_FROZEN (revision + 1)
```

Moves happen only through `gridiron.usp_AdvanceWeek` / `usp_ReviseWeekRatings` with the expected version under the week
app lock; each appends `gridiron.Audit`. `Week.CurrentRatingRunId` is the explicit head of the week's ratings (never
"latest by clock").

### 4.1 When a week is due (`gridiron.week_close = AFTER_LAST_CREDIT_DEADLINE_AND_EVALUATE`)

A week moves `OPEN → RATING_FROZEN` only when all hold, otherwise the step records `not_due` with the reason:

| Condition | Reason when false |
| --- | --- |
| `as_of ≥ EvidenceCutoffUtc` (every shift's credit deadline has passed) | `CUTOFF_NOT_REACHED` |
| `gridiron.vEvaluateWatermark.EvaluatedThroughUtc ≥ EvidenceCutoffUtc` for the scope (an `evaluate` step completed on a cut after the cutoff) | `EVALUATE_PENDING` |
| The previous week of the season is `CLOSED` (ratings chain week to week) | `PREVIOUS_WEEK_OPEN` |
| Live: `gridiron.enabled` confirmed (§3.1) | `GRIDIRON_LIVE_NOT_CONFIRMED` |
| The Gridiron policy validates (`gridiron_policy_errors` empty) | `GRIDIRON_POLICY_INVALID` (run `REJECTED`) |

## 5. Canonical inputs

Gridiron reads only these views (SELECT through ownership chaining; the worker has no grant on any `focus` table except
`focus.Policy`). They are data-minimized: no superintendent, no names, no evidence references, no display columns where
an exact payload exists.

| View | Rows | Used for |
| --- | --- | --- |
| `gridiron.vCanonicalTeamShift` | `focus.TeamShiftPerformance` current revision per team-shift: status, evaluation id, goal id, plan of record, grading `PolicySha`, exact `ComponentsPayload` | PLAYBOOK, DRIVE, DISCIPLINE (pooled), canonical status |
| `gridiron.vCanonicalJobOutcome` | `focus.JobOutcome` rows of each team-shift's **current** evaluation only | BALL_SECURITY sample, COMEBACK outcomes, reconciliation |
| `gridiron.vCanonicalGoalUnit`, `gridiron.vCanonicalGoalOfRecord` | Frozen units (behind-gate factor) and the goal of record with its exact payload, window end and overtime end | COMEBACK, person units, credit deadlines |
| `gridiron.vCanonicalDefectOrigin`, `gridiron.vCanonicalDefectFeedCoverage` | Producer-verified defect origins; `defect_evidence` feed receipts with the observation head flag | BALL_SECURITY and its coverage |
| `gridiron.vCanonicalCrewMembership` | Crew members of each team-shift's plan-of-record assignments (`PersonId` hashed in memory) | Person-player measures (gated) |
| `gridiron.vCanonicalTeamAuthority` | Effective team of persons in the current accepted executable plan's snapshot | Person roster membership receipts (gated) |
| `gridiron.vEvaluateWatermark` | Latest cut with a completed `evaluate` step per scope | Due rule §4.1 |

Allowed but unused by `gridiron-ratings-1`: verified `focus.Event`, `focus.RecognitionEvent`, `focus.BadgeAward`,
`focus.CommitmentResult`, `focus.PlanAircraftOutcome` (each would need a new view, a new measure and a policy revision).
Never read: candidate, stage or snapshot payloads, economics, eligibility, XP totals as a rating input, anything personal
outside the two gated views.

### 5.1 Feed receipts (`gridiron.FeedReceipt`, one per week, rating revision and feed)

| `FeedCode` | Source | `CoverageStatus` rule |
| --- | --- | --- |
| `TEAM_SHIFT_PERFORMANCE` | `vCanonicalTeamShift` rows with `ProductionDay` in the ISO week, league teams | `ROWS` when rows exist; `CERTIFIED_EMPTY` when none exist and the watermark covers the cutoff; else `NOT_PROBED` |
| `JOB_OUTCOME` | `vCanonicalJobOutcome` for those team-shifts | `ROWS` / `CERTIFIED_EMPTY` as above |
| `GOAL_UNITS` | `vCanonicalGoalOfRecord` + `vCanonicalGoalUnit` | as above |
| `DEFECT_EVIDENCE` | `vCanonicalDefectFeedCoverage` head receipt + `vCanonicalDefectOrigin` | The head receipt's `Status` (`ROWS`, `CERTIFIED_EMPTY`, `EMPTY_UNCERTIFIED`, `NOT_PROBED`, `FAILED`); covered only when `ROWS`/`CERTIFIED_EMPTY`, `Complete = 1` and `CoveredThroughUtc ≥ WeekEndUtc` (else `IssueCode` `FEED_NOT_CERTIFIED` or `WATERMARK_BEFORE_CUTOFF`) |
| `CREW_MEMBERSHIP`, `TEAM_MEMBERSHIP` | Gated views | Written only when person players are rated |

`SourceDigestSha` = SHA-256 of the canonical list of (row identity, content hash or evaluation id + revision) sorted;
`FocusRefsSha` = SHA-256 of the sorted FOCUS ids referenced. `RatingRun.InputsSha` = SHA-256 of the sorted feed digests.
A changed `InputsSha` for a frozen week is how a late correction is detected (§11.3).

## 6. The attribute model (one model, team level)

Eight attribute codes exist; five are active, three are **unavailable** by owner decision or because no canonical
producer exists. Unavailable attributes have weight 0, status `UNAVAILABLE`, no value, and a reason; they are shown as
"not rated" with the reason, never as 0.

| Code | Measure (`MeasureCode`) | Raw value r ∈ [0, 1] (exact) | Sample n (unit) | Prior weight K | Overall weight | Unit composition |
| --- | --- | --- | --- | ---: | ---: | --- |
| `PLAYBOOK` | `PLAN_ADHERENCE` | `adherence` = min(1, Cp/D) of the pooled week | D (spm) | 2,400 | 0.30 | offense 0.50 |
| `DRIVE` | `OUTPUT_ATTAINMENT` | `attainment` = min(1, (Cp + Uc)/D) of the pooled week | D (spm) | 2,400 | 0.25 | offense 0.35 |
| `DISCIPLINE` | `SEQUENCE_DISCIPLINE` | 1 − `oos_affected_share`, share = min(1, oos_affected/D) | D (spm) | 2,400 | 0.20 | defense 0.50 |
| `BALL_SECURITY` | `FIRST_PASS_QUALITY` | 1 − min(1, R/W) | W (jobs) | 40 | 0.15 | defense 0.50 |
| `COMEBACK` | `GATE_RECOVERY` | earned behind-gate spm / expected behind-gate spm | behind-gate expected spm | 600 | 0.10 | offense 0.15 |
| `SPEED` | `LABOR_EFFICIENCY` | — `UNAVAILABLE_DEC_32` (labor efficiency is not adopted) | — | — | 0 | — |
| `PLAYMAKING` | `FLOW_IMPACT` | — `UNAVAILABLE_DEC_31` (no criticality weighting) | — | — | 0 | — |
| `TEAMWORK` | `CREW_SUPPORT` | — `UNAVAILABLE_NO_PRODUCER` (no verified support attribution) | — | — | 0 | — |

Definitions (for franchise f and ISO week w; all sums exact `Fraction`s; spm = standard person-minutes):

1. **Pooled period result.** `members` = every `vCanonicalTeamShift` row of f's FOCUS team with `ProductionDay` in w.
   `c = canonical.pooled(exact components of members)`; `(status, _, _, reasons) = canonical.status_and_score(c,
   grading_policy, canonical.period_reasons(members))` (the strict official-result reasons `SHIFTS_NOT_SCORED: k of n`
   and `MIXED_POLICY` of 08 §11, the same function `rollup.py` uses), the grading policy being the bundle whose semantic hash
   equals the members' `PolicySha` (`GRADING_POLICY_MISMATCH` when it cannot be loaded). `ratios = canonical.ratios(c)`
   supplies `adherence`, `attainment` and `oos_affected_share`. Gridiron never divides components itself. (C52, C54)
2. **First-pass quality.** W = number of `vCanonicalJobOutcome` rows of f's members with `Outcome IN ('done',
   'unplanned')` (verified completed units and completions). R = number of `vCanonicalDefectOrigin` rows of the scope
   with `OriginTeam` = f's team and `IngestedAtUtc ∈ [WeekStartUtc, WeekEndUtc)`. Requires the `DEFECT_EVIDENCE` feed to
   be covered (§5.1).
3. **Gate recovery.** G = the **original** goal-of-record units of f's members whose frozen behind-gate factor (exact, from
   the goal payload) is > 0. Each unit's canonical outcome comes from its job record (`vCanonicalJobOutcome.UnitId`, §18
   P-01): `done` earns; `missed` is expected but not earned; `excused` (approved relief or `DONE_BEFORE_SHIFT`) is left
   out; `open` makes the attribute unknown (`UNIT_OUTCOME_OPEN`). Expected = Σ spm(done ∪ missed), earned = Σ spm(done),
   spm exact from the goal payload (`GOAL_PAYLOAD_INCOMPLETE` when absent).
4. **Neutral and unknown.** Canonical status `neutral` → franchise `NEUTRAL` (`NO_PLANNED_WORK`): every active attribute
   is carried forward unchanged. Canonical `unknown`, an uncovered feed, a missing unit outcome, a grading-policy mismatch
   or a reconciliation failure → franchise `UNKNOWN`. Otherwise `READY`; within it, an attribute whose sample n is 0 (no
   completions, no behind-gate units) is `NEUTRAL` with reason `NO_SAMPLE` and carried forward.
5. Criticality, delivery cost, late days, throughput and output per hour never enter any measure (DEC-31; 08 §14).
   `gridiron.labor_efficiency_measures` and `gridiron.criticality_weighting` stay `false`; turning either on is an owner
   decision and a new policy revision, never a code change.

## 7. Ratings

### 7.1 Update rule (per active attribute)

```python
def update_rating(raw: Fraction, n: Fraction, k: Fraction, prior: Decimal, cap: Decimal) -> Decimal:
    target = 100 * raw                                   # 0..100
    posterior = (n * target + k * Fraction(prior)) / (n + k)   # shrinkage toward the prior
    change = max(-Fraction(cap), min(Fraction(cap), posterior - Fraction(prior)))
    return round_half_up(Fraction(prior) + change, 1)    # once, exact half away from zero
```

- `prior(f, a, w)` = the attribute's rating in the head run of the most recent earlier week of the same season in which
  f was `READY` or `NEUTRAL`; if none, `gridiron.ratings.initial` (70.0). An `UNKNOWN` week never becomes a prior.
  Priors are bound when a week freezes; a later revision of an earlier week never cascades into later frozen weeks.
- Weekly cap `gridiron.ratings.weekly_cap` = 5.0 rating points; prior weights K per §6 (`gridiron.ratings.prior_weight`).
- Ratings are `decimal(5,1)` in 0.0–100.0 (`gridiron.ratings.rounding = HALF_UP_0.1`).

### 7.2 Composition

`OverallRating = round_half_up(Σ w_overall(a) × rating(a), 1)`, `OffenseRating` and `DefenseRating` likewise with
`gridiron.units.offense` / `gridiron.units.defense`, over the **rounded** attribute ratings as exact decimals, each
rounded once. Weights of active attributes sum to exactly 1 in each vector; unavailable attributes have weight 0
(`gridiron_policy_errors` refuses anything else). For `NEUTRAL` franchises the composition of the carried ratings is
written again (identical to the previous week's values). For `UNKNOWN` franchises all three are NULL (CHECK-enforced).

### 7.3 Worked example (Riveters, a READY week)

| Input | Value |
| --- | --- |
| Pooled components | D = 30,000 spm; Cp = 26,100; Uc = 1,800; oos_affected = 900 (O = 90 at `score.oos_rate` 0.10) |
| Ratios from `canonical.ratios` | adherence 0.87, attainment 0.93, oos share 0.03 → discipline 0.97 |
| First-pass quality | W = 120, R = 3 → 0.975 |
| Gate recovery | expected 1,500 spm, earned 1,200 → 0.8 |
| Priors | PLAYBOOK 84.0, DRIVE 90.0, DISCIPLINE 95.0, BALL_SECURITY 96.0, COMEBACK 78.0 |

| Attribute | Target | Posterior (exact) | Change | New rating |
| --- | ---: | ---: | ---: | ---: |
| PLAYBOOK | 87.0 | (30000·87 + 2400·84)/32400 = 86.777… | +2.777… | **86.8** |
| DRIVE | 93.0 | 3,006,000/32,400 = 92.777… | +2.777… | **92.8** |
| DISCIPLINE | 97.0 | 3,138,000/32,400 = 96.851… | +1.851… | **96.9** |
| BALL_SECURITY | 97.5 | (120·97.5 + 40·96)/160 = 97.125 | +1.125 | **97.1** |
| COMEBACK | 80.0 | (1500·80 + 600·78)/2100 = 79.428… | +1.428… | **79.4** |

Overall = 0.30·86.8 + 0.25·92.8 + 0.20·96.9 + 0.15·97.1 + 0.10·79.4 = 91.125 → **91.1**; offense = 0.50·86.8 + 0.35·92.8 +
0.15·79.4 = 87.79 → **87.8**; defense = 0.50·96.9 + 0.50·97.1 = **97.0**. The same week as a season's first week (priors
70.0) is capped: PLAYBOOK, BALL_SECURITY and COMEBACK each become **75.0**. Pooling, not averaging: two team-shifts
D 400/Cp 200 and D 100/Cp 100 give adherence **0.6**, never the 0.75 mean (A59 analogue, A102).

### 7.4 Statuses

| Level | Statuses | Values |
| --- | --- | --- |
| Franchise (`FranchiseRating.Status`) | `READY`, `NEUTRAL`, `UNKNOWN` | NULL ratings iff `UNKNOWN`; canonical `unknown` ⇒ `UNKNOWN` |
| Attribute (`FranchiseAttribute.Status`) | `READY` (raw present), `NEUTRAL` (carried, no raw), `UNKNOWN`, `UNAVAILABLE` (weight 0) | reason required unless `READY` |
| Player (`PlayerRating.Status`) | `READY`, `PROVISIONAL` (`BELOW_MIN_SAMPLE`), `UNKNOWN` (`INPUT_PURGED`, …), `EXCLUDED` (`OPTED_OUT`, `TEAM_MEMBERSHIP_UNVERIFIED`) | rating only when `READY` |

### 7.5 Player ratings (only where §3.4 is open)

- Units of person p in week w = the goal-of-record units of p's franchise team-shifts whose plan-of-record assignment
  lists p in its crew (`vCanonicalCrewMembership` joined to goal units on plan id, job, phase kind and segment), with the
  unit's canonical outcome by `UnitId`. Work p did for other teams through support pools is not counted.
- Player attributes (`gridiron.player.attributes`): `PLAYBOOK` = Σ spm(done)/Σ spm(done ∪ missed); `DISCIPLINE` = 1 −
  Σ spm(units with the OOS charge)/Σ spm(done ∪ missed); `COMEBACK` = as §6 over p's behind-gate units. `DRIVE`
  (`OFFPLAN_NOT_ATTRIBUTABLE`), `BALL_SECURITY` (`ROLE_ATTRIBUTION_UNVERIFIED`) and the three team-unavailable codes are
  `UNAVAILABLE` for players.
- Same update rule with K = `gridiron.player.prior_weight` (600 spm); `READY` needs ≥ `gridiron.player.min_shifts` (3)
  distinct team-shifts **and** ≥ `gridiron.player.min_minutes` (120 spm); otherwise `PROVISIONAL` with no rating. Player
  overall = `gridiron.player.weights.overall` (PLAYBOOK 0.50, DISCIPLINE 0.30, COMEBACK 0.20).
- **Position fit** `FitRating(p, pos) = round_half_up(Σ W_pos(a) × rating_p(a), 1)` with `gridiron.positions.fit_weights`:

| Position | PLAYBOOK | DISCIPLINE | COMEBACK | | Position | PLAYBOOK | DISCIPLINE | COMEBACK |
| --- | ---: | ---: | ---: | --- | --- | ---: | ---: | ---: |
| QB | 0.50 | 0.30 | 0.20 | | DL | 0.30 | 0.45 | 0.25 |
| RB | 0.40 | 0.20 | 0.40 | | LB | 0.35 | 0.40 | 0.25 |
| WR | 0.45 | 0.15 | 0.40 | | DB | 0.35 | 0.30 | 0.35 |
| TE | 0.40 | 0.30 | 0.30 | | K | 0.60 | 0.40 | 0.00 |
| OL | 0.35 | 0.50 | 0.15 | | P | 0.50 | 0.50 | 0.00 |

- A franchise rating never reads a player rating (G4). The sum of player sample spm is reconciled against the team's
  expected spm only as a consistency check (§8, R6).

### 7.6 Lineups and squads

- Formation (`gridiron.lineup.formation`): OFFENSE QB 1, RB 1, WR 3, TE 1, OL 5; DEFENSE DL 4, LB 3, DB 4; SPECIAL K 1,
  P 1 — 24 slots, `SlotNumber` 1..n per position.
- **Avatar squad** (`AVATAR_SQUAD`): the franchise's 24 avatars, one per slot, `FitRatingAtKickoff` NULL. Every
  `LIVE_TEAM` game uses avatar squads.
- **Person squad** (`PERSON_SQUAD`): rostered, effective-`OPT_IN`, `READY` players of the franchise only. Assignment
  maximizes Σ fit over the 24 slots; within a side a player appears once; a player may also start on the other side only
  when fewer than 24 `READY` players exist and `gridiron.lineup.allow_two_way = WHEN_SHORT` (`IsTwoWay = 1`). With fewer
  than `gridiron.lineup.min_ready_players` (11) `READY` players the franchise fields its avatar squad instead
  (`LINEUP_FALLBACK_AVATARS` in the lineup proof). A squad is never mixed (`52036`).
- Unique optimum, no input-order bias: rows = players sorted by `PlayerId` (a hash of the pseudonymous token), columns =
  slots sorted by (side, position, slot); integer cost `c(i, j) = (1000 − fit10(i, j)) · 2^(N·M) + 2^(i·M + j)` (N
  players, M slots, Python integers). The perturbation makes the optimal assignment unique, so every implementation of
  the Hungarian method returns the same lineup. `LineupSha` = SHA-256 of the canonical lineup proof (slots, fits,
  fallback reason).

## 8. Reconciliation and fail-closed rules (`gridiron.reconciliation = FAIL_CLOSED`)

Per franchise and rating revision the worker writes `MeasureReceipt` rows (numerator, denominator, labels, unit, source
object, source rows, digest, exact payload with the contributing FOCUS ids and no person ids) and a reconciliation proof
whose SHA-256 is `FranchiseRating.ReconciliationSha`. Any failed check makes the franchise `UNKNOWN` with
`RECONCILIATION_FAILED:<check>`; the run still freezes for the other franchises.

| Check | Rule |
| --- | --- |
| R1 job records ↔ components | For f's members: Σ `Minutes` of planned `done` rows = Cp, of planned rows = B, of `excused` rows = E, of `unplanned` rows = U, and Σ `Minutes` of planned rows with `OutOfSequence = 1` = oos_affected — each at display precision (6 dp), exact components from the payload |
| R2 evaluation identity | The set of `EvaluationId`s in `vCanonicalJobOutcome` equals the set on the members (no stale or missing record) |
| R3 receipts ↔ attributes | Each `READY` attribute's raw value equals its receipt's exact numerator/denominator under §6 |
| R4 composition | Overall, offense and defense recompute exactly from the attribute ratings and weights |
| R5 independence | No franchise receipt references a player id; player rows never feed franchise rows |
| R6 person sample bound | Σ over p of p's unit spm ÷ crew size ≤ the team's planned spm (person mode only) |

Whole-run `REJECTED` (no franchise rows) only for structural breaks: invalid policy, a canonical view missing a required
column, or a feed that cannot be read at all (`FAILED`). Everything else is per franchise.

## 9. The simulation engine `gridiron-sim-2` (pure, deterministic, bounded)

### 9.1 Signature and seed

`simulate_game(spec, home, away, home_lineup, away_lineup, sim_policy, seed) -> GameLog` — no I/O, clock, global
randomness or SQL. `home`/`away` carry only `OffenseRating`, `DefenseRating` and the league centering of §9.3.
`seed = int.from_bytes(sha256("gridiron-seed|" + engine_version + "|" + league_id + "|" + season_id + "|" +
week_number + "|" + slot).digest()[:8], "big") & 0x7FFF_FFFF_FFFF_FFFF` (`gridiron.seed_derivation`; fits signed
`bigint`). The seed is the same for every revision of a fixture, so an unchanged rating pair replays byte-identically.
Example: league `GLG-06ca527b…` (scope `SITE=DEMO;PROGRAM=787`, code `DEMO-LEAGUE`), season `GSN-a5aa0d97…` (code
`2026`), week 1, slot 1 → seed **3643610477029687211**.

### 9.2 PRNG (SplitMix64, `gridiron.sim.prng`)

```python
MASK = (1 << 64) - 1
def next_u64(state):                       # returns (new_state, output)
    state = (state + 0x9E3779B97F4A7C15) & MASK
    z = state
    z = ((z ^ (z >> 30)) * 0xBF58476D1CE4E5B9) & MASK
    z = ((z ^ (z >> 27)) * 0x94D049BB133111EB) & MASK
    return state, z ^ (z >> 31)
def uniform_int(lo, hi):                   # inclusive, rejection sampling (no modulo bias)
    n = hi - lo + 1; limit = (1 << 64) - ((1 << 64) % n)
    draw until x < limit; return lo + x % n
def chance(ppm): return uniform_int(0, 999_999) < ppm
```

Test vector: seed 0 → `0xe220a8397b1dcdaf`, `0x6e789e6aa1b965f4`, `0x06c45d188009454f`. `Play.RngDigest` = first 16 hex
characters of SHA-256 of the 8-byte big-endian state after the play.

### 9.3 Strength

Ratings are tenths-exact. League centering per rating run: μ_off, μ_def = exact means of `OffenseRating` /
`DefenseRating` over the run's `READY`/`NEUTRAL` franchises (centering only — never a performance figure). For offense X
against defense Y: `adv10 = clamp(round_half_up(10 · ((OFF_X − μ_off) − (DEF_Y − μ_def)), 0), −200, +200)` tenths of a
rating point (`gridiron.sim.adv_clamp_tenths`).

### 9.4 Probabilities (integer parts per million; `gridiron.sim.probabilities`)

| Event | ppm |
| --- | --- |
| Sack (on a pass) | clamp(62,000 − 250·adv10, 25,000, 150,000) |
| Interception (pass not sacked) | clamp(28,000 − 100·adv10, 10,000, 65,000) |
| Completion (pass not sacked or intercepted) | clamp(610,000 + 800·adv10, 380,000, 820,000) |
| Explosive completion bonus | 140,000 |
| Field goal (yard line y, kick distance 117 − y) | clamp(680,000 + 10,000·(y − 72) + 500·adv10, 200,000, 940,000) |
| PAT | 940,000 |
| Two-point try | clamp(480,000 + 400·adv10, 300,000, 650,000) |
| Fumble lost (run that did not score) | 8,000 |
| Kickoff touchback | 600,000 |
| Pass call | 580,000 when distance ≥ 5, else 430,000; 700,000 when trailing by ≥ 9 in Q4/OT; 250,000 when leading in Q4 with ≤ 300 s left |

Run yards (`gridiron.sim.run_yards`): `z = Σ_{12} uniform_int(0, 999_999) − 5_999_994` (Irwin–Hall, mean 0, sd ≈ 10^6);
`yards = clamp(round_half_away(((4_500 + 12·adv10) · 10^6 + 4_100 · z) / 10^9), −5, 21)` (mean 4.5 yd + 0.012 yd per
tenth, sd 4.1 yd). Completion yards: `uniform_int(1, 13)` plus `uniform_int(6, 24)` on the explosive bonus. Sack loss
`uniform_int(2, 9)`; interception return `uniform_int(0, 22)`; punt `uniform_int(33, 53)`; kickoff return spot
`uniform_int(15, 40)` (all ranges from `gridiron.sim.ranges`; spots from `gridiron.sim.spots`; thresholds of §9.5 from
`gridiron.sim.decisions`).

### 9.5 Game flow

- **Field.** Yard line y ∈ [0, 100] from the possession team's own goal line; `Play.YardLine`/`EndYardLine` use the
  perspective of the team in possession at the snap (the kicking team on kickoffs and punts).
- **Opening.** Draw `uniform_int(0, 1)`: 0 → home receives the opening kickoff, 1 → away receives. The other team
  receives the second-half kickoff.
- **Kickoff** (`KICKOFF`, no down; kicking team's `YardLine` 35; PAT from 85, two-point try from 98 — `gridiron.sim.spots`):
  touchback → receiver at its 25, 0 s; else `RETURNED` at the drawn spot, 4–8 s
  (`uniform_int(4, 8)`). Kickoffs follow the opening, halftime, every score (by the scoring team) and every safety (by
  the team that conceded it).
- **Fourth down.** Go for it when distance ≤ 1 and y ≥ 40, or in Q4 with ≤ 300 s left while trailing by 1–8; else field
  goal when y ≥ 63; else punt. In overtime: field goal when y ≥ 63 and it ties or wins (or on the first possession of a
  round); go for it when trailing on the second possession; else punt.
- **Pass.** Order of draws: pass call; sack; interception; completion; yards; then attribution picks. Sack → loss
  (safety when the spot reaches 0). Interception → defense ball at min(99, 100 − y + return), 1st & 10. Completion
  reaching 100 → `TOUCHDOWN`. Incomplete → no gain.
- **Run.** Yards; **touchdown checked before the fumble** (a run reaching 100 scores; prototype bug fixed); a spot ≤ 0 is
  a safety; otherwise the fumble draw; fumble → defense ball at 100 − y′.
- **Downs.** Distance to go t = min(10, 100 − y) at each first down (goal-to-go when 100 − y < 10). A gain ≥ t sets
  `FirstDown = 1`; a failed fourth-down play has outcome `TURNOVER_ON_DOWNS` (defense at 100 − y′). Markers are folded
  into the play's outcome — one row per play; stored `DistanceToGo` is the pre-play distance, always ≥ 1.
- **Field goal** good → +3; missed → defense ball at 100 − y. **Punt**: landing y + p ≥ 100 → `TOUCHBACK` (receiver at
  its 20), else `PUNTED` (receiver at 100 − landing).
- **Touchdown** +6, then a try: `TWO_POINT` when in Q4/OT and the margin after the touchdown (scorer − opponent) is in
  `gridiron.sim.two_point_margins` = {−10, −5, −2, 1, 5}, else `PAT`; tries take 0 s.
- **Clock.** Runs, completions and sacks `uniform_int(22, 38)` s; incompletions 5–9 s; interceptions 8–16 s; punts and
  field goals 5–9 s; kickoffs as above. A play never spans a quarter: `ClockSecondsRemaining = max(0, s − tick)`; at 0
  the quarter ends after that play; Q1→Q2 and Q3→Q4 keep the drive; the last regulation play shows 0:00 (fixes the
  prototype's 15:00). Timeouts, penalties, fatigue and formations are not modeled in sim-2 (documented, not faked).
- **End.** Regular season: ties stand (`gridiron.sim.regular_season_ties`). Playoffs: untimed overtime rounds
  (`Quarter` 5–7, clock NULL; `gridiron.sim.overtime_rounds` = 3): each team gets one possession from its own 25 (home
  first in rounds 1 and 3, away first in round 2); after a round the leader wins (`TiebreakRule = OVERTIME`); still tied
  after round 3 → the higher seed (`HIGHER_SEED`).
- **Guard.** `gridiron.sim.max_plays` = 400 plays per game including kickoffs and tries. Reaching it ends the game with
  the current points (playoff tie → `HIGHER_SEED`) and records `SIM_GUARD_REACHED` in the game receipt; the calibration
  test requires it never to happen in 10,000 games.

### 9.6 Lineup roles in play attribution (position-aware, fixes the prototype's DL/OL/QB-kicker quirks)

Tickets come from `gridiron.sim.attribution_tickets`.

| Event | Credited |
| --- | --- |
| Pass | QB `pass_att` (not on sacks); target picked from tickets WR1×2, WR2×2, WR3×1, TE1×1, RB1×1; pass defender from DB1–DB4×2, LB1–LB3×1 |
| Completion | QB `pass_cmp`, `pass_yds`; target `rec`, `rec_yds`; defender `tackles` unless a touchdown |
| Touchdown pass / run | QB `pass_td` + target `rec_td` / RB1 `rush_td` |
| Interception | QB `int_thrown`; defender `def_int` |
| Sack | QB `sacked`; rusher (DL1–DL4×2, LB1–LB3×1) `sacks`, `tackles` |
| Run | RB1 `rush_att`, `rush_yds`; tackler (DL×1, LB×2, DB×1) `tackles` unless a touchdown |
| Fumble lost | RB1 `fumbles_lost`; tackler `forced_fumbles` |
| Field goal / PAT | K `fg_att`/`fg_made`, `xp_att`/`xp_made` |
| Two-point try | QB `two_pt_att`/`two_pt_made` |
| Punt | P `punts`, `punt_yds` (gross) |
| Kickoff return | receiving WR3 `kick_returns`, `kick_return_yds` |

The 27 `StatCode`s are exactly those of `CK_GrBoxStat_Code`. OL earn no individual statistic (stated in the UI).
`Play.ActorPlayerId` = QB, RB1, K or P (kicker on kickoffs); `TargetPlayerId` = pass target or returner;
`DefenderPlayerId` = defender, rusher or tackler. `Description` uses aliases only, e.g. "Q2 07:41 · 2nd & 6 at own 34 ·
RIV-QB1 pass to RIV-WR2 for 12 yards (tackle FLT-DB3)".

### 9.7 Invariants (engine assertions, re-checked by `gridiron.usp_CheckGameResult`)

11 offense + 11 defense + K + P per franchise, every player rostered for that franchise that week, no player twice on a
side, never a mixed squad; plays numbered 1..PlayCount without gaps; home/away points equal the sum of scoring plays; the
last play carries the final points; playoff games have a winner; regular-season winners follow the points; box statistics
equal the play events; yard lines in 0–100; clock in 0–900 in Q1–Q4 and NULL in Q5–Q7; every `PlaySha`/`PlayLogSha`/
`BoxScoreSha`/`LineupSha` recomputes. A violation is a bug: the fixture's result is not written and the week stays
`RATING_FROZEN` (step `failed`, `GRIDIRON_SIM_INVARIANT`).

### 9.8 Results that are not simulated

A fixture whose home or away franchise is `UNKNOWN` in the head run is written as `RATING_UNKNOWN`
(`HOME_RATING_UNKNOWN`, `AWAY_RATING_UNKNOWN` or `BOTH_RATINGS_UNKNOWN`): no seed, points, plays or lineups, no
standings effect (`NotPlayed`). In a playoff fixture the higher seed advances (`WinnerFranchiseId` set,
`TiebreakRule = HIGHER_SEED_BY_VOID`). `VOIDED` is a reviewed correction (`VOIDED_BY_REVIEW`) written as a new revision.

### 9.9 Calibration targets (`gridiron-calibrate`, 10,000 games per pairing; reasoned ranges, not an NFL claim)

Points per team per game mean 14–26; plays per game 140–220; completion rate 55–68% of non-sack attempts; sacks 3–8% of
dropbacks; turnovers 1.0–3.0 per game; field-goal success 70–90%; regular-season ties ≤ 5%; playoff games beyond round 3
≤ 2%; home-win frequency strictly increasing across adv10 buckets {−200…−101, −100…−1, 0, 1…100, 101…200}; underdog win
frequency > 0 at the clamp; guard reached 0 times. The report (JSON + Markdown) is evidence for A94/A106.

## 10. Schedule, standings, playoffs and awards

- **Schedule** (regular weeks, created at season setup): circle method over franchises ordered by `EntryOrdinal` (code
  order); round r pairs `c[i]` with `c[n−1−i]`, home first when `(r + i)` is even; after each round rotate to
  `[c0, c[−1], c1 … c[−2]]`; an odd count adds a bye. Rounds 1..n−1 then the mirror (home/away swapped); if
  `RegularWeeks ≠ 2(n−1)`, rounds repeat cyclically (mirrored on odd cycles). `Fixture.Slot` = pairing order 1..⌊n/2⌋.
  No count is fixed anywhere: the UI derives weeks, games and franchises from the season.
- **Standings** (`gridiron.StandingRow`, a rebuildable projection per `(season, through week)`): only current `SIMULATED`
  results of regular-season fixtures count; `RATING_UNKNOWN`/`VOIDED` are `NotPlayed`. `LeaguePoints = 2W + T`;
  `WinPct = round_half_up((W + T/2)/Played, 3)`, NULL when nothing has been played (never 0); rank by (−LeaguePoints,
  −(PF − PA), −PF, FranchiseCode); `PlayoffSeed` = provisional seed 1..`PlayoffFranchises` each week, final after the
  last regular week. Rows through a playoff week repeat the final regular-season rows (playoff games never change
  standings). `SourceSha` = SHA-256 of the result ids and revisions used.
- **Playoffs.** Fixtures are created when the previous week closes: semifinals seed 1 (home) v 4 and 2 (home) v 3; the
  final is hosted by the **higher remaining seed** (fixes the prototype's semi-1 host); with 2 playoff franchises, 1 v 2.
- **Awards** (`gridiron.Award`, append-only, `Revision`/`Revoked`/`SupersedesAwardId`; never XP, never read by
  eligibility): `CHAMPION`, `RUNNER_UP` (after the final), `WEEK_GAME_BALL` (each regular week: the winner of the
  simulated game with the largest margin; ties by higher league points, then lower slot) and `MVP_POINTS_LEADER` (only
  when `gridiron.individual_leaderboard.enabled` and the league shows player cards). `mvp_points` uses football box
  statistics only (`gridiron.awards.mvp_points_weights`): pass_yds·0.04 + pass_td·4 − int_thrown·2 + rush_yds·0.1 +
  rush_td·6 + rec·0.5 + rec_yds·0.1 + rec_td·6 + tackles + sacks·3 + def_int·4 + forced_fumbles·3 + fg_made·3 + xp_made,
  exact decimal, over regular weeks only. A re-simulation that changes an award revokes it and appends the new one.

## 11. The weekly worker and the pipeline

### 11.1 Entry points

- Pipeline step `gridiron_week` (role `gridiron`, needs `evaluate`; never inside the 20-minute plan window):
  `focus.gridiron.worker.run_closed_weeks(as_of, services)` → receipt `{weeks: [{week, from_state, to_state,
  rating_revision, franchises_by_status, games_by_outcome, reasons}], not_due: [{week, reason}]}`. The pipeline runner
  writes the step receipt and the outbox event `gridiron.week.closed` per closed week (Gridiron's role never writes
  `focus` tables).
- CLI `python -m focus.cli gridiron-week --week 2026-W40` (or `--closed`): same function for one or all due weeks;
  `--rebuild` forces the late-correction check; `--enqueue` creates `focus.WorkerRun` kind `gridiron_rebuild_week`.
- Disabled (`FOCUS_GRIDIRON_ENABLED=false` or `gridiron.enabled=false`): the step is not registered; receipts say
  `GRIDIRON_DISABLED`; FOCUS outputs are byte-identical (A91).

### 11.2 One week, step by step (each step idempotent by deterministic ids)

```text
lease  WeekRun(week, idempotency key = pipeline id | command key)  # replay of a finished key returns its receipt
open   UPCOMING→OPEN when as_of ≥ WeekStartUtc
due?   §4.1, else not_due(reason)
rate   evidence = collect_week_evidence(...)        # feed receipts, canonical rows, consent filter, coverage
       run = rate_week(evidence, priors, policy)    # franchise (+ player) rows, receipts, reconciliation, payloads
       ONE transaction: RatingRun(FROZEN) + FeedReceipt + MeasureReceipt + FranchiseRating + FranchiseAttribute
                        (+ PlayerRating/PlayerAttribute/PlayerPositionFit)
       usp_AdvanceWeek(OPEN→RATING_FROZEN, run)
play   for each fixture (create playoff fixtures first): lineups → simulate or RATING_UNKNOWN →
       ONE transaction per fixture: GameResult + LineupSlot + Play + BoxStat; usp_CheckGameResult
       usp_AdvanceWeek(RATING_FROZEN→SIMULATED)
close  rebuild StandingRow(season, through week) → awards → usp_AdvanceWeek(SIMULATED→CLOSED)
```

Lease: `gridiron.WeekRun` (`queued → running → completed | failed | not_due`), lease `gridiron.worker.lease_seconds`
(900 s), at most `gridiron.worker.max_attempts` (3) attempts; a
crashed run resumes from the durable state (the state machine and the rows already written). Version conflicts
(`52003`, `52020`) are re-read and retried once; lock timeouts (`52001`) fail the attempt.

### 11.3 Late corrections and revisions

On every run, for weeks in `RATING_FROZEN`, `SIMULATED` or `CLOSED` whose `EvidenceCutoffUtc ≥ as_of −
gridiron.revision.lookback_days` (28), recompute the feed digests. If `InputsSha` differs from the head run's: rate again
as revision n + 1 (`SupersedesRatingRunId` = head, `ReasonCode = LATE_CORRECTION`), `usp_ReviseWeekRatings` (week back to
`RATING_FROZEN`), re-simulate **every** fixture of the week as a new `GameResult` revision on the new head (same seeds:
unchanged rating pairs replay byte-identically), rebuild standings for that week and every later closed week, revise
awards, close again. Older revisions stay as history; the UI shows "revised". Corrections outside the lookback or in a
closed season are reported (`LATE_CORRECTION_IGNORED`), never applied. Person inputs older than the plan read-model
retention make player statuses `UNKNOWN` (`INPUT_PURGED`) in a revision; franchise ratings never depend on them.

## 12. SQL Server objects

26 tables (generated DDL `sql/ddl/14_gridiron.sql`; dictionary [`docs/sql/14_gridiron.md`](../sql/14_gridiron.md)),
12 views and 9 procedures (`sql/programmability/08_gridiron.sql`), 22 generated lifecycle triggers
(`01_append_only_triggers.sql`, errors 52050–52071). Verified on SQL Server 2022 (`tools/verify_sql_server.sh`; the
Gridiron functional test is `sql/tests/10_gridiron_test.sql`).

| Group | Tables (lifecycle) |
| --- | --- |
| Governance | `Policy` (immutable), `League` (immutable; `RetiredAtUtc` settable once), `Season` (immutable; `ClosedAtUtc` once), `Audit` (append-only) |
| Franchises and people | `Franchise` (versioned head via `usp_UpsertFranchise`), `SeasonFranchise` (immutable), `Player` (immutable; `RetiredAtUtc` once), `Enrollment` (append-only), `RosterEntry` (append-only; end once) |
| Weeks and runs | `Week` (versioned head), `WeekRun` (lease state), `FeedReceipt`, `RatingRun` (immutable) |
| Ratings | `FranchiseRating`, `FranchiseAttribute`, `MeasureReceipt`, `PlayerRating`, `PlayerAttribute`, `PlayerPositionFit` (immutable; player rows and player receipts deletable only by the retention procedures) |
| Games | `Fixture`, `GameResult`, `LineupSlot`, `Play` (immutable; plays purgeable by retention), `BoxStat` (immutable) |
| League tables | `StandingRow` (rebuildable projection), `Award` (append-only) |

| View | Readers |
| --- | --- |
| `vCanonicalTeamShift`, `vCanonicalJobOutcome`, `vCanonicalGoalUnit`, `vCanonicalGoalOfRecord`, `vCanonicalDefectOrigin`, `vCanonicalDefectFeedCoverage`, `vCanonicalCrewMembership`, `vCanonicalTeamAuthority`, `vEvaluateWatermark` | `focus_gridiron_worker` only |
| `vCurrentGameResult` (highest revision per fixture), `vCurrentFranchiseRating` (week head run), `vLeagueWeek` | web (app reader) and worker |

| Procedure | Purpose | Errors |
| --- | --- | --- |
| `usp_UpsertFranchise` | Create/update a franchise head with expected version; identity immutable | 52001 lock, 52002 league unknown, 52003 version, 52004 identity immutable |
| `usp_AddRosterEntry` | Add a roster entry (replay no-op) | 52010 idempotency, 52011 scope, 52012 avatar receipt, 52013 `TEAM_MEMBERSHIP_UNVERIFIED`, 52014 not opted in, 52015 overlap |
| `usp_EndRosterEntry` | End an entry once | 52016 unknown, 52017 already ended, 52018 invalid |
| `usp_AdvanceWeek` | State machine with the expected version | 52019 unknown, 52020 version, 52021 illegal transition, 52022 not started, 52023 cutoff not reached, 52024 run invalid, 52025 results incomplete on head, 52026 standings missing |
| `usp_ReviseWeekRatings` | Move the head to revision + 1 | 52027 too early, 52028 revision invalid, 52029 reason required |
| `usp_CheckGameResult` | Independent result check | 52031–52041 (§9.7) |
| `usp_PurgePlayerEvidence` | Purge player evidence older than @KeepDays (≥ 30) | 52042 |
| `usp_PurgeGameReplays` | Purge plays of closed seasons older than @KeepDays (≥ 90) | 52043 |
| `usp_ErasePlayerEvidence` | Erase one person-player's evidence now | 52044 player unknown, 52045 avatar |

Roles: `focus_gridiron_worker` selects `gridiron.*` (views included) and `focus.Policy`, inserts/updates `gridiron.*`
through the lifecycle rules, executes `gridiron.usp_*` except the purge/erase procedures; `focus_retention` executes
`gridiron.usp_Purge*` and `gridiron.usp_Erase*`; `focus_app_reader` selects the read views and tables, never the
`vCanonical*` views. Ids (`PREFIX-<sha256 hex>`, varchar(80)): `GPO` policy, `GLG` league, `GSN` season, `GFR`
franchise, `GWK` week, `GPL` player, `GEN` enrollment, `GRS` roster entry, `GFD` feed receipt, `GWR` week run, `GRR`
rating run, `GFX` fixture, `GGR` game result, `GAW` award, `GAU` audit (inputs in the YAML column descriptions). They do
not collide with the FOCUS registry (docs/sql/00 §4). Retention: franchise rows, receipts, results, lineups and box
statistics forever; player evidence `gridiron.retention.player_evidence_days` (400) or at once on erasure; plays
`gridiron.retention.replay_days` (800) for closed seasons (a play log regenerates from the seed and is checked against
`PlayLogSha`). The `RetentionRun` kinds are `GRIDIRON_REPLAY` and `GRIDIRON_PLAYER_EVIDENCE` (§18 P-05).

## 13. API (`/api/v1/gridiron/*`, read-only, registered in the one operation registry)

Every response uses the FOCUS envelope ([11 §5](11_UI_AND_API.md)) with `policy_id` = the season's Gridiron policy and
`data` containing `authority: "GAME_ONLY"`, `official_employment_grade: false`, `policy_status`, `league_mode`,
`week{number, iso_week, phase, state, rating_revision}`. `status`: `ready`; `unknown` (week not frozen yet, ratings
withheld — reasons listed); `blocked` (`GRIDIRON_DISABLED`, `GRIDIRON_LIVE_NOT_CONFIRMED`, `PLAYER_CARDS_DISABLED`,
`INDIVIDUAL_LEADERBOARD_DISABLED`, `NOT_ENROLLED`); `empty` (certified empty: no fixtures that week). Grants: any FOCUS
read grant; scope per §3.4. `mcp_tool = false` for all.

| Method · path | Operation | Query | `data` |
| --- | --- | --- | --- |
| GET `/gridiron/context` | `get_gridiron_context` | — | league, season, weeks[{number, iso_week, phase, state}], franchises[{id, code, name, short_name, color, ink}], gates{player_cards, individual_leaderboard} |
| GET `/gridiron/standings` | `get_gridiron_standings` | `week` | rows[{rank, franchise_id, played, wins, losses, ties, not_played, points_for, points_against, diff, league_points, win_pct (null at 0 played), playoff_seed}], through_week, source_sha |
| GET `/gridiron/schedule` | `get_gridiron_schedule` | `season` | weeks[{number, phase, fixtures[{fixture_id, slot, home, away, outcome, home_points, away_points, winner, tiebreak_rule, revision, reason}]}] |
| GET `/gridiron/games/{fixture_id}` | `get_gridiron_game` | `revision` | result, revisions[], lineups{home, away: slots[{side, position, slot, player_id, alias, jersey, kind, two_way}]}, box[{player_id, alias, franchise_id, stats{code: value}, display_order}], provenance{engine_version, seed, play_log_sha, box_sha, lineup_sha, rating_run_id, rating_revision} |
| GET `/gridiron/games/{fixture_id}/plays` | `list_gridiron_plays` | `limit`, `cursor` | plays[{number, quarter, clock, possession, down, distance, yard_line, end_yard_line, play_type, outcome, yards, first_down, points, home_points_after, away_points_after, actor, target, defender, description, rng_digest}] |
| GET `/gridiron/franchises/{franchise_id}` | `get_gridiron_team_card` | `week` | summary{status, overall, offense, defense, canonical_status, reasons}, attributes[8 × {code, name, measure, status, weight, raw, sample, sample_unit, prior, rating, reason}] (detail per §3.4), receipts_ref, history[{week, status, overall, offense, defense}] (weeks ≤ the selected week only), roster[{alias, position, kind}] |
| GET `/gridiron/franchises/{franchise_id}/receipts` | `get_gridiron_receipts` | `week` | feeds[{feed, coverage, rows, covered_through, issue, digest}], measures[{attribute, measure, status, numerator, numerator_label, denominator, denominator_label, unit, raw, source_object, source_rows, digest}], reconciliation{sha, checks[{id, passed}]} |
| GET `/gridiron/players/{player_id}` | `get_gridiron_player_card` | `week` | gated (§3.4): status, overall, attributes, fits[{position, fit}], history (≤ week) |
| GET `/gridiron/me` | `get_gridiron_me` | — | gated: own player, enrollment state |
| GET `/gridiron/leaders` | `get_gridiron_leaders` | `week` | gated by `gridiron.individual_leaderboard.enabled`: rows[{alias, franchise, mvp_points, games}] |
| GET `/gridiron/attributes` | `get_gridiron_attributes` | — | catalog of §6 (code, name, measure, formula text, weight, unit weights, availability, reason) from the stored policy |

Numbers are JSON strings for exact decimals (`"86.8"`), `null` for unknown; every ordering (standings, box statistics,
plays, history) is done by the server. Errors: 404 `FRANCHISE_NOT_FOUND`, `FIXTURE_NOT_FOUND`, `WEEK_NOT_FOUND`,
`PLAYER_NOT_FOUND` (also for players outside visibility), 400 `INVALID_PARAMETER`. No Gridiron command is exposed on the
web in this rebuild; enrollment arrives with OD-19's adoption as a new reviewed stage. Gridiron adds no gate in front of
`/health/*`.

## 14. UI (stage 28)

### 14.1 Views (group "Gridiron" in the side nav; registered only when Gridiron is enabled)

| View id | Content |
| --- | --- |
| `gridiron-league` | Hero (season, week, state, mode and policy status chips), this week's games (results, "Not played — ratings withheld" cards), standings snapshot, team ratings table, playoff picture, governance line "Game only · built from canonical team facts · not an employment evaluation" |
| `gridiron-schedule` | Weeks with fixtures and results; counts derived from the season |
| `gridiron-standings` | Full standings with NP column, tie-break explanation, provisional seeds |
| `gridiron-team` | Team card: overall/offense/defense dial with status, 8 attribute bars (status chip, weight, prior → rating, reason), per-measure receipt table, feed receipts, history sparkline (≤ week), roster by alias/position, lineup of the selected week, method box |
| `gridiron-game` | Gamecenter: result header, 2D field replay (SVG), play list, text-only replay, box statistics, lineups, provenance footer (engine, seed, play-log hash, rating revision) |
| `gridiron-player` | Player card when §3.4 allows; otherwise the blocked card with the reason |
| `gridiron-leaders` | Blocked card while the leaderboard flag is off |
| `gridiron-about` | Attribute catalog, statuses (ready/neutral/unknown/unavailable), governance, data sources |

Deep links: `#gridiron-team?franchise=GFR-…&week=7`, `#gridiron-game?fixture=GFX-…&play=42`. Both FOCUS layouts (iOS,
Classic) and all four widths (375, 390, 820, 1,280 px) render every Gridiron view; the views join the browser matrix.

### 14.2 Theme and tokens (`focus/web/static/css/gridiron.css`, scoped to `.gridiron`)

The FOCUS shell keeps its light tokens ([11 §9.1](11_UI_AND_API.md)); Gridiron content renders inside a `.gridiron`
container with an aviation-inspired navy/cobalt/steel/white palette. Fonts: `var(--font)` and `var(--mono)` only
(`font-variant-numeric: tabular-nums` for numbers). No company names or brand tokens.

| Token | Value | Use | Contrast (measured) |
| --- | --- | --- | --- |
| `--gr-bg` | `#061226` | Gridiron canvas | — |
| `--gr-panel` / `--gr-raised` | `#0F213E` / `#152C4D` | cards / nested cards | — |
| `--gr-ink` | `#F2F6FF` | text | 17.29 bg · 14.84 panel · 12.94 raised |
| `--gr-muted` | `#9AACC6` | secondary text | 8.10 · 6.95 · 6.06 |
| `--gr-accent` | `#68C5FF` | links, primary buttons, focus ring, positive differences | 9.82 · 8.43 · 7.35 |
| `--gr-accent-ink` | `#0C274A` | text on `--gr-accent` | 7.84 |
| `--gr-gold` | `#F1C677` | awards, highlights | 11.66 · 10.01 · 8.73 |
| `--gr-negative` | `#FF8E83` | negative differences, unknown chip text | 8.42 · 7.23 · 6.30 |
| `--gr-steel` | `#C7D2E4` | neutral chips | 12.27 · 10.53 · 9.18 |
| `--gr-line-strong` | `#6A8AB5` | input and card boundaries that convey meaning | 5.27 · 4.52 · 3.95 (≥ 3:1) |
| `--gr-line` | `#2C496F` | decorative dividers only | 2.04 · 1.75 · 1.53 (never the only boundary) |
| `--gr-aviation-blue` / `--gr-aviation-navy` | `#005BBB` / `#071D43` | hero art, backgrounds with `--gr-ink` text | white on blue 6.53; ink on navy 15.33 |

Franchise colors (vivid, non-green; saturation > 0.70; hue outside 80–170°; pairwise hue gap ≥ 25°) with the jersey ink
chosen as whichever of `#000000`/`#FFFFFF` contrasts more and stored in `Franchise.InkHex`:

| Franchise (demo) | Color | Ink | Ink contrast | On `--gr-panel` |
| --- | --- | --- | ---: | ---: |
| Riveters | `#FF6900` | `#000000` | 7.27 | 5.56 |
| Torque | `#FFE000` | `#000000` | 15.91 | 12.17 |
| Volt | `#00D8FF` | `#000000` | 12.27 | 9.38 |
| Wing | `#A547FF` | `#000000` | 4.95 | 3.78 |
| Steel | `#FF268E` | `#000000` | 5.92 | 4.53 |
| Flight | `#0652FF` | `#FFFFFF` | 5.74 | **2.80** → swatches carry a 2 px `--gr-ink` outline |

Rules: a team color is never the only carrier of meaning (always beside the team name or short name); every swatch, dot
and tile carries a 2 px `--gr-ink` outline; text on a team color uses `InkHex` (≥ 4.5:1 for normal text). The contrast
test computes every pair from the CSS and the franchise rows, against the ink actually rendered (A95).

### 14.3 Field (SVG `viewBox 0 0 1000 525`)

Canvas `#0B3827`; turf stripes `#215E41` / `#276747` (80 px); field outline and yard lines `#E4FFE2` (7.18 / 6.32);
yard numbers `#D5E9DC` at full opacity (6.02 / 5.30); line of scrimmage `#FFDF71` (5.85 / 5.15); first-down line
`#ECF7B7` (6.77 / 5.95); ball `#E2A16C` (3.48 / 3.06); end zones in franchise colors with the short name in `InkHex`.
Home end zone on the left; the offense attacks toward the opponent's end zone and the drawing mirrors for the away
offense (x = 100 + 8y for home, 900 − 8y for away). Player markers: radius 14 (19 active), team-color fill, 2.5 px
`#FFFFFF` stroke (7.66 / 6.74 vs turf), dark halo `#081E18`, jersey number in `InkHex`, 12 px bold system font.
Caption bar `#09291F` with `#D9EEDC` text (12.76). The SVG has `role="img"` and an `aria-label` naming offense, defense,
down, distance and ball spot; the play list is the accessible equivalent.

### 14.4 Behavior and accessibility

- Replay: autoplay 750 ms per play, **off** under `prefers-reduced-motion: reduce`; controls previous / play-pause /
  next / restart are buttons with names; the current play is announced through a polite live region; a text-only replay
  mode lists every play with its description; keyboard: arrows step, space toggles.
- States: ready; unknown (reasons + next actions, "—" with `aria-label="unknown"`, never 0); neutral ("No planned work
  this week — ratings carried forward"); blocked (reason card); not played (`RATING_UNKNOWN` card); revised ("revised
  from revision n" chip with a link to the history).
- Drilldowns use native `<details>`/`<summary>`; dialogs trap focus, close on Escape and on the scrim, and return focus.
- Copy: "team rating", "offense rating", "defense rating", "attribute rating", "fit", "points", "MVP points"; never the
  forbidden terms. Every view footer: "Gridiron · game only · <policy status> · <league mode> · not an employment
  evaluation".
- No external request of any kind (fonts, images, scripts, analytics); the test intercepts every network request.

## 15. Policy keys

Bundle `gridiron-v1` (`fixtures/policies/gridiron-v1.json`, mirrored exactly in [03 §4a](03_POLICY_REGISTRY.md)) holds
60 keys: the 17 governance keys (`gridiron.enabled`, `gridiron.player_cards.enabled`, `gridiron.player_cards.fixture_synthetic_enabled`, `gridiron.player_cards.opt_in_required`, `gridiron.player_cards.visibility`, `gridiron.individual_leaderboard.enabled`, `gridiron.week_basis`, `gridiron.week_close`, `gridiron.neutral_week_rule`, `gridiron.unknown_feed_rule`, `gridiron.reconciliation`, `gridiron.seed_derivation`, `gridiron.forbidden_terms`, `gridiron.labor_efficiency_measures`, `gridiron.criticality_weighting`, `gridiron.contrast_min_text`, `gridiron.contrast_min_graphics`) and the 43 model keys below. Its hashes are independent
of the planning and grading bundles. Values are exact decimal strings where a ratio is meant; maps and lists are JSON.
Code reads every number from the bundle — the values quoted elsewhere in this page are the current values of these keys.

| Key | Value | Unit | Authority | Consumed by |
| --- | --- | --- | --- | --- |
| `gridiron.ratings.algorithm_version` | `"gridiron-ratings-1"` | enum | `manual_specified` | `focus/gridiron/ratings.py` |
| `gridiron.ratings.initial` | `"70.0"` | rating | `demo_default` | `focus/gridiron/ratings.py` |
| `gridiron.ratings.weekly_cap` | `"5.0"` | rating points | `demo_default` | `focus/gridiron/ratings.py` |
| `gridiron.ratings.prior_weight` | `{"PLAYBOOK": "2400", "DRIVE": "2400", "DISCIPLINE": "2400", "BALL_SECURITY": "40", "COMEBACK": "600"}` | map | `demo_default` | `focus/gridiron/ratings.py` |
| `gridiron.ratings.rounding` | `"HALF_UP_0.1"` | enum | `manual_specified` | `focus/gridiron/ratings.py` |
| `gridiron.attributes.weights.overall` | `{"PLAYBOOK": "0.30", "DRIVE": "0.25", "DISCIPLINE": "0.20", "BALL_SECURITY": "0.15", "COMEBACK": "0.10", "SPEED": "0", "PLAYMAKING": "0", "TEAMWORK": "0"}` | map | `demo_default` | `focus/gridiron/ratings.py` |
| `gridiron.units.offense` | `{"PLAYBOOK": "0.50", "DRIVE": "0.35", "COMEBACK": "0.15"}` | map | `demo_default` | `focus/gridiron/ratings.py` |
| `gridiron.units.defense` | `{"DISCIPLINE": "0.50", "BALL_SECURITY": "0.50"}` | map | `demo_default` | `focus/gridiron/ratings.py` |
| `gridiron.attributes.unavailable` | `{"SPEED": "DEC-32", "PLAYMAKING": "DEC-31", "TEAMWORK": "NO_PRODUCER"}` | map | `manual_specified` | `focus/gridiron/ratings.py` |
| `gridiron.player.attributes` | `["PLAYBOOK", "DISCIPLINE", "COMEBACK"]` | list | `manual_specified` | `focus/gridiron/ratings.py` |
| `gridiron.player.weights.overall` | `{"PLAYBOOK": "0.50", "DISCIPLINE": "0.30", "COMEBACK": "0.20"}` | map | `demo_default` | `focus/gridiron/ratings.py` |
| `gridiron.player.prior_weight` | `"600"` | spm | `demo_default` | `focus/gridiron/ratings.py` |
| `gridiron.player.min_shifts` | `3` | shifts | `demo_default` | `focus/gridiron/ratings.py` |
| `gridiron.player.min_minutes` | `120` | spm | `demo_default` | `focus/gridiron/ratings.py` |
| `gridiron.positions.fit_weights` | `{"QB": {"PLAYBOOK": "0.50", "DISCIPLINE": "0.30", "COMEBACK": "0.20"}, "RB": {"PLAYBOOK": "0.40", "DISCIPLINE": "0.20", "COMEBACK": "0.40"}, "WR": {"PLAYBOOK": "0.45", "DISCIPLINE": "0.15", "COMEBACK": "0.40"}, "TE": {"PLAYBOOK": "0.40", "DISCIPLINE": "0.30", "COMEBACK": "0.30"}, "OL": {"PLAYBOOK": "0.35", "DISCIPLINE": "0.50", "COMEBACK": "0.15"}, "DL": {"PLAYBOOK": "0.30", "DISCIPLINE": "0.45", "COMEBACK": "0.25"}, "LB": {"PLAYBOOK": "0.35", "DISCIPLINE": "0.40", "COMEBACK": "0.25"}, "DB": {"PLAYBOOK": "0.35", "DISCIPLINE": "0.30", "COMEBACK": "0.35"}, "K": {"PLAYBOOK": "0.60", "DISCIPLINE": "0.40", "COMEBACK": "0"}, "P": {"PLAYBOOK": "0.50", "DISCIPLINE": "0.50", "COMEBACK": "0"}}` | map | `demo_default` | `focus/gridiron/ratings.py` |
| `gridiron.lineup.formation` | `{"OFFENSE": {"QB": 1, "RB": 1, "WR": 3, "TE": 1, "OL": 5}, "DEFENSE": {"DL": 4, "LB": 3, "DB": 4}, "SPECIAL": {"K": 1, "P": 1}}` | map | `manual_specified` | `focus/gridiron/roster.py` |
| `gridiron.lineup.allow_two_way` | `"WHEN_SHORT"` | enum | `fixture_default` | `focus/gridiron/roster.py` |
| `gridiron.lineup.min_ready_players` | `11` | players | `manual_specified` | `focus/gridiron/roster.py` |
| `gridiron.identity.token` | `"HMAC_SHA256_SCOPE_PERSON"` | enum | `manual_specified` | `focus/gridiron/identity.py` |
| `gridiron.privacy.alias_source` | `"GENERATED_CALL_SIGN"` | enum | `manual_specified` | `focus/gridiron/identity.py` |
| `gridiron.season.regular_weeks` | `10` | weeks | `fixture_default` | `focus/gridiron/league.py` |
| `gridiron.season.playoff_franchises` | `4` | franchises | `fixture_default` | `focus/gridiron/league.py` |
| `gridiron.season.rating_carryover` | `"RESET_TO_INITIAL"` | enum | `demo_default` | `focus/gridiron/ratings.py` |
| `gridiron.week.evidence_lag_hours` | `48` | hours | `fixture_default` | `focus/gridiron/league.py` |
| `gridiron.revision.lookback_days` | `28` | days | `fixture_default` | `focus/gridiron/worker.py` |
| `gridiron.worker.lease_seconds` | `900` | seconds | `fixture_default` | `focus/gridiron/worker.py` |
| `gridiron.worker.max_attempts` | `3` | attempts | `manual_specified` | `focus/gridiron/worker.py` |
| `gridiron.sim.engine_version` | `"gridiron-sim-2"` | enum | `manual_specified` | `focus/gridiron/sim.py` |
| `gridiron.sim.prng` | `"SPLITMIX64"` | enum | `manual_specified` | `focus/gridiron/sim.py` |
| `gridiron.sim.max_plays` | `400` | plays | `manual_specified` | `focus/gridiron/sim.py` |
| `gridiron.sim.overtime_rounds` | `3` | rounds | `demo_default` | `focus/gridiron/sim.py` |
| `gridiron.sim.regular_season_ties` | `true` | flag | `demo_default` | `focus/gridiron/sim.py` |
| `gridiron.sim.adv_clamp_tenths` | `200` | tenths of a rating point | `demo_default` | `focus/gridiron/sim.py` |
| `gridiron.sim.probabilities` | `{"sack": {"base": 62000, "per_tenth": -250, "min": 25000, "max": 150000}, "interception": {"base": 28000, "per_tenth": -100, "min": 10000, "max": 65000}, "completion": {"base": 610000, "per_tenth": 800, "min": 380000, "max": 820000}, "explosive": 140000, "field_goal": {"base": 680000, "per_yard": 10000, "pivot_yard": 72, "per_tenth": 500, "min": 200000, "max": 940000}, "pat": 940000, "two_point": {"base": 480000, "per_tenth": 400, "min": 300000, "max": 650000}, "fumble": 8000, "touchback": 600000, "pass_long": 580000, "pass_short": 430000, "pass_trailing": 700000, "pass_protect_lead": 250000}` | map | `demo_default` | `focus/gridiron/sim.py` |
| `gridiron.sim.run_yards` | `{"mean_milli": 4500, "per_tenth_milli": 12, "sigma_milli": 4100, "min": -5, "max": 21}` | map | `demo_default` | `focus/gridiron/sim.py` |
| `gridiron.sim.ranges` | `{"completion_yards": [1, 13], "explosive_bonus_yards": [6, 24], "sack_loss_yards": [2, 9], "interception_return_yards": [0, 22], "punt_yards": [33, 53], "kickoff_return_spot": [15, 40], "tick_seconds": {"run_complete_sack": [22, 38], "incomplete": [5, 9], "interception": [8, 16], "punt_field_goal": [5, 9], "kickoff_return": [4, 8]}}` | map | `demo_default` | `focus/gridiron/sim.py` |
| `gridiron.sim.decisions` | `{"go_for_it_max_distance": 1, "go_for_it_min_yard": 40, "field_goal_min_yard": 63, "kick_distance_offset": 17, "late_game_seconds": 300, "late_trailing_go_max": 8, "pass_trailing_min_margin": 9}` | map | `demo_default` | `focus/gridiron/sim.py` |
| `gridiron.sim.spots` | `{"kickoff": 35, "kickoff_touchback": 25, "punt_touchback": 20, "overtime_start": 25, "pat": 85, "two_point": 98}` | map | `manual_specified` | `focus/gridiron/sim.py` |
| `gridiron.sim.two_point_margins` | `[-10, -5, -2, 1, 5]` | list | `demo_default` | `focus/gridiron/sim.py` |
| `gridiron.sim.attribution_tickets` | `{"pass_target": {"WR1": 2, "WR2": 2, "WR3": 1, "TE1": 1, "RB1": 1}, "pass_defender": {"DB": 2, "LB": 1}, "pass_rusher": {"DL": 2, "LB": 1}, "run_tackler": {"DL": 1, "LB": 2, "DB": 1}, "kick_returner": "WR3"}` | map | `demo_default` | `focus/gridiron/sim.py` |
| `gridiron.awards.mvp_points_weights` | `{"pass_yds": "0.04", "pass_td": "4", "int_thrown": "-2", "rush_yds": "0.1", "rush_td": "6", "rec": "0.5", "rec_yds": "0.1", "rec_td": "6", "tackles": "1", "sacks": "3", "def_int": "4", "forced_fumbles": "3", "fg_made": "3", "xp_made": "1"}` | map | `demo_default` | `focus/gridiron/league.py` |
| `gridiron.retention.player_evidence_days` | `400` | days | `fixture_default` | `focus/retention.py` |
| `gridiron.retention.replay_days` | `800` | days | `fixture_default` | `focus/retention.py` |

Validation (`gridiron_policy_errors`): every weight vector sums to exactly 1 over its active attributes; unavailable
attributes weigh 0; probabilities are integers in [0, 1,000,000] with `min ≤ max`; ranges have `lo ≤ hi`;
`evidence_lag_hours > 8`; `max_plays ≥ 200`; `regular_weeks` 1–52; `playoff_franchises ∈ {0, 2, 4}`;
`worker.max_attempts ≤ 3`. Engine constants that are rules of football, fixed by the schema CHECKs and therefore not
policy keys: four 900-second quarters, a 100-yard field, first downs at 10 yards (or goal to go), touchdown 6, field goal
3, safety 2, PAT 1, two-point try 2. Settings: `FOCUS_GRIDIRON_ENABLED` (default `true`), `FOCUS_GRIDIRON_POLICY_ID`
(`gridiron-v1`) and `FOCUS_GRIDIRON_IDENTITY_KEY_REF` (secret reference; required only for leagues with person players;
fixture `TEST-GRIDIRON-IDENTITY`). The prototype's `FOCUS_DATA_SOURCE`, `FOCUS_DEPLOYMENT_CLASS`, `FOCUS_SQL_APPROVED`
and `VERCEL` variables do not exist in the rebuild.

## 16. Tests, fixtures and acceptance

### 16.1 Acceptance cases

A91–A95 ([13](13_ACCEPTANCE_CATALOG.md)) plus these proposed cases (numbers to be confirmed in the catalog):

| Case | Stage | Statement |
| --- | --- | --- |
| A101 | 24 | Import boundary and vocabulary firewall hold (§2.2, §2.3); no B0/B/E/D/Cp/U/Uc/O arithmetic in `focus/gridiron`. |
| A102 | 24 | Franchise ratings are pooled: D 400/Cp 200 + D 100/Cp 100 → adherence 0.6; the fixture franchise rating differs from the mean of its players' ratings and is computed without them. |
| A103 | 24 | Consent: a `LIVE_TEAM` league never queries the crew or team-authority views; non-enrolled or opted-out people produce no rating rows or computation; an opted-out rostered player shows `EXCLUDED`. |
| A104 | 25 | `RATING_UNKNOWN` fixtures are not simulated and count as not played; a playoff fixture with an unknown rating advances the higher seed (`HIGHER_SEED_BY_VOID`). |
| A105 | 25 | Play-log invariants of §9.7 hold for 10,000 games; `usp_CheckGameResult` accepts every stored game and rejects each seeded corruption with its code. |
| A106 | 25 | Monte Carlo monotonicity and calibration ranges of §9.9; the guard never triggers. |
| A107 | 25 | Weekly close is idempotent (re-run → no new rows); a late correction inside the lookback yields rating revision 2, re-simulated fixture revisions (unchanged pairs byte-identical) and rebuilt standings; history kept. |
| A108 | 28 | Every Gridiron view × 2 layouts × 4 widths renders its real states, including blocked, unknown, neutral, not played and revised; text-only replay; reduced motion stops autoplay; keyboard paths. |
| A109 | 24 | Receipts reproduce: every `READY` attribute equals its receipt's numerator/denominator; feed digests and `ReconciliationSha` recompute from the canonical rows. |
| A110 | 24 | Retention: player evidence is purged or erased only through the procedures; franchise receipts and open-season replays remain. |

### 16.2 Fixtures

- **`gridiron_demo`** (built by `tools/build_gridiron_demo.py --seed 2601027`; FOCUS's own `score.components`,
  `status_and_score` and job-record code produce every canonical row from synthetic unit facts, so the inputs are genuine
  outputs of the one formula): league `DEMO-LEAGUE` (scope `SITE=DEMO;PROGRAM=787`, `FIXTURE`, `America/New_York`),
  season `2026` from `2026-W33`, 10 regular weeks + semifinals (`2026-W43`) + final (`2026-W44`); six franchises on
  synthetic teams `DEMO-RIV`, `DEMO-FLT`, `DEMO-STL`, `DEMO-TRQ`, `DEMO-VLT`, `DEMO-WNG` with the colors of §14.2; 26
  synthetic people per franchise (24 opted in, 2 never opted in); two demo personas: `gr-player` (a Riveters synthetic
  person) and `gr-lead` (team lead of `DEMO-RIV`).
- Edge weeks in the demo season: week 1 Torque has fewer than 11 `READY` players (avatar fallback); week 4 Torque has no
  planned work (`NEUTRAL`); week 5 a Flight player transfers to Wing; week 6 a Volt team-shift is unscored (Volt
  `UNKNOWN`, its game not played) and one Steel player opts out (`EXCLUDED`); week 7 a Steel job record disagrees with
  its components in the fixture repository (`RECONCILIATION_FAILED:R1`); week 8 a Riveters correction arrives after the
  freeze (revision 2).
- Dedicated fixtures: `gridiron_feed_uncertified` (defect feed `EMPTY_UNCERTIFIED` → every franchise `UNKNOWN`),
  `gridiron_pooling` (A102 vectors), `gridiron_live_team` (a `LIVE_TEAM` league over the `manufacturing_demo` teams,
  avatars only), `gridiron_odd_league` (five franchises, byes).

## 17. Conflict resolution (C-01 … C-54)

| ID | Topic | Resolution in the rebuild |
| --- | --- | --- |
| C-01 | 5 categories vs 8 attributes | One 8-code team-level model: 5 active from canonical measures, 3 unavailable with weight 0 (§6). |
| C-02 | Name of the 5th category | No "records"/"data accuracy" category; source integrity is FOCUS coverage (unknown), not a rating. Names live in policy and the catalog (§6). |
| C-03 | Positions | 10 positions with a SPECIAL side; special teams modeled (§7.6, §9.5). |
| C-04 | Lineup tie-break | Pseudonymous order plus a unique-optimum perturbation; never input order (§7.6). |
| C-05 | Two-way play | `WHEN_SHORT`, flagged `IsTwoWay`; no fatigue term is needed because sim-2 outcomes depend only on franchise ratings (§7.6, §9.3). |
| C-06 | Minimum evidence | Players: ≥ 3 shifts and ≥ 120 spm else `PROVISIONAL`; franchises: shrinkage, n = 0 → neutral (§6, §7.5). |
| C-07 | Shrinkage and caps | Prior weights and a ±5.0 weekly cap (§7.1). |
| C-08 | Rating precision | `decimal(5,1)`, exact rationals, half-up once (§7). |
| C-09 | Rating statuses | READY/NEUTRAL/UNKNOWN (franchise), +UNAVAILABLE (attribute), READY/PROVISIONAL/UNKNOWN/EXCLUDED (player) (§7.4). |
| C-10 | Match states | `SIMULATED`, `RATING_UNKNOWN`, `VOIDED`; no roster-incomplete state because avatar squads always complete a lineup (§9.8). |
| C-11 | Lineup role | Starters only, by side OFFENSE/DEFENSE/SPECIAL; no bench rows (§7.6). |
| C-12 | Lineup key | `(GameResultId, FranchiseId, Side, PositionCode, SlotNumber)` + one player per side (§12). |
| C-13 | Keys and indexes | Every unique key in the YAML (dedupe, revisions, roster, aliases) (§12). |
| C-14 | Box statistic codes | One list of 27 codes (§9.6). |
| C-15 | Simulation features | sim-2 adds kickoffs, PAT/two-point, safeties, halftime, bounded playoff overtime, situational calls; penalties, timeouts, fatigue and formations stated as not modeled (§9.5). |
| C-16 | Play cap and quarters | 400-play guard; Q1–Q4 timed, Q5–Q7 untimed overtime (§9.5). |
| C-17 | Trace vs checks | One row per play; markers folded into outcome/first-down; distance ≥ 1; spots in 0–100 (§9.5, §9.7). |
| C-18 | Playoff tie-break | Higher seed hosts; bounded overtime, then higher seed (§9.5, §10). |
| C-19 | Team = mean of players | Team ratings from pooled team measures; no player input (§6, §7). |
| C-20 | Per-person ratings | Only in fixtures (synthetic) or `LIVE_PERSONAL` after OD-19 and every §3.4 gate. |
| C-21 | Second scoring module | Import boundary, vocabulary firewall, no-formula test; components only via `canonical.*` (§2). |
| C-22 | Browser computation | Server orders and computes everything; the client renders (§13, §14). |
| C-23 | Unknown becomes 0 | NULL + reason everywhere; WinPct NULL at 0 played; CHECK constraints (§7.4, §10). |
| C-24 | Individual evidence exposure | Own card and own-team leads only; others see alias/position (§3.4). |
| C-25 | Cross-team individual board | Off; football statistics only when enabled (§10). |
| C-26 | Week bounds | ISO production weeks; season length in policy (§4). |
| C-27 | Identifiers | Deterministic `PREFIX-<sha256>` ids (C60), not GUIDs (§12). |
| C-28 | Alias duplicates | Generated call signs, unique by construction (§3.2). |
| C-29 | Per-measure evidence | `gridiron.MeasureReceipt` + `FeedReceipt` (§5.1, §8). |
| C-30 | Table names | The 26 `gridiron.*` tables of §12. |
| C-31 | SQL schema | Schema `gridiron` (prefix fallback `WEB_APP.FOCUS_GR_*` via `FOCUS_SQL_PLACEMENT`). |
| C-32 | Configuration | FOCUS settings only (§15). |
| C-33 | Company naming | Neutral `--gr-aviation-*` tokens; no company names (§14.2). |
| C-34 | External fonts | System fonts; no external request (§14). |
| C-35 | Theme | Dark palette scoped to `.gridiron`; FOCUS shell unchanged; franchise and turf colors kept (§14.2). |
| C-36 | Jersey contrast | Ink `#000000`/`#FFFFFF` by maximum contrast, stored, tested against the rendered ink (Wing 4.95) (§14.2). |
| C-37 | Hard-coded counts | Derived from season data (§10, §14.1). |
| C-38 | Future-week leak | History limited to weeks ≤ the selected week (§13). |
| C-39 | Fumble cancels touchdown | Touchdown checked first (§9.5). |
| C-40 | Final clock 15:00 | No play spans a quarter; last play 0:00 (§9.5). |
| C-41 | Literal `${…}` label | Tested template rendering; a test fails on a literal `${` in rendered HTML (stage 28). |
| C-42 | "AVG RATING" label shows week value | Labels state exactly what is shown ("week team rating") (stage 28). |
| C-43 | Field orientation | Mirrored for the away offense (§14.3). |
| C-44 | Statistic attribution | Position-aware credits (§9.6). |
| C-45 | Edge fixtures | Neutral, unscored, uncertified, reconciliation, correction, transfer, opt-out, fallback fixtures (§16.2). |
| C-46 | Document path drift | This spec names the rebuild's real paths (§2). |
| C-47 | Health in private mode | Gridiron adds no gate on `/health/*` (§13). |
| C-48 | Hard-coded catalog source | Catalog reports the stored league mode and policy (§13). |
| C-49 | Whole-league failure | Per-franchise unknown with reasons; whole-run rejection only for structural breaks (§8). |
| C-50 | Awards not persisted | `gridiron.Award`, append-only with revisions (§10). |
| C-51 | Implicit single season | Season, Week and SeasonFranchise tables (§4). |
| C-52 | Labor efficiency | `SPEED` unavailable until DEC-32 (§6). |
| C-53 | Seed width | 63-bit mask; engine version stored (§9.1). |
| C-54 | Non-consenting people processed | Consent filter before any computation; `LIVE_TEAM` reads no person data; `EXCLUDED` without evidence (§3.3). |

## 18. Open decisions and dependencies

| Id | Item | State in the rebuild |
| --- | --- | --- |
| OD-19 | Personal player cards in live mode | Open (owner only); `LIVE_PERSONAL` leagues cannot be created while it is open. |
| OD-20 | Confirm the live team league (`gridiron.enabled` relabeled for live) | Until confirmed, live `gridiron_week` is `not_due` `GRIDIRON_LIVE_NOT_CONFIRMED`. |
| DEC-31 / DEC-32 | Criticality weighting / labor efficiency | `PLAYMAKING` / `SPEED` unavailable. |
| OD-15 | Live observation producers | Until certified, live canonical statuses and the defect feed are unknown → franchises `UNKNOWN`, games not played (honest). |

Producer dependencies — present before stage 24 starts (a missing one is a stop-and-report, never a workaround):

| Id | Needed from | What |
| --- | --- | --- |
| P-01 | Stage 22, `schema/tables/12_focus_performance.yaml` | `focus.JobOutcome.UnitId varchar(80) NULL` (goal unit id of planned rows) and `jo.UnitId` in `gridiron.vCanonicalJobOutcome` |
| P-02 | Stage 22, `focus/performance/score.py` | `Components.oos_affected` (exact affected planned spm, stored in `ComponentsPayload`); `ratios(components) -> Ratios(attainment, adherence, oos_affected_share) \| None`; `period_reasons(rows)` (moved from the rollup so the rollup and Gridiron share it) |
| P-03 | `schema/roles.yaml` | §12 grants (worker without purge/erase and without direct `focus` table grants except `focus.Policy`; retention gets the Gridiron purge/erase procedures; app reader excludes `gridiron.vCanonical*`) |
| P-04 | `schema/tables/03_focus_control.yaml` | `gridiron` in `CK_PipelineStep_Role` and `CK_WorkerRun_Role`; WorkerRun kind `gridiron_rebuild_week` |
| P-05 | `03_focus_control.yaml`, retention CLI | `RetentionRun` kind `GRIDIRON_PLAYER_EVIDENCE` |
| P-06 | `03_POLICY_REGISTRY.md` §7, stage 03 settings | `FOCUS_GRIDIRON_IDENTITY_KEY_REF` (secret) |
