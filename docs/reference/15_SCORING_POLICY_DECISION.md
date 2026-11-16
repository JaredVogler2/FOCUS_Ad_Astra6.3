# 15 — Scoring policy decision record (SP)

> **Status: mixed, and every item says which.** Part A is **adopted** (rebuild decision R-16). It changes no score, and
> stages 19, 21, 22, 27, 30 and 31 build it as normative requirements. Part B is **proposed** to the owner (open decision
> OD-21). Until the owner decides, Part B exists only in `tools/` (the what-if scorer and the scoring lab of `16`); none of
> it enters `focus/`. **The canonical score stays D-27, exactly as `08_SCORING_AND_PERFORMANCE.md` §9 defines it.**
> Companion: [`16_SCORING_LAB_TESTING_GUIDE.md`](16_SCORING_LAB_TESTING_GUIDE.md) — how the proposals here (and any
> future scoring idea) are tested on simulations and real data before anyone decides.

## 0. How a coding agent uses this page

1. Read `08_SCORING_AND_PERFORMANCE.md` first; this page assumes its vocabulary (B0, B, E, D, Cp, U, Uc, O, plan of
   record, earning unit, spm).
2. **Build Part A** in the stages named in §9; its rules carry the same weight as `08`. It adds diagnostics, a frozen
   dependency tier per earning unit, guardrail tests and the scoring lab. None of these changes a score.
3. **Do not build Part B in `focus/`.** Implement its formulas only where §6 says (`tools/right_work_score.py`, the
   scoring lab) so they can be measured. When the owner approves a Part B item, apply that item's *Adoption steps*
   checklist exactly. Adoption is a new grading-policy revision at a period boundary, not a code switch flipped in place.
4. If this page and `08` disagree, `08` wins for anything about today's score; report both (file and line) and stop.
5. Every number in this page was computed with exact rational arithmetic. Tests reproduce them with `Fraction`, never
   floats. A score in a table is the displayed value (rounded half-up once to one decimal); the exact value is given
   beside it when the two differ.
6. **Identifiers.** Items are `SP-0`, `SP-A1` … `SP-A5` and `SP-B1` … `SP-B4`; properties are `SP-P1` … `SP-P11`. Always
   write the `SP-` prefix. Bare `A1`, `B2`, `P10` or `C3` mean other things elsewhere in this repository (acceptance
   cases, fixture ids, percentiles, requirements).

## 1. Decision summary

| Id | Decision | Status | Who decides | Built in | Cases |
| --- | --- | --- | --- | --- | --- |
| SP-0 | Keep D-27 (80/20, Uc, OOS charge, cap 100, pooled sums) as the one canonical score | **Confirmed** (owner D-27, DEC-21, DEC-22) | Owner (decided) | unchanged (`08`) | A57–A60, A84 |
| SP-A1 | Freeze a dependency tier (MUST / PLAN / FILL) for every earning unit at acceptance, using the definition in §5.1 | **Adopted** (R-16) | Engineering | 19, 21, 22 | A128 |
| SP-A2 | Make the swap watch (DEC-20) a first-class diagnostic, tier-aware, on performance views and the pilot report | **Adopted** (R-16) | Engineering | 22, 27, 31 | A129 |
| SP-A3 | Report plan executability: fleet and team adherence, loss by cause and by causing team, and repeat-miss jobs for IE review | **Adopted** (R-16) | Engineering | 22, 27 | A130 |
| SP-A4 | Enforce the incentive properties of D-27 with property-based guardrail tests | **Adopted** (R-16) | Engineering | 22 | A131 |
| SP-A5 | Build the scoring lab (`16`): simulation and real-data evaluation of any scoring candidate, pre-registered decision rules | **Adopted** (R-16) | Engineering | 30, 31 | A132, A133 |
| SP-B1 | Add `QUALITY_OR_SAFETY_STOP` and `TOOL_OR_EQUIPMENT_DOWN` as excusable causes; hold a team-shift's score as unknown while a safety-stop claim is pending | **Proposed** (OD-21a) | Owner | `tools/` until approved | A134 |
| SP-B2 | Recognize verified, in-sequence work a team does with capacity freed by an approved excusal (`capacity_recovered`) | **Proposed** (OD-21b) | Owner | `tools/` until approved | A135 |
| SP-B3 | Extra work matched to a missed **MUST** unit earns w_M instead of 0.80 (tiered substitution credit, written as a charge on the plan); everything else stays D-27 | **Proposed** (OD-21c); needs SP-B1 first and the lab's evidence | Owner | `tools/` until approved | A136 |
| SP-B4 | Set grade bands from pilot data (DEC-23 process, restated in §6.4) | Existing open decision | Owner | 31 | — |

**Not recommended** (reasons in §7; DEC-31 and DEC-33 stay the owner's to decide): individual scores; credit above 100 for one shift; automatic excusal of duration overruns; weighting points by
criticality (DEC-31); full DEC-33 reweighting (tier weights 2/1/½ with a global substitute rate of 0.30–0.50); "no
backfill" for MUST units (w_M = 0); ranking teams on throughput, points or single shifts; grading on delivery cost.

## 2. Context: what the score is for

FOCUS exists to deliver every aircraft with open work at the lowest late-delivery cost (`05_ECONOMIC_OBJECTIVE.md`). The
**plan** is the instrument that does it: the scheduler orders work by cost of delay, defends commitments, respects every
precedence, certification and capacity constraint, and gives each team-shift a frozen goal. The score is the third of
FOCUS's three jobs. It answers one question for each team-shift: **did the team execute the plan it was given?** It does
that fairly (causes outside the team's control are excused by an independent reviewer) and in one formula.

The owner's words set the shape (`08` §1):

- "Adherence should be counted if the same job is worked as what's in the plan. We do not need to judge against when it
  was started and/or completed vs plan." → adherence is job identity, not timing.
- "I don't want work done that wasn't on plan to be worth zero. They should not count toward adherence however."
- "The teams should get credit because they burned energy getting the work done, but it shouldn't be as rewarded as
  working the right jobs. If they aren't rewarded they would rather sit stagnant than work ahead, and that isn't
  acceptable." Rate confirmed: 80%.

What the score must **not** be, from measured lessons (`04` §6):

- not a volume measure (L-16: throughput follows head count, correlation 1.00);
- not a delivery-cost grade for a shift (L-19: correlation 0.26);
- not a personnel measure (`08` §14: team-shift only; personal grades disabled; OD-16);
- not a number that hides its parts (L-42: relief shrinks the denominator, so components are always shown).

## 3. Decision drivers

Every option on this page was judged against these, in this order.

| # | Driver | Source |
| --- | --- | --- |
| K1 | **Alignment.** The score-maximizing behavior is executing the plan, which is the cost-minimizing behavior the scheduler designed. | System intent (§2) |
| K2 | **Never prefer idling.** Verified in-sequence work must earn something, below planned work. | Owner D-27, DEC-22 ("do not reopen") |
| K3 | **Substitute credit strictly between 0 and 1.** At 1 a swap is free; at 0 teams stagnate. | L-04 |
| K4 | **Fairness.** A cause outside the team's control, proved to an independent reviewer, costs nothing. | `08` §7 |
| K5 | **Safety culture.** Stopping for a safety or quality problem must never cost a score. | Aerospace production practice; §6.1 |
| K6 | **Reliability.** Grade over ≥ 5 days; a single shift is feedback (no-change bands ±3.5 shift, ±1.9 day, ±1.0 five days). | `08` §11, L-16 |
| K7 | **Simplicity.** Standard person-minutes stay the only earned currency; a supervisor can recompute a score from the job record. | L-09, `08` §12 |
| K8 | **Team-level only; unknown never zero.** | `08` §9, §14 |
| K9 | **Owner's decided values stand** unless evidence that the owner accepts says otherwise, applied at a period boundary. | DEC-21, D-27 |

## 4. The canonical score and why it is kept (SP-0)

### 4.1 The rule (unchanged)

```
D     = B − E
A     = min(1, (Cp + Uc) / D)
H     = min(1, Cp / D)
base  = 100 × (0.80·A + 0.20·H)
final = clamp(base − 100·O/D, 0, 100), rounded half-up once to 1 decimal
Equivalent below the cap:  final = 100 × (Cp + 0.80 × min(Uc, D − Cp)) / D − 100·O/D
```

### 4.2 Why it is right: the marginal-value argument

Below the cap, a planned minute earns `100/D` points and a credited extra minute earns `80/D` points. An idle minute earns
nothing. So for any team-shift:

```
value(planned minute) = 1.00 × 100/D  >  value(in-sequence extra minute) = 0.80 × 100/D  >  value(idle minute) = 0
value(out-of-sequence-by-choice minute) = 0 credit, and a charge of 0.10 × affected planned spm when it disturbs planned work
```

That is exactly the ordering K1–K3 demand. **Worked example (team-shift T, D = 400 spm, four planned units of 100):**

| Behavior | Cp | Uc | Score |
| --- | ---: | ---: | ---: |
| Executes the plan | 400 | 0 | **100.0** |
| Executes the plan and pulls 100 spm ahead | 400 | 100 | **100.0** (a shift stops at 100; the extra counts when shifts are pooled) |
| Skips one unit, does 100 spm of other verified in-sequence work | 300 | 100 | **95.0** |
| Skips one unit, does nothing else | 300 | 0 | **75.0** |
| The skipped unit was blocked by an approved late part (E = 100) | 300 | 0 | **100.0** |

The owner's own example (`08` V15: ten 1-hour jobs, 8 done plus 4 unplanned) gives 96.0. With the 2 misses excused it
gives 100.0, and without the extra work 80.0.

### 4.3 Properties the formula has (SP-A4 turns each into a test)

| Property | Statement | Holds for D-27 because |
| --- | --- | --- |
| SP-P1 Range | Score ∈ [0, 100]; D ≤ 0 → neutral; any unknown input → unknown | `08` §9 status rules |
| SP-P2 Extra work never lowers | Raising Uc never lowers the score | `min(Uc, D − Cp)` is non-decreasing in Uc |
| SP-P3 Planned beats substitute | Moving δ spm from Uc to Cp never lowers the score, and strictly raises it while the score is below 100 and Cp + δ ≤ D | 1.00 > 0.80 per minute |
| SP-P4 Never better idle | While Cp + Uc < D (credited extra work has not yet covered the unexcused shortfall), more verified in-sequence work strictly raises the score | 0.80 > 0 |
| SP-P5 Excusal never hurts | Relieving a missed unit never lowers the base score (the score before the OOS charge); with O = 0, never lowers the score | A and H never fall when D shrinks with Cp unchanged; at A = 1 the base is ≥ 80, at least the 0.80 credit the uncovered extra minutes lose |
| SP-P6 OOS once | A discretionary violation on planned work lowers the score by exactly `100 × 0.10 × spm / D`, once per unit | `08` §8 |
| SP-P7 Cap | One shift's score ≤ 100; work beyond D raises only pooled periods | `min(1, ·)` |
| SP-P8 Pooling | A group's score = the formula applied once to summed components | `score.pooled` |
| SP-P9 Scale invariance | Multiplying every spm by k > 0 leaves the score unchanged (no head-count effect) | homogeneous of degree 0 |
| SP-P10 Strict substitute credit | 0 < (marginal credit of Uc) / (marginal credit of any Cp minute) < 1 wherever Cp + Uc < D | 0.80 / 1.00 |
| SP-P11 Team-only input | The score reads only team-shift components | `08` §14 |

Two statements are deliberately narrow. "Below 100" in SP-P4 is not enough: at B 200, Cp 0, Uc 400 the score is 80.0
(V8) and more extra work cannot raise it, because extra work never earns the adherence share. SP-P5 is stated on the base
score because the OOS charge is a share of D: at B = D = 100, Cp 0, Uc 100 and O 5 the score is 75.0, and relieving
10 spm of the missed work gives 74.4 (exact 670/9). The charge per violation grows as expected work shrinks, which is
what "a share of expected" means. The base score never falls. "Strictly raises" (SP-P3, SP-P4) and the ratio in SP-P10
apply to the unclamped value (base minus the OOS charge); the clamp to [0, 100] can only flatten them.

### 4.4 Known weaknesses (each answered by an item below)

| Weakness | Evidence | Answer |
| --- | --- | --- |
| Skipping a hard **gating** job and backfilling with easy work costs little | L-20: a crew leaving ~27% of planned effort scored ~93 while blocking 13,300 min of others' work (vs 955 for a plan-following crew); only tiers tracked the harm (correlation −0.71 to −0.78) | SP-A1 + SP-A2 now (measure it); SP-B3 if the lab and pilot confirm it (§6.3) |
| Stopping for a safety or quality problem has no excusable cause | The taxonomy has eight causes; none fits a quality stop or a tool/equipment failure (`08` §7) | SP-B1 |
| With an approved excusal, working ahead earns nothing anywhere | Excused units shrink D, so the rest of the plan reaches 100; extra Uc is capped and earns no XP (`xp.offplan_earns = false`) | SP-B2 (recognition, not score) |
| The score is blind above the plan | L-17: always-ahead and fast teams both score ≈ 100. With no miss to cover, a team that idles when blocked scores the same as one that works ahead. | Keep it blind; report work beyond plan beside it (DEC-32), never rank on it. The lab measures how much idling would pay if effort has a cost (`16` §5.6), evidence for SP-B2 and Q17. |
| Excusing hides loss from higher levels | L-18: 84% of lost planned minutes excused; 42% of excused minutes caused by another production team | SP-A3 |

## 5. Part A — adopted (R-16), changes no score

### 5.1 SP-A1 — Dependency tier per earning unit, frozen at acceptance

**Decision.** Every earning unit of every frozen goal carries `tier ∈ {MUST, PLAN, FILL}`, a `tier_reason` and
`tier_rule_version`, computed once from the accepted EXECUTABLE plan and frozen with the goal. Today the tier is
**reported only**: it is stored in the goal payload and in `focus.JobOutcome.PriorityTier`, and no score reads it.

**Why.** L-20 shows that the harm of skipped work concentrates in jobs that gate other planned work. To measure that (SP-A2),
to test SP-B3 and to keep any future adoption a policy change, the tier must exist from day one (L-28: store every component
from day one) and must be frozen at acceptance. A tier computed later would let the plan's successors change the past.
Dependency tiers can be frozen with the executable goal; delivery classes cannot, because they need the forecast (L-41).

**Definition** (module `focus/valuation/priority.py`, function `unit_tiers(plan, snapshot) -> dict[unit_id, TierFact]`;
pure, deterministic, executable plan and snapshot graph only). The publish orchestration calls it once per EXECUTABLE
candidate, in the pipeline role that still holds the snapshot, immediately before canonical serialization
(`19` rule 12). The tiers travel inside the signed payload, and `freeze_goals` copies them, because frozen goals are
computed from the signed payload alone (A143):

```python
TIER_RULE_VERSION   = "tiers-1"
TIER_HORIZON_MIN    = 1440      # look this far past the unit's planned finish for planned successors
SLIP_PROBE_MIN      = 420       # one (shortest) shift: would a one-shift slip of this unit delay a successor?
# Engine constants recorded in the goal payload. They become policy keys only if SP-B3 is adopted (§6.3, Adoption steps).

def unit_tiers(plan, snapshot):
    facts = {}
    for u in plan.earning_units:                                   # one per planned phase/segment of the plan's goals
        if u.unit_id in plan.defended_commitment_units:            # KEPT or CREW_CHANGED incumbent work (CommitmentResult)
            facts[u.unit_id] = TierFact("MUST", "COMMITMENT"); continue
        gated = []
        for e in snapshot.hard_out_edges(u.phase_id):              # FS / SS / FF / SF hard edges, lags included
            for q in plan.assignments_of_phase(e.succ):            # planned successor work in this plan
                if q.start >= u.finish + TIER_HORIZON_MIN: continue
                if free_slack(e, u, q) < SLIP_PROBE_MIN:           # a one-shift slip of u would push q
                    gated.append(q.phase_id)
        if gated:
            facts[u.unit_id] = TierFact("MUST", "GATES:" + ",".join(sorted(set(gated))))
        elif any_planned_hard_successor(u, plan, snapshot, within=TIER_HORIZON_MIN):
            facts[u.unit_id] = TierFact("PLAN", "SUCCESSOR_WITH_SLACK")
        else:
            facts[u.unit_id] = TierFact("FILL", "NO_SUCCESSOR_IN_HORIZON")
    return facts

def free_slack(e, u, q):                                           # minutes the successor could absorb
    if e.type == "FS": return q.start - (u.finish + e.lag)
    if e.type == "SS": return q.start - (u.start + e.lag)
    if e.type == "FF": return q.finish - (u.finish + e.lag)
    if e.type == "SF": return q.finish - (u.start + e.lag)
```

- Successors are walked through RELEASE nodes to the next real planned work, as the attribution rule does (L-32). A
  successor owned by the same team counts: leaving a gating job undone blocks one's own next job too.
- Amendment units are added during the shift, after the plan was signed, so `unit_tiers` never sees them. Stage 21's
  `amend_goal` gives each one tier `PLAN`, reason `AMENDMENT`: its successors were not planned around it.
- A unit whose tier cannot be computed (missing graph facts) gets `null` with reason `TIER_UNKNOWN`. It is counted in the
  diagnostics and treated as `PLAN` by every what-if formula (fail-safe toward D-27).
- Expected mix on the synthetic floor: MUST is a minority of units. The lab (`16` §6, metric M12) reports the actual
  shares, and SP-B3 requires MUST ≤ 35% of B0 minutes on the pilot.

**Storage.** The signed plan payload and the goal payload (`focus.FrozenGoal.Payload`, canonical JSON) carry `tier`,
`tier_reason` and `tier_rule_version` for every unit. `focus.JobOutcome.PriorityTier` already exists (`CK_JobOutcome_Tier`). Job-record
rows copy the frozen tier: `rollup.job_rows` reads it from the goal and never recomputes it. No schema change.

**Tests (stages 19, 21 and 22).** `test_tiers_frozen_at_acceptance_from_plan_only` (the same plan and snapshot give the same
tiers; the tiers are in the signed payload; `freeze_goals` copies them without reading a snapshot; a later plan never
changes a frozen tier); `test_tier_gating_by_one_shift_slip` (a successor 400 min after
the finish → MUST; 500 min → PLAN; none in the horizon → FILL); `test_commitment_units_are_must`;
`test_amendment_units_are_plan` (stage 21); `test_job_record_copies_frozen_tier`; `test_no_score_reads_tier` (static guard: `score.py`
never references `tier`).

### 5.2 SP-A2 — The swap watch as a first-class diagnostic (DEC-20 made visible)

**Decision.** Compute the swap watch for every evaluated team-shift and every pooled group and period. Show it beside the
score on the Shift Performance and Management views and in the pilot report. It is a diagnostic: it changes no score and
is never ranked.

**Why.** D-27 deliberately does not classify off-plan work (classifiers misread 15–38% of cases, L-07). It relies on the
20% share plus the swap watch to catch replacement of planned work. Until now the swap watch lived only in a calibration
tool. If nobody sees it, the 20% share is the only guard, and L-20 shows that guard is weak for gating jobs.

**Definitions** (module `focus/performance/diagnostics.py`; exact Fractions; inputs are the current evaluation's unit
facts and off-plan facts):

```
missed_unexcused     = Σ spm of planned units with status MISSED and no relief                (= D − Cp, ≥ 0)
missed_no_reason     = Σ spm of those units with reason NO_REASON_ON_RECORD (no claim names them)
missed_no_reason_MUST= the same, restricted to tier MUST
possible_swap        = min(missed_no_reason, Uc)               # extra work done while planned work was missed silently
possible_swap_MUST   = min(missed_no_reason_MUST, Uc)
swap_share_of_unplanned = Σ possible_swap / Σ Uc               # DEC-20's measure; pooled = sums first
swap_share_of_expected  = Σ possible_swap / Σ D
flag SWAP_WATCH          when swap_share_of_unplanned > 0.05 over ≥ 5 team-shifts of a team in a period (DEC-20)
flag SWAP_WATCH_MUST     when Σ possible_swap_MUST / Σ D_MUST > 0.02 over the same window
```

`min(·)` is used because only the overlap can be replacement. A miss with no extra work is an ordinary miss; extra work
with no silent miss is ordinary work beyond plan. A missed unit that a claim names, approved or not, is excluded:
the team gave a reason, and the review process judges it.

**Worked example** (one team, one week, five team-shifts): Σ D = 2,000; Σ Uc = 400; per-shift
`min(missed_no_reason, Uc)` = 0, 60, 0, 40, 20 → Σ possible_swap = 120. swap_share_of_unplanned = 120/400 = **30%** →
`SWAP_WATCH`. swap_share_of_expected = 120/2,000 = 6%. The supervisor confirms or rejects the flag in the pilot report.
Confirmed flags across teams are the evidence DEC-20 and SP-B3 wait for.

**Where it shows.** `get_performance` and `get_performance_rollup` responses gain a `diagnostics.swap` object with every
value above, as exact text plus display decimals. The Team Lead view lists the silently missed units (it already lists
missed units). Thresholds are diagnostic constants in `diagnostics.py`, not grading policy, so changing them changes no
score and no policy hash.

**Tests (stage 22).** `test_swap_watch_definitions` (the worked example above, exactly);
`test_swap_ignores_claimed_misses`; `test_swap_must_restricted_to_must_units`; `test_swap_pooled_by_sums`;
`test_swap_never_changes_score` (scores before and after computing diagnostics are byte-identical);
`test_swap_never_ranked` (no endpoint emits a rank field for swap or score).

### 5.3 SP-A3 — Plan executability and loss by owner

**Decision.** Report, per shift for the whole fleet and per team, superintendent and business unit over any period:

```
adherence_pooled          = Σ Cp / Σ D                          (planned work done, of planned work expected)
unexcused_shortfall_share = Σ (D − Cp) / Σ D
excused_share             = Σ E / Σ B, broken down by cause and by causing team (the claim's `OriginTeam`)
done_before_shift_share   = Σ spm DONE_BEFORE_SHIFT / Σ B
repeat_miss_jobs          = SOIs missed unexcused or claimed DURATION_OVERRUN by ≥ 3 distinct team-shifts in 14 days
plan_quality_alarm        = unexcused_shortfall_share (fleet, one shift) > 0.10 on 2 consecutive shifts
```

**Why.** When many teams miss the same plan, the plan is wrong (durations, crew sizes, sequence), not the teams. The score
is also the scheduler's best feedback loop, and L-21 measured late plans hurting teams more than any floor behavior.
Separately, excusal is right for a team but hides loss from managers (L-18). Showing loss by cause and causing team keeps
it visible above the team without charging the team.

**Behavior.** `repeat_miss_jobs` appear in the IE view as candidates. An industrial engineer opens a `focus.IEReview`
through the existing command; FOCUS never creates one and never changes a standard on its own. `plan_quality_alarm` is
an event in the pipeline status and the Objective & Readiness panel. All values are diagnostics in `diagnostics.py`.

**Tests.** `test_plan_executability_values` (fixture with three teams; exact shares);
`test_loss_by_causing_team_from_claim_origin`; `test_repeat_miss_jobs_threshold`; `test_alarm_two_consecutive_shifts`;
`test_executability_changes_no_score`.

### 5.4 SP-A4 — Incentive guardrail tests

**Decision.** Property-based tests (Hypothesis, exact Fractions, components drawn from realistic ranges: D 30–3,000 spm,
shares 0–1) assert SP-P1 … SP-P11 of §4.3 against `focus/performance/score.py`, plus these regressions:

| Test | Asserts |
| --- | --- |
| `test_prop_extra_work_never_lowers` | SP-P2 for random components |
| `test_prop_planned_beats_substitute` | SP-P3 (strict while the score is below 100 and Cp + δ ≤ D) |
| `test_prop_never_better_idle` | SP-P4 |
| `test_prop_excusal_never_hurts` | SP-P5 on the base score, and on the score when O = 0 |
| `test_prop_oos_exact_once` | SP-P6 |
| `test_prop_cap_and_pooling` | SP-P7, SP-P8 (sum-then-formula equals `score.pooled`) |
| `test_prop_scale_invariance` | SP-P9 |
| `test_prop_strict_substitute_credit` | SP-P10: the ratio equals `score.attainment_weight` (exactly 0.80 today); a test policy with weight 0 or 1 breaks the property, which is why DEC-22 and L-04 forbid such a policy |
| `test_no_person_level_score_anywhere` | SP-P11: no API operation, view or table returns a score keyed by person |
| `test_overrun_never_auto_excused` | `disruption.overrun_auto_excuse = NEVER` refuses any automatic relief for `DURATION_OVERRUN` |
| `test_no_rank_fields` | no score, swap or executability response contains a rank |

**Why.** These properties are the reasons D-27 was chosen. Each has been broken before: L-01 (extra work lowered scores),
L-05 (extra work covered misses), L-29 (averages instead of sums). A property test fails the moment a refactor or a policy
change breaks one.

### 5.5 SP-A5 — The scoring lab

**Decision.** Build the scoring lab of `16_SCORING_LAB_TESTING_GUIDE.md`. Stage 30 builds phases 0–3 (axioms, simulation,
best-response analysis) on synthetic data. Stage 31 and live operations run phases 4–6 (retrospective real data, pilot,
decision report) in company storage. The lab is the only way any Part B item or any future scoring idea becomes evidence
for the owner.

**Why.** The first build learned that each kind of evidence can decide only some questions. The synthetic floor cannot set
bands (L-22). Real data cannot pick weights, and shadow data measures the plan, not the teams (L-23). Simulation flatters
classifiers (L-07). The lab assigns each question to the evidence that can answer it and fixes the decision rules before
anyone sees real results (`16` §10).

## 6. Part B — proposed to the owner (OD-21)

Each item gives the proposal, the reasoning, the exact rule, its dependencies, risks, what the lab and pilot must show
(adoption criteria), and the adoption checklist. **Until approved, implement only in `tools/` (what-if scorer, lab).**

### 6.1 SP-B1 — Safety, quality and equipment stops are excusable; never a low score while pending (OD-21a)

**Proposal.**

1. Add two causes to the taxonomy, both nominally excusable and both needing evidence:
   - `QUALITY_OR_SAFETY_STOP`: work stopped because of a safety concern, a nonconformance, a QA hold or an engineering
     disposition. Evidence: `QA_HOLD:<ref>`, `NCR:<ref>`, `SAFETY_STOP:<ref>` or `ENGINEERING_HOLD:<ref>`.
   - `TOOL_OR_EQUIPMENT_DOWN`: a required tool, fixture or equipment item was unavailable or failed. Evidence:
     `MAINT:<ref>` or `TOOL_STATUS:<ref>`.
2. **Hold rule.** While a team-shift has a SUBMITTED `QUALITY_OR_SAFETY_STOP` claim without an effective decision, its
   evaluation status is `unknown` with reason `SAFETY_CLAIM_PENDING`. No provisional low score is ever displayed. The
   period result is unknown until the decision, and a labeled partial is shown as today.
3. Decisions still need an independent `excusal_decider` (claims are evidence, never relief). Automatic decisions from an
   authoritative QA or safety system are a later option the owner may add (OD-21a.2), not part of this proposal.

**Why.** K5. Today a team that stops for a nonconformance has no excusable cause. A reviewer can approve only through a
recorded exception under a cause that does not fit, such as `DURATION_OVERRUN`, which mislabels the data. Under D-27 a
stopped 100-spm unit costs 25 points of a 400-spm shift (100 → 75). In aerospace assembly, a production metric that
penalizes stopping for quality or safety is unacceptable. It would also make SP-B3 dangerous: SP-B3 multiplies the cost of
missing a MUST unit, so SP-B3 must not be adopted without SP-B1.

**Exact rule** (changes to `08` §7 when adopted): the taxonomy becomes ten causes, seven nominally excusable. Evidence is
required for both new causes. The hold applies only to `QUALITY_OR_SAFETY_STOP`. Automatic attribution adds one row: a
cited QA hold, NCR or safety stop on the unit's phase, observed after the plan's source cutoff → `QUALITY_OR_SAFETY_STOP`,
SUBMITTED.

**Worked example.** D = 400; unit U3 (100 spm) stopped for an NCR. Today: Cp = 300 → **75.0**. With SP-B1: while the claim is
pending, status `unknown` (`SAFETY_CLAIM_PENDING`); after approval, E = 100, D = 300 → **100.0**.

**Risks.** Over-claiming quality stops. Mitigations: evidence is mandatory; the reviewer is independent; the claim
approval rate by cause and the decision latency are pilot metrics (`16` §8). A pending hold is visible and blocks the
team's official period result, which pushes reviewers to decide quickly.

**Adoption criteria.** The owner's agreement. The lab shows that, with SP-B1, a team that stops for a quality problem
scores no lower than one that keeps working past it (`16` metric M8 ≤ 0). The pilot shows a median decision latency
≤ 1 shift for safety claims.

**Adoption steps** (one change set, at a period boundary):

1. `fixtures/policies/grading-demo-v1.json` → new revision: `disruption.causes` += the two causes;
   `disruption.nominally_excusable` += both; new key `score.hold_for_safety_claims = true` (`owner_decision`, ref OD-21a);
   registry rows in `03_POLICY_REGISTRY.md` §4 and counts in §2.
2. Taxonomy guard (`performance/disruption.py`, `taxonomy_errors`): the required lists become ten and seven causes.
3. Schema: `schema/tables/11_focus_observations.yaml` `CK_DisruptionClaim_Cause` adds both. In the
   `schema/tables/02_landing_supplemental_feeds.yaml` `DisruptionClaim.Cause` description, add both. In
   `sql/programmability/05_observations.sql`, add the two causes to the nominally-excusable lists (the exception check near
   the `51527` rule and the review-queue view). Regenerate, then run `tools/verify_sql_server.sh`.
4. `score.status_and_score`: add reason `SAFETY_CLAIM_PENDING` (unknown) when the hold applies.
5. `performance/disruption.py` `auto_attribute`: the stop-evidence row. UI cause pickers and API enums gain both causes.
6. Tests: extend A54/A55 vectors; add `test_safety_stop_excused_after_approval`, `test_safety_claim_pending_holds_unknown`,
   `test_tool_down_requires_evidence`; re-record acceptance (L-40).
7. Update `08` §7, `21` rules and `13` (A134 becomes a stage-21 case).

### 6.2 SP-B2 — Recognize work done with capacity freed by an approved excusal (OD-21b)

**Proposal.** A new recognition event `capacity_recovered`, derived per team-shift evaluation revision:

```
E_relief          = Σ spm of planned units relieved by effective APPROVED decisions (excludes DONE_BEFORE_SHIFT)
Uc_beyond         = max(0, Uc − (D − Cp))        # credited in-sequence extra work not needed to cover unexcused misses
recovered         = min(Uc_beyond, E_relief)      # bounded by capacity an independent reviewer freed
value (level b2)  = recovered / recognition.base_divisor (5); no gate bonus
dedupe key        = capacity:<team>:<shift_id>#r<revision>; reversed by correction_applied when a later revision lowers it
```

Two adoption levels: **b1, visibility only.** The event is emitted with 0 XP and listed in `xp.zero_value_events` (D-33
pattern). It appears on the team's page and in Gridiron as recognition. **b2, valued.** It is removed from the zero-value
list and a value key is added. Because the event credits off-plan output, b2 is an explicit, bounded exception to
`xp.offplan_earns = false`.

**Why.** K2 in the one case D-27 cannot cover. When a planned job is blocked and excused, D shrinks and the rest of the
plan reaches 100. Working ahead with the freed capacity then earns nothing: the score is capped and off-plan work earns
no XP. That is exactly the "sit stagnant" situation the owner rejected. **It cannot be fixed inside the score**: making
work-ahead expected would penalize teams that are blocked and genuinely have nothing they can work on. In assembly, access
and precedence often leave no available work. So the reward belongs in recognition, outside the score. L-08 measured the
value: pulling work into idle time produced +1.92 to +2.21 minutes of output per off-plan minute.

**Farming analysis.** The award is capped at `E_relief`, and relief exists only after an independent reviewer approves an
evidenced external cause (self-review is banned, `08` §7). A team cannot create excused capacity. The award covers only
credited Uc, which already excludes out-of-sequence work by choice. The award-inflation monitor
(`xp.inflation_alert_awards_per_team_week`) applies.

**Worked example.** D = 400 with unit U1 (100) blocked by an approved late part: E = 100, D = 300. The team completes the
remaining 300 and 120 spm of verified in-sequence work ahead. Score **100.0** with or without the work-ahead.
Uc_beyond = 120 − (300 − 300) = 120; recovered = min(120, 100) = 100; b2 value = 100/5 = **20 XP**.

**Adoption criteria.** b1: the owner's agreement; the lab shows recognition stays separate from the score (score
byte-identical with and without). b2: also the pilot shows no rise in claim volume per team after b1 (no incentive to
seek excusals), and the owner accepts the exception to `xp.offplan_earns`.

**Adoption steps.**

1. Schema `12_focus_performance.yaml`: `CK_RecognitionEvent_Type` adds `capacity_recovered`, and the `EventType`
   description becomes "one of the eight stream types". Regenerate and verify.
2. Policy revision: b1 adds `capacity_recovered` to `xp.zero_value_events`. b2 instead adds `xp.capacity_recovered_rule =
   "BASE_RECOGNITION_CAPPED_AT_RELIEF"` (`owner_decision`, OD-21b) and leaves it off the zero-value list.
3. `focus/analytics/points.py` (stage 23): derive the event in the revision-diff stream (`23` §6.2a), with the dedupe and
   correction rules above.
4. Tests: `test_capacity_recovered_bounded_by_relief`, `test_capacity_recovered_zero_without_relief`,
   `test_capacity_recovered_excludes_oos`, `test_capacity_recovered_reversed_on_revision`,
   `test_capacity_recovered_never_changes_score`.
5. Update `23` rule 4 (stream types) and rule 13, `08` §16, `13` (A135 becomes a stage-23 case).

### 6.3 SP-B3 — Tiered substitution credit for MUST shortfall (OD-21c)

**Proposal.** Keep D-27 for everything except extra work that may have replaced a missed **MUST** unit: each such minute
earns w_M instead of 0.80. Written as one charge on top of D-27:

```
S_M     = D_M − Cp_M ≥ 0          unexcused shortfall of MUST units (D_M = MUST spm net of E; Cp_M = MUST spm done)
g       = min(Uc, S_M)            extra minutes matched to missed MUST minutes, MUST first
charge  = 100 × (0.80 − w_M) × g / B                                      B = planned obligation before relief
final   = clamp(100 × (0.80·A + 0.20·H) − charge − 100·O/D, 0, 100)       w_M ∈ (0, 0.80], proposed 0.30
```

Without relief (B = D), a matched minute earns exactly `0.80 − (0.80 − w_M) = w_M`. With relief it earns
`0.80 − (0.80 − w_M)·D/B`, which lies between w_M and 0.80.

**Why it is written this way.** Two simpler forms were tried and rejected because each lets an approved excusal lower a
score (SP-P5, a fairness gate):

- *Non-MUST shortfall first, divided by D*: `f_P = min(Uc, S_P)` at 0.80, then `f_M = min(Uc − f_P, S_M)` at w_M. Excusing
  a PLAN unit shrinks the 0.80 bucket and pushes extra work into the w_M bucket. Counterexample: D = 100 (MUST 50, PLAN
  50), nothing planned done, Uc = 50 → 40.0; excuse 10 PLAN minutes → 38.9 (exact 350/9).
- *MUST first, divided by D*: excusing a PLAN unit while extra work covers the whole shortfall drops 0.80 credit per
  excused minute while the MUST penalty keeps the score below 80, so the score falls. Counterexample: D = 100 (MUST 50
  missed; PLAN 50 with 40 done), Uc = 60 → 63.0; excuse the 10 missed PLAN minutes → 61.1 (exact 550/9).

Matching MUST first (`g = min(Uc, S_M)`) makes g a function of the MUST shortfall alone, so no excusal can raise it.
Dividing the charge by B, which relief never changes, keeps the charge in points from growing when D shrinks. D-27's own
base never falls under relief, so base minus a charge that never rises never falls. Matching MUST first is also the
conservative reading: the score cannot tell which extra minute replaced which unit (L-07).

**Properties.** With w_M = 0.80, or with no MUST shortfall, SP-B3 equals D-27 exactly (the charge is 0), so SP-B3 is a
strict generalization of D-27. SP-P1 … SP-P11 all hold. A brute-force check over exact grids found no violation; the lab's
axiom phase (`16` §4) repeats it with property-based tests. SP-P10 holds because a matched minute earns between w_M and
0.80, so K2 and K3 hold. SP-P4 holds because B ≥ D makes the charge per matched minute, `(0.80 − w_M)·100/B`, smaller than
the credit `0.80·100/D` it offsets. Pooling sums B, D, Cp, Uc, O and S_M over the group, then applies the formula once
(SP-P8).

**Why the narrow version.**

- L-20 locates the harm in gating jobs. A flat 20% penalty for skipping one is too weak (95.0 for skipping a gating unit
  and backfilling), while the same 20% is right for slack work.
- SP-B3 changes only that case, keeps standard person-minutes as the one currency (no 2/1/½ point weights, L-09), and keeps
  the owner's 80% everywhere else (K9).
- **w_M = 0 ("no backfill") is rejected.** It breaks K2 and K3: a team whose only miss is a MUST unit would gain nothing
  by working ahead, which is the stagnation DEC-22 forbids.
- **The full DEC-33 proposal is not chosen first.** It lowers the substitute rate for all work and reweights all minutes,
  a larger departure that is harder to explain, and at ρ = 0.50 it breaks SP-P10 (§7).

**Worked examples** (B = 400; MUST unit U1 = 100, PLAN units 300; w_M = 0.30; O = 0):

| Case | E | Cp_M | Cp_P | Uc | D-27 | SP-B3 |
| --- | ---: | ---: | ---: | ---: | ---: | ---: |
| Skips a PLAN unit, backfills 100 | 0 | 100 | 200 | 100 | 95.0 | **95.0** |
| Skips the MUST unit, backfills 100 | 0 | 0 | 300 | 100 | 95.0 | **82.5** (87.5 at w_M = 0.50) |
| Skips the MUST unit, nothing else | 0 | 0 | 300 | 0 | 75.0 | **75.0** |
| Skips the MUST unit and one PLAN unit, backfills 150 | 0 | 0 | 200 | 150 | 80.0 | **67.5** |
| As above with only 100 backfilled, and the PLAN unit excused (approved late part) | 100 | 0 | 200 | 100 | 93.3 (exact 280/3) | **80.8** (exact 485/6) |
| The same without the excusal | 0 | 0 | 200 | 100 | 70.0 | **57.5** |
| MUST unit blocked by an approved late part | 100 | (excused) | 300 | 0 | 100.0 | **100.0** |
| Executes the plan and pulls 100 ahead | 0 | 100 | 300 | 100 | 100.0 | **100.0** |

The excused and unexcused rows show SP-P5: the excusal raises the score from 57.5 to 80.8.

**Dependencies.** SP-B1 is mandatory first. Without it, a team that stops a MUST unit for quality and backfills 100 spm of
other work loses 17.5 points instead of 5. SP-A1 is mandatory (the tier must have been frozen for every unit evaluated).

**Risks.** Tier errors (a unit marked MUST that gates nothing real) would add unfair penalties. Mitigations: the tier
reason is shown on every unit; the pilot must report the MUST share (≤ 35% of B0 minutes) and supervisor agreement that
MUST units are the right ones (≥ 80% of sampled units). Matching MUST first charges a team that missed a MUST unit for
reasons it did not report and also did unrelated extra work. That is why the charge applies only to the unexcused MUST
shortfall, and why a claim that a reviewer approves removes it completely.

**Adoption criteria** (pre-registered in `16` §10): the lab shows that SP-B3 improves harm alignment (M1) and
proportionality (M3) relative to D-27 and does not raise any exploit margin (M2), with no loss on fairness (M5), safety
(M8) or reliability (M6). The pilot confirms a swap problem: `SWAP_WATCH_MUST` confirmed by supervisors for ≥ 10% of
teams, or DEC-20's 5% threshold confirmed. Supervisor agreement for SP-B3 ≥ that of D-27 (`16` §8). w_M is chosen by the
lab's selection rule from {0.30, 0.40, 0.50}, never below 0.30 without new evidence.

**Adoption steps.**

1. Policy revision: new key `score.must_substitute_rate = "0.30"` (`owner_decision`, OD-21c), new keys
   `score.tier_horizon_minutes = 1440` and `score.tier_slip_probe_minutes = 420` (moved from engine constants to policy so
   the hash binds them), `score.right_work_proposal` changes from `"NOT_ADOPTED"` to `"ADOPTED_MUST_ONLY"` (the key's enum
   gains that value); registry rows and counts in `03` §2 and §4.
2. `focus/performance/score.py`: components gain `D_M` and `Cp_M` (exact); `formula` gains the charge with
   `w_M = policy.must_substitute_rate`. The one-formula guard still holds: one `def formula(` under `focus/`.
3. `ComponentsPayload` stores `D_M` and `Cp_M`. Rows written before adoption pool as unknown until re-evaluated under the
   new revision (L-28). The revision change is a period boundary (`MIXED_POLICY` otherwise).
4. `rollup.job_rows`: unchanged (tiers already copied). Gridiron reads `ratios()` only; no change.
5. Tests: SP-P1 … SP-P11 for SP-B3; `test_b3_equals_d27_without_must_shortfall`; `test_b3_vectors` (the table above,
   exact values); `test_b3_excusal_never_lowers` (the two counterexamples above must not reproduce);
   `test_b3_pooled_from_summed_components`; re-record every acceptance score (L-40).
6. Update `08` §9 and §15 (new vectors), `22`, `13` (A136 becomes a stage-22 case), `04` (DEC-33 closed by OD-21c).

### 6.4 SP-B4 — Grade bands from pilot data (DEC-23, restated)

Bands are tolerances on unexcused shortfall, set on pilot data. The starting proposal is A ≤ 2%, B ≤ 5%, C ≤ 10% and
D ≤ 20% shortfall (98/95/90/80). Choose the set whose week-to-week grade flip rate is ≤ 5% and whose grades agree with
blinded supervisor grades within one grade for ≥ 9 in 10 team-weeks. Label ≥ 20 team-shifts per grade, and tie
recognition to pooled days and weeks, never single shifts. The synthetic floor cannot set bands (L-22: all 1,302
team-shifts graded A at 50 aircraft). `16` §8 gives the procedure.

## 7. Options not recommended, and why

| Option | Rejected because |
| --- | --- |
| Individual (personal) scores | An individual's adherence is set by the plan and the crew, not the person. It invites gaming and grievances and needs labor-relations review. Personal grades stay disabled (OD-16); Gridiron player cards stay policy-gated (OD-19). |
| Credit above 100 for one shift | It rewards over-plan heroics and overtime over executing the plan, and makes scores incomparable. Extra minutes already count in pooled periods. |
| Automatic excusal of duration overruns | It would excuse slow work. Repeated overruns mean the standard is wrong: SP-A3 routes them to IE review. `disruption.overrun_auto_excuse = NEVER` stays. |
| Weighting points by criticality (DEC-31) | Measured effect 0.05 points mean (L-24). Single-job one-shift slips moved no delivery (378/378, L-09). It adds complexity without signal. It also breaks SP-P10 for any k ≥ 0.25: with weights 1 + k·c, an extra minute on a critical aircraft earns 0.80·(1 + k) against a planned minute's 1 on a non-critical one, so abandoning the plan for work on critical aircraft would raise the score. |
| Full DEC-33 (tiers 2/1/½, global ρ 0.30–0.50) | It changes the currency for every minute and the substitute rate for all work, a large departure from the owner's 80% for a harm that L-20 locates in gating jobs. At ρ = 0.50 it breaks SP-P10: a FILL minute (weight ½) earns the same as a substitute minute (0.50), so skipping FILL work for any other work is free (the L-04 failure). SP-B3 is the narrow test of the same idea. The lab still evaluates full DEC-33 as candidate SC4 (`16` §3). |
| No backfill for MUST units (w_M = 0) | Violates K2 and K3: working ahead would earn nothing when the only miss is a MUST unit (DEC-22). |
| Throughput, points or output per available hour | It follows head count and plan load (L-16). |
| Grading a shift on delivery cost or late days | Correlation 0.26; forecasts move ±5 late days per shift for other reasons (L-19). |
| Ranking teams on single shifts or small differences | Shift noise is ±3.5 points (`08` §11). Grade over ≥ 5 days; show spread, not ranks. |

## 8. Adoption and governance

- The score stays `DEMONSTRATION` until the owner's approval receipt (OD-16). This page does not change that.
- Before any grade counts, a pilot of ≥ 4 weeks and about 1,000 team-shifts runs with teams dispatched from FOCUS's
  accepted plan (DEC-19). Shadow data measures the plan, not the teams (L-23).
- Policy changes go into a new grading revision at a period boundary (Monday 00:00 site time or a month start). Rollups
  that span revisions are `MIXED_POLICY`. Acceptance scores are re-recorded after every change (L-40).
- The labor-relations review the site requires happens before any score is shown to teams as more than a demonstration.
- Part B decisions are recorded as OD-21a/b/c in `04_DECISIONS_AND_LESSONS.md` with the lab's decision report attached.
  Rejection is a valid outcome and is recorded the same way.

## 9. Implementation plan by stage

| Stage | Build (Part A unless marked) | Files | Tests and cases |
| --- | --- | --- | --- |
| 19 | `unit_tiers` before serialization; tiers in the signed payload and the goal payload | `focus/valuation/priority.py`, `focus/publication/serializer.py`, `focus/publication/goals.py` | §5.1 tests, A128 |
| 21 | Amendment units carry tier `PLAN` (`AMENDMENT`) | `focus/performance/amendments.py` | `test_amendment_units_are_plan` |
| 22 | Job record copies tiers; `diagnostics.py` (swap watch, executability); guardrail property tests; `tools/right_work_score.py` adds the SP-B3 variant (`--variant must-only --w-m 0.30`) beside DEC-33 | `focus/performance/diagnostics.py`, `tests/unit/test_score_properties.py`, `tools/right_work_score.py` | §5.2–§5.4 tests, A129–A131 |
| 23 | Nothing until OD-21b (SP-B2 lives in the lab) | — | — |
| 27 | Swap watch and executability beside the score (Shift Performance, Management, Team Lead missed list, IE candidates); no rank fields | `focus/web/…` per `27` | `test_swap_shown_beside_score`, `test_no_rank_fields` |
| 30 | Scoring lab phases 0–3 (`16` §11–§13); team archetypes in the floor simulator (`TeamTraits`) | `tools/scoring_lab/`, `focus/sim/traits.py` | A132, A133 |
| 31 | Lab phases 4–6 with real data in company storage; decision report into OD-16 / OD-21 / DEC-20 / DEC-23 / DEC-33 | `tools/scoring_lab/` | `16` §13 gates |
| on OD-21a/b/c | Apply the matching *Adoption steps* | as listed | A134–A136 move into stages 21–23 |

## 10. Glossary of terms introduced here

| Term | Meaning |
| --- | --- |
| Tier (MUST / PLAN / FILL) | Frozen per earning unit at acceptance: MUST gates planned successor work within one shift of slip, or is defended commitment work; PLAN has planned successors with slack; FILL has no planned successor in the horizon. |
| Swap watch | Extra work done while planned work was missed with no reason on record: `min(missed_no_reason, Uc)` per team-shift. |
| Plan executability | Planned work done of planned work expected, fleet-wide or by group (`Σ Cp / Σ D`), with loss by cause and owner. |
| Capacity recovered | Credited in-sequence extra work up to the minutes an approved excusal freed. Recognition only (SP-B2). |
| Tiered substitution credit | SP-B3: extra work matched to missed MUST minutes (MUST first, `min(Uc, S_M)`) earns w_M instead of 0.80, written as a charge `100·(0.80 − w_M)·g/B`. |
| Scoring lab | `tools/scoring_lab/`, the evaluation harness of `16`. |
