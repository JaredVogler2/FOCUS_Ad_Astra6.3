# 08 · Shorten staging, signing and publication of the read model

Follow the [shared review rules](README.md#rules-shared-by-all-prompts). Review only unless implementation is requested separately.

Trace validated bytes into the staging role, SQL readback, signer acceptance, projection and application verification. Identify avoidable allocations and repeated transformations within a single attempt. Keep authorization and recovery boundaries intact.

## Inspect

- [Transfer handoff](../../focus-app/focus/publication/commands.py#L44-L77) and [staging and signed input](../../focus-app/focus/publication/service.py#L284-L384). Compare the normal path with the [opt-in paired stager](../../focus-app/evidence/30/stage_sql/README.md). The latter still re-reads SQL and checks complete input equality.
- [Projection rows](../../focus-app/focus/publication/projections.py#L207-L229), [signer flow](../../focus-app/focus/publication/service.py#L527-L606) and [typed normalization](../../focus-app/focus/data/plan_store.py#L171-L225). Trace how the proposed manifest and [write_read_model](../../focus-app/focus/data/plan_store.py#L839-L886) each normalize, sort and hash rows.
- [Signer verification](../../focus-app/focus/publication/service.py#L387-L401), [application verification](../../focus-app/focus/pipeline_publication.py#L137-L158) and [stored projection reads](../../focus-app/focus/data/publication_projections.py#L128-L167). They serve separate principals. Measure each independently.

## Design the experiment

1. Separate upload, SQL readback, decode, proof, human approval wait, signing, frozen goals, inserts, verification and head movement. Identify how many complete representations are live at once. Determine whether the opt-in staging result applies to the actual worker lifecycle.
2. Evaluate preparing one immutable typed row sequence per signer attempt, with bounded chunks and independent digest checks during write and actual readback. Compare sort and index costs for the six projection groups. Preserve exact key order, duplicate rejection, relationships, decimal scale, null treatment, signed counts and signatures. Keep independent app verification.
3. Test crash after stage insert, corruption before readback, interruption after acceptance, concurrent head change, stale source, missing projection, same-key retry and replay after finalization. Require a single immutable acceptance and frozen baseline, correct rejection of conflicting requests, and no repeated signing on completion-only recovery.
4. Include a failed forecast after successful executable publication. The crew must retain its valid executable. A pending forecast cannot authorize dispatch or silently replace a newer head.

## Return

Give an attempt-by-attempt publication timeline, bytes and peak memory by principal, recovery results and the earliest time each view is safe to show. Distinguish human response time from machine work while including both in the complete clock.
