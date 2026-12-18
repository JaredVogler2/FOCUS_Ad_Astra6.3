# 04 · Eliminate repeated preparation of the same verified input

Follow the [shared review rules](README.md#rules-shared-by-all-prompts). Review only unless implementation is requested separately.

Map every reconstruction of a cut to its consumer, purpose, authorization and integrity checks. Determine which immutable inputs can be reused and which independent checks must run again. Use prompt 03’s source-generation contract.

## Inspect

- [Admission and reconstruction](../../focus-app/focus/data/snapshot_builder.py#L436-L508) and [rebuild from retained evidence](../../focus-app/focus/data/snapshot_builder.py#L682-L724). The dated file experiment spent 624.913 s on reconstruction. Measure this again on SQL before assigning a saving.
- [Template instantiation](../../focus-app/focus/data/graph_template.py#L190-L334) already shares direct rules within a cut. [Prior SQL reuse results](../../focus-app/evidence/30/reuse_sql/README.md) show why equality of job or edge keys is insufficient to prove reusable content.
- [Scoped replay](../../focus-app/focus/data/snapshot_store.py#L582-L662), [pair and cycle contexts](../../focus-app/focus/data/snapshot_store.py#L244-L349) and [paired role execution](../../focus-app/focus/orchestration.py#L278-L294). The normal application already supports schedule-to-validation pairing with separate leases. Broader cycle reuse is fixture-gated.

## Design the experiment

1. Count source reads, decompress operations, conversions, policy builds, graph instantiations and hashes per role. Attribute the cost of each to the two clocks. Compare cold rebuild, existing paired mode and the experimental same-process reuse on identical SQL inputs.
2. Separate stable model-level topology from aircraft-specific endpoints, options, repair links, release dates, current work, calendar, incumbent and evidence. Design a revision-keyed immutable template. Regenerate line-local endpoints and all per-cut facts. Test a changed lag with unchanged counts and a model rule missing one endpoint.
3. Define a reuse key and reauthentication protocol covering scope, role, source run, snapshot bytes, seal, schema, policy, revision, process lifetime and relevant purpose. Rebuild on mismatch or fail closed on corruption. Keep each validator’s independent reconstruction of constraints. Never share a mutable ledger, validator outcome or credentials between workers.
4. Size decoded objects, compressed payload, temporary copies and simultaneous processes. Check [repository size bounds](../../focus-app/focus/data/plan_store.py#L285-L289) and [snapshot admission](../../focus-app/focus/data/snapshot_store.py#L352-L364). If large payloads exceed a bound, propose a versioned, bounded stream with independent length and content checks. Do not solve the problem by removing limits.

## Return

Deliver a table of required reads versus avoidable conversions, invalidation tests and cold/warm memory ceilings. Require independent byte, census, manifest, eligibility, gap and decision parity under replay, source supersession, stale caches, interrupted workers and privilege changes.
