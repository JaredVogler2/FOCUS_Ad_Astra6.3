# Stage 00 self-check — answers to the twelve questions of prompt 00 §6.3

Date: 2026-12-04

Every answer below was derived from the reference pages cited beneath it, which were opened and read at the cited lines.

Citations give the file (path from the repository root), the section and the line range, at specification commit
`d6ba4aaa75095ef674f8a3d517666ab5cae02c31`. A range such as "lines 54–54" is a single line, usually one table row. Money
is kept as an exact fraction of a cent and time as whole UTC minutes, as the specification requires; a decimal marked
"about" is for reading only. Where two pages word the same rule differently, a short "Reading note" under the answer
names both places; there `05`, `09` and so on are the reference pages `docs/reference/05_…`, `docs/reference/09_…` by
number.

## Q1. In what order are two candidate schedules compared, and where does money come in that order? What extra rule applies when two candidates leave different aircraft with unknown cost?

**The order.** Two candidates are compared lexicographically. The comparison walks a fixed list of keys, lower is
better on each, and a later key is consulted only when every earlier key is exactly equal. There is no weighted sum and
no monetary tolerance (`economics.monetary_tolerance_cents` is 0).

| Order | Policy level | What is compared (lower is better) |
| ---: | --- | --- |
| 0 | `FEASIBILITY` | An entry condition rather than a ranking key: only candidates the independent validator passes (V1–V9 plus the extended checks, zero violations, zero required skips) are compared at all. No constraint is traded for cost. |
| 1 | `COMMITMENT_DEFENSE` | More incumbent tasks kept in their committed slot (outcome KEPT or CREW_CHANGED), then more kept with exactly the same crew (KEPT). |
| 2 | `CONTROLLABLE_COST`, first field | Fewer aircraft whose late cost cannot be worked out. |
| 3 | `CONTROLLABLE_COST`, second field | Lower exact controllable late-delivery cost in cents, summed over the aircraft whose cost is known or conditional. |
| 4 | `NVA_MINUTES` | Less crew travel plus waiting. |
| 5 | `OT_AND_CHURN` | Less authorized overtime, then fewer crew changes on a job. |
| 6 | `SCARCITY_AFFINITY_GATE` | Fewer phases left unplaced for lack of capacity. |
| 7 | (none) | The plan signature, a hash of the sorted (phase, start, crew) triples, so the same inputs always choose the same plan. |

Policy `objective.order` names six levels. The table has eight orders because `CONTROLLABLE_COST` holds two key fields
and the signature is appended as the last tie-break.

**Where money comes.** Dollars are order 3, the fourth thing looked at. They decide only between candidates that are
all valid, defend the same commitments and leave the same number of aircraft uncosted (and, by the extra rule below,
the same aircraft). They outrank travel and waiting, overtime and churn, and the count of deferred phases. An older
constraints document of the first build ranked deferred phases above money; that order is superseded, and a backlog
count never outranks money.

**The extra rule for different unknown aircraft.** When the first key on which two candidates differ is the
unknown-aircraft count or any later key, and the two candidates do not leave exactly the same set of aircraft with
unknown cost, the challenger is better only if its unknown set is a strict subset of the current best's: it makes at
least one more aircraft's cost known and loses none. Two candidates that each leave one aircraft unknown, but a
different one, are therefore not comparable on dollars, and the cheaper one does not win (vector T10). Its total leaves
out a different aircraft, so the two sums do not describe the same fleet. A candidate can never look cheaper by leaving
a different aircraft out.

A companion guard sits beside it: a commitment the current best keeps can never be lost or downgraded. A KEPT task must
stay KEPT, and a CREW_CHANGED task must stay KEPT or CREW_CHANGED, so a candidate that is $1 cheaper but loses a kept
commitment is not better (vector T11).

Citations:

- docs/reference/05_ECONOMIC_OBJECTIVE.md §2 (lines 19–27)
- docs/reference/05_ECONOMIC_OBJECTIVE.md §5 (lines 65–109)
- docs/reference/05_ECONOMIC_OBJECTIVE.md §10, vectors T9–T11 (lines 235–237)
- docs/reference/03_POLICY_REGISTRY.md §3, `economics.monetary_tolerance_cents` (lines 160–160)
- docs/reference/03_POLICY_REGISTRY.md §3, `objective.order` (lines 166–166)
- docs/reference/04_DECISIONS_AND_LESSONS.md §5, R-09 (lines 330–330)
- docs/reference/04_DECISIONS_AND_LESSONS.md §7.2, defect B1 (lines 486–487)
- docs/reference/04_DECISIONS_AND_LESSONS.md §9, X-01 and X-02 (lines 541–542)
- docs/reference/06_SCHEDULING_CONSTRAINTS.md preamble, "Comparator order" (lines 7–12)
- docs/reference/13_ACCEPTANCE_CATALOG.md Part 1, C43 (lines 54–54)
- docs/reference/13_ACCEPTANCE_CATALOG.md Part 2, A75 (lines 184–184)

## Q2. What makes an aircraft's cost unknown, and what does the scheduler do with an unknown cost?

**What makes it unknown.** The late cost of one aircraft needs three inputs: a usable daily rate, a due instant and a
finish. If any one of them is missing or ambiguous, the cost is unknown.

- **No usable rate.** The owner's rate table has no row for the aircraft's operator and minor model, so no term was
  loaded and the aircraft is listed as unpriced; the aircraft is not mapped to a customer and model
  (`AIRCRAFT_NOT_MAPPED`); there is no single current mapping revision or active scenario; no term is effective at the
  cut (`NO_EFFECTIVE_TERM`); the term's authority cannot be shown; two terms at the winning precedence cannot be told
  apart (ambiguous, and never settled by row order); or a customer-model rate does not match the stored rate table
  byte for byte (`RATE_TABLE_MISMATCH`, or `RATE_TABLE_UNAVAILABLE` when no table was captured).
- **No due.** The aircraft's line has no admitted control-station 744 row, or no unload date on it, in the same source
  run (`DUE_UNKNOWN`). The gate date and the earliest date are not substitutes.
- **No finish.** The finish is the release of the last required open job. If even one required job cannot be placed,
  the finish is unknown (`COMPLETION_UNKNOWN`). The usual reasons are a job with no duration, no control-station
  window, a dependency loop (the jobs are quarantined), an invalid crew size, a calendar that ends too early and, in
  the executable plan only, a part with no confirmed receipt.

Two neighbouring cases are not "unknown". A supported term whose rate is 0 is a known zero and still counts as
cost-known. A non-linear curve, an unsupported currency or a sub-cent rule the code does not implement is unsupported:
it is reported and never quietly treated as linear. Separately, a line whose calendar ends at or before its due can
only be planned on time or not at all, so its lateness is never costed; that is reported as `CALENDAR_ENDS_BEFORE_DUE`
or `CALENDAR_NO_DAYS_LEFT`.

**What the scheduler does with it.**

1. It never fills the gap: no zero, no average or median, no rate borrowed from another model or airline, no invented
   due or duration. Unknown is never zero.
2. It still plans the aircraft. An unknown cost is an information-level gap and never rejects a run.
3. In the comparator the aircraft is counted at order 2 (fewer unknown aircraft is better) and left out of the dollar
   sum at order 3. The strict-subset rule of Q1 stops a candidate from looking cheaper by leaving a different aircraft
   out.
4. In steering, an aircraft whose term or due is unknown or unsupported gets no priority weight. It does not rank at
   all, which is different from ranking as free. An aircraft with a rate and a due but no finish still gets its
   weight: the marginal cost of one more day evaluated at the due instant, which is the full daily rate.
5. It reports the aircraft in every run. `objective.cost_unknown_by_reason` counts the first cause per aircraft, the
   lists `aircraft_without_rate`, `aircraft_without_due_date` and `aircraft_without_finish` name the lines, and
   `cost_steering` falls to `partial` or `none`. Screens show "unknown", never "$0".
6. The independent validator recomputes finishes and costs from the snapshot and the final plan (check E_ECONOMICS) and
   keeps unknown lines unknown.

The only acceptable fixes are real inputs: a term loaded from the owner's table (or a row the owner adds), corrected
control-station data, a duration producer, a calendar that reaches past the due. An unknown that is reported honestly
is the right output. A number built on a guessed input is the wrong output, and it is dangerous because nothing about
it looks wrong.

Reading note. The pages describe the ambiguous-term case in two ways. `05` §3 (line 34) and vector T8 (line 234) say
two effective candidates at one precedence are ambiguous and report the case as `NO_EFFECTIVE_TERM` (ambiguous). `09`
§4.7 (line 651) and §6.3 step 9 (line 839) first prefer the highest `TermVersion` inside the winning selector and treat
only a shared top version as ambiguous, with the reason `TERM_VERSION_CONFLICT`. Both end in an unknown cost that row
order never settles, which is what the answer above relies on. In the same way `05` §9 (line 197) lists six plan-level
reason codes while `09` §8 (line 919) lists finer snapshot-level codes, and no page read here maps one list onto the
other.

Citations:

- docs/reference/05_ECONOMIC_OBJECTIVE.md §3 (lines 29–38)
- docs/reference/05_ECONOMIC_OBJECTIVE.md §4, known zero, unknown and unsupported (lines 57–60)
- docs/reference/05_ECONOMIC_OBJECTIVE.md §5 (lines 65–97)
- docs/reference/05_ECONOMIC_OBJECTIVE.md §6, priority weights (lines 113–121)
- docs/reference/05_ECONOMIC_OBJECTIVE.md §9 (lines 183–221)
- docs/reference/05_ECONOMIC_OBJECTIVE.md §10, vectors T7–T8 (lines 233–234)
- docs/reference/05_ECONOMIC_OBJECTIVE.md §11, lessons 2 to 6 (lines 248–255)
- docs/reference/05_ECONOMIC_OBJECTIVE.md §13 (lines 276–284)
- docs/reference/09_DATA_SOURCES.md §4.7, `econ_term` row (lines 651–651)
- docs/reference/09_DATA_SOURCES.md §6.2, unpriced aircraft (lines 810–814)
- docs/reference/09_DATA_SOURCES.md §6.3 (lines 829–858)
- docs/reference/09_DATA_SOURCES.md §8, economics gap codes (lines 919–919)
- docs/reference/13_ACCEPTANCE_CATALOG.md Part 1, C43 (lines 54–54)
- docs/reference/13_ACCEPTANCE_CATALOG.md Part 2, A73 (lines 182–182)
- docs/reference/13_ACCEPTANCE_CATALOG.md Part 2, A88 (lines 197–197)
- docs/reference/04_DECISIONS_AND_LESSONS.md §2, D-30 and D-31 (lines 217–225)
- docs/reference/04_DECISIONS_AND_LESSONS.md §4, DEC-35 (lines 311–311)
- docs/reference/11_UI_AND_API.md §1, principle 4 (lines 25–26)

## Q3. How is the due instant computed for an aircraft whose CS744 unload date is 2026-03-08, and what does one minute of lateness cost at $58,282.43/day?

**The rule.** The due is the planned unload date at control station 744 plus `due.grace_days` (2) calendar days. That
gives a whole local day. The due instant is the end of that local day, which is the next local midnight in the site
zone `America/New_York`, converted to UTC. Lateness begins the next minute. Dates are site-local calendar dates, so the
day arithmetic is done on the calendar and the conversion to UTC happens once, at the end.

**The due instant.**

1. Unload date (site-local): 2026-03-08.
2. Add 2 calendar days, once: 2026-03-08 + 2 days = 2026-03-10. The due date is the whole local day 2026-03-10.
3. End of that local day = the next local midnight = 2026-03-11 00:00 `America/New_York`.
4. Convert with the offset in force at that instant. United States daylight time began at 02:00 local on Sunday
   2026-03-08, the unload date itself, so on 2026-03-11 New York is on daylight time, UTC−4 (it was UTC−5 until that
   change). 00:00 local + 4 hours = 04:00 UTC.

Due instant = **2026-03-11T04:00:00Z**, which is engine minute 29,553,360 since the Unix epoch
(29,553,360 minutes × 60 = 1,773,201,600 seconds). The conversion was checked against the IANA zone data.

Counting 3 × 1,440 minutes forward from the unload date's own local midnight (2026-03-08T05:00Z, still standard time)
would give 2026-03-11T05:00Z, one hour late, because the local day 2026-03-08 is only 23 hours long. The local midnight
of 2026-03-11 exists exactly once, so neither daylight-saving resolution rule (gap or repeated hour) is involved.

**One minute late at $58,282.43 per day.**

- rate = `Fraction("58282.43") × 100` = 5,828,243 cents per day, exact from the decimal text, never a float.
- delay = max(0, finish − due) = 1 minute, for a finish at 2026-03-11T04:01Z.
- cost = 5,828,243 cents/day × 1 minute ÷ 1,440 minutes/day = **5,828,243/1,440 cents**.

The fraction is already in lowest terms: 1,440 = 2⁵ × 3² × 5, and 5,828,243 is odd, has digit sum 32 (not a multiple of
3) and does not end in 0 or 5. As a mixed number it is 4,047 563/1,440 cents (1,440 × 4,047 = 5,827,680, remainder
563), about 4,047.39 cents or about $40.47; in dollars exactly 5,828,243/144,000. No cap applies (a cap exists only
when a term carries one explicitly, and the owner set none) and no booked floor is given, so the penalty equals this
raw value. The comparator carries the exact fraction and never rounds it. Rounding happens only when a money value is
written to storage for display, never inside a comparison.

A finish exactly at the due instant has a delay of 0 minutes and costs 0 cents, a known zero. Finishing early is worth
nothing extra.

Reading note. A74 (line 183) says daylight time "starts that night". The clock change is at 02:00 local on 2026-03-08,
the unload date itself. The result is the same either way: the due instant falls three days later, on daylight time.

Citations:

- docs/reference/05_ECONOMIC_OBJECTIVE.md §3, "Due instant" row (lines 35–35)
- docs/reference/05_ECONOMIC_OBJECTIVE.md §4 (lines 40–55)
- docs/reference/05_ECONOMIC_OBJECTIVE.md §10, vectors T3–T4 (lines 229–230)
- docs/reference/03_POLICY_REGISTRY.md §3, `due.*` keys (lines 120–123)
- docs/reference/03_POLICY_REGISTRY.md §3, `economics.penalty_curve` and `economics.cap_policy` (lines 158–159)
- docs/reference/03_POLICY_REGISTRY.md §3, shift geometry part, `shift.timezone` (lines 222–222)
- docs/reference/09_DATA_SOURCES.md §2.4, calendar dates and DST (lines 96–105)
- docs/reference/09_DATA_SOURCES.md §4.4, `CS_OP_UNLOAD` row (lines 502–502)
- docs/reference/09_DATA_SOURCES.md §6.3, step 12 and the cost rule (lines 851–858)
- docs/reference/09_DATA_SOURCES.md §10, DC-13 (lines 947–947)
- docs/reference/13_ACCEPTANCE_CATALOG.md Part 1, C41–C42 (lines 52–53)
- docs/reference/13_ACCEPTANCE_CATALOG.md Part 2, A74 (lines 183–183)
- docs/reference/04_DECISIONS_AND_LESSONS.md §2, D-31 (lines 221–225)
- docs/reference/01_GLOSSARY.md §"Aircraft manufacturing", Control station row (lines 12–12)
- docs/reference/14_SYNTHETIC_FIXTURES.md §2, due instants either side of a clock change (lines 25–32)

## Q4. A team was expected to do 900 minutes, did 720 planned and 80 extra. What is its score, and why? What if one planned 100-minute job was started out of sequence by choice?

**Inputs, in standard person-minutes (spm).** Expected D = 900. Verified planned completion Cp = 720. Verified off-plan
output U = 80, none of it started out of sequence by choice, so the credited part Uc = 80. Out-of-sequence charge O = 0.
Policy weights: attainment 0.80 = 4/5, adherence 0.20 = 1/5.

**The score.**

- A (output attainment) = min(1, (Cp + Uc)/D) = min(1, (720 + 80)/900) = 800/900 = 8/9
- H (plan adherence) = min(1, Cp/D) = min(1, 720/900) = 4/5
- base = 100 × (4/5 × 8/9 + 1/5 × 4/5) = 100 × (32/45 + 4/25) = 100 × (160/225 + 36/225) = 100 × 196/225
  = 784/9 points = 87.111… points
- final = min(100, max(0, 784/9 − 100 × 0/900)) = 784/9 points
- score = 784/9 rounded half-up once to one decimal = **87.1 points** (demonstration band B: at least 80, below 90)

**Why.** Below the cap a planned minute earns 100/D = 100/900 = 1/9 point and a credited extra minute earns
80/D = 80/900 = 4/45 point, which is 80% of a planned minute. Extra work counts in attainment (80% of the score) but
not in adherence (the last 20%, which only planned jobs earn). So 720 × 1/9 + 80 × 4/45 = 80 + 64/9 = 784/9. Without
the extra work the team would score 100 × 720/900 = 80.0. The 80 extra minutes add 64/9, about 7.1 points. The same 80
minutes done as planned work would have added 80/9, about 8.9 points (100 × 800/900 = 800/9, which rounds to 88.9).
That is the owner's decision D-27: extra work earns credit, so a team is never better off idle than working ahead, but
it earns less than the same minutes of planned work. A missed planned job costs points on its own unless an approved
excusal relieves it, which takes its minutes out of the expected amount D. Here the team missed 180 of its 900 expected
minutes (D − Cp = 900 − 720). That costs 180 × 1/9 = 20 points, and the extra work earns back 64/9 points:
100 − 20 + 64/9 = 784/9.

**With one planned 100-minute job started out of sequence by choice.** A discretionary sequence violation on planned
work is charged once per unit: O = `score.oos_rate` × affected planned spm = 1/10 × 100 = 10 spm. Cp stays 720.

- charge = 100 × O/D = 100 × 10/900 = 10/9 points, about 1.1 points
- final = 784/9 − 10/9 = 774/9 = 86 points exactly
- score = **86.0 points** (band B)

The charge is taken once; XP and economics never subtract it again. A directed start, or one that relied on a recorded
completion, is not discretionary and draws no charge. A violation that cannot be classified makes the result unknown
rather than a number.

Reading note. `03` (line 264) describes the rounding key as "round half-up once after every sum", while `08`
(line 223) says once, at the very end. One rounding of the final value gives 87.1 and 86.0 under either wording.

Citations:

- docs/reference/08_SCORING_AND_PERFORMANCE.md §1, D-27 row (lines 17–17)
- docs/reference/08_SCORING_AND_PERFORMANCE.md §2 (lines 30–39)
- docs/reference/08_SCORING_AND_PERFORMANCE.md §8, the charge (lines 200–208)
- docs/reference/08_SCORING_AND_PERFORMANCE.md §9 (lines 212–233)
- docs/reference/08_SCORING_AND_PERFORMANCE.md §15, vectors V16–V19 (lines 362–365)
- docs/reference/03_POLICY_REGISTRY.md §4, score keys (lines 259–265)
- docs/reference/04_DECISIONS_AND_LESSONS.md §2, D-27 (lines 200–206)
- docs/reference/04_DECISIONS_AND_LESSONS.md §5, R-08 (lines 329–329)
- docs/reference/13_ACCEPTANCE_CATALOG.md Part 1, C52 (lines 63–63)
- docs/reference/13_ACCEPTANCE_CATALOG.md Part 2, A84 (lines 193–193)

## Q5. Which plan is a shift scored against, and what happens to a job finished just before the shift starts?

**The plan of record.** For each shift, take the EXECUTABLE plans whose goals cover that shift's production day and
that were finalized, in finalize order. "Finalized" means the read model was written and verified and the plan head
moved; the instant is `focus.PlanHeadHistory.FinalizedAtUtc`.

- The plan of record is the last of them finalized at or before the shift start. A finalize exactly at the start counts.
- If none was finalized by then, the first plan finalized covering the day stands in, and the team-shift row is flagged
  `PlanFinalizedAfterShiftStart`.
- If no plan covers the day, the status is `NO_OBLIGATION_PLAN`: the team-shift is neutral (no score) and its verified
  work is recorded as `no_plan`.
- Any plan finalized later is only a proposal for that shift. Its new work counts only through an approved, feasible
  amendment (B grows; B0 never changes).
- A plan that was accepted but never finalized is never a plan of record, and neither is one accepted at 05:58 but
  finalized at 06:02 for the 06:00 shift. Forecast plans freeze no goals at all.

Example with shifts starting 06:00, 14:30 and 23:00 and plans finalized at 05:55, 14:40 and 22:50: shift 1 is judged on
the 05:55 plan; shift 2 also on the 05:55 plan, because 14:40 is ten minutes after its start; shift 3 on the 22:50 plan.

**A job finished just before the shift starts.** There is never early credit. The shift's goal still holds a unit for
the job, because the plan was cut 15–20 minutes before the previous shift ended.

- In the shift that is about to start, the unit becomes `DONE_BEFORE_SHIFT` (reason
  `VERIFIED_COMPLETE_BEFORE_SHIFT_START`), provided the whole phase has a verified COMPLETED effective before the shift
  started. It stays in B0 and counts in E, so the expected amount D = B − E shrinks by its minutes. The team neither
  earns it nor is charged for it. If that leaves D at 0 or below, the result is neutral (`ALL_EXCUSED`).
- The work is credited once, where it happened. If the goal whose shift window (or, failing that, authorized overtime
  window) contains the completion had planned the job, it counts there as planned completion (Cp). Otherwise it is
  off-plan output of the team-shift whose window contains it, credited at the 80% rate unless it was started out of
  sequence by choice.
- The rule is for whole phases only. A segment of a split phase that was merely verified early by a progress record
  earns nothing in the later goal and ends `MISSED` there.

Reading note. The owner's words, and several sentences of `08` §3 and `10` §3, say "accepted". The rebuild reads that
as finalized (R-15), because an accepted plan whose read model has not finalized was not visible on the floor. The
owner may overrule this reading; policy key `observations.plan_of_record_rule` names it.

Citations:

- docs/reference/08_SCORING_AND_PERFORMANCE.md §2, E and D rows (lines 34–35)
- docs/reference/08_SCORING_AND_PERFORMANCE.md §3 (lines 41–65)
- docs/reference/08_SCORING_AND_PERFORMANCE.md §5 (lines 90–125)
- docs/reference/08_SCORING_AND_PERFORMANCE.md §9, status table (lines 238–245)
- docs/reference/04_DECISIONS_AND_LESSONS.md §2, D-26 (lines 192–199)
- docs/reference/04_DECISIONS_AND_LESSONS.md §5, R-15 (lines 336–336)
- docs/reference/03_POLICY_REGISTRY.md §4, `observations.*` keys (lines 280–283)
- docs/reference/13_ACCEPTANCE_CATALOG.md Part 1, C50–C51 (lines 61–62)
- docs/reference/13_ACCEPTANCE_CATALOG.md Part 2, A81–A83 (lines 190–192)
- docs/reference/01_GLOSSARY.md §"FOCUS concepts", DONE_BEFORE_SHIFT (lines 48–48)
- docs/reference/01_GLOSSARY.md §"FOCUS concepts", Plan of record (lines 58–58)
- docs/reference/10_PIPELINE_AND_OPERATIONS.md §1, D-26 row (lines 13–13)
- docs/reference/10_PIPELINE_AND_OPERATIONS.md §2.2, step 10 (lines 52–52)
- docs/reference/10_PIPELINE_AND_OPERATIONS.md §3, late plans (lines 120–122)
- docs/reference/02_ARCHITECTURE.md §4, step 6 (lines 148–154)

## Q6. A job requires certifications A AND B. Three people: A-only, B-only, A+B+C. Who can be on the crew, and why can the first two not combine? What if A+B+C's B expires halfway through the work?

**Who can be on the crew.** Only the person holding A+B+C. Every crew member must personally hold the job's whole
AND-bundle (for each AND group, at least one approved OR alternative), from raw holdings, valid over the whole booking
interval. Holding more than the bundle is fine, so the extra C changes nothing. The decisions are:

- A-only: `CERT_BUNDLE_NOT_HELD`, reason `missing (B:NOT_HELD)`
- B-only: `CERT_BUNDLE_NOT_HELD`, reason `missing (A:NOT_HELD)`
- A+B+C: `CERT_BUNDLE_HELD`

**Why the first two cannot combine.** The requirement is on each person who does the work, not on the crew as a
whole. Certificates are never pooled across people: two half-qualified people do not make one qualified person, and
each of them would be doing work they are not certified for. Policy `qualifications.full_bundle_every_member` is true.
If the job demands a crew of 2, there is 1 qualified person of 2 demanded, so the job waits with `CREW_UNQUALIFIED`.
The demand is not clamped to 1, nobody is borrowed from another team or shift, and no anonymous or duplicate person
fills the gap. If the job demands 1 person, the A+B+C person can do it, subject to the usual pool membership,
availability, duty-ledger and activation-cap rules.

**If the A+B+C person's B expires halfway through the work.** Coverage is tested over the whole booking interval
`[s, e)`, from the first segment's start to the last segment's end. Certificate dates are site-local calendar dates,
and an inclusive expiry date becomes an exclusive `valid_to` at the next local midnight. If that instant falls inside
the interval (`s < valid_to < e`), B's reason is `EXPIRES_DURING_INTERVAL` (it would be `EXPIRED` if `valid_to ≤ s`).
The bundle is then `CERT_BUNDLE_NOT_HELD` with `missing (B:EXPIRES_DURING_INTERVAL)`, and the person is not eligible for
that booking at all. There is no partial eligibility for the valid half.

With nobody else qualified, the job waits. The person can be used only on a booking that ends at or before the expiry
instant: `valid_to = e` passes, so an expiry date of 2026-10-27 covers work until 2026-10-28 00:00 local exactly. With
that expiry, a second-shift booking from 14:30 to 23:00 local on 2026-10-27 is valid, and a booking from 22:00 to 01:00
across midnight is not. The validator and the dispatch check use the same ordered test. If a certificate lapses or is
revoked after the plan was accepted, the dispatch check blocks the action and requests a repair, and history stays
unchanged.

Reading note. `06` G14 (line 205) lists the code `CERT_EXPIRES_DURING_WORK`, while `07` §8.1 (line 428) and §10
(line 617) name the per-certificate reason `EXPIRES_DURING_INTERVAL` under the decision `CERT_BUNDLE_NOT_HELD`. The
outcome is the same (not eligible); the two names belong to different layers and no page read here maps one to the
other. Also, `14` (line 74) describes a fixture holding that "expires 2026-10-26 (expires during shift-2 work)". Under
the inclusive-expiry rule that holding covers work until 2026-10-27 00:00 local, so it expires during the work only if
the booking runs past local midnight or onto a later day.

Citations:

- docs/reference/07_CERTIFICATION_AND_ELIGIBILITY.md §0 (lines 35–37)
- docs/reference/07_CERTIFICATION_AND_ELIGIBILITY.md §4.4 (lines 204–216)
- docs/reference/07_CERTIFICATION_AND_ELIGIBILITY.md §8.1 (lines 421–435)
- docs/reference/07_CERTIFICATION_AND_ELIGIBILITY.md §8.2 (lines 437–440)
- docs/reference/07_CERTIFICATION_AND_ELIGIBILITY.md §8.3 (lines 442–448)
- docs/reference/07_CERTIFICATION_AND_ELIGIBILITY.md §8.5 (lines 458–465)
- docs/reference/07_CERTIFICATION_AND_ELIGIBILITY.md §8.6 (lines 471–474)
- docs/reference/07_CERTIFICATION_AND_ELIGIBILITY.md §10 (lines 616–619)
- docs/reference/07_CERTIFICATION_AND_ELIGIBILITY.md §11.3 (lines 661–670)
- docs/reference/07_CERTIFICATION_AND_ELIGIBILITY.md §11.4 (lines 672–677)
- docs/reference/06_SCHEDULING_CONSTRAINTS.md §3, G13 (lines 187–195)
- docs/reference/06_SCHEDULING_CONSTRAINTS.md §3, G14 (lines 197–206)
- docs/reference/03_POLICY_REGISTRY.md §3, `qualifications.inclusive_expiry` (lines 136–136)
- docs/reference/03_POLICY_REGISTRY.md §3, `qualifications.full_bundle_every_member` (lines 140–140)
- docs/reference/13_ACCEPTANCE_CATALOG.md Part 1, C05 (lines 16–16)
- docs/reference/13_ACCEPTANCE_CATALOG.md Part 1, C34 (lines 45–45)
- docs/reference/13_ACCEPTANCE_CATALOG.md Part 2, A11–A13 (lines 102–104)
- docs/reference/13_ACCEPTANCE_CATALOG.md Part 2, A34 (lines 131–131)
- docs/reference/13_ACCEPTANCE_CATALOG.md Part 2, A53 (lines 153–153)
- docs/reference/04_DECISIONS_AND_LESSONS.md §4, DEC-39 (lines 315–315)
- docs/reference/14_SYNTHETIC_FIXTURES.md §4, certification variants (lines 74–76)

## Q7. A pool has 10 admitted people; how many distinct people may be activated? With 2? With 1?

The cap is `(activation.fraction_numerator × N) // activation.fraction_denominator` = floor(85 × N / 100), where N is
the number of distinct admitted members of the pool for that purpose.

| N (admitted people) | 85 × N | 85 × N / 100 | Cap = floor |
| ---: | ---: | ---: | ---: |
| 10 | 850 | 850/100 = 17/2 = 8.5 | **8 people** |
| 2 | 170 | 170/100 = 17/10 = 1.7 | **1 person** |
| 1 | 85 | 85/100 = 17/20 = 0.85 | **0 people** |

There is no minimum-one exception: `activation.minimum_one_exception` is false, and a policy that sets it true is
refused at load. A pool of one therefore cannot be activated at all, and a crew of k needs a cap of at least k.

What the cap limits is the number of distinct people holding any counted duty (WORK, TRAVEL, TOOL, WAIT, OTHER, with
locked carry-in included) in that pool's shift. It is not a limit on simultaneous presence, and reusing a person who is
already active adds no head. Duplicate rows, absent or excluded people and people with unknown availability never
count in N, and there is no second 15% reduction of minutes. The duty ledger enforces the cap on every change, the
validator's check V8 recomputes N and never trusts a stored cap, and a database constraint rejects any other stored
value.

Citations:

- docs/reference/06_SCHEDULING_CONSTRAINTS.md §3, G19 (lines 250–257)
- docs/reference/06_SCHEDULING_CONSTRAINTS.md §5, V8 (lines 445–445)
- docs/reference/07_CERTIFICATION_AND_ELIGIBILITY.md §6.5 (lines 377–393)
- docs/reference/03_POLICY_REGISTRY.md §3, activation keys (lines 77–80)
- docs/reference/13_ACCEPTANCE_CATALOG.md Part 1, C17 (lines 28–28)
- docs/reference/13_ACCEPTANCE_CATALOG.md Part 2, A37–A38 (lines 134–135)
- docs/reference/01_GLOSSARY.md §"FOCUS concepts", Activation cap (lines 34–34)
- docs/reference/04_DECISIONS_AND_LESSONS.md §0.1, `user_requirement` row (lines 17–17)
- docs/reference/14_SYNTHETIC_FIXTURES.md §4, pool table (lines 54–59)

## Q8. What does the web application read, and what does it never read?

The web application only displays what the pipelines published. It reads small, pre-computed, relational read models
through its own least-privilege SQL login (`focus_app_reader`), and it resolves the caller's scope before any fetch.

| It reads (GET) | It never reads |
| --- | --- |
| The heads: source, plan, observation and evaluation heads, for context, revision stamps and staleness | Snapshot payloads (`focus.Snapshot.PayloadGzip`) |
| The current plan's read model (assignments, crew members, duties, job dispositions, aircraft outcomes) through `focus.vCurrentPlan`, after checking that the head's plan and its projection manifest agree | Plan payloads: the staged plan payload (`focus.PlanStage.PayloadGzip`) and candidate payloads (`focus.CandidatePlan.PayloadGzip`) |
| Frozen goals, goal units and amendments; snapshot projections of the head snapshot (jobs, readiness reasons, pools, eligibility, economics summary) | Source dataset payloads (`focus.SourceDataset.PayloadGzip`) and the source schemas `WEB_APP`, `IE787` and `focus_stage` |
| Commitment results and delivery-commitment state, readiness gaps, pipeline run and step status, candidate and validation-receipt headers | Signing keys or any other secret beyond its own session secret |
| Stored canonical evaluations and performance rows, job outcomes, recognition events and badge awards | Anything that would need a scheduler, a validator or a score computation |
| Precomputed twin cells, scenarios, explanations, dispatch checks, repair requests, IE reviews, worker-run status | |
| The Gridiron read views | |

Rules that follow from this:

- A GET never acquires, solves, writes, validates or grades, and no browser, SQL statement or template computes a score.
- Commands that need a snapshot (scenarios, explanations, schedule runs) only enqueue a durable `focus.WorkerRun` and
  return 202; a worker does the computing.
- The web holds no signing key, so it cannot verify a plan's HMAC signature and never claims to. It checks the binding
  the signer wrote (head, then plan, then manifest hash; row counts equal to the manifest; a clean readback receipt). If
  the stored rows no longer hash to the manifest (`READ_MODEL_MISMATCH`), the plan is shown as `DISPLAY_NOT_VERIFIED`.
- Cost and contract columns are returned only to callers with an economics grant; others get null with
  `ECONOMICS_RESTRICTED`, never zero. Null always means unknown. Lists are paged (100 by default, 500 at most).

The never-read rule is enforced three ways: the repository the web uses has no method that returns a payload; the web's
SQL login is denied SELECT on the payload columns, so a regression fails at the database engine (error 229 or 230); and
an instrumented test runs every GET with the payload decoders patched to raise. The reason is the first build: one web
request that loaded a 50-aircraft snapshot needed 7 GB, while the web process must stay under 1 GB.

Citations:

- docs/reference/02_ARCHITECTURE.md §1 (lines 19–21)
- docs/reference/02_ARCHITECTURE.md §2 (lines 28–33)
- docs/reference/02_ARCHITECTURE.md §2, "Why this split" (lines 46–48)
- docs/reference/02_ARCHITECTURE.md §7 (lines 219–235)
- docs/reference/02_ARCHITECTURE.md §8 (lines 237–252)
- docs/reference/11_UI_AND_API.md §1 (lines 15–27)
- docs/reference/11_UI_AND_API.md §2.3 (lines 65–84)
- docs/reference/11_UI_AND_API.md §2.4 (lines 86–98)
- docs/reference/11_UI_AND_API.md §15, the two never-read tests (lines 673–674)
- docs/reference/13_ACCEPTANCE_CATALOG.md Part 1, C56 (lines 67–67)
- docs/reference/13_ACCEPTANCE_CATALOG.md Part 2, A01 (lines 89–89)
- docs/reference/13_ACCEPTANCE_CATALOG.md Part 2, A68 (lines 174–174)
- docs/reference/13_ACCEPTANCE_CATALOG.md Part 2, A87 (lines 196–196)
- docs/reference/13_ACCEPTANCE_CATALOG.md Part 2, A161 (lines 269–269)
- docs/reference/04_DECISIONS_AND_LESSONS.md §2, D-23 (lines 176–179)
- docs/reference/04_DECISIONS_AND_LESSONS.md §5, R-05 (lines 326–326)
- docs/reference/04_DECISIONS_AND_LESSONS.md §6, L-25 (lines 390–392)
- docs/sql/00_SCHEMA_GUIDE.md §5 (lines 76–95)
- docs/reference/10_PIPELINE_AND_OPERATIONS.md §5 (lines 144–144)
- docs/reference/01_GLOSSARY.md §"FOCUS concepts", Read model (lines 61–61)

## Q9. What is the difference between a FORECAST and an EXECUTABLE plan, and which one decides delivery dates and costs?

Both are built in the same run, from the same snapshot, by the same scheduler under the same constraints. Every
candidate carries exactly one purpose, and the purpose decides which facts it may use.

| | EXECUTABLE | FORECAST |
| --- | --- | --- |
| Facts it may use | Confirmed facts only: parts actually received, real named people with admitted roster or attendance availability, known requirements, located QA holds | The same, plus conditional facts: expected part dates (at precision-aware floors), inferred or nominal crews, and exactly 10 synthetic support people per MHE, PSC and TST team and shift |
| What it must never do | Use synthetic or virtual people, a conditional part date, an unknown requirement census or inferred nominal capacity | Claim that a part has been received or that a named mechanic is present; every conditional fact is labeled as conditional |
| What it is for | Dispatch, and the next shift's frozen goals (what teams are later scored against) | Delivery dates, costs, commitments and criticality |
| When it is published | First; its finalize (plan head moved) ends the 20-minute pre-shift window | After the executable acceptance step is over, on the same snapshot; it freezes no goals |
| Finish dates | Many aircraft legitimately have an unknown finish, for example because a part without a confirmed receipt waits, or a support-team job is left unscheduled with a reason | A finish that rests on forecast-only facts (an expected part date, a nominal or virtual crew) is labeled conditional |

**Which one decides delivery dates and costs.** The FORECAST. The executable plan refuses every conditional fact, so
many of its aircraft have an unknown finish (5 of 5, 9 of 10 and 20 of 20 aircraft in the first build's measured runs)
and it carries no usable cost; cost steering is judged on the forecast. After the forecast finalizes, the signer
records one delivery observation per aircraft and one delivery receipt for the purpose named by
`forecast.delivery_commitment_purpose`, which is `FORECAST`. That key is labeled an open decision (OD-14): FORECAST is
the value in force until the owner confirms it.

If forecast scheduling fails, dispatch still proceeds on the executable plan, the failure is reported, and dates and
costs keep the previous accepted forecast, labeled stale. A `SCENARIO` is a separate, isolated what-if purpose that is
never published.

Citations:

- docs/reference/05_ECONOMIC_OBJECTIVE.md §7 (lines 155–160)
- docs/reference/05_ECONOMIC_OBJECTIVE.md §9, "Part with no date" row (lines 216–216)
- docs/reference/02_ARCHITECTURE.md §4, steps 3 to 7 (lines 143–158)
- docs/reference/02_ARCHITECTURE.md §5 (lines 166–178)
- docs/reference/06_SCHEDULING_CONSTRAINTS.md §1 (lines 17–29)
- docs/reference/04_DECISIONS_AND_LESSONS.md §1 (lines 65–75)
- docs/reference/04_DECISIONS_AND_LESSONS.md §2, D-22 (lines 171–175)
- docs/reference/04_DECISIONS_AND_LESSONS.md §3, OD-14 (lines 262–262)
- docs/reference/04_DECISIONS_AND_LESSONS.md §6, L-10 (lines 364–365)
- docs/reference/07_CERTIFICATION_AND_ELIGIBILITY.md §6.3 (lines 357–367)
- docs/reference/07_CERTIFICATION_AND_ELIGIBILITY.md §7 (lines 395–413)
- docs/reference/10_PIPELINE_AND_OPERATIONS.md §2.2, steps 2 to 11 (lines 44–53)
- docs/reference/03_POLICY_REGISTRY.md §3, `forecast.delivery_commitment_purpose` (lines 68–68)
- docs/reference/13_ACCEPTANCE_CATALOG.md Part 1, C47 (lines 58–58)
- docs/reference/13_ACCEPTANCE_CATALOG.md Part 2, A64 (lines 170–170)
- docs/reference/13_ACCEPTANCE_CATALOG.md Part 2, A79 (lines 188–188)
- docs/reference/01_GLOSSARY.md §"FOCUS concepts", Capability / purpose (lines 37–37)

## Q10. What may Gridiron read, what may it never do, and what happens to player cards in live mode?

**What it may read.** Gridiron is a consumer only. It reads canonical FOCUS facts through its own data-minimized views
and nothing else; its worker has no grant on any `focus` table except `focus.Policy`. The views expose:

- the current performance row of each team-shift (status, evaluation, goal, plan of record, exact components);
- the job outcomes of each team-shift's current evaluation;
- the frozen goal units and the goal of record;
- producer-verified defect origins and the coverage receipts of the defect feed;
- crew membership and effective team of persons, two person-level views that are gated and not queried at all in a
  live team league;
- the watermark of the last completed evaluation.

In code it may import only the standard library, `focus.domain`, `focus.codec`, `focus.performance.score` and the
repository protocol types. It never reads candidate, stage or snapshot payloads, economics, eligibility, XP totals as a
rating input, or anything personal outside the two gated views.

**What it may never do.**

- Compute, store or show a score or grade. It never re-derives the score components or runs a weighted formula or an
  average of its own; it obtains components, statuses and ratios only from the one FOCUS scoring module. Its numbers
  are ratings, fits, football points and awards; the words "score" and "grade" are banned from its identifiers, payload
  keys and screen text, and every payload says the figures are for the game only.
- Feed or change anything FOCUS decides. Nothing in the scheduler, validator, publication, dispatch, scoring,
  recognition, XP, eligibility or crew selection reads a Gridiron table, view, API or module. Gridiron writes only
  `gridiron.*` tables, and disabling or deleting it leaves every FOCUS output byte-identical.
- Block or alter a FOCUS step. Its weekly step runs after evaluation, never inside the 20-minute plan window, and a
  Gridiron failure never blocks collection or evaluation.
- Guess. No planned work is neutral (ratings carried forward); missing, uncertified or unreconciled input is unknown (no
  ratings, games not played); zero appears only as a validated value. If the chain from raw facts to team rating does
  not reconcile, the card is withheld with `RECONCILIATION_FAILED`.
- Rate a team as the mean of its players. Team ratings come from pooled team facts (sum, then divide).
- Publish an individual leaderboard, rate anyone who has not opted in, or compute anything in the web process or the
  browser.

**Player cards in live mode.** They are off. A live league is a team league: players are generated avatars with no
link to any person, every player-card request is answered as blocked with `PLAYER_CARDS_DISABLED`, team cards work,
and no person data is read. Cards for real people exist only in fixture mode, for synthetic people, or in a personal
live league after the owner adopts a personal-card policy (open decision OD-19). While OD-19 is open, such a league
cannot even be created. The live team league itself also awaits the owner's confirmation (OD-20): until then the live
weekly step reports `not_due` with `GRIDIRON_LIVE_NOT_CONFIRMED` and the API answers blocked with the same reason.

Reading note. `02` §3 (line 79) and A91 (line 203) summarize Gridiron's inputs as canonical evaluations, verified
events and accepted plans. `12` §5 (lines 201–218) is the exact list and is narrower: the views above, with verified
events and a few other tables "allowed but unused" by the current rating model, each needing a new view, a new measure
and a policy revision. The answer follows `12` §5.

Citations:

- docs/reference/12_GRIDIRON.md preamble (lines 3–7)
- docs/reference/12_GRIDIRON.md §1 (lines 14–36)
- docs/reference/12_GRIDIRON.md §2.2 (lines 65–75)
- docs/reference/12_GRIDIRON.md §2.3 (lines 77–85)
- docs/reference/12_GRIDIRON.md §3.1 (lines 89–101)
- docs/reference/12_GRIDIRON.md §3.4 (lines 139–162)
- docs/reference/12_GRIDIRON.md §5 (lines 199–218)
- docs/reference/12_GRIDIRON.md §11.1 (lines 562–572)
- docs/reference/12_GRIDIRON.md §12, view readers and roles (lines 623–643)
- docs/reference/12_GRIDIRON.md §13 (lines 651–658)
- docs/reference/12_GRIDIRON.md §18 (lines 919–926)
- docs/reference/13_ACCEPTANCE_CATALOG.md Part 1, C61–C63 (lines 72–74)
- docs/reference/13_ACCEPTANCE_CATALOG.md Part 2, A91–A93 (lines 203–205)
- docs/reference/04_DECISIONS_AND_LESSONS.md §3, OD-19 and OD-20 (lines 267–268)
- docs/reference/04_DECISIONS_AND_LESSONS.md §5, R-11 (lines 332–332)
- docs/reference/04_DECISIONS_AND_LESSONS.md §6, L-56 (lines 443–447)
- docs/reference/03_POLICY_REGISTRY.md §4a, `gridiron.enabled` and player-card keys (lines 317–319)
- docs/reference/03_POLICY_REGISTRY.md §4a, `gridiron.individual_leaderboard.enabled` (lines 322–322)
- docs/reference/03_POLICY_REGISTRY.md §4a, `gridiron.forbidden_terms` (lines 329–329)
- docs/reference/02_ARCHITECTURE.md §3, Gridiron row (lines 79–79)
- docs/reference/02_ARCHITECTURE.md §3, import rules (lines 89–94)
- docs/reference/02_ARCHITECTURE.md §9, personal data (lines 273–274)
- docs/reference/10_PIPELINE_AND_OPERATIONS.md §2.2, step E3 (lines 63–63)
- docs/reference/11_UI_AND_API.md §3.3, Gridiron cards (lines 152–152)
- docs/reference/11_UI_AND_API.md §7.7, Gridiron API (lines 379–381)
- docs/reference/01_GLOSSARY.md §"FOCUS concepts", Gridiron (lines 54–54)

## Q11. Name three defects of the first build that this series prevents, and the mechanism that prevents each.

| # | Defect of the first build | Mechanism that prevents it here |
| ---: | --- | --- |
| 1 | **SQL that was never executed, kept by hand in three places.** Ten migration files, a schema ledger and an allowlist were written by hand and never run on a server. Migration 001 used the reserved word `RowCount` unquoted and would have failed on its first install. The allowlist named tables no migration created and missed 29 that existed, sixteen runtime collections had no table, and two triggers shared one error number. | SQL Server is the system of record from stage 04, and CI runs every migration, procedure and repository test on a disposable SQL Server 2022 (`tools/verify_sql_server.sh`) before schema work counts as done. One YAML schema authority (`schema/*.yaml`) generates the DDL, the data dictionary, the lifecycle triggers, the role grants and the object allowlist, so they cannot drift apart. A reserved-word lint and unique error-number ranges catch the two specific slips, and every runtime collection has a table. |
| 2 | **A comparator that let backlog outrank money, and runs that never compared a dollar.** The comparator ranked the deferred-phase count above dollars and compared costs between candidates whose unknown-cost aircraft differed. Separately, a run could publish a plan without ever comparing a dollar, and nothing failed to show it. | The order is defined once (`05` §5) and read from policy `objective.order`, which must contain exactly the six levels: dollars at order 3, deferred phases at order 6, with the strict-subset rule and the kept-commitment guard inside `better()`. Vectors T9–T11 (case A75) pin it. Every run must report the `objective` block with `cost_steering`, so a plan chosen without dollars says so, and monitoring pages on `none`. The validator recomputes finishes and costs independently (E_ECONOMICS). |
| 3 | **Web requests that loaded whole snapshots.** Every page loaded the whole snapshot and both accepted plan artifacts; the explanations endpoint and the twin loaded a full snapshot inside a web request (7 GB at 50 aircraft, with a 12.1 GB peak measured on a full load); the blob "display parts" reached 5.9 GB per shift. | The signer writes a normalized plan read model with a signed projection manifest at acceptance, and the web reads only read models, heads, receipts and views. This is enforced three ways: no repository method returns a payload, the web's SQL login is denied the payload columns, and an instrumented test runs every GET with the decoders patched to raise. Commands only enqueue worker runs (202), and twin cells are precomputed. |

Other defects handled the same way include the old adherence term that punished helpful work (replaced by the D-27
formula), the per-day goal freeze that charged plan-following teams twice (replaced by the per-shift plan of record),
and a 30-second search budget that the first pass consumed (replaced by a policy budget split whose first-pass and
search times appear in every receipt).

Citations:

- docs/reference/04_DECISIONS_AND_LESSONS.md §2, D-30 (lines 217–220)
- docs/reference/04_DECISIONS_AND_LESSONS.md §5, R-02 (lines 323–323)
- docs/reference/04_DECISIONS_AND_LESSONS.md §5, R-05 to R-09 (lines 326–330)
- docs/reference/04_DECISIONS_AND_LESSONS.md §5, R-12 and R-13 (lines 333–334)
- docs/reference/04_DECISIONS_AND_LESSONS.md §6, L-01 and L-02 (lines 344–348)
- docs/reference/04_DECISIONS_AND_LESSONS.md §6, L-11 to L-13 (lines 366–370)
- docs/reference/04_DECISIONS_AND_LESSONS.md §6, L-25 (lines 390–392)
- docs/reference/04_DECISIONS_AND_LESSONS.md §6, L-43 and L-44 (lines 421–424)
- docs/reference/04_DECISIONS_AND_LESSONS.md §7.1, LG-01 (lines 461–461)
- docs/reference/04_DECISIONS_AND_LESSONS.md §7.2, B1 (lines 486–487)
- docs/reference/04_DECISIONS_AND_LESSONS.md §7.2, D2 to D4 (lines 499–500)
- docs/sql/00_SCHEMA_GUIDE.md §1 (lines 11–17)
- CLAUDE.md, schema and verification rules (lines 7–11)
- docs/reference/05_ECONOMIC_OBJECTIVE.md §5 (lines 65–97)
- docs/reference/05_ECONOMIC_OBJECTIVE.md §9 (lines 185–203)
- docs/reference/05_ECONOMIC_OBJECTIVE.md §11, lesson 1 (lines 246–247)
- docs/reference/05_ECONOMIC_OBJECTIVE.md §13, E_ECONOMICS (lines 284–284)
- docs/reference/06_SCHEDULING_CONSTRAINTS.md preamble, "Comparator order" (lines 7–12)
- docs/reference/10_PIPELINE_AND_OPERATIONS.md §10, cost steering alert (lines 308–308)
- docs/reference/02_ARCHITECTURE.md §2, "Why this split" (lines 46–48)
- docs/reference/02_ARCHITECTURE.md §7 (lines 231–235)
- docs/reference/02_ARCHITECTURE.md §8 (lines 237–252)
- docs/reference/11_UI_AND_API.md §2.4 (lines 86–98)
- docs/reference/11_UI_AND_API.md §16, first-build rows 1 to 3 (lines 687–689)
- prompts/00_READ_FIRST.md §10 (lines 212–217)

## Q12. What must every pipeline run report, and how do you know the cost objective actually steered the plan?

**What every run must report.** Every pipeline status and every schedule receipt carries an `objective` block for each
plan, executable and forecast:

- `cost_steering` (`full`, `partial` or `none`) and a one-sentence `message` saying the same;
- `aircraft` and `cost_known` (aircraft with a known or conditional cost);
- `rate_known` and the line list `aircraft_without_rate`;
- `due_date_known` and the line list `aircraft_without_due_date`;
- `past_due_when_planned`;
- `finish_known`, `finish_conditional`, `finish_unknown` and the line list `aircraft_without_finish`;
- `cost_unknown_by_reason`, the first cause per unknown-cost aircraft, counted;
- `unplanned_open_jobs` and `unplanned_open_jobs_by_reason`, largest first.

Beside it the run reports `readiness_gaps` (admitted data gaps by code, largest first, including the two calendar
codes), `criticality` (per plan; the forecast's is the one to read) and `window` (minutes from the data cut to the
executable plan's finalize, against the owner's 20). The full status report adds the run's identity and state, the
`steps[]`, a `search` block per purpose and the `outbox[]`. It is persisted with the run and summarized on the
operator dashboard.

**How to know the cost objective steered the plan.**

1. Read `cost_steering` on the FORECAST. The executable plan legitimately has many unknown finishes, so it is the
   wrong place to look. `full` means every aircraft has a cost, so dollars were compared for the whole fleet.
   `partial` means only some aircraft were compared, and the lists say which aircraft lack a rate, a due or a finish
   and why. `none` means no aircraft has a cost: every candidate ties at orders 2 and 3, the plan was chosen on
   travel, waiting and overtime, and the rates only ordered the search. Such a run has not optimized cost, and its
   report must say so in one sentence.
2. Check the counts behind the label: `cost_known` equal to `aircraft`, empty `aircraft_without_…` lists, nothing in
   `cost_unknown_by_reason`, no unplanned open jobs.
3. Check that the improvement search had time to work, in the `search` block: first-pass time, search time, the
   search's share of the budget, moves tried and accepted, the stop reason and the flag `FIRST_PASS_OVER_BUDGET`. In
   the first build the first pass used up the whole budget.
4. Rely on independent proof rather than the scheduler's own word. The validator recomputes each finish and cost from
   the snapshot and the final plan (E_ECONOMICS), and a mismatch is a violation. The test vectors require that economic
   redispatch lowers the exact fleet cost against a neutral seed (T16, case A44) and that missing all, half or none of
   the rates yields `none`, `partial` or `full` with exact counts (case A76).

A plan can be valid and published while `cost_steering` is `none`, because nothing fails in that case; that is why the
status is mandatory, why monitoring warns on `partial` and pages on `none`, and why the report is required with every
run until the forecast shows `full`. Priority weights and cost of delay only order the search; the exact comparison
decides what is kept, so weights alone never show an improvement.

Citations:

- docs/reference/05_ECONOMIC_OBJECTIVE.md §2, steering sentence (lines 25–27)
- docs/reference/05_ECONOMIC_OBJECTIVE.md §6, lesson on search time (lines 149–153)
- docs/reference/05_ECONOMIC_OBJECTIVE.md §7 (lines 155–160)
- docs/reference/05_ECONOMIC_OBJECTIVE.md §9 (lines 183–221)
- docs/reference/05_ECONOMIC_OBJECTIVE.md §10, vectors T12 to T16 (lines 238–242)
- docs/reference/05_ECONOMIC_OBJECTIVE.md §11 (lines 246–259)
- docs/reference/05_ECONOMIC_OBJECTIVE.md §13, E_ECONOMICS (lines 284–284)
- docs/reference/10_PIPELINE_AND_OPERATIONS.md §1, D-30 row (lines 15–15)
- docs/reference/10_PIPELINE_AND_OPERATIONS.md §4 (lines 124–140)
- docs/reference/10_PIPELINE_AND_OPERATIONS.md §10, cost steering and unpriced aircraft (lines 308–309)
- docs/reference/04_DECISIONS_AND_LESSONS.md §2, D-30 (lines 217–220)
- docs/reference/04_DECISIONS_AND_LESSONS.md §4, DEC-29 (lines 305–305)
- docs/reference/04_DECISIONS_AND_LESSONS.md §4, DEC-34 (lines 310–310)
- docs/reference/04_DECISIONS_AND_LESSONS.md §5, R-12 (lines 333–333)
- docs/reference/04_DECISIONS_AND_LESSONS.md §6, L-10 to L-13 (lines 364–370)
- docs/reference/13_ACCEPTANCE_CATALOG.md Part 1, C44 (lines 55–55)
- docs/reference/13_ACCEPTANCE_CATALOG.md Part 2, A44 (lines 144–144)
- docs/reference/13_ACCEPTANCE_CATALOG.md Part 2, A76 (lines 185–185)
- docs/reference/11_UI_AND_API.md §7.1, `/pipeline-runs` (lines 308–308)
- docs/reference/11_UI_AND_API.md §7.2, `/objective` (lines 317–317)
- docs/reference/01_GLOSSARY.md §"FOCUS concepts", Cost steering (lines 43–43)
- docs/reference/01_GLOSSARY.md §"FOCUS concepts", Objective status (lines 57–57)

## Derived values

Gate values Q3: due instant 2026-03-11T04:00Z (2026-03-11 00:00 America/New_York, daylight time, UTC−4); one minute late costs 5,828,243/1,440 cents (exactly; about 4,047.39 cents, about $40.47).

Gate values Q4: 87.1 (from 784/9 points), then 86.0 (from 774/9 = 86 points) with the out-of-sequence charge.

Gate values Q7: 8, 1, 0 (caps for pools of 10, 2 and 1 admitted people).
