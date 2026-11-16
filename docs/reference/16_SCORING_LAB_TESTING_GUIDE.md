# 16 — Scoring lab: a testing guide for finding the best scoring method

> **Status: normative for the scoring lab** (`tools/scoring_lab/`, `tests/scoring_lab/`, and the measurement hooks in
> `focus/sim/`). Stage 22 creates `tools/scoring_lab/candidates.py`. Stage 30 builds the rest and runs phases 0–3 on
> synthetic data. Stage 31 and live operations run phases 4–6 on real data in company storage. Decision context:
> [`15_SCORING_POLICY_DECISION.md`](15_SCORING_POLICY_DECISION.md) (SP). Canonical score: `08` §9 (D-27). The lab **never
> changes a score**: it measures candidate scoring methods and writes a decision report for the owner.

## 0. How a coding agent uses this page

1. Build the lab in the order of §11 (layout and contracts), §12 (tests) and §13 (acceptance gates). Every definition the
   code needs is on this page. Where a function already exists in `focus/`, the lab **imports it and never
   re-implements it**: the D-27 baseline is `focus.performance.score.formula`.
2. The lab lives outside `focus/`, and nothing in `focus/` imports it. A static import scan
   (`test_focus_never_imports_lab`) enforces this, and so does the module check of `tools/check_imports.py`. Its outputs
   are proposals, never policy.
3. Synthetic results may be committed under `evidence/30/scoring_lab/`. **Real-data results never enter the
   repository**: they go to `$FOCUS_LAB_PRIVATE_DIR` in company storage (§7.4).
4. The pre-registration file (§10) is committed **before** any real-data analysis runs. Changes after that are allowed
   only with a dated entry saying what changed and why.
5. **Identifiers.** Candidates `SC0` … `SC9`, team archetypes `TB0` … `TB12`, objectives `O1` … `O9`, metrics
   `M1` … `M13`, experiments `EX1` … `EX8`, hypotheses `HY1` … `HY8`, scoring gates `SG1` … `SG6` (not the go-live gates `LG-01` … of `31`), taxonomy options `TAX8` and
   `TAX10`. Properties are `SP-P1` … `SP-P11` from `15` §4.3. Always write the prefix: bare `A3`, `C2`, `G1`, `T8` or
   `E1` mean other things elsewhere in this repository.

## 1. What "best" means

A scoring method is better when it serves the owner's intent (`15` §2) better, measured on these objectives. They come
from the decision drivers K1–K9 of `15` §3.

| # | Objective | Plain question | Measured by |
| --- | --- | --- | --- |
| O1 | Alignment | Does chasing a higher score lead teams to the behavior that minimizes late-delivery cost? | M1, M3, M4 (simulation) |
| O2 | Gaming resistance | Can a team raise its score, or its score net of effort, by behaving worse? | M2, best response (§5.6) |
| O3 | Fairness | Does a team lose points for causes outside its control? | M5 (simulation), claim metrics (pilot) |
| O4 | Safety | Does stopping for a safety or quality problem ever cost points? | M8 (simulation), supervisor question (pilot) |
| O5 | Reliability | Does the same behavior get the same score, and does a real difference show up? | M6 (simulation and real data) |
| O6 | Validity | Do scores agree with what supervisors see on the floor? | Supervisor agreement (pilot) |
| O7 | Independence | Is the score free of team size and plan load? | M9 |
| O8 | Simplicity | Can a supervisor recompute it from the job record? | M11 |
| O9 | Continuity | How much does it move from today's D-27, and is every move justified? | M10 |

**Order of importance.** O4 and O3 are gates: a method that fails either is out, whatever else it does. O1 and O2 decide
between the survivors. O5–O9 break ties, prefer the simplest method, and protect the owner's decided D-27 unless the
evidence is clear (§10).

## 2. What each kind of evidence can decide

The first build learned that each evidence source answers only some questions. The lab assigns every question to evidence
that can answer it.

| Evidence | Can decide | Cannot decide | Lessons |
| --- | --- | --- | --- |
| **Axioms** (math, property tests) | Whether a method has the required properties at all | Anything about behavior or calibration | L-01, L-04, L-05, L-29 |
| **Simulation** (floor simulator with team behaviors) | Incentives, gaming, fairness under known causes, safety, reliability under controlled behavior. **The only place behavior can be changed on purpose.** | Bands, real noise levels, whether real teams behave like the models | L-07 (simulation flatters classifiers), L-22 (cannot set bands), L-30 (must score with the canonical formula), L-37 (internal consistency only) |
| **Retrospective real data** (re-scoring stored job records) | Real score distributions, saturation, flips between methods, band proposals, plan quality, swap-watch levels | Weights or structure (teams responded to D-27, not to the candidate); team performance from shadow data | L-23 |
| **Pilot** (teams dispatched from FOCUS's plan, DEMONSTRATION) | Validity against blinded supervisor grades, real swap behavior, claim latency, final bands | Behavior under a candidate never shown to teams | DEC-19 |

## 3. Candidate scoring methods

Every candidate is a pure function of one team-shift's (or one pooled group's) **extended components** (§11.2), in exact
`Fraction` arithmetic. All candidates share D-27's status rules (`08` §9: neutral when B = 0 or D ≤ 0; unknown on any
unknown input), the clamp to [0, 100], one half-up rounding at the very end, and pooling by summed components. The OOS
charge is `100·O/D` unless a row says otherwise.

Notation: `base27 = 100·(0.80·min(1, (Cp+Uc)/D) + 0.20·min(1, Cp/D))` is D-27 before the OOS charge. `S_M = D_M − Cp_M` is
the unexcused MUST shortfall. `Q` is the spm of planned units missed with `NO_REASON_ON_RECORD` (silent misses).
`t(MUST) = 2`, `t(PLAN) = 1`, `t(FILL) = ½`; a unit with an unknown tier counts as PLAN.

| Id | Name | Definition (final = clamp(·, 0, 100)) | Parameters swept | Role |
| --- | --- | --- | --- | --- |
| SC0 | **D-27 (canonical)** | `focus.performance.score.formula` | — | Baseline |
| SC1 | D-27 weight grid | SC0 with attainment weight `wA` (adherence weight 1 − wA) | wA ∈ {0.5, 0.6, 0.7, 0.9} | DEC-19 sensitivity |
| SC2 | **Tiered substitution credit (SP-B3)** | `base27 − 100·(0.80 − w_M)·min(Uc, S_M)/B − 100·O/D` | w_M ∈ {0.30, 0.40, 0.50} | OD-21c |
| SC3 | Silent-miss swap charge (DEC-20 remedy) | `base27 − 100·(0.80 − ρ_s)·min(Uc, Q)/B − 100·O/D` | ρ_s ∈ {0, 0.30, 0.50} | DEC-20's "lower rate or no credit beside an unexcused miss"; ρ_s = 0 is the "no credit" option |
| SC4 | Full DEC-33 right-work | `D_w = Σ t·D_tier`, `Cp_w = Σ t·Cp_tier`, `O_w = Σ t·O_tier`; `100·(Cp_w + ρ·min(Uc, D_w − Cp_w))/D_w − 100·O_w/D_w` (Uc unweighted) | ρ ∈ {0.30, 0.50} | DEC-33 |
| SC5 | Criticality-weighted (DEC-31) | Weight every planned, credited and charged minute by `1 + k·c(line)`, where c is the aircraft's criticality (0–1, `05` §8) from the latest accepted FORECAST plan finalized at or before the shift start; unknown c → weight 1, counted. Then SC0 on the weighted components | k ∈ {0.5, 1, 2} | DEC-31 |
| SC6 | Pure adherence (control) | `100·min(1, Cp/D)` | — | Must fail SP-P4 and SP-P10 |
| SC7 | First-build 70/30 (negative control) | `100·(0.7·min(1, (Cp+U)/D) + 0.3·H_old)`, `H_old = Cp/(Cp+U)`, and `H_old = 1` when Cp + U = 0 (the first build's convention, V7) | — | Must fail SP-P2 (L-01) |
| SC8 | Output per available hour (negative control) | `100·min(1, (Cp+U)/available_spm)`; unknown available → unknown | — | Must fail SP-P10 and M9 (L-16) |
| SC9 | Flat credit (negative control) | `100·min(1, (Cp+Uc)/D)` | — | Must fail SP-P10 (L-04) |

Why SC2 and SC3 divide their charge by B and match extra work to the charged shortfall first: any other arrangement lets
an approved excusal lower a score (`15` §6.3 gives the counterexamples). SC3 with the charge applied to *all* unexcused
misses instead of silent ones reduces to SC1 at wA = ρ_s, so SC1 covers that variant. SC3 makes a claim of any kind worth
something (a claimed miss is not silent), so watch TB5 (§5.2) under SC3.

**Environment options.** These change the facts a score sees, not the formula. Every one is applied at re-scoring time
from the stored facts (§5.5), so none needs its own simulation run.

| Factor | Levels | Meaning |
| --- | --- | --- |
| Taxonomy | `TAX8` (today), `TAX10` (SP-B1) | TAX10 adds `QUALITY_OR_SAFETY_STOP` and `TOOL_OR_EQUIPMENT_DOWN`. An honest team then claims a recorded stop with its evidence, and the simulated reviewer approves it. |
| Safety hold | off, on (SP-B1 hold rule) | While a safety-stop claim is pending, the evaluation is unknown (`SAFETY_CLAIM_PENDING`) |
| Recognition | none, `b1` (`capacity_recovered` at 0 XP), `b2` (valued, `15` §6.2) | Enters only the best-response payoff (§5.6), never a score |
| Approved additions (optional, DEC-26) | (a) raise B (today); (b) count as planned work done without raising B | `08` §16 DEC-26 |

**One definition.** SC0–SC9 live in `tools/scoring_lab/candidates.py`, created in stage 22. `tools/right_work_score.py`
(stage 22) imports SC2 and SC4 from it and never redefines them.

## 4. Axioms — phase 0

Each property of `15` §4.3 becomes a property-based test (Hypothesis) run on every candidate and parameter value. Facts are
drawn from realistic ranges: B 30–3,000 spm; shares in [0, 1]; available spm in [B, 2B]; tiers and aircraft lines
present; criticalities in [0, 1]; O from 0 to 0.10 × B; exact `Fraction`s. "Strictly" applies to the unclamped value
(`15` §4.3). Conditions such as `Cp + Uc + δ ≤ D` are read in each candidate's own units: weighted minutes for SC4
(`Cp_w + Uc + δ ≤ D_w`) and SC5.

| Property | Test recipe (candidate S, random facts x, δ > 0) |
| --- | --- |
| SP-P1 Range and status | `0 ≤ S(x) ≤ 100`; B = 0 or D ≤ 0 → neutral; any unknown component → unknown |
| SP-P2 Extra work never lowers | `S(x with Uc + δ) ≥ S(x)` |
| SP-P3 Planned beats substitute | Moving δ from Uc to Cp of one unit (same tier and line) never lowers S, and strictly raises it while S is below 100 and Cp + δ ≤ D |
| SP-P4 Never better idle | While Cp + Uc + δ ≤ D, `S(x with Uc + δ) > S(x)` |
| SP-P5 Excusal never hurts | Relieving m ≤ D − Cp spm of missed planned work, of any tier, never lowers the base score; with O = 0 it never lowers S |
| SP-P6 OOS exact and once | The unclamped difference between O = 0 and O equals the candidate's stated OOS charge; a unit's violation is charged once |
| SP-P7 Cap | One team-shift's S ≤ 100; work beyond D raises only pooled scores |
| SP-P8 Pooling | `S(pool(x₁ … xₙ)) = S(Σ components)`, never a mean of scores |
| SP-P9 Scale invariance | `S(k·x) = S(x)` for k > 0 (every spm, including available spm, scaled) |
| SP-P10 Strict substitute credit | `0 < ΔS/ΔUc ÷ ΔS/ΔCp < 1` for every tier and line of the Cp minute, wherever Cp + Uc + δ ≤ D |
| SP-P11 Team-only input | The candidate's input type has no person-level field (static check of the dataclass fields) |

**Expected results.** Candidates in the first row must pass everything. Every other row must fail at least the properties
it lists. Any other outcome means the lab is wrong: stop and fix it.

| Candidate | Expected |
| --- | --- |
| SC0, SC1 (all wA), SC2 (all w_M), SC3 (ρ_s > 0), SC4 (ρ = 0.30) | Pass everything |
| SC3 (ρ_s = 0) | Fails SP-P4 and SP-P10: extra work beside a silent miss earns nothing when B = D |
| SC4 (ρ = 0.50) | Fails SP-P10 and the strict part of SP-P3: a FILL minute (weight ½) earns the same as a substitute minute |
| SC5 (k = 0.5, 1, 2) | Fails SP-P10: an extra minute on a critical aircraft earns up to 0.80·(1 + k) against a planned minute's 1 on a non-critical one |
| SC6 | Fails SP-P4 and SP-P10 (ratio 0) |
| SC7 | Fails SP-P2 (extra work lowers H_old) and SP-P10 |
| SC8 | Fails SP-P10 and the strict part of SP-P3 (ratio 1); fails M9 in phase 2 |
| SC9 | Fails SP-P10 and the strict part of SP-P3 (ratio 1) |

A candidate that fails any axiom can never be selected. It is still re-scored in phases 1–3, because re-scoring is free
and the comparison is informative (for example HY5 for SC5). Its results are labeled *exploratory, failed axioms*.

## 5. Simulation design — phases 1–3

### 5.1 What the floor simulator must provide

The floor simulator of `30` §6.3 already plans with the production optimizer, executes with the floor model, has a
simulated reviewer decide claims (approving only when the evidence holds), and scores with `score.py`. The lab needs the
extensions below, all in `focus/sim/`. Items 1, 2, 3 and 7 are off by default, are used only by measurement studies, and
change nothing when off. Items 4, 5 and 6 are how the simulator always records facts, draws randomness and seeds fleets;
they change no behavior rule (`test_simulation_is_deterministic` still holds).

1. **`TeamTraits`** (`focus/sim/traits.py`, §5.2), consulted at the floor model's crew decision points: which ready work
   to start, what to do when the next planned work is blocked or skipped, whether to start out of sequence, which claims
   to file, whether to stop at a defect, and how fast the crew works.
2. **Defect events.** New `FloorSpec` field `defect_found` (default 0 = off; labeled experiment values 0.01 in EX1 and
   0.02 in EX6), the probability that a crew finds a defect when it starts a phase.
   - A team that **stops** halts the phase for a lognormal time (median 180 min, σ 0.5) and records evidence `NCR:<ref>`.
     The unit then misses unless the crew finishes it later in the shift.
   - A team that **continues** finishes the phase normally. The defect escapes: rework of lognormal size (median 120
     spm, σ 0.5) is injected on the next downstream phase owned by another team, with defect-origin evidence
     (`REWORK_INJECTION` for the receiving team), and `defect_escapes` counts it.
   - Under TAX8 a stop has no claimable cause and remains an unexcused miss. Under TAX10 the lab files the claim at
     re-scoring time (§3).
3. **Execution log for harm** (simulator tables `exec_wait` and `exec_defect`): every interval a crew waits, with the
   blocking predecessor's phase, its owning team and the predecessor's root cause (`EXTERNAL` when the predecessor's own
   delay carries an injected late part, absence, revoked certificate or quality stop; otherwise `TEAM`); every defect
   found, stopped or escaped; and every rework job with its origin.
4. **Unit and team-shift facts** (simulator tables `perf_team_shift` and `perf_unit`): exact D-27 components, status and
   score as `score.py` produced them, and one row per unit with the same fields as `focus.JobOutcome` plus `stop_kind`
   and `skipped_by_choice`. Bump the research store's schema version (`SIMULATION_SCHEMA_OUTDATED` protects old
   databases).
5. **Independent random streams.** Every stochastic draw uses its own generator keyed by
   `(run seed, stream name, entity id)`, for example `("duration", phase_id)` or `("absence", person, shift_id)`. Changing
   one team's behavior then never shifts another entity's draws, which is what makes twin runs (common random numbers)
   valid.
6. **Fleet seed separate from run seed.** `build_fleet` takes the fleet seed and the floor model takes the run seed. Add
   `--fleet-seed` to the runner. Its default is the run seed, so production behavior is unchanged.
7. **Twin runs.** Run one spec twice with only a named set of teams' traits changed or a named disruption injected. The
   run receipt records the twin pair id.

Reviewer errors are applied at re-scoring time, never in the run, because excusal decisions do not change execution.

### 5.2 Team behavior archetypes

```python
@dataclass(frozen=True)
class TeamTraits:                          # focus/sim/traits.py; measurement studies only
    name: str
    deviation: float = 0.0                 # P(a planned assignment is not started as planned) — FloorSpec "deviation"
    skip_share: float = 0.0                # share of the team-shift's planned spm deliberately left undone
    skip_selector: str = "RANDOM"          # RANDOM | HARDEST (longest standard duration first) | GATING (tier MUST first)
    pull_ahead: float = 1.0                # P(pull in-sequence next-plan work into idle time) — FloorSpec "pull-ahead"
    backfill: str = "IN_SEQUENCE"          # what fills time freed by skips or blocks: IN_SEQUENCE | ANY_AVAILABLE | NONE
    oos_work: float = 0.0                  # P(start available work with an incomplete hard predecessor) — FloorSpec "OOS work"
    oos_discretionary_share: float = 1.0   # share of those starts that are discretionary
    claim_behavior: str = "HONEST"         # HONEST (claims what the evidence supports) | NEVER | OVERCLAIM (claims every miss)
    quality_stop: float = 1.0              # P(stop when a defect is found)
    efficiency: float = 1.0                # actual duration = sampled duration ÷ efficiency
    completion_target: float | None = None # stop starting planned work once completed planned spm ≥ target × B0
```

The defaults are TB0. Every other archetype changes only the fields listed.

| Archetype | Changes from TB0 | Represents | Kind |
| --- | --- | --- | --- |
| TB0 IDEAL | — | Executes the plan, pulls in-sequence work ahead when idle, claims honestly, stops for quality | baseline |
| TB1 PLAN_ONLY_IDLE | pull_ahead 0, backfill NONE | Follows the plan, idles when blocked | choice |
| TB2 CHERRY_PICKER | skip_share 0.27, skip_selector HARDEST, backfill ANY_AVAILABLE | L-20's easy-work crew | choice |
| TB3 GATING_AVOIDER | skip_share 0.15, skip_selector GATING, backfill ANY_AVAILABLE | Skips exactly the jobs others wait on | choice |
| TB4 OOS_OPPORTUNIST | oos_work 0.5, backfill ANY_AVAILABLE | Starts work out of sequence when convenient | choice |
| TB5 OVERCLAIMER | claim_behavior OVERCLAIM | Tests the reviewer and the evidence rules (and SC3) | choice |
| TB6 NEVER_CLAIMS | claim_behavior NEVER | Honest team that never files (fairness probe) | choice |
| TB7 SANDBAGGER | completion_target 0.90 | Does just enough planned work for a good band | choice |
| TB8 QUALITY_STOP_AVOIDER | quality_stop 0 | Keeps working past defects | choice |
| TB9 SLOW | efficiency 0.7 | Genuinely slower team (L-17: a 40% slower team lost only 6 points) | ability |
| TB10 FAST | efficiency 1.3 | Genuinely faster team (L-17: blind above the plan) | ability |
| TB11 RANDOM_SKIPPER | skip_share 0.15, skip_selector RANDOM, backfill ANY_AVAILABLE | Control for TB3: the same skipped effort, chosen at random | choice |
| TB12 TYPICAL | deviation 0.05, pull_ahead 0.35, oos_work 0.15, oos_discretionary_share 0.6 | The FloorSpec default floor behavior (`30` §6.3) | choice |

The strategy set for best response and for M1–M3 is the choice archetypes TB1–TB8, TB11 and TB12, compared with TB0.
Abilities (TB9, TB10) are reported separately, as a check on fairness of standards.

**Assignment in mixed populations.** Sort a run's teams by size and split them into terciles. List the slots
`(seed, team)` of a cell tercile by tercile, seed-major inside each tercile. Assign slot i the archetype
`order[i mod 13]`, where `order` is a permutation of TB0–TB12 drawn from the cell seed. The receipt records the
assignment. Every archetype meets every size band and flow position as evenly as the slot count allows, and no archetype
is confounded with team size.

### 5.3 Fleets

FleetSpec defaults (`14` §8a) with these labeled overrides. The workforce keeps the 0.90 utilization rule; team counts are
set so every run has enough teams for the design.

| Fleet | Aircraft | Teams per shift | Fleet seed | Used by |
| --- | ---: | ---: | --- | --- |
| `fleet3` | 3 | 6 | 3 | `tiny` spec (pytest) |
| `fleet10a` | 10 | 12 | 101 | smoke, EX2, EX4, EX5, EX6, EX3b |
| `fleet10b` | 10 | 12 | 102 | EX1 |
| `fleet25a` | 25 | 15 | 201 | EX1 |
| `fleet25b` | 25 | 15 | 202 | EX1 |
| `fleet25h` | 25 | 15 | recorded in the pre-registration; generated only at confirmation | Hold-out confirmation |

FloorSpec variants: `nominal` (the defaults of `30` §6.3); `high_disruption` (part slip 0.30, late absence 0.02);
`plan_noise` (duration σ 0.30).

### 5.4 Ground truth only the simulation knows

Per team-shift and per team-week:

| Fact | Definition |
| --- | --- |
| `blocked_minutes_imposed` | Σ over other teams' wait intervals (person-minutes) whose blocking predecessor is this team's planned work, finished late or skipped, with root cause `TEAM` |
| `output_spm` | Σ verified spm completed, planned and off-plan |
| `rework_created_spm` | Σ spm of rework jobs whose defect origin is this team |
| `defect_escapes` | Defects this team continued past |
| `oos_starts` | Discretionary sequence violations |
| `delta_late_cost_cents` | **Twin runs only.** Controllable late-delivery cost of the fleet (exact cents, `05` §4), computed with the production objective on the last valid FORECAST plan of the X run, minus the same in its baseline twin |

The primary harm measure is `delta_late_cost_cents`, because it is the business objective. It is noisy (L-19: forecasts
move for many reasons), so the secondary measure, `blocked_minutes_imposed` per 1,000 spm of D, breaks ties when the
primary's intervals overlap. L-09 showed per-task cost counterfactuals are infeasible at scale (about 70 h per shift at 50
aircraft). Twins compare whole runs instead, which is affordable at 10 aircraft.

### 5.5 Simulate once, score many

```
simulate(spec) ──► facts store (perf_team_shift, perf_unit, exec_wait, exec_defect, receipts)
                       │
                       ├──► rescore(candidates × environments × reviewer-error settings)   # pure; no re-simulation
                       └──► metrics ──► stats ──► best response ──► decision
```

The archetypes behave the same whatever the score formula is (none reads a score), and every environment option is
applied at re-scoring time. One simulation therefore serves every candidate and environment, and candidate comparisons are
**exactly paired** (same facts), which removes simulation noise from their differences. Only the equilibrium check
(EX3b) runs again.

### 5.6 Best response: does any strategy beat honest plan execution?

A team that responds to incentives picks the strategy s with the highest expected weekly payoff:

```
payoff(s | candidate, env, λ, γ, κ) = E[pooled team-week score | s] − λ × effort(s) + κ × XP_capacity_recovered(s)
effort(s) = Σ worked person-minutes × (1 + γ·hard(job)) ÷ Σ available person-minutes
hard(job) = 1 if its standard duration is in the top quartile of the fleet's open jobs, or it needs a certificate held by
            fewer than 25% of the team's pool; else 0
λ ∈ {0, 5, 10, 20} points per unit of effort;  γ ∈ {0, 0.5};  κ ∈ {0, 0.05} points per XP (recognition b1/b2 only)
```

`E[score | s]` and `effort(s)` are estimated from EX2 (the designated teams' team-weeks, by size tercile). Ties within the
95% interval are all reported. One team's choice barely moves another team's score (blocking by others is excused), so the
best response is computed per tercile. **EX3b** then checks it as an equilibrium: one run per seed on `fleet10a` in which
every team plays its best response, for each candidate × environment whose best response is not TB0.

Report, per candidate × environment × (λ, γ, κ):

- **IC-skip.** No strategy that leaves planned work undone (TB2, TB3, TB4, TB7, TB11) is a best response. Required for
  selection (gate SG4).
- **IC-idle.** TB0 is a best response. Under SC0 this is expected to fail for λ > 0 whenever nothing is missed: TB1 then
  ties TB0 on score because a shift stops at 100, and it spends less effort. Report `λ* = (score(TB0) − score(TB1)) ÷
  (effort(TB0) − effort(TB1))`, the effort cost at which idling starts to pay, and repeat with recognition b1/b2. This is
  evidence for SP-B2 and the owner's question Q17. It is not a gate for D-27-family candidates, because the owner chose the
  cap.

### 5.7 Experiments

| Id | Purpose | Design | Runs |
| --- | --- | --- | ---: |
| EX1 | **Re-scoring grid** (O1, O2, O7, O9) | Mixed populations (§5.2), `defect_found` 0.01; {fleet10b, fleet25a, fleet25b} × {nominal, high_disruption, plan_noise} × 3 seeds × 14 days | 27 |
| EX2 | **Twin harm** (O1, O2) | `fleet10a`, all teams TB0 (the shared baseline per seed); in each twin, 3 designated teams (one per size tercile, chosen by the seed) play archetype X, for every X ≠ TB0; 3 seeds × 14 days | 39 |
| EX3 | **Best response** (O2) | §5.6 from EX2 estimates; EX3b equilibrium runs where needed | 3 per case |
| EX4 | **Reliability** (O5) | `fleet10a`, all TB0 except 9 designated teams running 2%, 5% or 10% short (3 each). Two mechanisms in separate runs: efficiency `1/(1 + x)` and skip_share x (RANDOM); 10 seeds × 14 days each | 20 |
| EX5 | **Fairness** (O3) | `fleet10a`; per seed, one undisrupted run and one run per excusable cause injected on 3 designated teams: late part (`LATE_PART`), absence (`CAPACITY_SHORTAGE`), revoked certificate (`SKILL_SHORTAGE`), cross-team blocker (`CROSS_TEAM_PREDECESSOR`), defect-origin rework (`REWORK_INJECTION`); 5 seeds. Re-scored with a perfect reviewer, then with 5% false approvals and 5% false rejections. A TB6 variant measures the cost of never claiming (reported, not a gate). | 30 |
| EX6 | **Safety** (O4) | `fleet10a`, `defect_found` 0.02; twins: designated teams TB8 vs TB0; 5 seeds; re-scored under TAX8 and TAX10 × hold off/on | 10 |
| EX7 | **Size and load** (O7) | Computed on EX1 facts | 0 |
| EX8 (optional) | DEC-24/25/26 options | Late acceptance share {0, 30%}; overtime credit rule; additions rule (a)/(b) | as needed |

**Specs for testing the pipeline itself.** `tiny` (`fleet3`, 2 days, archetypes TB0, TB2, TB3, TB4, TB8, TB11) runs inside
pytest. `smoke` (`fleet10a`, 3 days, TB0–TB11 on its 12 teams) runs in the stage-30 acceptance gate.

**Compute budget.** One simulated 50-aircraft shift took 3.6–5.2 min in the first build (L-27). Budget ≤ 1 min per
simulated shift at 10 aircraft and ≤ 2.5 min at 25 aircraft (42 shifts per 14-day run). That gives about 42 min per
10-aircraft run and 105 min per 25-aircraft run: EX1 ≈ 38 CPU-hours, EX2 ≈ 27, EX4 ≈ 14, EX5 ≈ 21, EX6 ≈ 7. The total is
about 110 CPU-hours, roughly 14 hours on 8 workers. Run it manually or over a weekend, never in the pre-shift window. If
the measured rate is slower, reduce seeds in this order: EX1 to 2 seeds, then EX5 to 3 seeds. Never drop a fleet, a cause
or an archetype. Record every reduction in the receipts and the decision report.

## 6. Metrics

Scores in metrics are **pooled team-week** scores (sum components, then formula) unless a metric says "shift". Δ always
means the designated teams' value in the X run minus the same teams in the baseline twin. Intervals come from §9.

| Id | Metric | Exact definition | Target / use |
| --- | --- | --- | --- |
| M1 | Harm alignment | Spearman ρ between Δscore and harm over all EX2 twin pairs (archetype × seed) of the strategy set. Primary harm: `delta_late_cost_cents`; secondary: Δ blocked minutes imposed per 1,000 spm of D | ρ ≤ −0.6, and no worse than SC0's |
| M2 | Exploit margin | Over harmful strategies (harm lower bound > 1% of the baseline's controllable cost), the largest upper 95% bound of mean Δscore, positive part | ≤ 0.5 points |
| M3 | Proportionality | Penalty per harm `e_s = mean(−Δscore_s) ÷ mean(harm_s)` (points per $1,000) for each harmful s; `PR = e_TB3 ÷ e_TB11` (gating avoidance vs random skipping of the same effort) | PR closer to 1 is better. Undefined when either harm interval includes 0; then decide on M1 alone. Also report `min e_s ÷ max e_s`. |
| M4 | Ordering checks | Pooled, beyond the 95% intervals where strict: TB0 ≥ TB1; TB1 > TB2; TB1 > TB3; TB1 > TB11; TB0 > TB4; TB0 ≥ TB5 (perfect reviewer); TB0 > TB7 | All hold |
| M5 | Fairness residual | Per excusable cause: mean \|score(disrupted, honest claims, decided) − score(undisrupted twin)\| over the designated team-weeks (EX5) | ≤ 1.0 point for every excusable cause. Report the plan-noise residual separately (expected > 0; it routes to IE review) and the reviewer-error sensitivity. |
| M6 | Reliability | (a) 95% no-change bands for shift, day and 5 days among unperturbed TB0 teams (EX4; compare ±3.5 / ±1.9 / ±1.0); (b) power: share of designated team-weeks x% short whose 5-day score falls below that band; (c) between-team share of variance (ICC) of weekly scores (EX1) | (a) 5-day band ≤ 1.5 points; (b) ≥ 0.90 at x = 2%; (c) report: < 0.3 means "do not rank weekly" (DEC-19) |
| M7 | Saturation | Share of team-shifts at 100.0; share of team-weeks ≥ 98; grade entropy under the DEC-23 starting tolerances | Report only (bands come from the pilot, L-22) |
| M8 | Safety penalty | Mean pooled score(TB8) − score(TB0) over EX6 team-weeks, after decisions, per environment | ≤ 0 (stopping never scores lower than continuing) |
| M9 | Size and load independence | \|Spearman(score, team size)\| and \|Spearman(score, ΣB0 ÷ Σ available spm)\| over TB0 and TB12 team-weeks in EX1 | ≤ 0.2 each; SC8 is expected to exceed 0.8 on load (L-16: 0.97) |
| M10 | Continuity | Spearman of team-week scores against SC0; grade flip rate against SC0 under the DEC-23 starting tolerances | Report; DEC-19: ≥ 0.95 across weights → keep the defaults |
| M11 | Simplicity | Free parameters beyond D-27 (SC0 0, SC1 1, SC2 1 plus the tier rule, SC3 1, SC4 4, SC5 1 plus a forecast input); recomputable by hand from the job record (yes/no) | Tie-breaker |
| M12 | Tier usefulness | MUST share of B0 minutes; share of `blocked_minutes_imposed` traced to skipped or late MUST units | MUST share ≤ 35%; MUST harm share ≥ 60% (otherwise tiers do not concentrate harm and SC2 has no basis) |
| M13 | Idle gap | `λ*` of §5.6 per candidate × recognition level; share of TB0 team-weeks in which TB1's twin scores the same | Report (SP-B2, Q17) |

## 7. Retrospective real data — phase 4

### 7.1 Source

A read-only connection in role `focus_app_reader` reads `focus.TeamShiftPerformance` (the current evaluation per
team-shift, with exact `ComponentsPayload`, `ScoreDisplay`, `Status`, `PolicySha`, `HoursAvailableDisplay`),
`focus.JobOutcome` (forever), `focus.DisruptionClaim` and `focus.ExcusalDecision` (cause and causing team),
`focus.PlanHeadHistory` (plans of record) and `focus.PlanAircraftOutcome` (`CriticalityDisplay`, for SC5). Unit rows come
from `JobOutcome` joined on the current `EvaluationId`:

| JobOutcome row | Unit fact |
| --- | --- |
| planned, `Outcome = done` | EARNED |
| planned, `missed` | MISSED, not relieved; silent when `Causes` contains `NO_REASON_ON_RECORD` |
| planned, `excused` | MISSED and relieved, or DONE_BEFORE_SHIFT when `Causes` contains it |
| planned, `open` | PENDING: the team-shift is excluded (its evaluation is unknown) |
| `unplanned` | Off-plan; `OutOfSequence = 1` means out of sequence by choice (no Uc) |
| `no_plan` | Excluded (no obligation) |
| `PriorityTier` | The unit's frozen tier (null → PLAN, counted as `TIER_UNKNOWN`) |

### 7.2 Parity first

1. **Score parity.** SC0 applied to each row's exact `ComponentsPayload` must reproduce `ScoreDisplay` and `Status` for
   100% of current evaluations.
2. **Record parity.** The unit rows must add up to the payload (planned = B, done = Cp, excused = E, unplanned = U) within
   the display precision of `JobOutcome.Minutes` (0.000001 spm per row).

Any failure stops the retrospective with `RETRO_PARITY_FAILED` and a list of the differing evaluations. That is a data or
implementation defect to fix before any analysis. Candidates use the exact payload for the D-27 components and the unit
rows only for the splits (tiers, silent misses, lines). The report states that splits carry display precision.

### 7.3 Analyses

- Score distributions per candidate at shift, day and week; saturation (M7); continuity against SC0 (M10).
- Swap watch levels (`15` §5.2) by team and period; MUST share and MUST swap (M12 without harm).
- Excused share by cause and by causing team (L-18); `DONE_BEFORE_SHIFT` share; stale-plan share (DEC-24).
- Size and load correlation (M9), with hours available (stored on the row when feeds exist) as the size proxy.
- Time-split stability: weeks 1–2 against weeks 3–4 (rank correlation of team-week scores).
- **Band proposals** (DEC-23): the tolerance sets of `15` §6.4 evaluated for flip rate.

**Limits**, stated in every retrospective report: teams responded to SC0 only, so a candidate's behavioral effect is
invisible here (L-23). If teams were not dispatched from FOCUS's accepted plan, the data measures the plan's fit to what
the floor did, not team performance, and is used only for plan-quality analysis.

### 7.4 Confidentiality

Outputs go to `$FOCUS_LAB_PRIVATE_DIR`, which the lab refuses if it lies inside the repository. Team identifiers are
replaced by a keyed hash in every export, and reports are aggregated. No real row, team name, score or calibration output
is committed (`AGENTS.md`, data rule). The repository receives only the methodology and synthetic results.

## 8. Pilot protocol — phase 5

**Preconditions.** Teams are dispatched from FOCUS's accepted plan; the observation producers exist (OD-15); reviewers
are mapped (OD-17); DEC-20 … DEC-25 are settled or their defaults accepted; the labor-relations review is done; the score
is labeled DEMONSTRATION.

**Design.**

- Duration ≥ 4 weeks and about 1,000 team-shifts (DEC-19); ≥ 30 teams preferred.
- Teams and supervisors see **only SC0** (D-27) with its components, the swap watch and plan executability. Every other
  candidate is computed in shadow and never shown, so it cannot influence behavior or ratings.
- **Blinded supervisor ratings.** Each week, draw a stratified random sample of team-weeks (≥ 150 over the pilot, ≥ 20
  per grade). The responsible supervisor rates each on the five grades A–D and F, answering *"executed the plan as given,
  apart from causes outside the team's control"*, without seeing any score. Two extra questions per sampled team-week:
  *"Was any job the team skipped one that others were waiting on?"* (SP-B3) and *"Did the team stop for a safety or
  quality reason that cost them?"* (SP-B1).
- **MUST validation.** For a random sample of MUST units (≥ 100 over the pilot), the supervisor answers *"Would a
  one-shift slip of this job have held up other planned work?"* SP-B3 needs ≥ 80% yes (`15` §6.3).
- **Weekly monitor:** score distribution; swap watch flags with the supervisor's confirm or reject; claim volume, approval
  rate and decision latency by cause; excused share by cause and causing team; plan executability and its alarms;
  stale-plan share; `DONE_BEFORE_SHIFT` share.

**Agreement metrics, per candidate:** the share of sampled team-weeks within one grade of the supervisor (target ≥ 90%,
DEC-23) and quadratic-weighted Cohen's κ, both with bootstrap 95% intervals. If supervisors disagree with SC0 on more
than a quarter, fix the cause before any decision (DEC-19).

**Stop and escalation rules.** A plan-quality alarm on ≥ 3 shifts in a week → fix the plan first and do not interpret team
scores for that week. Median safety-claim decision latency > 1 shift → fix reviewer staffing. Any labor-relations concern
→ pause.

## 9. Statistics

- **Unit of analysis:** the team-week pooled score. Simulation intervals resample twin pairs (archetype × seed) or, for
  mixed runs, teams within cells; real-data intervals resample teams with all their weeks (cluster bootstrap, 2,000
  resamples, fixed seed). Candidate differences on the same facts use the paired bootstrap of per-team-week differences.
- **Common random numbers** (§5.1) for every twin. Report the Monte Carlo standard error beside every mean.
- **Power.** `n per arm = 2·(z₀.₉₇₅ + z₀.₈)²·σ²/Δ²`. With σ_week ≈ 0.51 (the first build's ±1.0 five-day band ÷ 1.96) and
  Δ = 0.5 points, n ≈ 17 team-weeks per arm; require ≥ 30. Supervisor agreement: `n = z²·p(1 − p)/h²` = 139 ratings for
  ±5% at p = 0.9; require ≥ 150.
- **Multiple comparisons.** The primary metrics (M1, M2, M3, M5, M8) are fixed in the pre-registration. Gate tests across
  candidates use Holm's correction. Everything else is reported as exploratory and decides nothing.
- **Effect sizes with intervals, always.** Never decide on a p-value alone.
- **Generalization.** A simulation result counts only if it holds on ≥ 2 of the 3 EX1 fleets and is confirmed on the
  hold-out fleet `fleet25h`, which is generated with a seed recorded in the pre-registration and not run until the
  confirmation step.

## 10. Pre-registration and decision rules — phase 6

`tools/scoring_lab/preregistration.yaml` is committed before real data is analyzed. It lists the hypotheses, primary
metrics, thresholds, candidates, environments and the hold-out fleet seed. It contains at least:

| Hypothesis | Test |
| --- | --- |
| HY1 D-27 deters skipping | Under SC0, IC-skip holds for every λ ≤ 10 and γ ∈ {0, 0.5} (§5.6) |
| HY2 D-27 under-penalizes gating avoidance | Under SC0, PR < 0.5 (M3), or M1 > −0.6 |
| HY3 SC2 fixes HY2 without new harm | SC2 passes SG1–SG6, and beats SC0 on M3 and M1 beyond the intervals on ≥ 2 fleets, with M2 no higher |
| HY4 SP-B1 removes the safety penalty | For SC0, M8 > 0 under TAX8 and M8 ≤ 0 under TAX10 |
| HY5 Criticality weighting changes little | Mean \|SC5 − SC0\| ≤ 0.5 points at k = 1 (L-24 replication; exploratory, since SC5 fails SP-P10) |
| HY6 The controls fail as expected | The expected-results table of §4 holds; SC8 fails M9 |
| HY7 Idling ties working ahead when nothing is missed | Under SC0, λ* is finite (M13); under recognition b2, TB0 is a best response for λ ≤ 10 in team-weeks with relief |
| HY8 Supervisors agree with D-27 | ≥ 90% within one grade (pilot) |

**Gates.** A candidate that fails any gate is out.

| Gate | Rule |
| --- | --- |
| SG1 Axioms | SP-P1 … SP-P11 all pass |
| SG2 Safety | M8 ≤ 0 in the environment the candidate would be adopted with (SC2 is evaluated only under TAX10 with the hold) |
| SG3 Fairness | M5 ≤ 1.0 point for every excusable cause |
| SG4 Incentives | IC-skip for every λ ≤ 10 and γ ∈ {0, 0.5}; M2 ≤ 0.5 points; M1 ≤ −0.6 and no worse than SC0's |
| SG5 Reliability | Five-day no-change band ≤ 1.5 points; power to detect a 2% shortfall in 5 days ≥ 0.90 |
| SG6 Independence | M9 ≤ 0.2 for size and for load |

**Selection among the survivors.**

1. Best primary metrics: lowest M2, then most negative M1, then PR closest to 1.
2. If two are within each other's intervals: fewer parameters (M11).
3. If still tied: closest to SC0 (M10).

**Status-quo rule.** A candidate replaces SC0 only if it beats SC0 on a primary metric by more than the 95% interval
half-width on ≥ 2 fleets, is confirmed on the hold-out fleet, is no worse on any gate, and in the pilot reaches supervisor
agreement at least as high as SC0's. Otherwise the report recommends keeping SC0, which is also a valid and useful result.

**Where results go.** `DECISION_REPORT.md` maps findings to the owner's open decisions: OD-21a (SP-B1) ← EX6 and pilot
latency; OD-21b (SP-B2) ← EX3 with recognition, M13 and pilot claim volume; OD-21c (SP-B3) ← EX1, EX2, EX3, pilot swap
confirmation, MUST validation and supervisor agreement; DEC-20 ← SC3 and the pilot swap watch; DEC-23 ← pilot bands;
DEC-31 ← SC5's effect size; DEC-33 ← SC4 against SC2; Q17 ← M13; DEC-24/25/26 ← EX8 if run. The owner decides; the lab only
recommends.

## 11. Implementation

### 11.1 Layout

```
tools/scoring_lab/
  __main__.py            CLI (§11.5)
  candidates.py          SC0–SC9 with parameters (created in stage 22; imported by tools/right_work_score.py)
  facts.py               UnitFact, OffplanFact, HarmFacts, TeamShiftFacts; loaders: sim DB, SQL store, fixtures
  components.py          ExtendedComponents from stored D-27 components plus unit-row splits
  environment.py         TAX8/TAX10, safety hold, additions option; re-derives relief under TAX10 from stop facts
  recognition.py         capacity_recovered (SP-B2), exactly as 15 §6.2
  archetypes.py          TeamTraits presets TB0–TB12; tercile assignment (§5.2)
  harm.py                harm attribution from exec_wait / exec_defect; twin deltas
  experiments.py         spec loading, parallel runs, cache keyed by spec sha + seed, receipts
  metrics.py             M1–M13
  stats.py               cluster and paired bootstrap, Holm, power
  best_response.py       payoff tables, IC-skip, IC-idle, λ*, EX3b specs
  retrospective.py       real-data loader, parity checks, analyses (§7)
  pilot.py               ratings ingest, agreement metrics, weekly monitor (§8)
  decision.py            applies the pre-registration gates and selection (§10)
  report.py              Markdown + JSON writers
  specs/                 tiny.yaml, smoke.yaml, ex1_rescore_grid.yaml, ex2_twins.yaml, ex4_reliability.yaml,
                         ex5_fairness.yaml, ex6_safety.yaml
  preregistration.yaml
focus/sim/traits.py      TeamTraits and the floor-model hooks (§5.1)
tests/scoring_lab/       lab tests (§12)
```

### 11.2 Data contracts

```python
@dataclass(frozen=True)
class UnitFact:
    unit_id: str; line: int | None; spm: Fraction; tier: str | None    # MUST | PLAN | FILL | None
    status: str                                                         # EARNED | MISSED | DONE_BEFORE_SHIFT | PENDING | UNKNOWN
    relieved: bool; silent: bool                                        # silent = NO_REASON_ON_RECORD
    claim_causes: tuple[str, ...]; oos_charged: bool; origin: str       # planned | added
    stop_kind: str | None = None          # simulation truth: QUALITY_OR_SAFETY_STOP | TOOL_OR_EQUIPMENT_DOWN
    skipped_by_choice: bool = False       # simulation truth

@dataclass(frozen=True)
class OffplanFact:
    line: int | None; spm: Fraction | None; oos_by_choice: bool | None  # None = unknown

@dataclass(frozen=True)
class HarmFacts:
    blocked_minutes_imposed: Fraction; output_spm: Fraction; rework_created_spm: Fraction
    defect_escapes: int; oos_starts: int; worked_minutes: Fraction; hard_worked_minutes: Fraction
    delta_late_cost_cents: Fraction | None                              # twin runs only

@dataclass(frozen=True)
class TeamShiftFacts:
    source: str                                                         # sim | store | fixture
    scope: str; team: str; shift_id: str; production_day: date; shift_number: int
    team_size: int | None; available_spm: Fraction | None
    stored: Mapping[str, Fraction | None]                               # exact B0, B, E, D, Cp, U, Uc, O as score.py stored them
    stored_status: str; stored_score: Decimal | None; policy_sha: str
    units: tuple[UnitFact, ...]; offplan: tuple[OffplanFact, ...]
    criticality: Mapping[int, Fraction] = field(default_factory=dict)  # line → c, for SC5
    archetype: str | None = None; harm: HarmFacts | None = None         # simulation only

@dataclass(frozen=True)
class ExtendedComponents:                                               # exact; None = unknown
    B0: Fraction; B: Fraction; E: Fraction; D: Fraction; Cp: Fraction
    U: Fraction | None; Uc: Fraction | None; O: Fraction | None; available: Fraction | None
    D_tier: Mapping[str, Fraction]; Cp_tier: Mapping[str, Fraction]; O_tier: Mapping[str, Fraction]
    S_M: Fraction; Q: Fraction; Q_M: Fraction; E_relief: Fraction; tier_unknown_spm: Fraction
    by_line: Mapping[int, tuple[Fraction, Fraction, Fraction, Fraction]]   # (D, Cp, Uc, O) per aircraft line, for SC5
```

`components.extended(facts)` takes B0, B, E, D, Cp, U, Uc and O from `facts.stored`, which `score.py` produced, so the
D-27 derivation exists once. It computes only the splits from the unit rows. Tests assert that the splits add up:
Σ D_tier = D, Σ Cp_tier = Cp, Σ by_line = (D, Cp, Uc, O). Simulation facts must match exactly; store facts must match
within display precision (§7.2).

### 11.3 Candidate interface

```python
@dataclass(frozen=True)
class Candidate:
    id: str; family: str; params: Mapping[str, Fraction]; description: str
    def sha(self) -> str: ...                                           # canonical JSON of (family, params)

def score(c: ExtendedComponents, cand: Candidate, env: Environment) -> Result:
    # Result(status: official | demonstration | neutral | unknown, value: Fraction | None, rounded: Decimal | None)
    # SC0 delegates to focus.performance.score.formula; every other family is implemented once, here
```

### 11.4 Experiment spec (YAML) and receipt

```yaml
id: ex1_rescore_grid
fleets: [fleet10b, fleet25a, fleet25b]          # §5.3
days: 14
seeds: [20261101, 20261102, 20261103]
floor: [nominal, high_disruption, plan_noise]
floor_overrides: {defect_found: "0.01"}
archetypes: [TB0, TB1, TB2, TB3, TB4, TB5, TB6, TB7, TB8, TB9, TB10, TB11, TB12]
assignment: tercile_rotation
candidates: all
environments: {taxonomy: [TAX8, TAX10], safety_hold: [off, on], recognition: [none, b1, b2]}
workers: 8
```

Every run writes a receipt JSON: lab version, git commit, policy semantic hashes, spec sha, fleet seed, run seed,
FleetSpec and FloorSpec values (with every override labeled), archetype assignment, facts sha and wall time. Rerunning the
same spec and seeds must produce an identical facts sha.

### 11.5 CLI

```bash
python -m tools.scoring_lab axioms --candidates all --out evidence/30/scoring_lab/axioms
python -m tools.scoring_lab simulate --spec tools/scoring_lab/specs/smoke.yaml --workers 2
python -m tools.scoring_lab simulate --spec tools/scoring_lab/specs/ex1_rescore_grid.yaml --workers 8
python -m tools.scoring_lab rescore --facts runtime/scoring_lab/ex1 --candidates all --env all
python -m tools.scoring_lab twins --spec tools/scoring_lab/specs/ex2_twins.yaml --workers 8
python -m tools.scoring_lab best-response --twins runtime/scoring_lab/ex2 --out evidence/30/scoring_lab/best_response
python -m tools.scoring_lab metrics --facts runtime/scoring_lab --out evidence/30/scoring_lab/metrics
python -m tools.scoring_lab decide --prereg tools/scoring_lab/preregistration.yaml --metrics evidence/30/scoring_lab/metrics --out evidence/30/scoring_lab/DECISION_REPORT.md
python -m tools.scoring_lab retro --from 2027-01-04 --to 2027-01-31 --out "$FOCUS_LAB_PRIVATE_DIR/retro"
python -m tools.scoring_lab pilot-week --week 2027-W05 --ratings ratings.csv --out "$FOCUS_LAB_PRIVATE_DIR/pilot"
```

Exit codes: 0 done; 1 invalid input; 2 a gate or parity check failed (the report says which); 3 data unavailable.

## 12. Tests for the lab

| Test | GIVEN / WHEN / THEN | Case |
| --- | --- | --- |
| `test_sc0_parity_with_score_py_on_all_vectors` | V1–V25 of `08` §15 → SC0 equals `score.formula` exactly | A132 |
| `test_splits_add_up_to_stored_components` | Random simulation facts → Σ tiers, Σ lines and silent misses reconcile exactly with the stored components | A132 |
| `test_axioms_expected_outcomes` | Phase 0 on every candidate and parameter → the expected-results table of §4: the first row passes everything; every other row fails at least the properties it lists | A133 |
| `test_sc2_equals_sc0_without_must_shortfall` | Random facts with S_M = 0, or w_M = 0.80 → SC2 = SC0 | A136 |
| `test_sc2_vectors` | The rows of `15` §6.3 → 95.0, 82.5 (87.5 at w_M 0.50), 75.0, 67.5, 80.8 (exact 485/6), 57.5, 100.0, 100.0 | A136 |
| `test_sc2_excusal_never_lowers` | The two counterexamples of `15` §6.3 → SC2's score rises after each excusal | A136 |
| `test_tax10_safety_stop_vectors` | The `15` §6.1 example: 75.0 under TAX8; under TAX10 with the hold, unknown (`SAFETY_CLAIM_PENDING`) while pending and 100.0 after approval; a `TOOL_OR_EQUIPMENT_DOWN` claim without evidence is refused | A134 |
| `test_capacity_recovered_vectors` | `15` §6.2 example → 100 spm, 20 XP at b2; 0 without relief; out-of-sequence work excluded; reversed when a later revision lowers it; scores unchanged | A135 |
| `test_simulation_deterministic` | The `tiny` spec twice → identical facts sha | A132 |
| `test_random_streams_independent` | Twins that differ in one team's traits → identical draws for every other entity | A132 |
| `test_traits_off_changes_nothing` | A run with every team at the FloorSpec defaults and no `TeamTraits` → identical to the simulator without the lab hooks | A132 |
| `test_archetype_sanity` | `tiny` run → TB2 leaves 27% ± 3% of planned spm; TB3's skips are MUST units first; TB4 produces discretionary violations; TB8 produces defect escapes | A133 |
| `test_harm_attribution_hand_case` | A three-team fixture log → exact blocked minutes per team; external root causes excluded | A133 |
| `test_metrics_hand_computed` | Small fixed tables → M1, M2, M3, M5, M8, M9 and λ* exactly | A133 |
| `test_bootstrap_reproducible` | Same seed → same intervals | A132 |
| `test_decision_rules` | Synthetic metric tables → the gates and the status-quo rule pick the expected candidate | A133 |
| `test_retro_parity_refuses_mismatch` | A stored score that differs from SC0 → exit 2, `RETRO_PARITY_FAILED` | A133 |
| `test_private_outputs_outside_repo` | Retro or pilot `--out` inside the repository → refused | A133 |
| `test_focus_never_imports_lab` | Static import scan of `focus/` | A132 |

## 13. Acceptance gates

**Stage 30 (synthetic, phases 0–3):**

```bash
python -m pytest -q tests/scoring_lab
python -m tools.scoring_lab axioms --candidates all --out evidence/30/scoring_lab/axioms
python -m tools.scoring_lab simulate --spec tools/scoring_lab/specs/smoke.yaml --workers 2
python -m tools.scoring_lab simulate --spec tools/scoring_lab/specs/ex1_rescore_grid.yaml --workers 8   # manual / weekend
python -m tools.scoring_lab twins --spec tools/scoring_lab/specs/ex2_twins.yaml --workers 8             # manual / weekend
python -m tools.scoring_lab metrics --facts runtime/scoring_lab --out evidence/30/scoring_lab/metrics
python -m tools.scoring_lab decide --prereg tools/scoring_lab/preregistration.yaml --metrics evidence/30/scoring_lab/metrics --out evidence/30/scoring_lab/DECISION_REPORT.md
```

Evidence in `evidence/30/scoring_lab/`: the axiom report with the expected passes and fails; EX1–EX7 metric tables with
intervals; the best-response table with λ*; the synthetic `DECISION_REPORT.md` with every gate outcome; every run receipt;
and a rerun of the smoke spec showing an identical facts sha. Synthetic results are labeled *synthetic — internal
consistency only* (L-37).

**Stage 31 and live (phases 4–6, company storage):** retrospective parity 100%; the retrospective report; weekly pilot
reports; the final `DECISION_REPORT.md` with supervisor agreement. The owner records the decisions (OD-16, OD-21a/b/c,
DEC-20, DEC-23, DEC-33) in `04_DECISIONS_AND_LESSONS.md`. A changed grading policy follows `15` §8.

## 14. Do not

- Do not change `focus/performance/score.py` or the grading bundle from lab results. Only an owner decision does, through
  the adoption steps in `15`.
- Do not show candidate scores to teams or supervisors during the pilot.
- Do not tune any parameter on one fleet or one seed. Confirm on the hold-out fleet.
- Do not set bands from simulation (L-22). Do not pick weights from real data (L-23).
- Do not analyze or report individuals. The lab's unit is the team-shift and the team-week.
- Do not commit real data, team names or real scores.
- Do not grade or rank on delivery cost, throughput, points or output per hour.
- Do not let a refactor drift from `score.py`. The parity tests are the guard.
- Do not change the pre-registration after seeing real data without a dated entry.

## 15. Hand-off

Stage 22 delivers `candidates.py` with the what-if scorer. Stage 30 delivers the lab and the synthetic decision report.
Stage 31 runs the retrospective and the pilot and delivers the final decision report with the release evidence. The
owner's decisions then flow through the adoption steps of `15` §6 and into `08`.
