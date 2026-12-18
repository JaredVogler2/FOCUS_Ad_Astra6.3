# Kiro IDE | Can we reconstruct the start of one shift?

Create a Requirements-First spec in the approved internal project. Limit this task to discovery and a proposed design. Do not modify production, publish, or change the scheduler. Review AGENTS.md, focus-app/docs/execution/{GOALS.md,STATUS.json,PROGRESS.md,DECISIONS.md,GITLAB_DATA_PIPELINE.md}, docs/reference/{05_ECONOMIC_OBJECTIVE.md,06_SCHEDULING_CONSTRAINTS.md,09_DATA_SOURCES.md} and focus-app/evidence/18/HANDOFF.md. Continue the current project. Report conflicting rules with precise evidence and decisions needed.

## Question

For one recent completed shift, could FOCUS have reconstructed every open aircraft and made defensible crew choices using only facts recorded by that cut? Prefer a shift with shared QA and a material change. Keep the whole fleet. Trace one disputed handoff in detail.

## Permissions and evidence

Use only the approved internal data path, read-only source permissions and bounded metadata or aggregate queries. Prefer an approved reporting replica or retained snapshots. No raw records, personal data or secrets in model context, prompts, reports or logs. Keep internal metadata and mappings in company storage. If no authorized connection exists, draft the checks for the approved internal runner and label all unmeasured facts. Never infer data availability from a column name.

## Deliverables

1. A table per feed with business meaning, grain, identity, units, timezone, observed time, effective time, version history, late corrections, deletions, coverage, freshness, authoritative owner, validation check and consequence of missing evidence. Classify as verified, ambiguous, unavailable or untested. Distinguish current state from historical availability.
2. Reconcile released jobs, completed predecessor anchors, prior accepted slots, local dependency endpoints, station loads and planned CS744 unload, calendars, shifts, travel, roster, skill validity over the entire assignment, absence, crew demand, in-progress work, written repairs, parts, holds, inspector release, tools, economic rate provenance and prior planner decisions. Identify feeds that cannot support simultaneous cross-aircraft constraints.
3. Specify three tests. A future correction cannot affect the past. Expected delivery cannot clear a part hold. Completed production with outstanding inspection cannot release a successor. Explain what is known when the event occurred before cutoff but was recorded later.
4. Produce one trace from a blocked job to its downstream delivery risk and earliest decision that could change it. Include a reason when the effect is unknown. Keep any actual evidence behind internal authorization.
5. List decisions for planning and finance. Confirm protected work versus revisable forecasts, grace boundary, rate basis, estimated rates, unavoidable versus controllable penalty, and whether this is proxy exposure or contractual liability. Confirm which bottlenecks the planner handles outside current systems.

## Acceptance

For every critical field, show how it was knowable at cutoff or record the gap. Identify the minimum corrections for an honest replay. If history was overwritten, design prospective immutable shift captures instead of fabricating history. Give an explicit go or blocked result for shadow evaluation, separate from dispatch readiness. Finish with requirements, design, scoped tasks and open decisions. Do not start implementation.
