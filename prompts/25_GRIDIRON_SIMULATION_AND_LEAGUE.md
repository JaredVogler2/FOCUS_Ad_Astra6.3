# Prompt 25 — Gridiron II: game simulation, weekly worker and persistence

> Stage 25 of 31 · **Needs:** 24 (evidence, ratings, rosters, lineups, the `gridiron_demo` league) · **Produces:** the
> pure deterministic engine `gridiron-sim-2` (SplitMix64, integer probabilities, special teams, bounded playoff
> overtime), schedules, standings, playoffs and awards, the week state machine and the weekly worker behind the pipeline
> step `gridiron_week`, late-correction revisions, game persistence with independent SQL checks, replay and calibration
> commands, Gridiron retention · **Requirement IDs:** C61, C63, C64 · **Acceptance cases:** A91, A93, A94 (and the
> proposed A104, A105, A106, A107 in `docs/reference/12_GRIDIRON.md` §16)

## 1. Why this stage matters

A league is only credible if its games are fair, reproducible and explainable. Anyone must be able to take a stored game,
re-run it from its seed and frozen ratings, and get the same play log byte for byte; a stronger franchise must win more
often without ever being certain to; a game must always end; and nothing about the games may leak back into FOCUS. The
prototype's engine had none of the special-teams rules a football fan expects, cancelled touchdowns when a fumble came
after the scoring run, showed every game ending at 15:00 of the fourth quarter, gave the wrong team home field in the
final, used seeds that overflowed SQL `bigint`, and computed the league lazily on the first web request (L-56). This stage
builds the engine and the weekly worker that freezes ratings, plays every fixture, rebuilds standings, closes the week —
and re-opens it honestly when FOCUS corrects a fact.

## 2. Read first (exact files and sections in this repository)

| Read | Why |
| --- | --- |
| `docs/reference/12_GRIDIRON.md` §4, §8–§12, §15–§17 | Week state machine and due rule, the engine (seed, PRNG, strength, probabilities, flow, attribution, invariants, calibration), schedule, standings, playoffs, awards, worker, revisions, SQL objects, policy keys, cases |
| `docs/sql/14_gridiron.md` — `Week`, `WeekRun`, `Fixture`, `GameResult`, `LineupSlot`, `Play`, `BoxStat`, `StandingRow`, `Award`, `Audit` | Storage, CHECK constraints, lifecycle |
| `sql/programmability/08_gridiron.sql` — `usp_AdvanceWeek`, `usp_ReviseWeekRatings`, `usp_CheckGameResult`, `usp_PurgeGameReplays`, `usp_PurgePlayerEvidence`, `usp_ErasePlayerEvidence`, `vCurrentGameResult`, `vCurrentFranchiseRating`, `vLeagueWeek` | Procedures and their THROW numbers |
| `docs/reference/10_PIPELINE_AND_OPERATIONS.md` §2 (step E3), §5 (workers), retention table | Where `gridiron_week` runs and what it may never block |
| `prompts/20_PRESHIFT_PIPELINE.md` — step registry, receipts, `NOT_INSTALLED` | The step slot this stage fills |
| `docs/reference/13_ACCEPTANCE_CATALOG.md` — C61, C63, C64, A91, A93, A94 | Requirements and cases |
| `docs/reference/03_POLICY_REGISTRY.md` §4a and `12_GRIDIRON.md` §15 | `gridiron.seed_derivation`, `gridiron.sim.*` (probabilities, run yards, ranges, decisions, spots, attribution tickets, two-point margins, guard, overtime), `gridiron.season.*`, `gridiron.week.*`, `gridiron.revision.*`, `gridiron.worker.*`, `gridiron.awards.mvp_points_weights`, `gridiron.retention.*` |

## 3. Inputs you can rely on (from earlier stages)

- **Stage 24:** `collect_week_evidence` (feed receipts, `InputsSha`), `rate_week` → `RatingRunResult` written in one
  transaction, the due check (`league.is_due(week, as_of, watermark)`), `select_lineup` / `avatar_squad`, the league,
  season, weeks, franchises, avatars, rosters, the Gridiron repository with its SQL and fixture implementations, and the
  `gridiron_demo` league with its edge weeks (fallback, neutral, transfer, unscored, opt-out, reconciliation, correction).
- **Stage 20:** the pipeline runner, `StepSpec("gridiron_week", 3, "gridiron", ("evaluate",), …)`, step receipts, the
  outbox writer, leases and idempotency keys; `focus.WorkerRun` for queued commands.
- **Stages 01–04:** policy bundle `gridiron-v1` (60 keys), canonical JSON and SHA-256 helpers, the SQL install and
  generated grants (role `focus_gridiron_worker`; `focus_retention` for the purge and erase procedures).

## 4. Deliverables (exact names)

| Path | Contents |
| --- | --- |
| `focus/gridiron/sim.py` | `class SplitMix64` (`next_u64`, `uniform_int(lo, hi)`, `chance(ppm)`, `state`), `game_seed(engine, league_id, season_id, week_number, slot) -> int`, `adv10(off, def_, mu_off, mu_def, clamp) -> int`, `simulate_game(spec: FixtureSpec, home: TeamStrength, away: TeamStrength, home_lineup: Lineup, away_lineup: Lineup, sp: SimPolicy, seed: int) -> GameLog` (pure: no I/O, clock, SQL or global randomness), `play_sha(play)`, `play_log_sha(plays)`, `box_score_sha(box)`, `lineup_sha(proof)`. |
| `focus/gridiron/league.py` (additions) | `round_robin(franchises, regular_weeks) -> list[list[Pairing]]`, `create_fixtures(season, week)`, `playoff_fixtures(standings, week, phase) -> list[FixtureSpec]`, `build_standings(results, season, through_week) -> list[StandingRow]`, `awards_for_week(...)`, `season_awards(...)`, `mvp_points(box_lines) -> Decimal`, `is_due(...)` (from stage 24). |
| `focus/gridiron/worker.py` | `run_closed_weeks(as_of: datetime, services: Services) -> GridironReceipt`; `process_week(services, league, season, week, as_of, run_key) -> WeekReceipt`; `rate_and_freeze(...)`, `play_week(...)`, `close_week(...)`, `revise_week(...)`; `worker_rebuild_week(run: WorkerRun) -> dict` (kind `gridiron_rebuild_week`, role `gridiron`). |
| `focus/data/repositories.py` (`GridironRepository` additions) + SQL/fixture implementations | `claim_week_run(week_id, key, owner, lease_seconds)`, `finish_week_run(...)`, `fixtures(week_id)`, `write_fixtures(...)`, `write_game_result(result, slots, plays, box)` (one transaction **including** `EXEC gridiron.usp_CheckGameResult`; any error rolls back), `current_results(season_id, through_week)`, `rebuild_standings(season_id, through_week, rows)` (delete + insert of the projection in one transaction), `append_awards(...)`, `advance_week(week_id, expected_version, to_state, rating_run_id, actor, request_id, now)`, `revise_week_ratings(...)`. |
| `focus/orchestration.py` (step registry) | Replace the `gridiron_week` `NOT_INSTALLED` no-op with `run_closed_weeks`; the runner writes the step receipt and one outbox event `gridiron.week.closed` per closed week. |
| `focus/retention.py` | Kinds `GRIDIRON_REPLAY` (`usp_PurgeGameReplays`, `gridiron.retention.replay_days`) and `GRIDIRON_PLAYER_EVIDENCE` (`usp_PurgePlayerEvidence`, `gridiron.retention.player_evidence_days`), each writing a `focus.RetentionRun` receipt. |
| CLI | `python -m focus.cli gridiron-week --week YYYY-Www \| --closed [--rebuild] [--enqueue] [--as-of T]`; `gridiron-replay --fixture GFX-… [--revision n]` (re-simulate from stored seed, ratings and lineups; compare `PlayLogSha`, `BoxScoreSha`; exit 1 on mismatch); `gridiron-calibrate --games 10000 --seed 2601027 [--out evidence/25/]`; `gridiron-erase --player GPL-… --request-id R` (retention role). |
| `tests/unit/test_gridiron_sim.py`, `test_gridiron_league.py`, `test_gridiron_worker.py`, `tests/integration/test_gridiron_week_sql.py`, `tests/slow/test_gridiron_calibration.py` | §9 |

## 5. Rules (normative)

1. MUST keep `simulate_game` pure: its only inputs are the fixture spec, the two franchises' offense/defense ratings and
   league centering, the two lineups, the simulation policy and the seed; same inputs → byte-identical `GameLog`. (C64, A94)
2. MUST derive the seed as `sha256("gridiron-seed|" + engine | league id | season id | week number | slot)`, first 8
   bytes big-endian, masked with `0x7FFF_FFFF_FFFF_FFFF`; never from the clock, a counter or the revision; store it with
   `EngineVersion`. (C64)
3. MUST use SplitMix64 with rejection sampling and integer parts-per-million probabilities exactly as `12_GRIDIRON.md`
   §9.2–§9.4; MUST NOT use `random`, floats in a probability or `hash()`. (C64)
4. MUST make outcomes depend only on franchise offense and defense ratings (centered per rating run, clamped to ±200
   tenths); player ratings MAY choose the lineup and who is credited, never an outcome probability. (C61, C64)
5. MUST model kickoffs, punts, field goals, PATs, two-point tries, safeties, interceptions, lost fumbles, turnovers on
   downs, halftime and bounded playoff overtime as specified; MUST state (not fake) what is not modeled: penalties,
   timeouts, fatigue, formations. (C64)
6. MUST check a touchdown before a fumble on a run; MUST NOT let a play span a quarter; MUST end the last regulation play
   at 0:00. (C64)
7. MUST write exactly one row per play with markers folded into `Outcome`/`FirstDown`, the pre-play `DistanceToGo` ≥ 1,
   spots in 0–100, `ClockSecondsRemaining` in 0–900 for Q1–Q4 and NULL for Q5–Q7, and an `RngDigest`. (C64, A105)
8. MUST end every game within `gridiron.sim.max_plays`; a playoff game tied after `gridiron.sim.overtime_rounds` goes to
   the higher seed (`HIGHER_SEED`); regular-season ties stand. (C64)
9. MUST credit statistics by position (§9.6 of the spec): K kicks, P punts, DL/LB sack, tacklers by position, QB never
   kicks; the 27 `StatCode`s only; box statistics MUST equal the play events. (C64)
10. MUST NOT simulate a fixture whose franchise is `UNKNOWN` in the head run: write `RATING_UNKNOWN` with the reason, no
    seed, points, lineup or plays; in a playoff fixture the higher seed advances (`HIGHER_SEED_BY_VOID`). (C63, A93, A104)
11. MUST persist a game (result, lineup slots, plays, box statistics) in one transaction that also runs
    `gridiron.usp_CheckGameResult`; any violation rolls everything back, leaves the week `RATING_FROZEN` and fails the step
    with `GRIDIRON_SIM_INVARIANT`. (C64, A105)
12. MUST move weeks only through `usp_AdvanceWeek` / `usp_ReviseWeekRatings` with the expected version; MUST freeze a
    week only when due (`12_GRIDIRON.md` §4.1: cutoff passed, evaluate watermark past the cutoff, previous week closed, live
    league confirmed, policy valid); otherwise record `not_due` with the reason. (C61, C63)
13. MUST make the worker idempotent and resumable: a `WeekRun` lease per (week, idempotency key); a replayed finished key
    returns its stored receipt; deterministic ids everywhere; a crash resumes from the durable state. (C63, A107)
14. MUST detect late corrections by recomputing `InputsSha` for frozen weeks inside `gridiron.revision.lookback_days`;
    on change MUST create rating revision n + 1, re-simulate **every** fixture of the week as a new result revision on the
    new head (same seeds), rebuild standings for that week and every later closed week, and revise awards; MUST keep every
    earlier revision. Outside the lookback or in a closed season: report `LATE_CORRECTION_IGNORED`, change nothing. (C63, A107)
15. MUST bind priors at freeze: revising week k never re-rates frozen weeks k + 1 …. (C63)
16. MUST build standings only from current `SIMULATED` regular-season results; `RATING_UNKNOWN`/`VOIDED` count as
    `NotPlayed`; `WinPct` NULL when nothing was played; rank by (−league points, −point difference, −points for, code);
    playoff games never change standings. (C63)
17. MUST create playoff fixtures only after the previous week closes, with the higher seed at home in every playoff game.
    (C64)
18. MUST derive every count (weeks, games, franchises, playoff slots) from season data; nothing is fixed in code. (C61)
19. MUST persist awards append-only (`CHAMPION`, `RUNNER_UP`, `WEEK_GAME_BALL`; `MVP_POINTS_LEADER` only when
    `gridiron.individual_leaderboard.enabled`); a re-simulation that changes an award revokes and replaces it; awards
    never feed XP, eligibility or anything in FOCUS. (C61)
20. MUST run only in the `gridiron` role after `evaluate`, outside the 20-minute plan window; a Gridiron failure MUST NOT
    fail, delay or alter any FOCUS step; the runner (not Gridiron) writes the outbox event. (C61, A91)
21. MUST compute everything in the worker; the web reads frozen rows; nothing is computed on a GET or in the browser.
    (C61)
22. MUST keep replays verifiable after retention: purged plays regenerate from the stored seed, ratings and lineups and
    must hash to `PlayLogSha` (`gridiron-replay`). (C64)
23. MUST apply retention only through the procedures and the retention role; erasure removes one person-player's
    evidence at once and keeps the pseudonymous player and football rows. (C62, A110)

## 6. Algorithms and data flow

### 6.1 Seed, PRNG and strength

```python
def game_seed(engine, league_id, season_id, week_number, slot):
    s = "|".join(["gridiron-seed", engine, league_id, season_id, str(week_number), str(slot)])
    return int.from_bytes(hashlib.sha256(s.encode()).digest()[:8], "big") & 0x7FFF_FFFF_FFFF_FFFF

class SplitMix64:                      # test vector: seed 0 → e220a8397b1dcdaf, 6e789e6aa1b965f4, 06c45d188009454f
    def __init__(self, seed): self.state = seed & MASK
    def next_u64(self):
        self.state = (self.state + 0x9E3779B97F4A7C15) & MASK
        z = self.state
        z = ((z ^ (z >> 30)) * 0xBF58476D1CE4E5B9) & MASK
        z = ((z ^ (z >> 27)) * 0x94D049BB133111EB) & MASK
        return z ^ (z >> 31)
    def uniform_int(self, lo, hi):
        n = hi - lo + 1; limit = (1 << 64) - ((1 << 64) % n)
        while True:
            x = self.next_u64()
            if x < limit: return lo + x % n
    def chance(self, ppm): return self.uniform_int(0, 999_999) < ppm

def adv10(off_x, def_y, mu_off, mu_def, clamp=200):        # Decimal ratings, exact means of the run's rated franchises
    return max(-clamp, min(clamp, int(round_half_up(10 * ((off_x - mu_off) - (def_y - mu_def)), 0))))
```

Example (`gridiron_demo`): league `GLG-06ca527b…`, season `GSN-a5aa0d97…`, week 1, slot 1 → seed
`3643610477029687211`; the first draw `uniform_int(0, 1)` is 1 (away receives), the next `uniform_int(0, 999_999)` is
616508. Put both in a unit test.

### 6.2 The game loop

```python
def simulate_game(spec, home, away, hl, al, sp, seed) -> GameLog:
    rng = SplitMix64(seed); g = State(quarter=1, clock=900, points={home: 0, away: 0})
    first_receiver = home if rng.uniform_int(0, 1) == 0 else away
    g.pending_kickoff = kicking_team = other(first_receiver)
    while not g.regulation_over and len(g.plays) < sp.max_plays:
        if g.pending_try:      try_after_touchdown(g)            # PAT or TWO_POINT; 0 s
        elif g.pending_kickoff: kickoff(g)                        # touchback 600,000 ppm, else return 15..40; 4..8 s
        else:                  scrimmage(g)                       # 4th-down decision, pass/run, outcome, downs
        end_of_quarter_rules(g)    # clock 0: Q1→Q2 / Q3→Q4 keep the drive; Q2 → halftime (pending kickoff by
                                   # first_receiver, a scorer's kickoff is cancelled); Q4 → regulation over
    if spec.phase != "REGULAR" and g.points[home] == g.points[away]:
        overtime(g)                # rounds 1..3, Quarter 5..7, clock NULL, own 25, home first in odd rounds
    return finish(g)               # winner, tiebreak rule, hashes, guard flag
```

Scrimmage (offense O at spot y, down d, distance t, adv = `adv10` for O's offense v D's defense; every number shown is
the current value of a `gridiron.sim.*` key and is read from the policy, never written in code):

```text
if d == 4: decide GO (t ≤ 1 and y ≥ 40, or Q4 ≤ 300 s trailing by 1–8; OT: trailing on the 2nd possession)
           | FIELD_GOAL (y ≥ 63; OT: only if it ties or wins, or on the 1st possession) | PUNT
PASS if chance(pass_ppm(t, quarter, clock, margin)) else RUN
PASS:  chance(sack) → loss uniform(2,9) (spot ≤ 0 → SAFETY)
       elif chance(int) → return uniform(0,22); D at min(99, 100 − y + return), 1st & 10
       elif chance(cmp) → gain uniform(1,13) [+ uniform(6,24) if chance(140,000)]; y + gain ≥ 100 → TOUCHDOWN
       else INCOMPLETE
       then attribution picks: target (WR1×2, WR2×2, WR3, TE1, RB1), defender (DB×2, LB×1) or rusher (DL×2, LB×1)
RUN:   z = Σ12 uniform(0, 999,999) − 5,999,994; yards = clamp(round_half_away(((4,500 + 12·adv)·10^6 + 4,100·z) / 10^9), −5, 21)
       y′ ≥ 100 → TOUCHDOWN (no fumble draw) | y′ ≤ 0 → SAFETY | chance(8,000) → FUMBLE_LOST (D at 100 − y′) | GAIN/NO_GAIN/LOSS
       then the tackler pick (DL×1, LB×2, DB×1) unless a touchdown
DOWNS: gain ≥ t → FirstDown = 1, d = 1, t = min(10, 100 − y′); else d += 1; a failed 4th down → TURNOVER_ON_DOWNS
FIELD_GOAL: chance(fg(y, adv)) → +3 then kickoff by O | miss → D at 100 − y
PUNT:  p = uniform(33,53); y + p ≥ 100 → TOUCHBACK (D at 20) | PUNTED (D at 100 − (y + p))
TOUCHDOWN: +6; pending try: TWO_POINT when Q4/OT and margin after the TD ∈ {−10, −5, −2, 1, 5}, else PAT (940,000)
CLOCK: run/complete/sack 22–38 s; incomplete 5–9; interception 8–16; punt/FG 5–9; tries 0; ClockSecondsRemaining = max(0, s − tick)
```

The draw order inside each play is exactly the order written above (call, outcome draws, yardage, attribution picks);
document it in the module and assert it with recorded `RngDigest`s for the first 20 plays of the example game.

### 6.3 Hashes and the game log

- `PlaySha` = SHA-256 of canonical JSON {number, quarter, clock, possession, defense, down, distance, yard_line,
  end_yard_line, play_type, outcome, yards, first_down, points, scoring_franchise, home_after, away_after, actor, target,
  defender, rng_digest, description} — no `GameResultId`, so a re-simulated revision with unchanged inputs has identical
  hashes.
- `PlayLogSha` = SHA-256 of the JSON list of `PlaySha` in order; `BoxScoreSha` = SHA-256 of the sorted (player, code,
  value) list; `LineupSha` = SHA-256 of both lineup proofs (slots, fits, squad kind, fallback reason).
- `GameResultId = GGR-sha256(fixture id | revision)`; `BoxStat.DisplayOrder` = server order (franchise home first,
  then QB, RB, WR, TE, DL, LB, DB, K, P, slot).

### 6.4 Schedule, playoffs, standings and awards

```python
def round_robin(franchises, regular_weeks):
    c = list(franchises) + ([None] if len(franchises) % 2 else []); n = len(c); rounds = []
    for r in range(n - 1):
        rounds.append([((c[i], c[n-1-i]) if (r + i) % 2 == 0 else (c[n-1-i], c[i]))
                       for i in range(n // 2) if c[i] is not None and c[n-1-i] is not None])
        c = [c[0], c[-1], *c[1:-1]]
    return [rounds[w % (n-1)] if (w // (n-1)) % 2 == 0 else [(b, a) for a, b in rounds[w % (n-1)]]
            for w in range(regular_weeks)]
```

Six franchises and 10 weeks give each ordered pair exactly once. Playoffs (4): seed 1 v 4 and 2 v 3 (higher seed home);
final: higher remaining seed at home; (2): 1 v 2. Standings per `12_GRIDIRON.md` §10 (`WinPct = round_half_up((W +
T/2)/Played, 3)`, NULL at 0 played; 13 of 18 → 0.722). Awards per §10 (`WEEK_GAME_BALL`: largest winning margin among the
week's simulated games, ties by higher league points then lower slot; `mvp_points` from box statistics only).

### 6.5 The weekly worker

```python
def run_closed_weeks(as_of, services) -> GridironReceipt:
    if not services.settings.gridiron_enabled or not services.gridiron_policy.enabled: return disabled()
    receipt = GridironReceipt(as_of=as_of)
    for league in services.repo.active_leagues(services.scope):
        if league.mode != "FIXTURE" and not services.gridiron_policy.live_confirmed:
            receipt.not_due.append(("*", "GRIDIRON_LIVE_NOT_CONFIRMED")); continue
        season = services.repo.open_season(league.id)
        revise_frozen_weeks(services, league, season, as_of, receipt)         # §6.6, before advancing
        for week in services.repo.weeks(season.id, states=("UPCOMING", "OPEN", "RATING_FROZEN", "SIMULATED")):
            r = process_week(services, league, season, week, as_of, run_key=services.idempotency_key)
            receipt.add(r)
            if r.stopped: break                                                  # weeks advance in order
    return receipt

def process_week(...):
    run = repo.claim_week_run(week.id, run_key, owner, lease_seconds=900)    # replay of a finished key → stored receipt
    if week.state == "UPCOMING" and as_of >= week.start_utc: advance(week, "OPEN")
    if week.state == "OPEN":
        reason = league_mod.is_due(week, as_of, repo.evaluate_watermark(scope), previous_week_closed, policy)
        if reason: return finish_not_due(run, reason)
        result = ratings.rate_week(evidence.collect_week_evidence(...), priors(...), policy)
        repo.write_rating_run(result)                                           # one transaction (stage 24)
        advance(week, "RATING_FROZEN", rating_run_id=result.rating_run_id)
    if week.state == "RATING_FROZEN":
        ensure_fixtures(week)                                                   # playoff fixtures when needed
        for fx in repo.fixtures(week.id):
            if current_result_on_head(fx, week): continue                       # resume after a crash
            repo.write_game_result(*play_fixture(fx, head_ratings, lineups, policy))   # includes usp_CheckGameResult
        advance(week, "SIMULATED")
    if week.state == "SIMULATED":
        repo.rebuild_standings(season.id, week.number, league_mod.build_standings(...))
        repo.append_awards(league_mod.awards_for_week(...))
        advance(week, "CLOSED")
    return finish_completed(run, ...)
```

`advance` calls `usp_AdvanceWeek` with the version just read; on `52020` it re-reads once and continues from the state
found (another worker may have advanced it); on `52001` the attempt fails and the lease expires.

### 6.6 Late corrections

```python
def revise_frozen_weeks(services, league, season, as_of, receipt):
    for week in repo.weeks(season.id, states=("RATING_FROZEN", "SIMULATED", "CLOSED")):
        if week.cutoff_utc < as_of - timedelta(days=policy.revision_lookback_days): continue
        ev = evidence.collect_week_evidence(...)
        if ev.inputs_sha == repo.head_run(week.id).inputs_sha: continue
        result = ratings.rate_week(ev, priors_bound_at_freeze(week), policy, revision=head.revision + 1,
                                   supersedes=head.id, reason="LATE_CORRECTION")
        repo.write_rating_run(result); repo.revise_week_ratings(week.id, week.version, result.rating_run_id, "LATE_CORRECTION")
        # the week is RATING_FROZEN again: process_week re-simulates every fixture as revision + 1 (same seeds),
        # then rebuilds standings for this week and every later CLOSED week, revises awards and closes it again
```

### 6.7 Calibration (`gridiron-calibrate`)

For each adv10 bucket {−200…−101, −100…−1, 0, 1…100, 101…200} build synthetic rating pairs at the bucket midpoint,
simulate 10,000 games with avatar squads and seeds `game_seed("calibration", "CAL", str(seed), bucket, i)`, and report:
home W/L/T frequencies, points per team (mean, p10, p90), plays per game, completion rate, sack rate, turnovers per
game, field-goal success, two-point attempts, overtime rounds used, guard hits, games per second. The report
(`evidence/25/calibration.json`, `.md`) must meet `12_GRIDIRON.md` §9.9: home-win frequency strictly increasing across
buckets, underdog wins > 0 at the clamp, guard hits 0, ranges met.

## 7. SQL Server objects

| Object | Use |
| --- | --- |
| `gridiron.Week` + `usp_AdvanceWeek` (52019–52026), `usp_ReviseWeekRatings` (52027–52029) | State machine, revisions |
| `gridiron.WeekRun` | Lease and idempotency per (week, key); statuses `queued`, `running`, `completed`, `failed`, `not_due` |
| `gridiron.Fixture`, `GameResult`, `LineupSlot`, `Play`, `BoxStat` | Games (immutable; CHECKs: outcome field rules, seed ≥ 0, clock/quarter, down/distance, yard bounds, points, side/position, unique player per side) |
| `gridiron.usp_CheckGameResult` (52031–52041) | Independent result check inside the write transaction |
| `gridiron.StandingRow` | Rebuildable projection per (season, through week) |
| `gridiron.Award` | Append-only with revisions; dedupe key unique |
| `gridiron.vCurrentGameResult`, `vCurrentFranchiseRating`, `vLeagueWeek` | Reads for the worker and stage 28 |
| `gridiron.usp_PurgeGameReplays` (52043), `usp_PurgePlayerEvidence` (52042), `usp_ErasePlayerEvidence` (52044, 52045) | Retention role only |
| `gridiron.Audit` | Every state change, revision, purge and erasure |

Docs: [`docs/sql/14_gridiron.md`](../docs/sql/14_gridiron.md). The integration tests run on a disposable SQL Server 2022
after `tools/verify_sql_server.sh` (which also runs `sql/tests/10_gridiron_test.sql`).

## 8. Failure behavior and reason codes

| Code | Where | Effect |
| --- | --- | --- |
| `CUTOFF_NOT_REACHED`, `EVALUATE_PENDING`, `PREVIOUS_WEEK_OPEN` | due check | `WeekRun.Status = not_due`; step completes (no-op) |
| `GRIDIRON_LIVE_NOT_CONFIRMED`, `GRIDIRON_DISABLED` | worker | `not_due`; nothing written |
| `GRIDIRON_POLICY_INVALID` | rating | Run `REJECTED`; week stays `OPEN`; step `failed` (exit 2) |
| `HOME_RATING_UNKNOWN`, `AWAY_RATING_UNKNOWN`, `BOTH_RATINGS_UNKNOWN` | fixture | `RATING_UNKNOWN` result; `NotPlayed` |
| `VOIDED_BY_REVIEW` | fixture | `VOIDED` revision (reviewed operator command, audited) |
| `SIM_GUARD_REACHED` | game receipt | Game ends at the guard; calibration must show 0 |
| `GRIDIRON_SIM_INVARIANT` (+ SQL code 52031–52041) | write | Transaction rolled back; week stays `RATING_FROZEN`; step `failed` |
| `LATE_CORRECTION`, `LATE_CORRECTION_IGNORED` | revision | Revision written / reported only |
| 52001 lock, 52020 version | procedures | Lock: attempt fails, lease expires; version: re-read once |

Exit codes: 0 completed or not due, 2 rejected/invariant failure, 3 store unavailable. FOCUS steps never wait on these.

## 9. Tests to write

| Test | GIVEN / WHEN / THEN | Case |
| --- | --- | --- |
| `test_splitmix_vectors_and_uniform` | Seed 0 → the three published outputs; `uniform_int` never exceeds bounds over 10^6 draws; rejection used for n not a power of two | A94 |
| `test_seed_derivation_and_width` | The `gridiron_demo` example → 3643610477029687211; 10^5 random fixtures → every seed in [0, 2^63 − 1]; seed independent of revision | A94 |
| `test_same_inputs_same_log` | Simulate the example twice and after a process restart → identical `PlayLogSha`, `BoxScoreSha`, every `RngDigest` | A94 |
| `test_first_draws_recorded` | Example game → first draw 1 (away receives), second 616508; first 20 `RngDigest`s equal the recorded list | A94 |
| `test_touchdown_before_fumble` | Force a run that reaches 100 with a fumble draw available → `TOUCHDOWN`, no fumble draw consumed | A105 |
| `test_no_play_spans_a_quarter_and_final_clock` | 10,000 games → no `ClockSecondsRemaining` < 0; last regulation play 0; Q5–Q7 clock NULL | A105 |
| `test_play_log_invariants` | 10,000 games → one row per play, numbering without gaps, points = Σ scoring plays, last play carries final points, box = play events, distance ≥ 1, spots in 0–100 | A105 |
| `test_special_teams_present` | Season of the demo → kickoffs, touchbacks, returns, punts, field goals, PATs, two-point tries and at least one safety occur; QB never kicks; DL credited with sacks | A105 |
| `test_playoff_overtime_bounded` | Tied playoff games → at most 3 rounds; tied after 3 → `HIGHER_SEED`; regular-season ties stand | A94 |
| `test_outcomes_ignore_player_ratings` | Swap person lineups for avatar squads with the same franchise ratings → identical points and outcomes (only actors change) | — |
| `test_rating_unknown_not_simulated` | Volt week 6 `UNKNOWN` → `RATING_UNKNOWN`, no seed/points/plays/lineups; standings `NotPlayed` + 1 | A93, A104 |
| `test_playoff_unknown_advances_higher_seed` | A semifinal team `UNKNOWN` → `HIGHER_SEED_BY_VOID`, winner = higher seed, final created | A104 |
| `test_round_robin_and_byes` | 6 franchises / 10 weeks → each ordered pair once; 5 franchises → one bye per round; counts derived | — |
| `test_standings_rules` | Hand-built results → league points 2W + T, `WinPct` 0.722 for 13 of 18, NULL at 0 played, tie-break order | — |
| `test_week_state_machine_sql` | Illegal transition → 52021; freeze before cutoff → 52023; simulate with a missing result → 52025; close without standings → 52026 | A93 |
| `test_check_game_result_rejects_corruptions` | Insert corrupted results (11th player missing, foreign franchise, borrowed player, mixed squad, play gap, wrong points, wrong final play, wrong winner, no box) → 52033–52041 and nothing persisted | A105 |
| `test_weekly_close_idempotent` | Run the demo season twice with the same keys → identical rows, ids and hashes; second run writes nothing | A107 |
| `test_crash_resume` | Kill the worker after 1 of 3 fixtures → next run finishes the week without duplicates | A107 |
| `test_late_correction_revision` | Riveters week 8 correction inside the lookback → rating revision 2, three result revisions (unchanged pairs byte-identical play logs), standings rebuilt for weeks 8–10, awards revised, history kept | A107 |
| `test_correction_outside_lookback_ignored` | Same correction 40 days later → `LATE_CORRECTION_IGNORED`, nothing written | A107 |
| `test_gridiron_never_blocks_focus` | Force a Gridiron failure → `collect_observations` and `evaluate` complete; plan steps unaffected | A91 |
| `test_replay_after_purge` | Purge plays of a closed season → `gridiron-replay` regenerates rows hashing to `PlayLogSha` | A94 |
| `test_retention_and_erasure` | Retention kinds write `RetentionRun`; erasure removes one player's evidence; avatar erasure → 52045 | A110 |
| `test_calibration_report` (slow) | 10,000 games per bucket → monotone home-win frequency, underdog wins > 0, guard 0, §9.9 ranges | A106 |

## 10. Lessons from the first build (what went wrong and what to do instead)

- **Fumble after a scoring run cancelled the touchdown**; **every game ended at Q4 15:00**; **the semifinal-1 winner
  hosted the final even as seed 4** (L-56). → Touchdown first; no play spans a quarter; the higher seed hosts.
- **Seeds up to 2^64 − 1** did not fit `bigint`. → 63-bit mask, engine version stored.
- **No kickoffs, two-point tries, overtime or special teams; the QB kicked; DL and OL never got a statistic; every run
  credited an LB.** → Special teams and position-aware attribution; the unmodeled parts are stated.
- **Markers stored as separate rows with distance ≤ 0** (964 rows) and a fumble spot outside 0–100. → One row per play,
  pre-play distance ≥ 1, CHECK-enforced spots.
- **The league was computed lazily on the first web request** and the box score was sorted in the browser by a second
  formula. → Weekly worker only; server order (`DisplayOrder`).
- **Only unit-average fit mattered and no Monte Carlo existed.** → Explicit, bounded formulas; calibration with
  monotonicity as evidence.
- **Corrections had no path** and results were edited in memory. → Revisions supersede; history kept; same seeds make
  unchanged games byte-identical.

## 11. Acceptance gate

```bash
python -m pytest -q tests/unit/test_gridiron_sim.py tests/unit/test_gridiron_league.py tests/unit/test_gridiron_worker.py
bash tools/verify_sql_server.sh && python -m pytest -q tests/integration/test_gridiron_week_sql.py
python -m focus.cli gridiron-week --closed --as-of 2026-11-15T12:00:00Z     # plays the gridiron_demo season
python -m focus.cli gridiron-replay --fixture <any GFX id from week 3>       # "matches": true
python -m focus.cli gridiron-calibrate --games 10000 --seed 2601027 --out evidence/25/
python -m pytest -q tests/slow/test_gridiron_calibration.py
```

Pass when A93 (unknown fixtures not played), A94 (byte-identical logs, bounded seeds, replay after restart) and the
proposed A104–A107 are observed with expected and observed values in `evidence/25/REPORT.md` (the season's standings,
champion, revision chain of week 8 and the calibration summary included); A91 still holds with the step registered; SQL
and fixture repositories produce identical rows and hashes. Set stage 25 to `fixture_verified` in
`docs/execution/STATUS.json` with changed paths, commands and case results.

## 12. Do not

- Do not use `random`, `time`, `uuid4`, `hash()` or floats in the engine; do not seed from the clock or a counter.
- Do not let a player rating, a person, criticality or any FOCUS cost influence an outcome probability.
- Do not simulate a fixture whose ratings are unknown, and do not count it in standings.
- Do not edit or delete a stored result, play or award; append a revision or a revocation.
- Do not compute games, standings or awards on a web request, and do not sort or derive them in the browser.
- Do not let the `gridiron_week` step block, delay or alter `collect_observations`, `evaluate` or any plan step.
- Do not purge or erase except through the retention procedures and role.

## 13. Hand-off to the next stage

Stage 26 already reserves `/api/v1/gridiron/*`; stage 28 registers the read operations of `12_GRIDIRON.md` §13 over the
rows this stage writes (`vLeagueWeek`, `vCurrentGameResult`, `vCurrentFranchiseRating`, standings, plays, box statistics,
lineups, awards, receipts) and builds the views of §14 — league, schedule, standings, team card, gamecenter with the
field replay, the gated player and leaders views. Stage 30 may reuse `gridiron-calibrate` timings in its performance
report; stage 31 includes the Gridiron cases and the calibration report in the release evidence.
