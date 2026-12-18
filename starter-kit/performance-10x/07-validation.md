# 07 · Encode once where possible and validate independently at every boundary

Follow the [shared review rules](README.md#rules-shared-by-all-prompts). Review only unless implementation is requested separately.

Account for every pass over a candidate and its serialized publication artifact. Identify removable representation work while keeping all proof stages. Measure whether the old benchmark predates an optimization already in main.

## Inspect

- [Candidate hashing and checks](../../focus-app/focus/validation/plan.py#L99-L212), [input construction](../../focus-app/focus/validation/input.py#L132-L183) and [independent graph validation](../../focus-app/focus/validation/dependencies.py#L136-L219). Trace snapshot-derived evidence separately from optimizer-generated facts.
- [Persistence](../../focus-app/focus/engine/schedule_cli.py#L105-L157) re-encodes retained PATH candidates and FINAL, checks hashes and reads candidate and receipt back. Identify which work repeats within a single authority.
- [Publication preparation](../../focus-app/focus/publication/service.py#L210-L249) revalidates a stored candidate, prepares a document and obtains FINAL and DETACHED proofs. [Artifact validation](../../focus-app/focus/validation/publication.py#L290-L350) requires fresh checks. The [reader trial](../../focus-app/evidence/30/plan_decode/README.md) already improved isolated decode CPU. Use the current reader as control.

## Design the experiment

1. Create a matrix for PATH, candidate FINAL, stored validation, serialized FINAL, DETACHED and staged READBACK. For each, record input source, trusted principal, expected bytes, proof type, coverage, serialization, decoding, CPU per check, SQL time, bytes copied and peak live objects. Reconcile nested measurements with prompt 01.
2. Evaluate capturing canonical candidate bytes during validator hashing into a bounded buffer with safe spill. Account for rejected candidates and cleanup. Only use when identity, encoding, policy, length, both digests and exact lineage agree. Keep durable byte and receipt readback. Never carry a proof for one representation over to a different one.
3. Separately benchmark bounded schema-specific conversion and reusable immutable validator-owned input indexes inside one verified scope. Keep validation independent from optimizer flags. Decode actual stored and staged data afresh where required.
4. Mutate a duty, shifted start, price, length, truncated chunk, duplicate key, predecessor, worker identity, wrong stage, corrupted stored byte and stale proof. Test a required check missing entirely. Compare every expected rejection to the unmodified implementation.

## Return

Provide the proof matrix, saved serialization and SQL seconds by purpose, peak memory and mutation results. Preserve every required independent check, including negative controls and precise reasons. A reduction in proof coverage is a failed experiment.
