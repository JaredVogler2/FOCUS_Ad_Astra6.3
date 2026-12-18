# 08 · Prepare display rows once per signer attempt

[Implementation rules](README.md) · [Original review](../08-publication.md)

Implement an opt-in path for a fresh SQL publication. Eliminate the second normalization and sort inside the signer. Leave staging, receipt validation, signature authority, human approval, recovery and independent readbacks unchanged.

## Build the change

In `focus-app/focus/publication/service.py`, change `Publisher._accept` and `_project` to share a private prepared object for this attempt. Today `projections.manifest` calls `projection_sha`, then `Plans.write_read_model` calls `_rows` again. Both paths materialize the six tables.

In `focus-app/focus/data/plan_store.py`, extract the validation and ordering rules from `_rows` into a single builder. Represent a prepared table as its ordered column names and immutable tuples of typed scalar values. Keep an immutable tuple of tables plus scope, plan ID, stage SHA, policy SHA and counts. Construct it only through the validating builder. Reject missing or duplicate keys, unexpected columns, invalid crew references and incorrect plan IDs. Preserve decimal quantization and explicit SQL nulls.

```text
prepared = validate_and_order(model, binding)
proposal = digest(fresh_row_iterators(prepared))
accept_with_existing_checks(proposal, frozen_goals)
inside existing projection transaction
    require binding matches this accepted plan
    require digest(fresh_row_iterators(prepared)) matches accepted SHA
    check existing manifest under existing locks
    if absent, insert bounded rows then signed counts and manifest
verify persisted tables as signer before finalizing
verify independently as application through existing pipeline
```

Use the canonical stream in `focus-app/focus/data/publication_projections.py` and the row and byte limits of `bulk_insert` in `focus-app/focus/data/sql.py`. Give the digest and writer separate iterators. Retain the small aircraft outcome group for delivery observations. Release large temporary groups as soon as their consumers finish. Expect one sort per table of size N at O(N log N), linear repeated hashing and O(N) retained rows. Measure peak memory during conversion.

## Lifetime and recovery

Between shifts retain schema metadata only. Construct fresh data after verifying the current staged artifact. Discard on any conflict, exception, retry or worker exit. Use the original path for restoration, replay and unsupported stores. On a mismatch fail closed. After an uncertain commit, reconcile using existing durable records.

## Verify and decide

Run from `focus-app/` with the disposable SQL replica configured for SQL cases.

```sh
python -m pytest -q tests/integration/test_publication_service.py tests/integration/test_publication_projections_store.py
FOCUS_CONTRACT_SQL=1 python -m pytest -q tests/integration/test_publication_sql.py
```

Add paired tests for empty groups, 255/256/257 rows, decimal boundaries, tampered rows with unchanged counts, stale heads and crashes immediately after acceptance or projection commit. Compare manifest bytes, signed envelopes, frozen goals, stored rows and delivery history under fixed inputs. Require one preparation per fresh plan and lower signer elapsed time without a peak-memory or cut-to-display regression. Disable the option on failure. Retain the existing storage format throughout.
