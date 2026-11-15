# Prompt 24 — Gridiron I: league domain, canonical evidence and team ratings

> Stage 24 of 31 · **Needs:** 22 (stored canonical evaluations, team-shift rows, job records, `score.py`), 23 (the
> recognition stream exists; read-only, not a rating input) · **Produces:** the consumer-only `focus/gridiron` package
> (contracts, typed policy access, identity, league/franchise/avatar setup, enrollment and roster rules), weekly evidence
> from canonical FOCUS facts with feed and measure receipts, fail-closed reconciliation, franchise attribute ratings,
> policy-gated player ratings and lineups, the `gridiron_demo` canonical history, the Gridiron repository and its SQL
> objects · **Requirement IDs:** C61, C62, C63 (with C52, C54) · **Acceptance cases:** A91, A92, A93 (and the proposed
> A101, A102, A103, A109, A110 in `docs/reference/12_GRIDIRON.md` §16)

## 1. Why this stage matters

FOCUS judges each team's shift with one formula. Gridiron turns those canonical team facts into a football league so
teams can see their week in a form people enjoy — without becoming a second scoring system, a personnel tool or a privacy
leak. The first prototype got all three wrong: it rated individuals from work evidence while FOCUS disables personal
grades, averaged player ratings into a team figure while FOCUS pools sums, turned missing values into zeros, served any
player's evidence publicly and rated people who had not consented (L-56). This stage builds the part that decides what a
franchise *is* each week: which canonical facts it reads, how they become five attribute ratings, how every number is
receipted and reconciled back to FOCUS, and how unknown and neutral weeks behave. Stage 25 plays the games; stage 28
shows them. If this stage is wrong, every game, standing and card downstream is wrong in a way users cannot see.

## 2. Read first (exact files and sections in this repository)

| Read | Why |
| --- | --- |
| `docs/reference/12_GRIDIRON.md` §1–§8, §12, §15–§18 | The normative Gridiron spec: rules G1–G11, package layout, import boundary, modes and gates, weeks, canonical inputs, the attribute model, ratings, reconciliation, SQL, policy keys, fixtures, conflict resolutions, producer dependencies P-01…P-06 |
| `docs/reference/08_SCORING_AND_PERFORMANCE.md` §2, §9, §11, §14 | The components (B0, B, E, D, Cp, U, Uc, O), the formula Gridiron must never re-implement, pooling (D-25), team-level only |
| `docs/sql/14_gridiron.md` and `sql/programmability/08_gridiron.sql` | The 26 tables, the `vCanonical*` views, the procedures and their THROW numbers (52001–52045; triggers 52050–52071) |
| `docs/sql/12_focus_performance.md` (`TeamShiftPerformance`, `JobOutcome`), `docs/sql/09_focus_publication.md` (`FrozenGoal`, `GoalUnit`), `docs/sql/11_focus_observations.md` (`DefectEvidence`, `ObservationFeedReceipt`) | What the canonical rows mean |
| `docs/reference/03_POLICY_REGISTRY.md` §1, §2, §4a, §7 | Authority labels, bundle hashing, the 60 keys of `gridiron-v1` (governance, ratings, lineup, simulation, worker, retention), settings |
| `docs/reference/04_DECISIONS_AND_LESSONS.md` — R-11, L-56, OD-15, OD-19, DEC-31, DEC-32 | Why Gridiron is consumer-only and what stays off |
| `docs/reference/13_ACCEPTANCE_CATALOG.md` — C61–C63, A91–A93 | Requirements and cases |
| `docs/reference/02_ARCHITECTURE.md` §3 (import rules) | Who may import `focus.gridiron` |
| `docs/reference/14_SYNTHETIC_FIXTURES.md` §1 and `12_GRIDIRON.md` §16.2 | Fixture conventions and the `gridiron_demo` league |

## 3. Inputs you can rely on (from earlier stages)

- **Stage 22:** `focus/performance/score.py` with `pooled(members) -> Components`, `status_and_score(components, policy,
  reasons)`, `period_reasons(rows)`, `ratios(components) -> Ratios | None` and `Components.oos_affected` (P-02);
  `focus.TeamShiftPerformance` rows whose `ComponentsPayload` holds the exact components including `oos_affected`;
  `focus.JobOutcome` rows of every evaluation revision with `UnitId` on planned rows (P-01); the evaluator's `evaluate`
  step writing all of them in one unit of work.
- **Stage 21:** `focus.DefectEvidence` (producer-verified defect origins with `OriginTeam`), `focus.ObservationRun`,
  `focus.ObservationFeedReceipt` (feed `defect_evidence`, status, `Complete`, `CoveredThroughUtc`), `focus.ObservationHead`.
- **Stage 19:** frozen goals of record with exact payloads (unit spm, behind-gate factor), `focus.PlanAssignment` and
  `focus.PlanCrewMember` (plan read model, retained about 30 days), `focus.PlanHead`/`focus.PublishedPlan`.
- **Stage 20:** pipeline runs and steps (`focus.PipelineRun`, `focus.PipelineStep`); the `gridiron_week` step slot
  (`NOT_INSTALLED` until stage 25).
- **Stages 01–04:** the policy loader and the `gridiron-v1` bundle (60 keys), canonical JSON and ids
  (`focus.codec`, `PREFIX-<sha256>`), settings (`FOCUS_MODE`, `FOCUS_GRIDIRON_ENABLED`, secret references), the repository
  protocol pattern (fixture + SQL), the schema installed from `sql/ddl` and `sql/programmability` with generated grants.

**Before writing code**, confirm that P-01 … P-06 of `12_GRIDIRON.md` §18 exist in your build (column, functions, role
grants, role checks, retention kind, setting). If one is missing, stop and report it with file and line — do not compute
a ratio in Gridiron, join job records to units heuristically or grant yourself a table.

## 4. Deliverables (exact names)

| Path | Contents |
| --- | --- |
| `focus/gridiron/__init__.py` | Empty. Importing it touches no database, file or network. |
| `focus/gridiron/contracts.py` | Frozen dataclasses (`slots=True`) and `StrEnum`s: `AttributeCode` (8), `MeasureCode` (8), `RatingStatus` (`READY`, `NEUTRAL`, `UNKNOWN`), `AttributeStatus` (+`UNAVAILABLE`), `PlayerStatus` (`READY`, `PROVISIONAL`, `UNKNOWN`, `EXCLUDED`), `FeedCode` (6), `CoverageStatus` (5), `LeagueMode` (3), `PlayerKind` (3), `WeekState` (5), `Phase` (3); `CanonicalTeamShift`, `CanonicalJobOutcome`, `CanonicalGoal`, `CanonicalGoalUnit`, `CanonicalDefectOrigin`, `FeedCoverage`, `CrewRow`, `TeamAuthorityRow`; `FeedReceipt`, `MeasureReceipt`, `AttributeRating`, `FranchiseRating`, `PlayerRating`, `PositionFit`, `Lineup`, `LineupSlot`, `Reconciliation`, `WeekEvidence`, `RatingRunResult`. Every decimal is `Decimal` (display) or `Fraction` (exact); never `float`. |
| `focus/gridiron/policy.py` | `GridironPolicy.from_values(values: Mapping[str, PolicyValue]) -> GridironPolicy`; `gridiron_policy_errors(policy) -> list[str]` (§15 validation of `12_GRIDIRON.md`); constants for nothing — every number comes from the bundle. |
| `focus/gridiron/identity.py` | `gridiron_id(prefix, *parts) -> str` (`PREFIX-` + SHA-256 hex of `"|".join(parts)`), `identity_token(key: bytes, scope: str, person_id: str) -> bytes` (HMAC-SHA256), `call_sign(league_id, ordinal) -> str`, `avatar_alias(short_name, position, slot) -> str`, `avatar_jersey(position, slot) -> int`, `membership_receipt(snapshot_id, token, team, basis) -> str`. |
| `focus/gridiron/league.py` | `create_league(repo, spec, mode, settings)` (refuses a mode the deployment does not allow), `create_season(...)`, `week_windows(season, tz) -> list[WeekWindow]` (Monday 00:00 local → next Monday 00:00 local as UTC; cutoff = end + `gridiron.week.evidence_lag_hours`), `is_due(week, as_of, watermark, previous_closed, policy) -> str | None` (the reasons of `12_GRIDIRON.md` §4.1). Stage 25 adds schedules, standings and awards. |
| `focus/gridiron/evidence.py` | `collect_week_evidence(repo, league, season, week, policy, *, identity_key=None) -> WeekEvidence`; `feed_receipts(...)`; `measure_receipts(evidence, franchise, policy) -> list[MeasureReceipt]`; `reconcile(evidence, franchise, receipts, rating) -> Reconciliation` (checks R1–R6). |
| `focus/gridiron/ratings.py` | `ATTRIBUTES` (the §6 catalog of `12_GRIDIRON.md`: code, measure, sample unit, policy key of its prior weight, unavailability reason), `rate_week(evidence, priors, policy) -> RatingRunResult`, `rate_franchise(...) -> FranchiseRating`, `update_rating(raw, n, k, prior, cap) -> Decimal`, `compose(ratings, weights) -> Decimal`, `rate_players(...) -> list[PlayerRating]`, `position_fits(player_rating, policy) -> list[PositionFit]`, `round_half_up(x: Fraction, places: int) -> Decimal` (local copy of the stage-02 helper is forbidden — import it from `focus.domain`). |
| `focus/gridiron/roster.py` | `avatar_squad(franchise) -> list[Player]` (24 avatars), `effective_decision(enrollments, at_utc)`, `can_roster(player, franchise, membership, enrollment) -> str | None` (reason), `select_lineup(franchise, ready_players, fits, policy) -> Lineup` (unique-optimum assignment), `hungarian(cost: list[list[int]]) -> list[int]` (pure Python, integer costs). |
| `focus/gridiron/cards.py` | Team-card and player-card assembly from stored rows (`team_card(repo, franchise_id, week)`, `player_card(repo, player_id, week, caller)`), `player_card_gate(context) -> str | None` (§3.4 of the spec), `GAME_ONLY = {"authority": "GAME_ONLY", "official_employment_grade": False}`. Stage 28 exposes them. |
| `focus/gridiron/serializers.py` | Canonical JSON (via `focus.codec`) for feed digests, measure payloads, reconciliation proofs, rating payloads and lineup proofs. |
| `focus/data/repositories.py` | `GridironRepository` protocol (reads of §7, `write_rating_run`, league/season/franchise/player/enrollment/roster writes); `focus/data/sql_gridiron.py` (SQL Server) and `focus/data/fixture_gridiron.py` (in-memory over `fixtures/gridiron/`). |
| `fixtures/policies/gridiron-v1.json` (application copy) | The bundle exactly as in this repository (60 keys); `GridironPolicy.from_values` exposes every key with its type; nothing is defaulted in code. |
| `fixtures/gridiron/demo_league.json` | League `DEMO-LEAGUE`, season `2026` (`2026-W33`, 10 + 2 weeks, 4 playoff franchises), six franchises (codes, synthetic FOCUS teams `DEMO-*`, names, short names, colors, inks), 26 synthetic people per franchise with enrollment decisions, personas `gr-player` and `gr-lead`. |
| `tools/build_gridiron_demo.py` | Deterministic canonical history for `gridiron_demo` (§6.7) into `fixtures/gridiron/demo_history/` with a SHA-256 manifest; `--emit-sql-seed` loads it into a disposable SQL Server through FOCUS's own evaluator procedures. |
| CLI | `python -m focus.cli gridiron-league --setup fixtures/gridiron/demo_league.json` (creates policy row, league, season, weeks, franchises, avatars, synthetic players, enrollments, rosters; idempotent); `python -m focus.cli gridiron-evidence --week 2026-W40 --dry-run` (prints feed receipts, measure receipts, ratings and reconciliation as JSON; writes nothing). |
| `tests/unit/test_gridiron_*.py`, `tests/integration/test_gridiron_evidence_sql.py`, `tools/check_imports.py` rules | §9 |

## 5. Rules (normative)

1. MUST read FOCUS data only through the `gridiron.vCanonical*` views and `gridiron.vEvaluateWatermark`; MUST write only
   `gridiron.*` tables, through the generated lifecycle rules and the Gridiron procedures. (C61)
2. MUST NOT be imported by any FOCUS module except `focus/web/api_gridiron.py`, the pipeline step registry and the lazy CLI
   handlers; `focus.gridiron` MUST import only the standard library, `focus.domain`, `focus.codec`,
   `focus.performance.score` (as `canonical`), `focus.data.repositories` and itself. (C61, A91, A101)
3. MUST obtain pooled components, period status and ratios only from `canonical.pooled`, `canonical.period_reasons`,
   `canonical.status_and_score` and `canonical.ratios`. MUST NOT divide, weight or average B0, B, E, D, Cp, U, Uc or O,
   and MUST NOT compute any figure presented as a score or grade. (C61, C52, C54)
4. MUST keep the vocabulary firewall of `12_GRIDIRON.md` §2.3: no `score`/`grade` token in identifiers, payload keys,
   reason codes or copy; every payload carries `authority: "GAME_ONLY"` and `official_employment_grade: false`. (C61)
5. MUST compute franchise ratings from pooled team-level measures (sum, then divide) and MUST NOT read any player rating
   when rating a franchise. Two team-shifts D 400/Cp 200 and D 100/Cp 100 give adherence 0.6, never 0.75. (C61, C54, A102)
6. MUST use exactly the eight attribute codes and five active measures of §6; `SPEED`, `PLAYMAKING` and `TEAMWORK` MUST be
   `UNAVAILABLE` with weight 0 and their reasons (`UNAVAILABLE_DEC_32`, `UNAVAILABLE_DEC_31`, `UNAVAILABLE_NO_PRODUCER`).
   Criticality, delivery cost, late days, throughput and output per hour MUST NOT enter any measure. (C61, DEC-31, DEC-32)
7. MUST treat a franchise whose pooled canonical status is `neutral` as `NEUTRAL` (`NO_PLANNED_WORK`): every active
   attribute carried forward unchanged, ratings rewritten unchanged. (C63, A93)
8. MUST mark a franchise `UNKNOWN` (NULL ratings, reasons listed) when its pooled canonical status is `unknown`, a required
   feed is not covered, a unit outcome is missing or open, the grading policy cannot be matched, or reconciliation fails.
   MUST NOT substitute 0, an average, a previous value or a default. (C63, A93)
9. MUST mark an attribute with sample n = 0 inside a `READY` franchise `NEUTRAL` (`NO_SAMPLE`), carried forward. (C63)
10. MUST update ratings with the shrinkage rule, prior weights, ±`gridiron.ratings.weekly_cap` cap and one half-up
    rounding to 0.1, using exact `Fraction`s; priors are the latest `READY`/`NEUTRAL` head rating of the same season, else
    `gridiron.ratings.initial`; priors are bound when a week freezes. (C63)
11. MUST compose overall, offense and defense ratings from the rounded attribute ratings with weight vectors that sum to
    exactly 1 over active attributes; a policy that violates this is refused (`GRIDIRON_POLICY_INVALID`). (C61)
12. MUST write one `FeedReceipt` per feed read, one `MeasureReceipt` per franchise and active measure (and per player and
    player measure when player ratings are computed), and a reconciliation proof per franchise; `FranchiseRating`,
    `FranchiseAttribute`, receipts and the `RatingRun` MUST be written in one transaction. (C63, A109)
13. MUST fail closed per franchise on any reconciliation check R1–R6 (`RECONCILIATION_FAILED:<check>`); MUST reject the
    whole run (`RatingRun.Outcome = REJECTED`, no franchise rows) only for structural breaks. (C63, A93)
14. MUST check the defect feed coverage for BALL_SECURITY: head receipt `ROWS` or `CERTIFIED_EMPTY`, `Complete = 1`,
    `CoveredThroughUtc ≥ WeekEndUtc`; otherwise every franchise of the scope is `UNKNOWN` (`DEFECT_FEED_NOT_CERTIFIED` or
    `DEFECT_FEED_BEHIND`). (C63, OD-15)
15. MUST determine a week's members by the ISO week of `ProductionDay` in the league's time zone; MUST NOT rate a week
    before it is due (`12_GRIDIRON.md` §4.1) — the due check lives in `focus/gridiron/league.py` and is used by stage 25.
    (C61)
16. MUST create leagues only in the mode the deployment allows: `FIXTURE` only with `FOCUS_MODE=fixture`; `LIVE_TEAM`
    only with `FOCUS_MODE=live`; `LIVE_PERSONAL` never while OD-19 is open (`PLAYER_CARDS_DISABLED`). A league never
    changes mode. (C62)
17. MUST give `LIVE_TEAM` leagues avatar squads only and MUST NOT query `vCanonicalCrewMembership` or
    `vCanonicalTeamAuthority` for them (test spies on the repository). (C62, A103)
18. MUST store persons only as `IdentityTokenHash = HMAC-SHA256(key, scope | person transport id)` with the key from
    `FOCUS_GRIDIRON_IDENTITY_KEY_REF`; MUST NOT write a BEMS id, name, FOCUS person id or team history to any Gridiron
    table, payload, receipt or log. Aliases are generated call signs; no free-text alias exists. (C62)
19. MUST apply the consent filter first: crew rows whose token is not an effective `OPT_IN` of a rostered player are
    dropped before any measure is computed and are never logged or persisted; a rostered player whose effective decision
    is `OPT_OUT` gets only an `EXCLUDED` row (`OPTED_OUT`). (C62, A103)
20. MUST roster a person only on the franchise of their effective team (membership receipt from
    `vCanonicalTeamAuthority`), at most one franchise per week, never borrowed; transfers end the old entry and start the
    new one the next week (`usp_AddRosterEntry`, `usp_EndRosterEntry`). (C62)
21. MUST compute player ratings only when the player-card gate of `12_GRIDIRON.md` §3.4 is open for the league (fixture
    synthetic people, or an approved `LIVE_PERSONAL` league); player `DRIVE` and `BALL_SECURITY` are `UNAVAILABLE`
    (`OFFPLAN_NOT_ATTRIBUTABLE`, `ROLE_ATTRIBUTION_UNVERIFIED`); `READY` needs ≥ 3 shifts and ≥ 120 spm. (C62)
22. MUST select person lineups by the unique-optimum assignment of §7.6 (pseudonymous order, integer costs, perturbation);
    MUST fall back to the avatar squad with fewer than 11 `READY` players; MUST NOT mix avatars and persons. (C62)
23. MUST produce identical rows, ids and hashes when the same week is rated twice on the same inputs (idempotent ids:
    `GRR-sha256(week id | revision | inputs sha)` etc.). (C63)
24. MUST keep `gridiron.player_cards.enabled = false` (live) and `gridiron.individual_leaderboard.enabled = false`;
    turning either on is an owner decision recorded as a new policy revision, never a code or environment change. (C62)
25. MUST label every output with the Gridiron policy status (`DEMONSTRATION` unless an `APPROVED` revision with
    `ApprovalRef` exists) and the league mode; MUST NOT self-approve. (C62)
26. MUST generate the `gridiron_demo` history only through FOCUS's own scoring and job-record code, deterministically
    (byte-identical regeneration), and only into fixture files or a disposable database. (C61)

## 6. Algorithms and data flow

### 6.1 Collecting one week's evidence

```python
def collect_week_evidence(repo, league, season, week, policy, *, identity_key=None) -> WeekEvidence:
    teams = {f.focus_team: f for f in repo.franchises(league.id, active_in=season.id)}
    shifts = repo.team_shifts(league.scope, teams.keys(), week.iso_week)          # vCanonicalTeamShift
    evals = {s.evaluation_id for s in shifts}
    jobs = repo.job_outcomes(league.scope, evals)                                  # current evaluation rows only
    goals = repo.goals_of_record(league.scope, evals); units = repo.goal_units(league.scope, {g.goal_id for g in goals})
    coverage = repo.defect_feed_coverage(league.scope)                             # head receipt or None
    defects = repo.defect_origins(league.scope, week.start_utc, week.end_utc)
    feeds = feed_receipts(week, shifts, jobs, goals, units, coverage, defects, repo.evaluate_watermark(league.scope))
    persons = None
    if player_card_gate(league, policy) is None:                                    # FIXTURE or approved LIVE_PERSONAL
        opted_in = {p.token: p for p in repo.rostered_opted_in(season.id, week.number, at=week.cutoff_utc)}
        persons = [r for r in repo.crew_rows(league.scope, evals)                   # streamed
                   if identity_token(identity_key, league.scope, r.person_id) in opted_in]   # consent filter first
    return WeekEvidence(week, teams, shifts, jobs, goals, units, coverage, defects, feeds, persons)
```

`feed_receipts` follows `12_GRIDIRON.md` §5.1. `SourceDigestSha` = SHA-256 of the canonical JSON list of
`[evaluation id, revision]` (team-shift feed), `[evaluation id, seq, content hash of the row]` (job feed), `[goal id,
membership sha]` (goal feed) or `[evidence id, content sha]` (defect feed), sorted. `InputsSha` = SHA-256 of the sorted
feed digests.

### 6.2 Measures (per franchise f; exact `Fraction`s)

```python
members = [s for s in ev.shifts if s.team == f.focus_team]
c = canonical.pooled([exact_components(s) for s in members])               # from ComponentsPayload
status, _, _, reasons = canonical.status_and_score(c, grading_policy, canonical.period_reasons(members))
if status == "unknown":  return unknown(f, reasons)                          # e.g. SHIFTS_NOT_SCORED: 1 of 14
if status == "neutral":  return neutral(f, ["NO_PLANNED_WORK"])
r = canonical.ratios(c)                                                      # attainment, adherence, oos_affected_share
PLAYBOOK      = (r.adherence,              n = c.D)
DRIVE         = (r.attainment,             n = c.D)
DISCIPLINE    = (1 - r.oos_affected_share, n = c.D)
W = count(j for j in jobs_of(members) if j.outcome in ("done", "unplanned"))
R = count(d for d in ev.defects if d.origin_team == f.focus_team)            # ingested in [week start, week end)
BALL_SECURITY = (1 - min(1, Fraction(R, W)), n = W) if W > 0 else NO_SAMPLE  # requires covered defect feed
G = [u for u in original_units_of(members) if u.behind_factor > 0]           # exact from the goal payload
outcome = {j.unit_id: j.outcome for j in jobs_of(members) if j.unit_id}       # P-01
if any(outcome.get(u.unit_id) is None for u in G): return unknown(f, ["UNIT_OUTCOME_MISSING"])
if any(outcome[u.unit_id] == "open" for u in G):   return unknown(f, ["UNIT_OUTCOME_OPEN"])
expected = sum(u.spm for u in G if outcome[u.unit_id] in ("done", "missed"))
earned   = sum(u.spm for u in G if outcome[u.unit_id] == "done")
COMEBACK = (earned / expected, n = expected) if expected > 0 else NO_SAMPLE
```

The grading policy passed to `status_and_score` is the bundle whose semantic hash equals the members' `PolicySha`
(injected by the host); a mismatch makes f `UNKNOWN` (`GRADING_POLICY_MISMATCH`). Each measure produces a
`MeasureReceipt` with labels: PLAN_ADHERENCE "Planned minutes done (Cp)" / "Expected minutes (D)"; OUTPUT_ATTAINMENT
"Credited minutes (Cp + Uc)" / "Expected minutes (D)"; SEQUENCE_DISCIPLINE "Out-of-sequence minutes" / "Expected minutes
(D)"; FIRST_PASS_QUALITY "Defects traced to the team" / "Verified completions" (unit `jobs`); GATE_RECOVERY "Behind-gate
minutes earned" / "Behind-gate minutes expected". `ExactPayload` holds the rationals and the contributing FOCUS ids, never
person ids.

### 6.3 Rating update and composition

```python
def update_rating(raw, n, k, prior, cap):
    target = 100 * raw
    posterior = (n * target + k * Fraction(prior)) / (n + k)
    change = max(-Fraction(cap), min(Fraction(cap), posterior - Fraction(prior)))
    return round_half_up(Fraction(prior) + change, 1)

def compose(ratings: dict[AttributeCode, Decimal], weights: dict[AttributeCode, Fraction]) -> Decimal:
    return round_half_up(sum(weights[a] * Fraction(ratings[a]) for a in weights if weights[a]), 1)
```

Worked example (must be a unit test, `test_worked_example_riveters`): D 30,000, Cp 26,100, Uc 1,800, oos_affected 900 →
adherence 0.87, attainment 0.93, discipline 0.97; W 120, R 3 → 0.975; behind-gate expected 1,500, earned 1,200 → 0.8;
priors 84.0 / 90.0 / 95.0 / 96.0 / 78.0 → **86.8, 92.8, 96.9, 97.1, 79.4**; overall 91.125 → **91.1**; offense 87.79 →
**87.8**; defense **97.0**. With priors 70.0 (season start) PLAYBOOK, BALL_SECURITY and COMEBACK are capped at **75.0**.

### 6.4 Reconciliation (per franchise; any failure → `UNKNOWN`, `RECONCILIATION_FAILED:<check>`)

```text
R1  Σ Minutes(planned, done) = Cp; Σ Minutes(planned) = B; Σ Minutes(excused) = E; Σ Minutes(unplanned) = U;
    Σ Minutes(planned, OutOfSequence = 1) = oos_affected        (display precision 6 dp vs exact components)
R2  {EvaluationId of job rows} = {EvaluationId of members}
R3  each READY attribute raw = receipt numerator / denominator under §6.2
R4  overall/offense/defense recompute from the attribute ratings and weights
R5  no franchise receipt or payload contains a player id
R6  (person mode) Σ_p Σ_units spm(unit) / crew_size(unit) ≤ Σ planned spm of the team
proof = canonical JSON {checks: [{id, passed, expected, observed}], inputs_sha}; ReconciliationSha = sha256(proof)
```

### 6.5 Player ratings, fits and lineups (only when the gate is open)

Units of person p = goal-of-record units of p's franchise team-shifts whose plan-of-record assignment (plan id, job,
phase kind, segment) lists p in its crew, with the canonical outcome by `UnitId`. Player PLAYBOOK, DISCIPLINE and
COMEBACK as in `12_GRIDIRON.md` §7.5; K = 600 spm; `READY` needs ≥ 3 distinct team-shifts and ≥ 120 spm else
`PROVISIONAL` (`BELOW_MIN_SAMPLE`). Fits use the position table of §7.5. Lineup:

```python
rows = sorted(ready_players, key=lambda p: p.player_id)               # pseudonymous, input-order independent
cols = formation_slots(policy)                                        # (side, position, slot) sorted; 24 slots
N, M = len(rows), len(cols)
cost[i][j] = (1000 - fit10(rows[i], cols[j].position)) * 2**(N*M) + 2**(i*M + j)   # unique optimum
# two-way only when N < 24 and allow_two_way == WHEN_SHORT: solve OFFENSE+SPECIAL, then DEFENSE separately
# N < min_ready_players (11) -> avatar_squad(franchise), proof note LINEUP_FALLBACK_AVATARS
```

### 6.6 Ids, identity and setup

`gridiron_id` inputs follow the YAML column descriptions (`GLG-sha256(scope|league code)`, `GSN-sha256(league id|season
code)`, `GFR-sha256(league id|franchise code)`, `GWK-sha256(season id|week number)`, `GPL-sha256(league id|kind|
identity)`, `GRS-sha256(season|franchise|player|from week)`, `GFD-…`, `GRR-sha256(week id|revision|inputs sha)`).
`gridiron-league --setup` registers the policy row (`gridiron.Policy`, `GPO-sha256(canonical payload)`), the league,
the season, its weeks (`week_windows`: Monday 00:00 local → next Monday 00:00 local as UTC; cutoff + 48 h), the
franchises through `usp_UpsertFranchise` (expected version 0 on create; `InkHex` = the higher-contrast of black/white,
computed, never typed), `SeasonFranchise` rows, 24 avatars per franchise, the synthetic players with enrollments and
roster entries (fixture), all idempotent: a second run changes nothing and reports `unchanged`.

### 6.7 The `gridiron_demo` canonical history (`tools/build_gridiron_demo.py --seed 2601027`)

Uses `focus.gridiron.sim.SplitMix64` (stage 25 provides it; until then a local copy in the tool with the same test
vector) so regeneration is byte-identical across Python versions. Every generator parameter below is read from the
`generator` block of `fixtures/gridiron/demo_league.json` (fixture data, not policy), never from code.

```text
for each franchise f: p_done ∈ [0.80, 0.95], p_excused = 0.03, p_oos = 0.02, p_defect ∈ [0.01, 0.04] (drawn once)
for each ISO week 2026-W33 … 2026-W44, each working day Mon–Fri, shifts S1 and S2 (S3 for DEMO-RIV):
    units: count uniform 6..12; spm = crew(1..3) × elapsed(30..240 step 30); behind factor ∈ {0.2,…,1.0} with p 0.25
    crews drawn from f's 26 synthetic people; outcome done | excused | missed by the draws; OOS charge on done units p_oos
    off-plan completions 0..2 (spm 30..120; 10% started out of sequence by choice)
    defects: per done unit with p_defect → DefectEvidence(OriginTeam = f's team) ingested 1–3 days later
    → FOCUS score.components / status_and_score / rollup.job_rows → TeamShiftPerformance, JobOutcome (with UnitId),
      FrozenGoal + GoalUnit, PlanAssignment + PlanCrewMember, DefectEvidence, ObservationFeedReceipt (ROWS, complete)
edge weeks: 12_GRIDIRON.md §16.2 (fallback, neutral, transfer, unscored, opt-out, reconciliation, late correction)
write JSONL per table + manifest.json {file: sha256}; --emit-sql-seed: disposable database only (refuse FOCUS_MODE=live)
```

## 7. SQL Server objects

| Object | Use in this stage |
| --- | --- |
| `gridiron.vCanonicalTeamShift`, `vCanonicalJobOutcome`, `vCanonicalGoalUnit`, `vCanonicalGoalOfRecord`, `vCanonicalDefectOrigin`, `vCanonicalDefectFeedCoverage`, `vEvaluateWatermark` | Canonical reads (SELECT through ownership chaining; no grant on `focus` tables except `focus.Policy`) |
| `gridiron.vCanonicalCrewMembership`, `vCanonicalTeamAuthority` | Gated person reads (never for `LIVE_TEAM`) |
| `gridiron.Policy`, `League`, `Season`, `SeasonFranchise`, `Week`, `Player`, `Enrollment` | Setup rows (immutable / append-only; generated triggers 52050–52056) |
| `gridiron.usp_UpsertFranchise` | Franchise head (52001–52004) |
| `gridiron.usp_AddRosterEntry`, `usp_EndRosterEntry` | Roster rules (52010–52018) |
| `gridiron.FeedReceipt`, `RatingRun`, `FranchiseRating`, `FranchiseAttribute`, `MeasureReceipt`, `PlayerRating`, `PlayerAttribute`, `PlayerPositionFit` | One rating-run transaction (immutable; CHECKs enforce unknown = NULL, unavailable = weight 0, neutral without raw) |
| `gridiron.usp_PurgePlayerEvidence`, `usp_ErasePlayerEvidence` | Retention role only (A110) |
| `gridiron.Audit` | Appended by every procedure |

Docs: [`docs/sql/14_gridiron.md`](../docs/sql/14_gridiron.md). The SQL repository maps each THROW number to a typed
exception (`GridironLockUnavailable` 52001, `GridironVersionConflict` 52003/52020, `GridironIdempotencyConflict` 52010,
`TeamMembershipUnverified` 52013, `GridironNotOptedIn` 52014, `GridironRosterOverlap` 52015, …) and never retries a
domain error except a version conflict (re-read once).

## 8. Failure behavior and reason codes

| Code | Level | Meaning → effect |
| --- | --- | --- |
| `NO_PLANNED_WORK` | franchise | Canonical neutral → `NEUTRAL`, carried forward |
| `NO_SAMPLE` | attribute | n = 0 → attribute `NEUTRAL`, carried forward |
| FOCUS reasons (`SHIFTS_NOT_SCORED: k of n`, `COMPONENT_UNKNOWN`, `MIXED_POLICY`, `WINDOW_OPEN`, …) | franchise | Canonical unknown → `UNKNOWN` (reason passed through verbatim) |
| `DEFECT_FEED_NOT_CERTIFIED`, `DEFECT_FEED_BEHIND` | scope | Every franchise `UNKNOWN` |
| `UNIT_OUTCOME_MISSING`, `UNIT_OUTCOME_OPEN`, `GOAL_PAYLOAD_INCOMPLETE`, `GRADING_POLICY_MISMATCH` | franchise | `UNKNOWN` |
| `RECONCILIATION_FAILED:R1` … `:R6` | franchise | `UNKNOWN`, card withheld |
| `UNAVAILABLE_DEC_32`, `UNAVAILABLE_DEC_31`, `UNAVAILABLE_NO_PRODUCER`, `OFFPLAN_NOT_ATTRIBUTABLE`, `ROLE_ATTRIBUTION_UNVERIFIED` | attribute | `UNAVAILABLE`, weight 0 |
| `BELOW_MIN_SAMPLE`, `INPUT_PURGED`, `OPTED_OUT`, `TEAM_MEMBERSHIP_UNVERIFIED` | player | `PROVISIONAL`, `UNKNOWN`, `EXCLUDED`, `EXCLUDED` |
| `LINEUP_FALLBACK_AVATARS` | lineup proof | Avatar squad fielded |
| `GRIDIRON_POLICY_INVALID`, `CANONICAL_VIEW_DRIFT`, `FEED_UNREADABLE` | run | `RatingRun.Outcome = REJECTED`, no franchise rows |
| `PLAYER_CARDS_DISABLED`, `GRIDIRON_DISABLED`, `GRIDIRON_LIVE_NOT_CONFIRMED` | gate | Blocked (cards.py; API in stage 28) |

A Gridiron failure never fails, delays or changes a FOCUS step; the CLI exits 0 for `UNKNOWN`/`NEUTRAL` outcomes (valid
results), 2 for a rejected run, 3 when the store is unavailable.

## 9. Tests to write

| Test | GIVEN / WHEN / THEN | Case |
| --- | --- | --- |
| `test_import_boundary` | AST scan of `focus/` → only the allowed importers import `focus.gridiron`; `focus.gridiron` imports only allowed modules | A91, A101 |
| `test_disable_or_delete_gridiron_changes_nothing` | Build plans, validations, scores, XP and eligibility for `manufacturing_demo` with Gridiron enabled, disabled, and with `focus/gridiron` removed from a temp copy → byte-identical outputs | A91 |
| `test_gridiron_vocabulary` | Tokenize identifiers, payload keys, reason codes and strings → no `score`/`grade` outside the allowlist; no component arithmetic outside `canonical.*` | A101 |
| `test_pooled_not_averaged` | Members D 400/Cp 200 + D 100/Cp 100 → adherence exactly 3/5; rating uses 0.6, never 0.75 | A102 |
| `test_franchise_rating_ignores_players` | Change every player rating in the fixture → franchise rows byte-identical; franchise overall ≠ mean of player overalls | A102 |
| `test_worked_example_riveters` | §6.3 inputs → 86.8 / 92.8 / 96.9 / 97.1 / 79.4; 91.1 / 87.8 / 97.0; season start capped at 75.0 | — |
| `test_neutral_week_carries_forward` | Torque week 4 (no planned work) → `NEUTRAL`, `NO_PLANNED_WORK`, every rating equal to week 3 | A93 |
| `test_unscored_shift_makes_franchise_unknown` | Volt week 6 with one unknown team-shift → `UNKNOWN`, NULL ratings, reason `SHIFTS_NOT_SCORED: 1 of n`; never 0 | A93 |
| `test_uncertified_defect_feed_withholds_every_card` | `gridiron_feed_uncertified` → every franchise `UNKNOWN` `DEFECT_FEED_NOT_CERTIFIED` | A93 |
| `test_reconciliation_mismatch_withholds_the_card` | Steel week 7 job record ≠ components → `UNKNOWN` `RECONCILIATION_FAILED:R1`; other franchises `READY`; run `FROZEN` | A93 |
| `test_unavailable_attributes_weight_zero` | SPEED/PLAYMAKING/TEAMWORK `UNAVAILABLE`, weight 0, reason; a policy giving SPEED weight 0.1 → `GRIDIRON_POLICY_INVALID` | — |
| `test_unknown_week_is_never_a_prior` | Week 6 unknown, week 7 ready → week 7 priors come from week 5 | A93 |
| `test_receipts_reproduce` | Recompute every READY attribute from its `MeasureReceipt`, every feed digest from canonical rows and every `ReconciliationSha` → equal | A109 |
| `test_rating_run_idempotent` | Rate week 3 twice → same ids, hashes and row counts; second write is a no-op | A107 (stage 25 completes it) |
| `test_live_team_reads_no_person_data` | `gridiron_live_team` with a repository spy → crew and team-authority methods never called; squads are avatars | A103 |
| `test_consent_filter_first` | Fixture with 2 never-opted-in people per franchise → their crew rows are dropped before measures; no row, receipt or log mentions them; an opted-out rostered player → `EXCLUDED` only | A103 |
| `test_player_cards_gate` | Live mode, OD-19 open → `player_card_gate` returns `PLAYER_CARDS_DISABLED`; `LIVE_PERSONAL` league creation refused; fixture synthetic cards allowed; caller not self/lead → not found | A92 |
| `test_identity_token_and_no_personal_data` | Token = HMAC(key, scope\|person); scan all Gridiron rows and payloads for person ids, BEMS ids and names → none | A92 |
| `test_lineup_unique_optimum_and_fallback` | Shuffle input order → same lineup; 10 READY players → avatar squad with `LINEUP_FALLBACK_AVATARS`; never mixed | — |
| `test_roster_rules_sql` | On SQL Server: borrowing, missing membership receipt, not opted in, overlap → 52011–52015; replay is a no-op | A92 |
| `test_jersey_ink_is_computed` | Every franchise `InkHex` equals the higher-contrast of black/white and reaches ≥ 4.5:1 | A95 |
| `test_demo_history_byte_identical` | Regenerate `gridiron_demo` → manifest hashes equal | — |
| `test_sql_and_fixture_repositories_agree` | Rate weeks 1–8 on both repositories (SQL seeded with `--emit-sql-seed`) → identical rows and hashes | A100 analogue |
| `test_retention_procedures_only` | Ad-hoc DELETE of player evidence → 52062; purge and erase through the procedures remove player rows only; franchise receipts remain | A110 |

## 10. Lessons from the first build (what went wrong and what to do instead)

- **Personal ratings from work evidence** (L-56): the prototype rated every individual and showed any player's evidence
  to anyone. → Live leagues use avatars; person cards only in fixtures or after OD-19 with every gate; own card and
  own-team leads only.
- **Team figure = mean of player figures** (X-27): it also averaged already-rounded values while a comment claimed "full
  precision". → Pool team measures exactly (sum, then divide), round once, never read players.
- **Unknown became 0** in six places (exposure, confidence, empty unit fit, coverage, win percentage at 0 games). → NULL
  plus a reason, enforced by CHECK constraints and property tests.
- **Five categories in code, eight attributes in the documents, no mapping** (X-26). → One model of eight codes, five
  active, three unavailable with reasons, in policy.
- **A whole-league failure for one NULL category** in the SQL adapter, and no neutral concept. → Per-franchise status
  with reasons; neutral weeks carry forward; whole-run rejection only for structural breaks.
- **Opted-out people were still processed** (fixture rows and ratings for everyone, filtered only at display). → Consent
  filter before any computation; `LIVE_TEAM` never reads person data.
- **Duplicate aliases** (72 unique of 180) and a labor-efficiency category nobody adopted (DEC-32). → Generated call signs
  unique by construction; `SPEED` unavailable.

## 11. Acceptance gate

```bash
python -m pytest -q tests/unit/test_gridiron_contracts.py tests/unit/test_gridiron_evidence.py tests/unit/test_gridiron_ratings.py \
  tests/unit/test_gridiron_roster.py tests/unit/test_gridiron_boundary.py
python tools/build_gridiron_demo.py --seed 2601027 --check
python -m focus.cli gridiron-league --setup fixtures/gridiron/demo_league.json
python -m focus.cli gridiron-evidence --week 2026-W36 --dry-run      # Torque NEUTRAL
python -m focus.cli gridiron-evidence --week 2026-W38 --dry-run      # Volt UNKNOWN
bash tools/verify_sql_server.sh && python -m pytest -q tests/integration/test_gridiron_evidence_sql.py
```

Pass when: A91 (byte-identical FOCUS outputs with Gridiron enabled/disabled/deleted), A92 (gate and visibility at the
`cards.py` level), A93 (neutral, unknown, reconciliation) and the proposed A101–A103, A109, A110 are observed with
expected and observed values in `evidence/24/REPORT.md`; the worked example matches; SQL and fixture repositories agree;
the policy bundle (60 keys) validates. Record P-01…P-06 as present. Set stage 24 to `fixture_verified` in
`docs/execution/STATUS.json` with changed paths, commands and case results.

## 12. Do not

- Do not import anything from `focus.engine`, `focus.validation`, `focus.publication`, `focus.analytics` or
  `focus.eligibility`, and never let them import Gridiron.
- Do not compute A, H, a share or any weighted figure from components in Gridiron; do not average across team-shifts,
  players or weeks to make a team figure.
- Do not turn unknown into 0, a mean, last week's value or "provisional 70" — only a neutral week carries forward.
- Do not read crew or team-authority data for a `LIVE_TEAM` league; do not keep a person id, BEMS id or name anywhere.
- Do not create a `LIVE_PERSONAL` league or enable player cards or an individual leaderboard by code, environment or
  "temporary" flag.
- Do not weight anything by criticality, delivery cost, late days, throughput or output per hour.
- Do not call any Gridiron number a score or grade, in code, payloads or copy.

## 13. Hand-off to the next stage

Stage 25 receives `rate_week` (a deterministic `RatingRunResult` written in one transaction), `collect_week_evidence`
with feed receipts and `InputsSha` (the late-correction signal), the due check of `12_GRIDIRON.md` §4.1, the league,
season, weeks, franchises, avatars and person rosters, `select_lineup` and `avatar_squad`, and the `gridiron_demo` league
with its edge weeks. Stage 25 adds the engine, fixtures, results, standings, awards, the week state machine and the
weekly worker; stage 28 exposes `cards.py` through the API and the UI.
