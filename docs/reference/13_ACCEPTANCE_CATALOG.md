# 13 — Requirements (C01–C70) and acceptance cases (A01–A100)

> **Normative.** Every prompt tags its rules with C-IDs and its tests with A-IDs from this page. C01–C39 and A01–A72
> come from the first build's manual and keep their numbers (A57–A60 are restated for owner decision D-27). C40–C70
> and A73–A100 capture what the first build and the owner taught us afterwards, and Gridiron. A stage is not done until
> its cases are observed and recorded in `evidence/<NN>/REPORT.md` with expected and observed values.

## Part 1 — Requirement register

| ID | Requirement | Stages | Cases |
| --- | --- | --- | --- |
| C01 | Task precedence and prerequisite closure | 11, 15, 18 | A25, A26 |
| C02 | Rework predecessor injection and affected-root closure | 11, 12, 18 | A27, A28 |
| C03 | Late-part child-to-root linkage | 11, 18 | A29 |
| C04 | Root succeeds the ETA/physical part-release milestone | 11, 19 | A29, A30 |
| C05 | Certification eligibility and individual multi-cert superset | 08, 13, 18 | A12, A13, A14 |
| C06 | Pure team/shift/day pools and no borrowing | 07, 08, 13, 18 | A10, A11, A34 |
| C07 | Mechanic home-team inference computed in SQL Server | 07, 04 | A08, A09 |
| C08 | Flow duration and NC/PU/CI P75 elapsed rework estimates | 09, 15, 18 | A15, A16, A17 |
| C09 | Persist P55/mean/P75/P90 with future toggling | 09, 04 | A17, A18 |
| C10 | 45 minutes TOTAL in-process inspection | 12, 18 | A31, A32 |
| C11 | Separate final 45-minute inspection before successors (FS ≥) | 12, 18 | A32, A33 |
| C12 | Distinct CS earliest / deadline / gate, same-run source lineage | 06, 10, 14, 18, 19 | A23, A24, A48 |
| C13 | Bounded authoritative FOCUS_CDAY_OP_PLAN per line | 10, 15, 18 | A19, A20 |
| C14 | FOCUS_FLOW_BUDGET.TOTAL_MECHANICS simultaneous full crew (OD-01) | 09, 12, 13, 18 | A15, A34 |
| C15 | Three shifts, regular budget plus at most 60 minutes authorized OT | 10, 13, 18 | A21, A35, A36 |
| C16 | Nonworking-day shift 3 allowed iff the next date is working on the same line | 10, 18 | A20, A21 |
| C17 | Exact floor(85·N/100) distinct activation cap | 13, 15, 18 | A37, A38 |
| C18 | Per-person complete duty load cap (work+travel+tool+wait+other) and OT | 13, 18 | A35, A36 |
| C19 | No new start after effective regular minutes − 30 (equality allowed) | 10, 13, 18 | A22 |
| C20 | Consecutive-aircraft transfer time for every crew member (A→B→A = two) | 13, 15, 18 | A39, A40 |
| C21 | Aircraft affinity and reduced walking | 13, 15 | A40, A41 |
| C22 | Fewer usable certs and rare-skill crew conservation | 08, 13, 15 | A41 |
| C23 | Feasible committed-first dispatch | 15, 16, 19 | A42, A43 |
| C24 | Enabled, 3-calendar-day, exact two-attempt task defense | 16, 18 | A42, A43 |
| C25 | FOCUS_ETRACS_ACTIVE current shortage blocking | 06, 11, 19 | A29, A30 |
| C26 | Parts ETA floor on every scan, mutation and status | 11, 15, 18, 19 | A30, A47 |
| C27 | EconomicsRegistry-weighted whole-WIP economic redispatch | 14, 15, 30 | A44, A45, A46 |
| C28 | Two-day delivery hysteresis and distinct-run persistence | 16, 20 | A49, A50 |
| C29 | Seven-day bad news immediately; other changes need sustained confirmation | 16 | A49, A50 |
| C30 | Eight disruption causes, five nominally excusable | 21, 22 | A54, A55 |
| C31 | Effort points, progression, badges, streams and XP (supplementary) | 23, 26, 27 | A57, A60, A62, A63 |
| C32 | Digital twin per team / shift / aircraft | 27, 29 | A65 |
| C33 | Behind-station value weight 35, cap 5 days, grace 2 days with explicit basis | 23, 27 | A61, A62 |
| C34 | Expired, revoked or not-yet-valid holdings never qualify | 08, 18, 19 | A13, A14, A53 |
| C35 | Exactly 10 synthetic MHE/PSC/TST support people per team/shift, union certs, forecast only | 07, 08, 18, 29 | A64 |
| C36 | Mock / recorded / BCAI explanation providers with strict validation | 29 | A66, A67 |
| C37 | Stable nine-check validator with independent mandatory enforcement | 18, 19, 31 | A47, A48, A52 |
| C38 | An in-progress successor never voids an incoming incomplete predecessor | 11, 15, 18, 19, 21 | A26, A47, A53 |
| C39 | Separate once-only out-of-sequence charge | 21, 22, 26 | A56, A57, A60 |
| C40 | The owner's airline economic proxy is the only daily rate; rows built from the rate file; unpriced aircraft listed, never filled (D-31, D-30, DEC-35) | 14, 06 | A73 |
| C41 | Due = CS744 planned unload + 2 days to the end of that local day; lateness begins the next minute; no other grace (OD-06, D-31) | 10, 14 | A74 |
| C42 | No cap; cost = daily rate × minutes late ÷ 1,440 exact; booked liability is a floor (D-31) | 14 | A73, A74 |
| C43 | Unknown cost is never zero; comparator order 0–7; strict-subset rule; kept commitments never downgraded | 14, 15 | A75 |
| C44 | Every run reports `objective`, `readiness_gaps`, `criticality` and `window` (D-30, D-28, D-29) | 14, 20 | A76 |
| C45 | Criticality = aircraft's marginal one-day cost share in the accepted forecast; reported only (D-29, DEC-31) | 14, 27 | A77 |
| C46 | The fleet is whichever aircraft have open tasks at the cut; no fixed list, customer set or count (D-32) | 05, 06 | A78 |
| C47 | Executable plan published first; forecast follows on the same snapshot (D-22) | 15, 20 | A79 |
| C48 | Plan repair between daily full solves, gated by FINAL validation, falling back to a full solve (D-22) | 17, 20 | A80 |
| C49 | 20-minute pre-shift window measured from the data cut to executable acceptance; tests on merge; protected refs (D-28) | 20 | A81 |
| C50 | Per-shift plan of record: last EXECUTABLE plan accepted at or before the shift start, else the first accepted covering the day (D-26) | 21, 22 | A82 |
| C51 | Credit window: the shift, then its authorized OT; never early; DONE_BEFORE_SHIFT is excused (D-26) | 21, 22 | A83 |
| C52 | Score = 80% × min(1,(Cp+Uc)/D) + 20% × min(1,Cp/D) − OOS share; extra work at 80% except OOS-by-choice; shift capped at 100; pooled periods (D-27) | 22 | A84 |
| C53 | NO_REASON_ON_RECORD is information only and changes no score (D-27) | 21, 22 | A84 |
| C54 | Rollups for team / superintendent / business unit over any period; superintendent fixed at first write; strict official result with a labeled partial (D-25) | 22, 27 | A85 |
| C55 | Job outcome record kept forever; per-unit evidence purged after 90 days only once the record exists (D-25) | 22 | A86 |
| C56 | The web reads only read models and manifests; never decodes snapshots or plan payloads (D-23) | 19, 26, 27 | A87 |
| C57 | Read-model and projection retention deletes only rebuildable caches (D-24) | 19, 31 | A87 |
| C58 | Calendar coverage gaps CALENDAR_NO_DAYS_LEFT / CALENDAR_ENDS_BEFORE_DUE; FOCUS never adds days (D-30, DEC-28) | 10, 14 | A88 |
| C59 | One SQL schema authority; DDL generated and executed on SQL Server 2022 in CI; least-privilege roles; no DDL on import | 04, 31 | A89 |
| C60 | Deterministic content-derived ids (`PREFIX-<sha256>`), consistent in code and SQL | 02, 04 | A90 |
| C61 | Gridiron consumes canonical FOCUS facts only; it is never read by the scheduler, validator, scoring, XP or eligibility | 24, 25, 28 | A91 |
| C62 | Gridiron personal player cards are policy-gated (off in live mode until the owner adopts a policy); team cards by default; privacy scoping; no public individual leaderboards | 24, 28 | A92 |
| C63 | Gridiron unknown/neutral semantics and fail-closed reconciliation raw → team | 24, 25 | A93 |
| C64 | Gridiron simulation is deterministic and bounded (seeded, reproducible, seeds fit bigint) | 25 | A94 |
| C65 | WCAG 2.2 AA contrast for every color including team colors; no external fonts or assets | 27, 28 | A95 |
| C66 | Search budget: the first pass leaves the improvement search measurable time; receipts report the split (DEC-34) | 15, 17, 30 | A96 |
| C67 | The floor simulation scores with the same formula (score.py) | 22, 30 | A97 |
| C68 | Plan acceptance only by the signer role; the app principal can never sign or accept (DEC-11) | 19, 20 | A98 |
| C69 | Eight observation feeds with producer receipts; certified-empty differs from unknown (OD-15) | 21 | A99 |
| C70 | A live-data port keeps the rules and the test suite; only adapters change | 31 | A100 |

## Part 2 — Acceptance cases

Format: **ID · stage · GIVEN/WHEN → THEN.** Stage numbers are this series' prompt numbers.

### Runtime, sources and snapshots

- **A01 · 03** — Launch with no SQL credentials and no source run → imports and pages succeed; typed no-data state; no acquisition, solve, write or grade on import or GET.
- **A02 · 03** — Remove the optional solver/LLM packages or change an optional module → runtime imports only the local `focus` package; optional dependencies are lazy; the fixture path still works.
- **A03 · 05** — Source census has 51 aircraft, one entirely blocked and one missing standards → all 51 reconciled; neither excluded by eligibility or a top-50 cap; reasons and complete inventory preserved.
- **A04 · 02, 05** — Two jobs share an SOI on different lines; two revisions differ → lossless keys stay distinct through graph, durations, parts, serialization and UI.
- **A05 · 06** — A mandatory dataset fails mid-run; another returns a certified empty set → the failed run never becomes head; certified empty differs from unavailable; the old head is unchanged.
- **A06 · 06** — A CS dataset belongs to another source run or active generation → snapshot admission fails; changing a candidate-declared hash cannot cure the evidence mismatch.
- **A07 · 06** — Crash before the source head update; replay the acquisition idempotency key → no partially visible run; one complete receipt/head, no duplicate source facts.

### Workforce and certifications

- **A08 · 07** — 30-day evidence ties between teams A/B for one person; department fallback for another → deterministic tie-break (team-name order), tie flag/count/window/confidence; fallback labeled and persisted.
- **A09 · 07** — An effective assignment moves a person from inferred A to B; attendance absent → assignment overrides inference at the exact instant; inference cannot assert executable presence.
- **A10 · 07** — One person appears twice or in overlapping team/shift memberships → true repeats deduplicated; conflicting overlaps fail admission; no double headcount or double booking.
- **A11 · 08** — A certified mechanic belongs to the wrong team or shift; the target pool cannot field a crew → no borrowing; work waits with a reason; no phantom mechanic.
- **A12 · 08** — Job requires A AND B from each operator; candidates A-only, B-only, A+B+C → only the individual superset qualifies; a union across two people is rejected; approved OR alternatives checked separately.
- **A13 · 08** — A cert expires during the job, is revoked, future-valid, blank or malformed; slash/ISO/compact dates → whole-interval eligibility rejects invalid/unknown; equivalent encodings agree; sentinel policy explicit.
- **A14 · 08** — Rework requires cert A but there is no requirements row; another job has an affirmative no-cert receipt → the rework is blocked (unknown), never cleared; the affirmed job may proceed; a SUBST label grants nothing.

### Durations, calendars, CS windows

- **A15 · 09** — Flow rows for one job on two lines differ; TOTAL=3, PRIMARY=2; zero/null/negative counts → composite lookup preserves fields; demand is 3 simultaneous people; no default 1 or primary-only demand.
- **A16 · 09** — Clock intervals [0,60], [10,20], [60,90], [100,110] with overlapping owners → running-max union gives active elapsed 100; no gap bridging or nested double count; owner unions produce effort independently.
- **A17 · 09** — Completed NC/PU/CI elapsed episodes with known distribution → persist P50/P55/mean/P75/P90 and n/window/units; scheduled P75 uses the elapsed cohort, never effort ÷ crew.
- **A18 · 09** — Select P90 instead of P75; skewed sample where mean > P75; stale cohort → new policy/plan only; prior frozen goals unchanged; no mean-ordering assertion; unavailable cohort is never a flat-60 fallback.
- **A19 · 10** — Saturday WORKING, Monday holiday NONWORKING, a missing date and an out-of-bounds date → the per-line calendar wins; holes and out-of-bounds block; no weekday fallback or auto-extension.
- **A20 · 10** — Sunday nonworking then Monday working; Saturday before nonworking Sunday; holiday before working Tuesday → S3 on Sunday/holiday allowed with same-line next-day evidence; Saturday-night case denied; S1/S2 on nonworking dates denied.
- **A21 · 10** — Working-day S3 with nonworking d+1; shifts over a US DST change → normal working-day S3 allowed; UTC endpoints built independently account for DST without a fictitious day length.
- **A22 · 10, 13** — New start at cutoff−1, cutoff, cutoff+1; add OT 60 → first two allowed if otherwise feasible, last rejected; OT never shifts the cutoff; break mapping and finish fit checked separately.
- **A23 · 10, 14** — A line has a past/day-0 gate at one station and a later window at another; earliest and economic due differ → exact station chosen; earliest hard where policy says; gate/due distinct; past dates retained.
- **A24 · 10** — Signed raw CS offsets, two conflicting active loads, missing date conversion policy → raw signs/lineage kept; ambiguity blocks (CS_LOAD_CONFLICT / CS_DATE_SEMANTICS_UNCONFIRMED); no guessed MAX(load).

### Graph, quality, duty

- **A25 · 11** — A incomplete → B; A missing from the candidate; a self-edge or cycle → A must finish before B; unresolved prerequisites/cycles diagnosed and never satisfied by deletion.
- **A26 · 11, 18, 21** — B in progress with 60 minutes remaining, predecessor A incomplete with earliest day 2, B proposed day 0 → incoming edge and history kept; unsafe continuation held; no backdating, restart fiction or OOS-only legalization.
- **A27 · 11** — Two active NC/PU/CI children of one unstarted root; another root already started → each rework gate injected once; unstarted root waits for rework/QA; started root gets the continuation/closure hold.
- **A28 · 11** — Reverse/cyclic rework relationship; reopened/voided rework completion → conflict quarantined; affected closure blocked; verified lifecycle revisions decide release; no edge deletion.
- **A29 · 11** — Shortage used on a child of a root on line A; same SOI on line B; multiple shortages; unknown root/ETA → line-A root and descendants gated by the latest release; line B unaffected; unknown rows kept blocked/conditional.
- **A30 · 11** — Timed ETA 14:15, date-only ECD, past ECD without receipt, receipt then reopen → forecast never before its precision-aware floor; date-only floor is end of the local day; executable needs current ready evidence; reopen re-blocks.
- **A31 · 12** — 100-minute production with two sourced IP holds, IP budget 45 total → production elapsed conserved; IP allocations sum to 45, not 90; no arbitrary midpoint without hold locations.
- **A32 · 12** — IP 45 + final 45 + another required parallel buyoff; two successors → 90 separate QA minutes; every successor gated by all releases; FS means ≥.
- **A33 · 12** — Two aircraft need one qualified inspector at once; crew waiting configured → the inspector never overlaps; retained-crew WAIT duty per policy; no unlimited or empty-cert QA pool.
- **A34 · 13** — A job needs 3 distinct simultaneous eligible people; only 2 or duplicate ids proposed → exact full crew or wait; no demand clamp.
- **A35 · 13** — S1 work 420 + two 15-minute transfers, regular 430, authorized OT 60 → total duty 450 with 20 OT; without OT rejected; each transfer counted once.
- **A36 · 13** — Duty 490 vs 491 on 430 + 60; carry-in duty overlaps the next shift → 490 allowed only inside authorized intervals; 491 rejected; occupancy checks cross shift labels.
- **A37 · 13** — Pure pool N = 0, 1, 2, 10 with duplicate/absent rows → caps exactly 0, 0, 1, 8 on the deduplicated admitted denominator; no min-one; no second 15% minute derate.
- **A38 · 13, 15, 18** — Seed uses 8 of 10; repair/continuity attempts a ninth distinct person → every mutation rejects the breach; V8 catches a forged final plan.
- **A39 · 13** — A work 0–60 → B work 60–120 → back to A, all members switch → B earliest 75 with 15-minute transfers; the return incurs a second transfer; reservations for all crew.
- **A40 · 13** — Insert/remove/swap a middle B between A and C; travel crosses a protected break or a busy tool → both neighbor transfers recomputed atomically; common arrival respected; blocked intervals respected.
- **A41 · 13** — A-only and A+B people can do A; a B-only future task needs rare B; an equivalent same-aircraft option exists → prefer lower opportunity cost/fewer usable certs/affinity; economic or commitment overrides explained with real travel.

### Commitments, economics, validation, publication

- **A42 · 16** — Contested committed jobs at days 0/1/2 and one at day 3; full incumbent crew, then one member unavailable → ready commitments first; attempt 1 exact slot/crew, attempt 2 same slot alternate crew; day 3 free; outcomes recorded.
- **A43 · 16** — A new process reloads the incumbent; a late part / expired cert / changed calendar invalidates it → only the accepted incumbent is used; safety overrides defense immediately with a reason.
- **A44 · 14, 15** — Two aircraft share one pure crew; $100/day vs $10/day with different prerequisite chains → the CLI schedule consumes registry weights and complete completion; steering improves exact fleet cost over the neutral seed.
- **A45 · 14** — A capped or nonlinear term makes lower weighted tardiness cost more dollars; one completion unknown → the exact evaluator governs; no improvement claim from weights; unknown never zero or hidden.
- **A46 · 14** — Assumed terms with NULL approval; actual term needs sale basis/checkpoint; CS proxy lacks due provenance → assumption/actual labeled; no fabricated rate or liability; supported zero differs from unknown.
- **A47 · 18** — Corrupt the final candidate once per V1–V9 and per source/cert/CS/travel/commitment/inventory invariant → every violation caught after every mutation; in-progress never skipped; coverage non-zero; nothing publishes.
- **A48 · 19** — Serialization changes crew, root edge, timezone, station/load, offset or source hash; stage readback corrupts the same → detached and readback validation reject; no signing or head move.
- **A49 · 16** — Delivery deltas +1, +2, +6, +7, −1, −3; repeated accepted runs within 1 day → < 2-day jitter holds; ≥ 7 worsening immediate; others need two distinct confirmations; safety/raw risk shown immediately.
- **A50 · 16** — Replay/reject the same run; cohort leaves and returns; crash after a commitment event → no extra confirmation or duplicate change; state recovers idempotently.
- **A51 · 19** — Crash at stage, after readback, signing, acceptance, pointer update or client timeout → previous head kept until atomic acceptance; recovery reconciles exact content/receipt.
- **A52 · 19** — Tampered signature/hash, replayed artifact, wrong scope, skipped check, synthetic capability or unauthorized signer → no acceptance or dispatch; explicit failure.
- **A53 · 19** — After acceptance a cert is revoked, a shortage reopens, a predecessor is incomplete or attendance withdrawn → dispatch check blocks the action and requests repair; history immutable.

### Observations, scoring, recognition

- **A54 · 21** — All eight causes and duplicate claims for one missed obligation → five nominal categories exact; claims and decisions separate; relief = union bounded by frozen missed effort; notes enforced for same-team/overrun.
- **A55 · 21** — Rework executed by another team, a misleading reversed DAG, actual burn below/above 3× standard → explicit defect-origin evidence used; no DAG causation guess; no automatic 3× overrun excuse.
- **A56 · 21** — Cancel before completion; physical completion then administrative cancel; reopen and late correction → no cancellation credit; prior verified work by ordered policy; original goals preserved; corrected evaluation appended.
- **A57 · 22** *(restated for D-27)* — B=200, E=0: Cp=100, U=0 → **50.0**; Cp=100, U=Uc=100 → **90.0**; Cp=0, U=0 → **0.0** (never a free 20 or 30).
- **A58 · 22** — B=200, E=100, Cp=100 → **100.0** with B0 preserved; B=200, E=200, Cp=0 → neutral (no score); no plan → neutral; missing evidence → unknown (no score).
- **A59 · 22** *(restated for D-27)* — Aggregate D=400, Cp=200 with D=100, Cp=100 (no U/O) → pooled **60.0**, not the 75.0 average; team, factory and history surfaces agree.
- **A60 · 22** — B=200, Cp=200, planned OOS affected effort 200 → O=20, score **90.0**, Cp stays 200; off-plan OOS-by-choice earns no credit and draws no second charge; XP/economics never subtract O again.
- **A61 · 23** — Actual gate G at ages 0, 2, 3, 5, 7; baseline proxy with grace 2; future/absent gate → behind factor 0, 0.4, 0.6, 1, 1; proxy grace once; future 0; absent unavailable.
- **A62 · 23** — Publish a recognition value, complete later, refresh on a later date, then a source correction → frozen value earned once; no post-completion aging; correction appends.
- **A63 · 23, 27** — Repeated completion/badge evaluation and a month transition; same evaluation in iOS/Classic/Arena → no duplicate XP/badge; awards name verified events; qualification never derives from XP.

### Twin, scenarios, explanations, UI, scale, operations

- **A64 · 07, 18, 29** — MHE/PSC/TST virtual pools; spoofed `mock_data=false` with production purpose → exactly 10 distinct virtual people per configured team/shift with union certs; forecast labeled; executable crews reject them by origin evidence.
- **A65 · 29** — Twin drill-downs and a +1 virtual staffing scenario, then cancel/timeout → same canonical totals; layers separate; scenario cannot mutate live heads, goals or commitments.
- **A66 · 29** — Mock and recorded explanations with real opaque ids; forged candidate/number/entity/unit/narrative → whitelist and strict validation reject forgery including narrative; deterministic fallback unchanged.
- **A67 · 29** — Prompt injection, non-finite/extra field, provider timeout, missing BCAI credentials → no tools, no planner mutation, no secret leakage; complete deterministic explanation; rank unchanged.
- **A68 · 26** — Unauthenticated or wrong-scope reads/commands, forged version/idempotency, GET refresh → scope before fetch; CSRF/version/idempotency enforced; GET never solves, writes or grades; commands return honest 202 status.
- **A69 · 27** — 375/390 px mobile, tablet, desktop, keyboard, reduced motion; all core views and empty/stale/blocked states → iOS/Classic accessible with the same facts; no overflow; no hard-coded Ready/100; travel and parts/QA reasons visible.
- **A70 · 30** — Whole-WIP benchmark with scarce certs, travel, rework, parts, shifts/DST; solver timeout/unavailable/invalid → zero required skips/violations; complete inventory; bounded runtime/memory; same-input baseline fallback only.
- **A71 · 20** — Source fails, competing schedule/evaluation jobs, migration replay, signing before readback attempted → needs/locks/idempotency block races; readback before sign enforced.
- **A72 · 31** — Fresh checkout run-through plus release review with existing review artifacts → documented commands complete the fixture flow; new versioned review preserves history; live gates listed precisely.

### New cases from the owner's decisions and lessons (A73–A90)

- **A73 · 14** — Rate file with a customer/model pair missing (e.g. an operator's 787-10) → that aircraft is listed unpriced, its cost unknown; the row builder exits 2; no rate is borrowed from another model, airline or average.
- **A74 · 10, 14** — CS744 unload 2026-03-08 (US DST starts that night) → due = 2026-03-11 00:00 America/New_York = 2026-03-11T04:00Z; a finish 1 minute later costs rate/1,440; a finish at the due costs 0.
- **A75 · 14** — Comparator vectors T9–T11 of `05_ECONOMIC_OBJECTIVE.md` §10 → unknown count beats dollars; different unknown sets are not comparable on dollars unless strict subset; a lost KEPT commitment is never better.
- **A76 · 14, 20** — Forecast with all rates missing / half missing / none missing → `cost_steering` none / partial / full with exact counts, line lists and reasons; the status appears in every pipeline status.
- **A77 · 14** — Criticality vectors T14 and every state of §8 → exact weights; unknown states null, never 0.
- **A78 · 05** — Census at cut 1 has 50 aircraft; at cut 2 two deliver and three new lines open → 51 aircraft; no list or count configured anywhere.
- **A79 · 15, 20** — Forecast scheduling fails after executable acceptance → dispatch proceeds on the executable plan; the forecast failure is reported; window measured to executable acceptance.
- **A80 · 17** — Repair mode keeps every placement whose slot and crew still hold and re-places the rest; an impossible repair or failed FINAL validation falls back to a full solve; the full solve records where the repair would have landed.
- **A81 · 20** — Pipeline cut at 05:40, executable accepted at 05:58, shift starts 06:00 → window 18 min, within budget, `late` false; accepted at 06:03 → `late` true and D-26 keeps the previous plan as the shift's plan of record.
- **A82 · 21** — Plans accepted at 05:55 (before S1), 14:40 (after S2 start) and 22:50 (before S3) → S1 judged on 05:55; S2 on 05:55 (14:40 is a proposal for S2); S3 on 22:50; a day with no plan before S1 uses the first plan accepted covering the day.
- **A83 · 21** — Completion inside the shift, inside authorized OT, before the shift start (verified whole phase), and a segment verified early by PROGRESS → credited / credited (OT) / DONE_BEFORE_SHIFT excused / MISSED.
- **A84 · 22** — Owner's example: 10 one-hour planned jobs, 8 done + 4 unplanned → **96.0** unexcused, **100.0** with the 2 misses excused, **80.0** without extra work; worked example (B 1,000, E 100, Cp 720, U 80) → **87.1 (B)**; variants 80.0 / 88.9 / 86.0 / 100.0; missed unit with no claim → NO_REASON_ON_RECORD and unchanged score.
- **A85 · 22** — Superintendent over an ISO week: pooled components then one formula; one team-shift unscored → official unknown with a labeled partial; two grading policy hashes → MIXED_POLICY; team spread reported.
- **A86 · 22** — Evidence older than 90 days with its job record present → purged and drill-down shows DETAILS_EXPIRED; without the job record → kept.
- **A87 · 19, 26** — Every dashboard request is served from read models; no request decodes a snapshot or plan payload (instrumented test); the read-model manifest hash equals the signed manifest.
- **A88 · 10** — A line's calendar ends the day before its due; another has no working shift left after the cut → CALENDAR_ENDS_BEFORE_DUE and CALENDAR_NO_DAYS_LEFT reported; no day added; lateness for the first line shows unknown.
- **A89 · 04** — CI installs every generated DDL file and programmability script on a fresh SQL Server 2022 database; each role can do exactly its granted operations (positive and negative grant tests).
- **A90 · 02, 04** — Re-running acquisition, scheduling and acceptance on identical inputs yields identical ids and no duplicate rows.

### Gridiron and cross-cutting cases (A91–A100)

- **A91 · 24, 25** — Disable or delete the Gridiron package → every plan, validation, score, XP award and eligibility result is byte-identical; Gridiron reads only canonical evaluations, verified events and accepted plans.
- **A92 · 24, 28** — Live mode without an adopted personal-card policy → player cards return `PLAYER_CARDS_DISABLED`; team cards work; a person can see only their own card when enabled; no public individual leaderboard.
- **A93 · 24, 25** — A team-week with no planned work → neutral (no rating change); a missing feed → unknown card; a raw → team reconciliation mismatch → the card is withheld with RECONCILIATION_FAILED.
- **A94 · 25** — Same week inputs and seed → byte-identical game log; seeds derived and bounded within bigint; replay after restart equal.
- **A95 · 27, 28** — Every UI color pair, including every team's jersey ink on its color, meets WCAG 2.2 AA contrast (≥ 4.5:1 text, ≥ 3:1 large/graphics) against the ink actually used; no external font or asset request.
- **A96 · 15, 17, 30** — Schedule receipt reports first-pass time, search time and moves; on the benchmark fleets the first pass uses at most the policy share of the budget so the search runs.
- **A97 · 30** — The simulator's team-shift scores equal score.py's formula on the same goal units (no second formula).
- **A98 · 19, 20** — The app principal attempts to execute the acceptance procedure → denied by SQL grants; only the signer role can accept.
- **A99 · 21** — Feeds: ROWS, CERTIFIED_EMPTY, EMPTY_UNCERTIFIED, FAILED, NOT_PROBED → only ROWS/CERTIFIED_EMPTY count as covered; others withhold official evaluation with reasons.
- **A100 · 31** — Swap the fixture adapters for the SQL adapters on a disposable SQL Server 2022 seeded from fixtures → the full suite stays green; only adapter tests are added.
