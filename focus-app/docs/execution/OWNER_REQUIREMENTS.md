# Owner requirements — in the owner's own words, with dates

This register holds what the owner said, as the owner said it. Nothing here is paraphrased into a rule; rules live in the
reference pages and in `DECISIONS.md`. Three sources, in the order they were said:

1. **Part 1** — the table of `prompts/00_READ_FIRST.md` §5.3, copied byte for byte (the stage-00 gate checks this).
2. **Part 2** — the owner decisions as the specification's decision register records them
   (`docs/reference/04_DECISIONS_AND_LESSONS.md` §0.2, §2 and §3), copied byte for byte with their line numbers at
   specification commit `d6ba4aaa75095ef674f8a3d517666ab5cae02c31`.
3. **Part 3** — the brief the owner wrote on **2026-12-04** at the start of this build, verbatim in
   [`OWNER_BRIEF_2026-12-04.md`](OWNER_BRIEF_2026-12-04.md) and indexed sentence by sentence below. Where the brief differs
   from an earlier recorded decision, both are kept: see [`BRIEF_RECONCILIATION.md`](BRIEF_RECONCILIATION.md) for each
   difference, the default in force and what the owner is asked. Nothing in the brief is silently applied and nothing is
   silently dropped.

## Part 1 — `prompts/00_READ_FIRST.md` §5.3 (verbatim)

| Date | Ref | Words |
| --- | --- | --- |
| 2026-10-31 | OD-01 | TOTAL_MECHANICS is the number of mechanics that must be on the job at once to work it. |
| 2026-11-01 | D-22, D-23 | The pipeline publishes the executable plan first; dashboards read small precomputed data, never the whole plan. |
| 2026-11-02 | OD-06 | The delivery due date is the planned unload at control station 744 plus a 2-day grace, as a whole local day. |
| 2026-11-02 | D-26 | Each shift is scored against its own plan, the one accepted before the shift starts (the rebuild reads "accepted" as *finalized*: published with the head moved). "Adherence is job identity, not timing." |
| 2026-11-02 | D-25 | Performance for any team, superintendent or the business unit over any period; keep the jobs behind each score; per-unit evidence 90 days. |
| 2026-11-10 | D-27 | "The teams should get credit because they burned energy getting the work done, but it shouldn't be as rewarded as working the right jobs. If they aren't rewarded they would rather sit stagnant than work ahead, and that isn't acceptable." Extra work earns 80%. |
| 2026-11-10 | D-28 | "The scheduling is for production prior to each shift to set the plan. The data gathering and scheduling and dashboard should be ready to go within 20 minutes." |
| 2026-11-10 | D-29 | "Criticality should be a function of how critical that job is toward the objective function of global minimization of penalty costs." |
| 2026-11-11 | D-31 | "Column should be 'daily_airline_economic_proxy_usd' for daily lateness penalty cost." "Assume deliveries are 744 unload + 2 days." "No cap on penalty costs." "Lateness begins at 744 unload plus 2 days." |
| 2026-11-11 | D-32 | "a dynamic 50 aircraft only depending on what tasks are open … a schedule derived a year from now will be different from the 50 aircraft of a schedule made today." |
| (this rebuild) | — | Production-grade, world-class application for aircraft manufacturing systems; Gridiron incorporated; SQL Server tables and columns fully documented, including certs-to-jobs, certs-to-people and eligible people per job. |

## Part 2 — the decision register's record of the owner's decisions (verbatim)

### 2.1 The owner's standing instruction — `04_DECISIONS_AND_LESSONS.md` §0.2, lines 26–31

> "Proceed with the recommendation now where no data is needed. Make the data-dependent decisions once real data is wired,
> using the rules below. The few decisions marked **OWNER** need the owner's sign-off even so: prepare the evidence, build
> the change behind a switch, and ask." Authority levels: **ENGINEERING** = decide and implement now; **DATA** = decide from
> the stated rule once real data is wired, default until then; **OWNER** = prepare evidence and a recommendation, implement
> behind a switch that is off, the owner signs. When a data rule is ambiguous, take the safer option — the one that
> withholds work from EXECUTABLE plans or scores UNKNOWN rather than guessing.

### 2.2 Owner decisions D-22 … D-32 — `04_DECISIONS_AND_LESSONS.md` §2, lines 171–216 and 221–227

- **D-22 Shift-cycle speed (owner, 2026-11-01).** Publish the executable plan first; the forecast follows on the same
  admitted snapshot so dispatch never waits; pipelines repair the accepted plan between daily full solves (`planning.*`,
  default `auto`): a repair keeps each accepted placement whose slot and crew still hold, re-places the rest over the whole
  horizon and redispatches by cost of delay; FINAL validation gates it; a failed or impossible repair falls back to the full
  solve; each scheduled full solve records how far the repair would have landed. *Kept.*
- **D-23 Display package (owner, 2026-11-01).** The web reads small, partitioned display data that the pipeline publishes
  and never loads a snapshot or decodes a plan artifact; the signer writes each plan's display data and signs its manifest
  (`FOCUS_DISPLAY_V1`) before the plan head moves. *Kept in intent; implemented as the SQL plan read model with a signed
  projection manifest (R-05).*
- **D-24 Display retention (owner, 2026-11-02).** Display data is deleted once nothing reads it — it is a cache rebuilt from
  records kept forever and must hash to its (signed) manifest; manifests, receipts and candidate digests are never deleted;
  kept whole: current packages, any package that can still become current, and every package of a head that moved less
  than the grace period ago (60 minutes); kept forever: each accepted plan's summary and goals. Without it every shift
  added up to 5.9 GB at 50 aircraft. *Kept for read-model rows (lifecycle `mutable_projection`).*
- **D-25 Performance over any period, and the jobs behind each score (owner, 2026-11-02).** One light row per team-shift
  with the canonical components (seven since D-27, with Uc) and the superintendent as of the shift (fixed at first write;
  `UNASSIGNED` when none); any group (team, superintendent, business unit) over any period (shift, day, ISO week, rolling
  30 days, month, quarter, year, custom ≤ 400 days) by summing components and applying the formula once; strict official
  result with a labeled partial; team spread with target 80; the jobs behind each score kept for good (~107 per team-shift
  at 50 aircraft, < 0.2 GB/year); per-unit evidence (~58 KB per team-shift) deleted after the owner's 90 days only once the
  job record carries the current evaluation (views say `DETAILS_EXPIRED`). *Kept.*
- **D-26 Each shift is scored against its own plan (owner, 2026-11-02).** A team-shift's goal of record is the last
  EXECUTABLE plan covering the day accepted at or before the shift starts; if none, the first accepted plan covering the
  day stands in (the rebuild reads "accepted" as *finalized* — head moved, recorded in `focus.PlanHeadHistory` — because
  an accepted plan whose read model never finalized was never visible to the floor); later plans are proposals; adherence is job identity, not timing; no early credit;
  `DONE_BEFORE_SHIFT` for whole-phase completions verified before the shift start (in B0, counts in E, never earned twice);
  amendments only during the shift; late events captured after the fact (scores computed once the window and overtime
  close, revised when data arrives late). Measured: plan-following work counted off-plan 2,335 → 0 spm; predecessor-
  blocked misses 16,800 → 635 spm; mean team-shift score 98.6 → 99.8. *Kept.*
- **D-27 Extra work earns credit, below the same planned work (owner, 2026-11-10).** A = min(1, (Cp + Uc)/D),
  H = min(1, Cp/D), base = 100(0.80·A + 0.20·H), the OOS charge and clamp unchanged; Uc = every verified off-plan
  completion except work started out of sequence by choice (an unclassified violation makes the credit unknown); a missed
  planned unit costs points on its own; `NO_REASON_ON_RECORD` is information only; one shift's score stops at 100, extra
  minutes count in pooled periods; weights 0.80/0.20 labeled `owner_decision`. Supersedes the manual's `H = Cp/(Cp+U)`
  and 70/30 split (examples become B200/Cp100 → 50; B200/Cp100/U100 → 90; pooled D400/Cp200 + D100/Cp100 → 60).
  The owner accepted the swap risk (DEC-20 watches it). *Kept.*
- **D-28 The pre-shift run takes 20 minutes at most (owner, 2026-11-10).** "The data gathering and scheduling and
  dashboard should be ready to go within 20 minutes." Measured from the data cut (the source run's cutoff) to the end of
  executable acceptance, which also writes the dashboard data; staging at the cut counts, a preload before the cut does
  not; the forecast is outside the window; the report gives minutes, within-budget, seconds per step and `late`; test
  suites run on merge requests and the default branch, and live runs use only code from a protected ref
  (`FOCUS_LIVE_VERIFY=full` restores suites in every run). *Kept.*
- **D-29 A job's criticality comes from the cost objective (owner, 2026-11-10).** Criticality = the modeled cost of one
  more day late for the job's aircraft in the accepted forecast, as a share of the fleet's highest (0–1); states LATE,
  ON_TIME, PAST_DUE, FINISH_UNKNOWN, NO_RATE_OR_DUE_DATE, NO_OPEN_WORK; reported only — no plan, goal or score reads it
  (DEC-31). *Kept; `docs/reference/05_ECONOMIC_OBJECTIVE.md` §8.*
- **D-31 The daily late-delivery rate is the airline economic proxy (owner, 2026-11-11).** Column
  `daily_airline_economic_proxy_usd` of the owner's rate table ($39,010.36–$84,372.07/day; 94 rows, 63 airlines); lateness
  begins at CS744 planned unload + 2 days (end of that local day); no other grace; no cap (`economics.cap_policy =
  EXPLICIT_ONLY`); rates are ASSUMED planning values, never contract liability; pairs the table lacks stay unpriced and
  listed (DEC-35). *Kept; `05_ECONOMIC_OBJECTIVE.md`.*
- **D-32 The fleet is whichever aircraft have open tasks (owner, 2026-11-11).** No list of aircraft, customers or count is
  fixed; 50 is a planning size; nothing is tuned to one fleet. *Kept.*

### 2.3 Decided semantic gaps — `04_DECISIONS_AND_LESSONS.md` §3, lines 249 and 254

| OD | Topic | Status | Live effect until decided | Recommended answer (how to decide) |
| --- | --- | --- | --- | --- |
| OD-01 | `TOTAL_MECHANICS` meaning | **Decided 2026-10-31**: simultaneous crew (`duration.total_mechanics_semantics = SIMULTANEOUS`) | none (any other policy value blocks every job: `FLOW_SEMANTICS_<value>`) | — |
| OD-06 | Commercial due date | **Decided 2026-11-02**: CS744 planned unload + 2-day grace, whole local day | none; an aircraft without the date still has unknown cost | — |

### 2.4 What the register says is already decided — `04_DECISIONS_AND_LESSONS.md` §8, lines 533–535

> Already decided — do not ask again: extra-work rate 0.80 (D-27); adherence = planned jobs worked, no timing test; each
> shift against its own plan (D-26); 20-minute window (D-28); criticality definition (D-29); rate column, lateness start,
> no cap (D-31); dynamic fleet (D-32); OD-01; OD-06; airline names kept.

## Part 3 — the owner's brief and rulings given in the build session

### 3.1 The brief of 2026-12-04

Recorded verbatim in [`OWNER_BRIEF_2026-12-04.md`](OWNER_BRIEF_2026-12-04.md) (the owner sent it twice, identically).
**Addendum 1** — sent later the same day, on a table of economics per line number, customer and minor model and on the
seat-and-price proxy for late penalties — is recorded verbatim at the end of the same file. How each statement relates
to the specification: [`BRIEF_RECONCILIATION.md`](BRIEF_RECONCILIATION.md) and
[`BRIEF_ADDENDUM_2026-12-04_ECONOMICS.md`](BRIEF_ADDENDUM_2026-12-04_ECONOMICS.md). The rule for differences between
the brief and decisions the owner recorded earlier is decision A-02: a recorded decision stays in force until the
owner changes it explicitly; nothing in the brief is silently dropped.

### 3.2 Rulings and instructions (the owner's words)

| Date | Asked | The owner's answer | Recorded as |
| --- | --- | --- | --- |
| 2026-12-04 | Which of the two definitions of a policy revision's id is built (conflict SC-01)? | "Schema + registry page" | A-04 |
| 2026-12-04 | Where should the application be built? | "focus-app/ folder here" | A-01, A-05 |
| 2026-12-04 | "The specification disagrees with itself much more often than expected … How should I proceed?" | "Pause, full report first" — the option read: "Stop building now. I sweep all 32 stage prompts against the reference pages, schema and SQL, and give you one complete, verified list of every difference with a recommended reading, so the specification can be corrected before any application code is written. Roughly a day of checking before stage 01 starts." | A-07 |
| 2026-12-04 | (standing instruction) | "If GitHub is not connecting then let me know ASAP" | — |
| 2026-12-11 | (after the checking run was cut off by the session's weekly usage limit) | "Proceed" | A-08 |
| 2026-12-12 | (review objective) | "continue review. Goal is for a world class optimizer capable of data pull and scheduling algorithm all constraints within 15 minutes." | A-09 |
| 2026-12-12 | (scope of performance review) | "Examine all that can be optimized but know that the schedule program must account for all the current constraints and probably more as this evolves.  The scheduler must be fast but I do not believe that’s the bottle neck" | A-10 |
| 2026-12-12 | (grading and intraday evidence) | "Part of the application will be to compare performance over a time frame - a shift a day a week a quarter a user defined range. We need to know what was done what should’ve been done why work wasn’t done etc. perhaps a way to do that is throughout the day, changes to what was done and what new jobs or constraints got added are searched for rather than waiting until end of shift for a data pull of all changes. Scheduler will only run at the top of each shift every day.   Is this performance grading requirement already understood" | A-11 |
| 2026-12-12 | When should the plan be ready? | "Ready at shift start, with one pre-shift run" | A-11 |
| 2026-12-12 | (pipeline environment) | "The data pipelines will need to run in GitLab I believe I haven’t found a way to use ODBC GitLab to push data to sql servers" | A-12 |
| 2026-12-12 | (workplace transfer preference) | "At work I haven’t found the way to do it so I want to stick to JSON and Python packages or or other like Teradatasql or mymssql" | A-12 |
| 2026-12-12 | (end-to-end readiness) | "where do we stand in terms of this aircraft scheduling software and ability to completely pull data, schedule, display results to use, within 15 minutes or so. 50 aircraft global constraint aware scheduling." | A-13 |
| 2026-12-12 | (implementation status) | "Has the codebase itself been developed to operate with any changes" | A-13 |
| 2026-12-12 | (proceeding after the review) | "Incorporate  as you best see fit." | A-13 |
| 2026-12-12 | (scheduler implementation) | "RUST is perfectly acceptable as well. Is that being used for the scheduler" | A-16 |
| 2026-12-12 | (synthetic development) | "How can we continue developing in this environment to establish as much as we can with synthetic data before converting to our production environment with real data" | A-20 |
| 2026-12-12 | (purpose of the application) | "What do you mean scheduling engineer not yet implemented? That’s the entire purpose of this application." | A-21 |
| 2026-12-12 | (scheduling priority and delivery plan) | "Yes proceed with your most critical and intelligent method of creating this application to run queries, retrieve data, perform calculations, performance quantifying, assigning mechanics to work, global constraint aware scheduling across a global system accounting for resource contingencies for 50 aircraft with economic penalty costs per aircraft minor model and customer for each day delivered beyond last control station.  What is your step by step plan." | A-21 |
| 2026-12-12 | When should late-delivery cost start? | "Keep CS744 unload date plus two days, prorated by minute" | A-21 |
| 2026-12-13 | (new goal) | "proceed as you see fit until a 50 aircraft global constraint aware schedule capability is achieved satisfying our requirements for processing times and constraints etc" | A-23 |
| 2026-12-13 | (memory and compression question) | "Proceed as you see fit but I have a question, Is row compression or anything like that possible where instead of defining something like a string is 50 characters, it’s dynamic to the exact length (up to a limit, and cuts off beyond that), then memory requirements should be reduced i think" | A-29 |
| 2026-12-13 | (pre-shift roster and attendance) | "Our application will have real rosters and have an assumption on utilization and labor loss we do not need to know exactly who is in for the day as we won’t know that early enough." | A-30 |
| 2026-12-13 | (D-36, missing operator rates) | "Need a way to price unpriced airline customers and their minor models 8,9,10. Should t have any unpriced. Worst case use the average of all minor model 9 for an airline customer minor model 9 pricing. Similar for 8, 10" | A-46 |
| 2026-12-13 | (D-37, aircraft task scale and build positions) | "Proceed as you best see fit but keep in mind that each aircraft has around 4000-4500 baseline tasks and 2500-3000 rework tasks per aircraft. Baseline tasks are tasks that are usually across all aircraft or at least common minor model to minor model. Reword tasks are tasks that were written due to a need to rework something so they usually only exist on their specific aircraft line numbers.  These 7500 tasks or so are distributed across the 4 positions (position 0 700, position 1 , position 2, position 3).   Current schedule has 4 work days per position. Things to consider." | A-48 |
| 2026-12-13 | (D-38, aircraft-local baseline precedence) | "Is it understood that task dependency networks are independent aircraft to aircraft? That is, job A is a predecessor to job B on the same aircraft line number. Job a on line number 1 is not a predecessor to job B on line number 2. Job A should be done before job B can start when they are coexisting on the same line. In real production the baseline jobs can have anywhere between 2-5 predecessors and 2-5 successors. The network is extremely commingled.  Is this already all assumed." | A-49 |
| 2026-12-13 | (separate repository) | "Has this new codebase been pushed anywhere? Is it worthy of its own separate repository?" | A-51 |
| 2026-12-13 | (designated project repository) | "I want everything relevant to this codebase you’ve been working on pushed here: <br><br>https://github.com/JaredVogler2/FOCUS_Ad_Astra6.3.git<br><br>Assumptions, constraints, timing tests, README, goals, everything required that we’ve worked on so far stored here. We are not don’t building it out yet however." | A-51 |
| 2026-12-13 | (role dashboards and blocker routing) | "When appropriate, I want you to develop a clean UI UX Dashboard for this application, especially quantifying performance for team/position/building over whatever date range and quickly return the results without memory issues. Must cover a variety of things across multiple roles in the system: production manufacturing mechanic, lead, first line manager (owns 1 team typically), senior manager (2nd level, they are over multiple teams), superintendent over all teams within multiple positions, director over the building. Supply chain when parts are late and they impact schedule, predecessors, etc they need to know wha parts are most critical and for what reasons and impact to flow and global cost, liaison engineering write up defects for rework - they have a queue and need to release most important critical tags holding up most critical work first. Quality assurance has a projected schedule each shift but its contingent upon mechanics getting it on time, QA they need a call board where work is organized and criticality is presented to help prioritize. Industrial engineering needs feedback when tasks are not done and valued excuses exist one of which should be that a predecessor task was not done the mechanic would be required to say what the predecessor task was and that would relay to an IE queue. Missing tooling would relay to LSCC dashboard, missing parts or kits and late parts relay to LSCC and Supply chain, etc. you imagine what the role would be like to run a manufacturing company and all the roles involved and ensure those roles which make sense can benefit from our smart global constraint scheduling prioritization system, as well as a digital twin or gamification aspect like gridiron or similar." | A-54 |
| 2026-12-13 | (development checkpoints) | "Push all to GitHub when you get a good opportunity to do so" | A-62 |
| 2026-12-13 | (minor-model dependency staging) | "The way the dependencies are currently stored in the database are job pairs per minor model for example: MINOR MODEL: 9, PREDECESSOR: JOB A, SUCCESSOR: JOB B, RELATIONSHIP TYPE: FINISH-START (meaning job A finishes then job B can start).<br><br>The original program was using a staged sql server table to hold these data from Teradata. This was done I believe once a week or once per night or can’t remember the cadence to pull the latest constraint information per minor model then the DAG, assuming no cycles, was created via networkx with Python. There may be more efficient methods of doing this and retaining the data for quick pulling of data." | A-79 |
| 2026-12-13 | (dependency convention) | "FINISH <= START is the appropriate convention." | A-79 |
| 2026-12-13 | (D-39, progressive job release) | "The jobs for each aircraft are entering the system not all at once they enter with the aircraft schedule per control station loading schedule. These are the earliest jobs can be scheduled. So we do not need to consider all 375000 jobs immediately together is this understood" | A-80 |
| 2026-12-13 | Before a control station loads, which job records can the source actually provide? | "Only released jobs appear they appear roughly 1 month before control station load." | A-80 |
| 2026-12-13 | (technical README) | "Once everything is finished update README and Create a technical README section about optimization performed throughout the application and resulting performance." | A-81 |
| 2026-12-13 | (hosted preview) | "I cannot access chatGPT files here determine if Dashboard can be hosted on my connected vercel so I can click through interactive Dashboard and refine. Host on Vercel." | A-82 |
| 2026-12-13 | (eTRAC and delivery) | "Every job needs to be scheduled following etrac part delivery dates fir part shortage constraints, predecessors assumed to alleviate per schedule, lateness allowed just ensure all jobs get scheduled." | A-83 |
| 2026-12-13 | (rolling horizon) | "Is the full 50 aircraft and horizon planned for, we could do 2-3 weeks at a time rolling if that’s more conducive to faster processing time etc. explore deeply." | A-84 |
| 2026-12-13 | (runtime) | "Be creative and explore ideas to drastically reduce into a 15-20 minute window." | A-84 |
| 2026-12-13 | (uncertainty and repair timing) | "Most rework starts accumulating in 722 and beyond. Not sure if that information is useful since really the further out you go the less deterministic is it due to the mechanic performance, late part and damage uncertainty etc" | A-85 |
| 2026-12-13 | Where does CS722 fall in your four-position flow? The simulator currently has CS700 at position 0 and placeholder codes for the others. I can test several mappings until that’s confirmed. | "Position 2" | A-85 |
| 2026-12-14 | (question about points, no policy adoption) | "What was your feedback on having a point system to handle the multi variable metrics such as throughput, adherence, burning calories on work but that work not on plan, criticality to resources and flow or economic lateness penalty avoidance globally etc" | A-86 |
| 2026-12-14 | (basis for a grade) | "So what is the grading performance methodology decision - what is it based on?" | A-87 |
| 2026-12-14 | (incentive to skip a gate) | "Is an issue with this method that you could work many non critical small jobs instead of important jobs needed today shift to minimize economic penalties" | A-87 |
| 2026-12-14 | (slack and job value) | "Can the formula for performance include slack or something similar somehow would that make sense to do" | A-87 |
| 2026-12-14 | (test a single fleet-aligned score) | "Be creative and perform testing to develop a singular scoring method to properly grade performance and potentially assign points to jobs without contradicting the scheduler objective of minimizing economic penalties globally across all WIP considering resource contention across aircraft." | A-87 |
| 2026-12-14 | (scoring scale and cadence) | "We have 5000+ jobs on a single aircraft is the single point system actually possible giving how many combinations of completions exist and our run time requirements - does it need to re run for every schedule produced at the top of each shift" | A-88 |
| 2026-12-14 | (management grade and feasible fleet planning, continued goal) | "Ideally we would have performance grading reported as a single value so management is t stuck comparing different variables and wondering what’s most critical. Note the scheduler doesn’t need to produce the optimal solution just a feasible one." | A-89 |
| 2026-12-14 | (schedule-dependent grading) | "Is this dynamic grading so it’s not a single system algorithm to use repeatedly? It’s dependent on the schedule?" | A-90 |
| 2026-12-14 | (throughput and adherence weights) | "What is the grading formula? Is it still 80/20 throughout to adherence" | A-91 |
| 2026-12-14 | (compare grading weights) | "Have you compared 60/40, 65/35, 70/30, 75/25 to see what makes most sense" | A-92 |
| 2026-12-14 | (current planning reliability) | "Currently mechanics on work about 33% of what they say they will and work other stuff instead due to poor planning. Does this insight help with any decisions. Making I believe 60/40 would actually make most sense by grading harsher and help us improve the system" |
| 2026-12-14 | (count definition) | "Share of promised jobs worked on, by count" |
| 2026-12-14 | (active policy) | "Make 60/40 the active demonstration score" |
| 2026-12-14 | (relief) | "Valid excuses however should not hurt their score. Is this already understood is there an exercise engine." |
| 2026-12-14 | (recognition) | "Do all valid excuses get auto recognized or do they need manual review" |
| 2026-12-14 | (automatic handling and engineering) | "I do not want manual review but long flows standards be actuals should relay to IE as well as wrong or missing job dependency predecessor information" |
| 2026-12-14 | (material, damage and precedence) | "Late parts should already be accounted for in the form of ETRACs which would already hold up a job or the jobs predecessor in the scheduled engineering so that shouldn’t really be an excuse unless the ETRACs is tied to the wrong job.   But searching for parts and lost parts and damage caused by mechanic are reasons a job could’ve not been worked none of which excusable and need to relate searching for parts to fulfillment supply chain damage to quality, Me, IE, precedence job dependency also needs send to ME" |
| 2026-12-14 | (operation) | "What is “two shift” when we just a threee shift operation I don’t understand." |
| 2026-12-14 | (progress) | "What are you working now what’s your to do list" |
| 2026-12-14 | (incremental loading) | "For faster data loads is is possible me that we do a one time snapshot pulling all data from nothing for a large pull them from that point forward we only pull differences would that pull the right data and do so faster? Add and remove as necessary from that initial data set or flag in a column as a time stamp when removed and another column as when it was added  rather than redoing large data pulls" |
| 2026-12-14 | (dashboard latency) | "What is our solution to enable faster dashboard rendering once all data is captured such as schedule being developed. Massive data sites load in seconds, we need that performance." |
| 2026-12-19 | (released workload) | "120-150k released jobs rework and baselines" |
| 2026-12-19 | (scheduler discovery) | "I want to give Astra the ability to search for new and improved scheduler algorithms as well. As long as constraints adhered to fully that’s acceptable. The solution must be repeatable and deterministic" |
| 2026-12-19 | (scheduler speed) | "The returned method must run faster as well." |
| 2026-12-19 | (integration sequence) | "Proceed with your code changes knowing that later we will utilize Kiro and MCPs to connect to our various databases." |
| 2026-12-20 | (pre-shift timing and comparative study) | "The 15-minute target applies to the normal pre-shift cycle, not the initial full snapshot. Initial build and exceptional recovery may take longer; measure them separately. At the next safe checkpoint, use synthetic data to compare full rebuild, incremental source refresh, and incremental refresh plus reuse of unchanged derived rows. Test both quiet and high-change shifts, including corrections, deletes, and aircraft entering or leaving scope. Keep the full refresh as a fallback. Count all work still required at cutoff through the first verified lead board; don’t stop the clock at the end of the query. Report the delivery forecast separately and preserve the same decisions and validation checks. Leave production settings unchanged." | A-100 |
