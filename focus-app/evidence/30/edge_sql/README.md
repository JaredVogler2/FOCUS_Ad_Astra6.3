# Sending one copy of repeated dependency evidence

**Keep the direct SQL writer.** The smaller batches transferred 47.7% fewer JSON bytes for 22,004 dependencies. Median elapsed time increased from 2.356 to 2.809 seconds. Adding an explicit sort brought the median to 2.523 seconds. Neither variant beat the existing writer consistently.

[Measurements](receipt.json) · [Comparison](compare.py) · [Checks](test_edge_transport.py) · [Earlier two-cut experiment](../edge_next/README.md)

| OPENJSON input | JSON bytes | Batches | Median elapsed s | Median driver s | Median worker CPU s |
| --- | ---: | ---: | ---: | ---: | ---: |
| Direct | 18,344,928 | 5 | 2.356 | 2.149 | 0.910 |
| Shared evidence | 9,595,008 | 3 | 2.809 | 2.435 | 0.919 |
| Direct, ordered by edge ID | 18,344,928 | 5 | 2.352 | 2.161 | 0.917 |
| Shared evidence, ordered by edge ID | 9,595,008 | 3 | 2.523 | 2.131 | 0.949 |

## How the trial worked

One synthetic aircraft had 4,688 visible jobs, 10,248 phases and 22,004 dependencies. The worker still received the complete source. Within a batch it shared identical text before and after one integer source ordinal, preserving the exact ordinal for each edge. A total of 16,256 rows used this path. Rows without an eligible ordinal retained their entire text. The index lasts one batch, with up to 256 entries. Each batch fits 4 MiB and 10,000 edges. SQL Server assembled the original evidence field with a left hash join. No prior snapshot, cross-aircraft predecessor or schema change was needed.

The [earlier file study](../edge_next/README.md) also reused almost all of the previous day's edge structure. This SQL trial tests only repetition inside the current batch, which works on the first cut. It measures the cost of reconstructing and indexing the original typed rows. The JSON totals exclude transport framing and the bound snapshot ID.

A restricted worker on a disposable SQL Server 2022 wrote each variant four times, rotating the order across four rounds. The timer includes preparing the rows, authenticated binary transfer, SQL execution and checking the response. Driver time falls inside elapsed time. Worker CPU excludes the database. The host was shared. This study cannot establish full-fleet latency or predict transfer times over the company network.

All 16 complete typed reads matched the manifest digest. The worker checked the transaction ID, depth, role, session, transaction health and zero remaining rows after each savepoint rollback. Verification and rollback were timed separately. The ordinary source path then committed 109,688 rows in 45 batches and verified the stored cut. Peak worker RSS was 422 MiB. The trial used the synthetic native extension and forced the large-input encoders. No scheduling, publication or live data was involved.

## Reproduce

From the application directory with the locked Python environment, [protocol 3 extension](../../../docs/execution/NATIVE_DECISION.md#reproduction), Docker and a free local port 16393, use a new output directory. Offline tests cover reconstructed text, large and multiple ordinals, Unicode, SQL paths, cancellation, batch bounds and the archived timings.

```sh
bash evidence/30/edge_sql/run.sh /tmp/focus-edge-check
python -m pytest -q evidence/30/edge_sql evidence/30/typed_sql
```
