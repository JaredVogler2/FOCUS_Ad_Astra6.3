# Incremental master orders

This opt-in experiment uses synthetic `master_task_list` exchanges and a local
SQLite database. It issues no staging receipt and does not start the scheduler.
The existing production path stays unchanged.

## Producer contract

1. Supply one complete baseline ordered by numeric line and UTF-16LE bytes of
   the shop order identifier. That pair must be unique. Use the registered
   canonical row format in [order_delta.py](order_delta.py), one row per line
   with a final LF.
2. At each later cut, send one net change per affected key in the same order.
   Each change has exactly `op`, `line`, `soi`, `before_sha` and `row`.
   `INSERT` takes a null before hash. `UPDATE` and `DELETE` require the
   previous row's SHA-256 excluding the LF. Send the complete new row except
   on deletion, where `row` is null. A key change is a deletion and an insertion.
   An empty change file is a heartbeat that still requires confirmation.
3. Independently confirm each complete cut. A full manifest has exactly
   `dataset`, `scope`, `cutoff_utc`, `rows` and `content_sha`. A change
   manifest also has `base_cutoff_utc`, `base_sha` and `changes_sha`.
   File hashes include every LF. The row count and content hash always refer
   to the **full resulting census**. The CLI checks SHA-256 of the exact
   manifest bytes against a trusted digest supplied through a separate
   producer channel. The Python functions expect already authenticated
   confirmations. Computing both from an untrusted download provides no
   authentication.

## CLI

Run from the app directory. Supply the files and trusted digests from a
synthetic producer such as [the mixed-change experiment](../evidence/30/delta_next/mixed.py).
The reconciliation manifest is a separate full-census confirmation.

```bash
scope='SITE=DEMO;PROGRAM=787'
python -m tools.order_history initialize --db orders.sqlite --scope "$scope" \
  --cutoff-utc 2026-10-26T09:40:00Z --prior prior --confirmation base.json \
  --confirmation-sha "$BASE_MANIFEST_SHA"
python -m tools.order_history apply --db orders.sqlite --scope "$scope" \
  --cutoff-utc 2026-10-27T09:40:00Z --changes changes --confirmation delta.json \
  --confirmation-sha "$DELTA_MANIFEST_SHA"
python -m tools.order_history reconcile --db orders.sqlite --scope "$scope" \
  --cutoff-utc 2026-10-27T09:40:00Z --confirmation independent.json \
  --confirmation-sha "$FULL_MANIFEST_SHA"
python -m tools.order_history export --db orders.sqlite --scope "$scope" \
  --cutoff-utc 2026-10-26T09:40:00Z --output baseline-verified.ndjson
```

Each version is valid from `valid_from_utc` inclusive to `valid_to_utc`
exclusive. A null end identifies the current version. Deletion closes the
last version. Reappearance starts a new one.
Times indicate when the producer first confirmed the state. Late corrections
retain the original source clocks and cannot rewrite an earlier observation.
Export between cuts returns the last confirmed state, with its actual cutoff.
Export outside the observed range is rejected.

Only changed rows cross the exchange after initialization. Every apply streams
the ordered local census to verify the producer's full SHA-256 before commit.
It avoids a full JSON reparse and replacement file. The local scan still costs
time as history grows. Use export only when a consumer needs a full file.
On a stale base, missing interval, digest mismatch or invalid row, the update
rolls back. Obtain the missing confirmed interval or initialize a separate
history from a fresh trusted census. A timestamp filter alone can miss
deletions and backdated corrections.
