# 01 — Glossary

Terms are listed alphabetically within groups. **Bold** terms are used as exact identifiers in code, SQL or policy.

## Aircraft manufacturing

| Term | Meaning in this system |
| --- | --- |
| Aircraft / line / line number | One airframe in final assembly, identified by its **line number** (an integer such as 1301; `LINE_NUMBER`, `LineNumber`). The fleet in a run is every line with open work at the data cut (D-32). |
| Buyoff | An inspection or acceptance step that releases work: in-process quality (IP), final quality (FINAL), customer (CC), ODA unit member, partner quality. Counts come from `FOCUS_BUYOFF_PLAN` / `FOCUS_INSPECTION_COUNTS`; hold *locations* come from a separate feed. |
| NC / PU / CI | The three rework classes carried by the quality system's `REWORK_CLASS` codes. The specification does **not** expand them: the fixtures label an NC job a nonconformance ("nonconforming fastener") and a PU job a pick-up item; CI's expansion must be confirmed with the quality system's owner when the rework-classification producer is built (OD-08). Rework durations use the P75 of comparable completed *elapsed* episodes of the same class. |
| Control station (CS) | An assembly position the aircraft moves through. **CS744** is the final station; its planned unload date anchors the delivery due date (unload + 2 days, end of local day). |
| CS window | Per line and station: load (earliest authorized start) and unload (gate) dates with signed offsets, from `FOCUS_CS_WINDOWS`, captured in the same source run as the snapshot. |
| Critical process | A process requiring certification; maps to certification codes through `NEO_CERT_COURSE_MAP`. |
| Customer code / operator | The build data's customer code (e.g. `UA`) and the operator airline name the owner's rate table uses (e.g. `United Airlines`), joined by an explicit exact-match list. |
| eTRACS | The shortage tracking system feeding `FOCUS_ETRACS_ACTIVE` (current shortages) and `_HISTORY`. **ECD** = estimated completion (arrival) date — a conditional forecast, never proof of receipt. **USED_ON** = the job the part is used on. |
| Final assembly | The stage where structures and systems are joined and the aircraft moves through control stations to roll-out and delivery. |
| Flow budget / flow standard | Per job and line: `CRITICAL_FLOW_MINUTES` (elapsed duration basis) and `TOTAL_MECHANICS` (simultaneous crew; OD-01) from `FOCUS_FLOW_BUDGET`. |
| Inspection hold (IP hold) | A point inside a job's work where in-process inspection must happen; 45 minutes of inspector time **in total** across a job's located holds. |
| Job / shop order / SOI | A unit of work: **SOI** = shop order instance identifier (`SHOP_ORDER_IDENTIFIER`). The same SOI on two lines is two jobs. A job expands into phases. |
| Mechanic | A production worker identified by a **BEMS id** (employee id, stored as text in some tables and as integers in others — never joined by implicit conversion). |
| Minor model | 787 variant (787-8, 787-9, 787-10), part of the rate key and of template precedence effectivity. |
| MHE / PSC / TST | Support functions modeled in forecasts with virtual pools (10 synthetic people per team/shift, union of the team's required certs); never executable. |
| PNet DAG | Template precedence network (`FOCUS_PNET_DAG`) between SOIs per minor model: FS/SS/FF/SF, concurrency labels, hard/advisory flag, signed lag. |
| Roll-out / delivery | Leaving final assembly / handing the aircraft to the customer. Lateness is measured against the due instant. |
| Shift 1 / 2 / 3 | 06:00–14:30, 14:30–23:00, 23:00–06:00 (America/New_York), regular minutes 430/430/340, labeled by the **start date** (shift 3 belongs to the date it starts). |
| Superintendent | A manager over several teams; team-shift results roll up to the superintendent the team's members named at the shift start (D-25). |
| Team | A production team (crew pool). Pools are per team, shift and date; no cross-team borrowing. |

## FOCUS concepts

| Term | Meaning |
| --- | --- |
| **Activation cap** | At most `floor(85 × N / 100)` distinct people of a pool may have counted duty in its shift; N = admitted deduplicated available members. No minimum-one exception. |
| **Aircraft completion / finish** | The release time of the last required open job on the aircraft; unknown if any required job cannot be placed. |
| **Assignment** | One scheduled phase segment with interval, shift, pool and crew. |
| **Capability / purpose** | `EXECUTABLE` (confirmed facts, real people; dispatch and goals), `FORECAST` (conditional facts, labeled; delivery dates, costs, commitments), `SCENARIO` (isolated what-if; never published). |
| **Census / dispositions** | Every job in scope with exactly one disposition: SCHEDULED, BLOCKED, QUARANTINED, EXCLUDED, VERIFIED_COMPLETE, CONDITIONAL, DEFERRED. |
| **Comparator** | The lexicographic rule that decides which candidate plan is better (`05_ECONOMIC_OBJECTIVE.md` §5). |
| **Commitment (task)** | An incumbent plan's placement inside the 3-calendar-day horizon, defended by two attempts (exact slot+crew, then same slot alternate crew). |
| **Commitment (delivery)** | An aircraft's committed delivery date, changed under hysteresis (hold < 2 days; ≥ 7 days worse immediately; otherwise two distinct confirmations within 1 day). |
| **Cost of delay** | A phase's search urgency: the aircraft's marginal one-day cost × an integer decay of its slack. A search aid, never an acceptance rule. |
| **Cost steering** | Whether money could steer a plan: `full`, `partial`, `none` (D-30). |
| **Criticality** | An aircraft's modeled cost of one more day late in the accepted forecast, as a share of the fleet maximum (0–1); shared by its jobs; reported only (D-29). |
| **Crew / role slot** | The distinct named people a phase needs at once, each satisfying the full requirement bundle over the whole interval. |
| **Data cut / cutoff** | The instant a source run captures the world (`SourceRun.CutoffUtc`); the 20-minute window starts here. |
| **Dispatch check** | A current-facts recheck of an accepted executable assignment before work starts. |
| **DONE_BEFORE_SHIFT** | A planned unit verified complete before its shift started: excused (leaves D), never earned twice (D-26). |
| **Duty ledger** | The per-person chronological record of WORK/TRAVEL/TOOL/WAIT/OTHER/CARRY_IN that every placement goes through. |
| **Earning unit** | A frozen job phase (or segment) with its standard person-minutes inside a frozen goal. |
| **Excusal** | A reviewed decision that a missed unit was not the team's fault; claims alone never excuse. |
| **Frozen goal / B0** | A team-shift's planned units and standard person-minutes in one accepted executable plan; never shrinks. |
| **Gap / readiness gap** | A coded statement that admitted data is missing or unusable (e.g. `CALENDAR_ENDS_BEFORE_DUE`, `UNPRICED_OPERATOR_MODEL`). |
| **Gridiron** | The football-league presentation of canonical team performance; a consumer only, never a score of record. |
| **Head** | The current accepted object of a kind per scope (source head, plan head, evaluation head); moves by optimistic version, last. |
| **Incumbent** | The accepted plan at the head that a new run defends. |
| **Objective status** | The per-plan report of rate/due/finish coverage, unknown-cost reasons and unplanned jobs (D-30). |
| **Plan of record** | For one shift: the last EXECUTABLE plan finalized (head moved; `focus.PlanHeadHistory.FinalizedAtUtc`) at or before the shift start, else the first finalized plan covering the day (D-26). An accepted plan that was never finalized is never a plan of record. |
| **Pool / pure pool** | `PoolKey(site, team, shift date, shift number, source run)`; only its members can staff its team's work in that shift. |
| **Rate table (owner's)** | `airline_economic_proxy.csv`: the daily late-delivery cost per operator airline × 787 minor model (column `daily_airline_economic_proxy_usd`, 94 rows, 63 operators, D-31). Stored in SQL Server as immutable revisions (`focus.EconomicRateTable` with the exact file bytes and SHA-256, `focus.EconomicRate`, `focus.EconomicCustomerOperator`; active revision in `focus.EconomicRateTableHead`), captured in every source run; every CUSTOMER_MODEL rate the objective uses must equal it. |
| **Read model** | The normalized rows of an accepted plan (assignments, crews, duties, dispositions, aircraft outcomes) that the web reads, verified by a signed manifest. |
| **Readback** | Reading back the exact staged bytes from SQL and revalidating them from source before signing. |
| **Rich MAX** | The scheduler: named list scheduling over the ready frontier plus exact-cost local search (no solver required). |
| **Snapshot** | The immutable, admitted planning facts of one source run under one policy. |
| **Source run** | One atomic acquisition: CAPTURING → COMPLETE or REJECTED. |
| **Standard person-minutes** | Sourced standard effort used for goals and scores (not actual clock burn, not elapsed). |
| **Uc** | Credited off-plan output: verified unplanned work except work started out of sequence by choice (D-27). |
| **Validator (independent)** | The checks V1–V9 and E_* that reconstruct constraints from source and the plan, never from scheduler flags. |
| **Window** | Minutes from the data cut (`SourceRun.CutoffUtc`) to the executable plan's finalize commit (read model verified, head moved — plan and dashboard data visible together), against the owner's 20 (D-28, C49). |

## Decision and authority labels

| Label | Meaning |
| --- | --- |
| `user_requirement` | A constant the user specified; never re-approved. |
| `owner_decision` | A semantic the owner decided (with date and decision id). |
| `manual_specified` | A value fixed by the first build's manual. |
| `fixture_default` | A demonstration choice, valid in fixture mode only. |
| `demo_default` | A proposed grading/recognition default, never an approved labor grade. |
| `open_decision` | No owner decision yet; in live mode a readiness gap named by its OD id. |
| D-nn / OD-nn / DEC-nn / R-nn | First-build decisions / semantic gaps / playbook decisions / rebuild decisions (`04_DECISIONS_AND_LESSONS.md`). |
| Cnn / Ann | Requirement / acceptance case (`13_ACCEPTANCE_CATALOG.md`). |
| Gnn | Constraint group (`06_SCHEDULING_CONSTRAINTS.md`). |
| Vn / E_* | Validator checks (`06`, prompt 18). |
