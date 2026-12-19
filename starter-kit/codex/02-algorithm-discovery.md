# Astra · Search for better FOCUS scheduling algorithms

**Find a deterministic scheduling method that runs faster than current FOCUS and reduces controllable late-delivery cost across the whole fleet.** You may change the order of work, crew assignments, timing, search strategy or the entire construction algorithm. An improved schedule can differ from today's result. The same approved method, version, settings and input must reproduce its own decisions exactly. Every eligible plan must pass the complete independent constraint checks.

**Faster runtime is mandatory.** Apply the [paired speed test](03-deterministic-replay.md#prove-the-method-runs-faster) to every finalist. Lower penalties cannot compensate for a slower or tied method. An equal-cost speedup can be reported separately as a performance improvement. If no method qualifies, return “retain the incumbent” with evidence and the next experiment.

## 1. Establish the control

Read [AGENTS.md](../../AGENTS.md), [current goals](../../focus-app/docs/execution/GOALS.md), [the economic objective](../../docs/reference/05_ECONOMIC_OBJECTIVE.md), [the constraint catalog](../../docs/reference/06_SCHEDULING_CONSTRAINTS.md), [search budgets](../../focus-app/docs/execution/SEARCH_BUDGET.md) and [the replay gate](03-deterministic-replay.md). Resume Stage 30 using the execution register and reviewed corrections. Use an isolated branch and synthetic inputs. Only conduct research and offline experiments. Keep operational defaults, policy, evidence history and publication authority unchanged.

Record the current validated winner under the configured search and repair settings for each cut and purpose. Distinguish the prior accepted plan, neutral seed, economic redispatch and final winner. A weak seed or a run with improvement disabled is useful for diagnosis. Use the validated winner as the primary comparison.

## 2. Search widely before choosing an experiment

Use the available literature and web search tools to find established methods and recent improvements. Search public sources with generic manufacturing terms. Keep private data, company queries, identifiers and internal implementation details out of searches. If external search is unavailable, identify that limitation, use accessible references and code, and label unverified ideas as hypotheses. Never invent sources or benchmark results.

Search across these families and investigate promising alternatives beyond this list.

| Search terms | FOCUS question |
| --- | --- |
| Multi-project resource-constrained scheduling, multi-skilled workforce, weighted tardiness | Which ready operation should get the next shared mechanic or inspector when aircraft have different slack and delay rates? |
| Flexible job shop, sequence-dependent travel, critical block search | Can moving a few competing operations remove a costly bottleneck without violating a downstream inspection or shift? |
| Deterministic large neighborhood search, ruin and recreate, ejection chains | Can a coordinated crew reassignment improve a plan that no single swap improves? |
| Constraint programming, CP-SAT, mixed integer scheduling, decomposition | Which bounded subproblem is worth solving exactly before rebuilding the complete fleet plan? |
| Reactive scheduling, incremental schedule repair, stability constraints | Can earlier material receipt or a roster change improve unprotected work while keeping every protected commitment? |

For each serious candidate cite the primary paper or official documentation with a link or DOI, date, relevant result and assumptions. Separate evidence on published instances from evidence on FOCUS. Record license and dependency implications before proposing library use. Check what the current optimizer already does. For each approach, identify exactly which work it avoids and the new work it adds. Screen for plausible net speed gains before ranking by economic value, constraints, determinism, testability and memory. Explain why the top option is worth testing against a simpler control.

## 3. Build an isolated challenger

Implement the strongest testable idea in an offline experiment. Repeat with another method if warranted. Preserve the current solver as the control. Keep source inputs immutable, give each candidate independent mutable state and use the existing proof and economic authorities. Research may run in parallel. The scheduling algorithm must be deterministic and runnable without an AI model, online search or live external decisions.

A first experiment could follow a late aircraft backward from its final required release. Find a contested QA slot, identify which other aircraft use that inspector, and propose alternate orders for the conflicting work. Include cases where the highest-rate aircraft has more slack. Rebook affected work with the shared duty ledger, then evaluate the whole fleet. Never manufacture a hold or change a release date to force a better order.

- For ordering proposals, inspect [neighborhood generation](../../focus-app/focus/engine/max/optimizer/neighborhoods.py), [candidate admission](../../focus-app/focus/engine/max/optimizer/orchestrator.py#L379-L453) and the [optional solver](../../focus-app/focus/engine/max/optimizer/solver.py). Use supported inputs and movement types. A relaxed model can propose orders. It cannot approve named assignments or certify a fleet optimum.
- For a new scheduler, produce an independently checkable complete candidate against the original cut. Preserve identity, lineage, timing, roles, assignment segments, duties, dispositions, commitments, economics and evidence. If a new representation needs a contract change, document it separately. Never relabel the method as the existing solver or weaken validation to fit it.
- Apply hard constraints throughout. Verify typed precedence, station loads, calendars, rosters, full-interval qualifications, crew sizes, activation limits, breaks, travel, overlapping work, parts, tools, in-progress work, inspections, holds, repairs and commitments. Keep every released job in scope. Missing evidence stays visible. Forecast assumptions never release executable work.

## 4. Compare under the existing objective

Use [the canonical comparator](../../focus-app/focus/engine/max/optimizer/comparator.py) and exact economics. Preserve protected commitments and the unknown-aircraft guard. Never trade a safety or feasibility breach for dollars. Report the first differing objective level. Label improvements in travel, overtime or continuity separately. A signature-only win is a tie for business value. When coverage changes, report it explicitly and compare dollars only on genuinely comparable outcomes.

Evaluate the actual first-shift decision using [the economic comparison brief](01-economic-goal.md). Freeze each alternative's independently executable actions and continue through delivery under identical assumptions. Report which assignments change, who gains or loses time and why. A lower conditional forecast alone does not prove a better executable shift.

## 5. Deliver the evidence

Execute [03 · Deterministic replay and challenge tests](03-deterministic-replay.md) for each finalist. Return the source survey, decision rationale, reproducible opt-in experiment, test commands, paired speed verdict, economic comparison, worst losses, timing failures and keep, reject or investigate recommendation. Give a small counterexample where the method fails, or report the search for one. Make no production change or optimality claim without the corresponding evidence. A well-supported rejection is a valid result.
