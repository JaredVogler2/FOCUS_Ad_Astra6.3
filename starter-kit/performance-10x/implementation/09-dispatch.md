# 09 · Reduce SQL round trips per checked assignment

[Implementation rules](README.md) · [Original review](../09-dispatch.md)

Implement a guarded SQL path for `DispatchStore.record` in `focus-app/focus/data/dispatch_store.py`. Combine its sequential head checks, lookup, insert and readback into one parameterized SQL batch per action. Keep each action’s transaction and any previously committed prefix of a partially failed request intact.

## Implement the transaction

Leave authorization, whole-team ranking and independent proofs in `focus-app/focus/publication/dispatch.py` unchanged. Preserve `persist_receipt` and its independent readback in `focus-app/focus/validation/stored.py`. Limit this experiment to the database calls inside the SQL branch of `record`.

Prepare a single immutable parameter sequence carrying expected scope, source and plan versions, typed check fields, canonical check bytes and optional repair fields and bytes. Use catalog-resolved table names and bound values. Return one status and the actual stored payloads. Use the existing transaction in `focus-app/focus/data/sql_store.py` so Python can reject a bad result before commit.

```text
for action in authorized request order
    persist and read back the independent proof as today
    construct check and optional repair with existing conflict handling
    within one action transaction execute one batch
        lock source head then executable head in existing order
        return conflict on missing or unequal identity, version or exact scope
        lock the check key and look up its repair
        if absent, insert check and required repair
        select stored check and repair bytes, flag prior versus new
    before commit compare returned bytes and status with expected values
    on error roll back this action and propagate existing error
```

Keep exact binary scope comparison including length. Preserve distinct conflict, missing-readback and changed-content errors. Existing IDs cannot acquire replacement payloads. Keep the 50-action cap and individual dispatch decisions. Work stays O(A) for A actions. Target one SQL execution per record instead of five or six for fresh checks, excluding transaction setup and proof operations. Measure these separately.

## Lifetime and failure

Between shifts retain only static SQL templates. At every request resolve authorization, both cuts, head versions and check time afresh. Retain the fixture path. On unsupported drivers select the original path before writes. On uncertain commit reconcile the original ID and bytes through existing recovery. Never retry a stale head as an allowed action.

## Verify and decide

Run from `focus-app/` including the SQL case on the configured disposable replica.

```sh
python -m pytest -q tests/integration/test_dispatch_actions.py tests/integration/test_dispatch_batch.py tests/integration/test_dispatch_replay.py
FOCUS_CONTRACT_SQL=1 python -m pytest -q tests/integration/test_publication_sql.py
```

Add old/new differential tests with 1, 44 and 50 actions, then two separately authorized requests totaling 51. Move each head mid-request, inject a failed repair insert, replay a duplicate and alter a receipt. Compare persisted prefixes, proofs, ranks, reasons, refusals and latest displayed checks. Require fewer SQL calls and faster checked rows, with observer time reported separately. Disable the option on regression. Keep the prior writer readable against all new records.
