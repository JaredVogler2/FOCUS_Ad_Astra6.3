# Rust encoding of the initial fixture snapshot

The measured full-density run at `9e36c37` spent [150.324 s building a snapshot and 144.657 s preparing projection rows and hashes](../dated/50/admitted.json). Both steps include work outside the encoder. This experiment isolates two inputs on a shared four-vCPU Linux host. It does not measure the original fleet again.

The existing protocol-3 Rust extension now handles JSON for normalized groups of a new dense fixture and for scalar SQL projection rows on the initial manifest. Typed field validation, ordering, UTF-16 lengths, exact integer bounds, hashing and framing remain in the Python reference path. Unsupported values return to Python. The producer is scoped to an explicit native benchmark with a fresh fixture. The default pipeline, sealed recovery, independent JSON readback, publication, and solver do not use this encoder.

## Paired measurements

The [comparison](compare.py) alternated eight pairs after one warmup. Each sample includes the same input normalization, output assembly and Python checks. The first case uses the [six typed inventories](../chunks/README.md), the second the [five scalar table layouts](../manifest_next/README.md) from one dated synthetic line. The manifest test includes sorting, SQL type checks, duplicate detection and hashing of every row. The native variant uses the same CPU optimization for unchanged fields as the control.

| Operation | Median process CPU, Python → Rust | Median elapsed, Python → Rust | CPU wins |
| --- | ---: | ---: | ---: |
| Write 6,594,131 bytes in 64 batches | 271.915 → 209.938 ms | 338.370 → 268.047 ms | 7 / 8 |
| Construct a manifest for 42,688 rows | 622.072 → 477.079 ms | 638.422 → 485.603 ms | 8 / 8 |

Every byte of the inventory and the entire manifest matched. Median CPU fell **22.8%** and **23.3%**. [Raw observations](paired.json) include source hashes, wheel protocol, exact invocation counts and peak RSS of 429,884 KiB including setup. Neither savings figure applies to all of acquisition, the real SQL driver or the schedule. Production verification is outstanding.

## Reproduce

[Build the wheel](../../../docs/execution/NATIVE_DECISION.md#reproduction) in the verification environment, then run from `focus-app/`.

```sh
(ulimit -v 760000 && PYTHONHASHSEED=42 python -B -m evidence.30.encode_next.compare > /tmp/paired-encoding.json)
python -m pytest -q tests/native/test_initial_encoding.py tests/native/test_benchmark_dispatch.py \
  tests/native/test_codec.py tests/unit/test_canonical_chunks.py tests/unit/test_inventory_chunks.py \
  tests/unit/test_dense_snapshot.py tests/unit/test_scalar_manifest.py tests/unit/test_fixture_projection_fastpath.py \
  tests/unit/test_projection_manifest_speed.py tests/bench/test_dated.py
```

The [tests](../../../tests/native/test_initial_encoding.py) distinguish a declined batch from a malformed result, reject an incorrect but plausible manifest during readback, check nested scope cleanup and prevent timing comparisons across different encoder configurations. Existing receipts keep their original counter format. The real-wheel suite passed 254 tests.
