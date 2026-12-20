# Normal pre-shift refresh study

[Owner clarification, December 20](../../../docs/execution/OWNER_REQUIREMENTS.md) · [A-100](../../../docs/execution/DECISIONS.md) · Synthetic only. No change to production settings or operational behavior.

## Timing and comparison

The **900-second target** is for a normal pre-shift cycle. Start at the earlier of the cutoff and the first pull of any inputs for this cycle. Include every remaining scan and digest, data transfer, verification, correction, removal, fallback, reconstruction, queue wait, scheduling pass, validation, durable write, readback, signing, acceptance, publication, dispatch check and signed-in render through the **first verified lead board**. In particular, do not subtract work performed by the producer for the measured cut. Record any genuinely prior preparation, background costs and starting storage separately.

Maintain distinct observations for the initial snapshot and exceptional recovery. They may exceed 900 s. If an ordinary refresh has to fall back, its entire elapsed time stays on that cycle. The 20-minute operating window, first lead display, delivery forecast completion and usable manager fleet remain separate measures. Show forecast work duration and cumulative time from the same start. No conditional placement supplies a dispatch action.

| Normal-cycle arm | Input at cutoff | Derived data |
| --- | --- | --- |
| Full | Complete fresh, independently censused read | Rebuild all rows |
| Changes | Authenticate the base, explicit before-images, additions, corrections and deletes against an independent current census | Rebuild all rows |
| Changes and reuse | Same authenticated refresh | Reuse only unchanged, verified rows with all dependencies bound to the current cut. Recompute changed or unproven rows |

For each arm, start from equivalent prior state, keep the same released work, timing policy, whole-fleet solver, scope, protections and independent checks. Exercise quiet and high-change shifts. Include a retroactive correction, an explicit deletion, an aircraft entering scope and one leaving it. Reconcile the complete job set, held orders, prior commitments, roster, dated and unknown delivery costs, decision digests, validation coverage, signed manifests and browser values against the full control. Register and retain failed trials. Reject missing revisions, untrusted caches and divergent decisions. A separate verified full export remains available after unusable incremental input. Fail closed if that export cannot be verified.

The primary scale is 135,000 released baseline and written rework orders across 50 aircraft. Any smaller integration control must identify its scale. A pre-shift result requires usable signed-in rows. A query profile, an initial load, the earlier order-only [source exchange](../verified_refresh/README.md) and the [resident worker experiments](../resident_cut/README.md) each answer a narrower question. The three-arm endpoint comparison is pending. No strategy is selected.
