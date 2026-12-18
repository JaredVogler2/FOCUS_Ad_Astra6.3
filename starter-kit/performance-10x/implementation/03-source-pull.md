# 03 · Combine verified order refresh with single-pass SQL capture

[Implementation rules](README.md) · [Original review](../03-source-pull.md)

Implement two independently selectable synthetic experiments. First reduce the volume of master orders exchanged with the loader. Then eliminate repeated row serialization during SQL capture. Measure each independently and together, including the producer’s cost of confirming completeness.

## Prepare versions between shifts

Reuse `initialize`, `apply` and `reconcile` in `focus-app/tools/order_history.py` and the sorted edit contract in `focus-app/tools/order_delta.py`. Retain a protected base per scope and source generation. Store the producer revision range, capture time, schema fingerprint, prior digest and authenticated confirmation of the target census. Use the existing line and order key and before-image hashes. Collect corrections by observation order even when business dates move backward.

At cutoff freeze one upper revision per feed bound to one consistent cut. Count any target-specific preload from its first pull. For orders, verify the base, ordered inserts, updates, explicit deletes and an independently calculated full-census count and digest. Keep completed anchors, reopened work and future station loads. Require a complete current export on missing history or an unverified base. Block promotion if no trusted reconstruction exists. Preserve full reads for every other feed. The local history tool cannot certify a stage receipt.

## Encode at capture

Add a private capture sink for the SQL path of `capture_all` in `focus-app/focus/data/acquisition.py` when callers discard captured rows. Retain the existing landing snapshot transaction, dataset ordering, derived-input dependencies and independent journal readback. Keep the original reader for unsupported sources.

```text
for batch in ordered source cursor:
    for raw in batch:
        row, issues = canonical_row(raw, ordinal)
        check projection and issues with existing rules
        line = row_bytes(row) + LF
        digest.update(line)
        gzip_spool.write(line)
        update freshness, receipt counters and ordinal
verify producer count and source metadata
persist compressed capture through the existing repository
```

Use `SqlDatasetReader.capture` in `focus-app/focus/data/datasets.py` and `RowHasher` in `focus-app/focus/data/source_values.py` as controls. Factor a byte-emitting path that retains column validation. Preserve the watermark versus row-clock distinction in `focus-app/focus/data/freshness.py`. Match `persist` in `focus-app/focus/data/capture_journal.py` for empty inputs, failure classification, gzip settings and receipt bytes. Bound and clean up private spill files on every exit. Include the final compressed parameter, validation buffers and issue records in peak memory.

For N orders and D changes, budget indexed updates of O(D log N) plus a full ordered census scan. Capture remains linear in input bytes.

## Run from `focus-app/`

```sh
python -m pytest -q tests/unit/test_order_history.py tests/unit/test_order_delta.py tests/unit/test_capture.py tests/unit/test_verified_capture.py tests/unit/test_source_encoding.py
```

On the configured disposable replica also run `FOCUS_CONTRACT_SQL=1 python -m pytest -q tests/integration/test_source_readers.py`. Inject same-count substitutions, stale revisions, truncation and backdated changes. Require identical canonical bytes, freshness, gaps and decisions under fixed clocks. Keep a variant only when it improves total capture time without shifting latency upstream or increasing peak memory. Disable both experiments to resume full capture from the last trusted generation.
