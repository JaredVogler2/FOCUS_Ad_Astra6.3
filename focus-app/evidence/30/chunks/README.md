# Streaming canonical inventory records

Eight alternating pairs compared `canonical_chunks` plus SHA-256 with the Python implementation at `d77b36bbfd6d2e6f8ece6a2d2bfb76e4ecf9b6b1`. Across six synthetic sections, all 6,594,070 bytes and every chunk boundary matched the earlier encoder. Each timed run also checked its digest against `canonical_bytes`. These measurements cover serialization only. They do not establish fleet runtime, schedule quality, admission or publication performance.

| Section | Rows | Before CPU ms | After CPU ms | Reduction | Before / after traced peak B |
|---|---:|---:|---:|---:|---:|
| Census dictionaries | 2,048 | 44.97 | 39.25 | 12.7% | 353,326 / 303,790 |
| Work phases with role demands | 2,048 | 81.81 | 57.14 | 30.1% | 1,278,382 / 1,278,366 |
| Same-line dependency edges | 6,138 | 91.67 | 70.54 | 23.0% | 347,038 / 332,678 |
| People with source sets | 2,048 | 35.51 | 30.35 | 14.5% | 285,710 / 285,710 |
| Pool members with minute windows | 2,048 | 44.13 | 34.81 | 21.1% | 460,902 / 393,142 |
| Job-ID map of nested records | 2,048 | 34.23 | 29.43 | 14.0% | 255,240 / 187,032 |

CPU numbers are medians. Each peak is from a separate `tracemalloc` pass on prebuilt inputs. [Raw results](results.json) include each CPU and elapsed observation, measured file hashes, chunk counts, output hashes and a separate cProfile run over the combined sections. The complete comparison process peaked at 39,620 KiB RSS on shared Linux with CPython 3.12.14, a Xeon Platinum 8573C, a four-CPU quota and 16 GiB memory limit. Timing varies with host load.

## What changed

The prior combined profile made 333,746 calls to `prepare`, including repeated scalar dispatch for every dataclass field. The updated implementation made 96,250. A stream-local cache keeps at most 128 validated class layouts. It reuses field names while reading each value anew. Common exact scalar fields avoid recursive calls. Empty immutable tuples and exact integer pairs go directly to the JSON encoder after size checks. The encoder still charges long keys and values, normalizes nested types, rejects invalid input and uses the original sort and encoding rules.

## Reproduce

Run from `focus-app` with the verification environment and the base commit available locally. The [script](compare.py) loads the old codec from Git, generates the same synthetic typed records for both encoders and uses a batch of 256. It does not need a stored snapshot, a server or a native extension.

```bash
PYTHONHASHSEED=0 .venv/bin/python -B -m evidence.30.chunks.compare > /tmp/focus-chunks.json
.venv/bin/python -m pytest -q tests/unit/test_inventory_chunks.py tests/unit/test_canonical_chunks.py \
  tests/unit/test_domain_codec.py tests/unit/test_plan_projection.py tests/unit/test_snapshot_streaming.py \
  tests/unit/test_dense_snapshot.py tests/unit/test_shared_digests.py tests/unit/test_section_codec.py
```
