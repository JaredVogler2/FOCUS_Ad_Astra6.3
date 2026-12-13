# Standalone section compression for synthetic snapshot data

[Implementation](../../../focus/data/section_codec.py) · [Tests](../../../tests/unit/test_section_codec.py) · [Measurement](measure.py) · [Receipt](result.json)

The opt-in V2 section codec restored all **114,251,902 bytes** of synthetic line 1301 twice from the same **7,155,199-byte** canonical JSON frame. This saves 93.74% including Base64 and frame metadata. Each pass compared all 218 output chunks with the original bytes, checked EOF and rehashed the output. A separate process checked the same frame and streamed the same SHA-256 without a reference tree. This module has no application callers. The existing snapshot format, IDs and scheduling behavior are unchanged.

## Scope of the measurement

The source is line 1301 from the [prior fifty-line inventory experiment](../scale/README.md), with 7,500 jobs, 15,008 phases and 25,874 phase edges. The benchmark checks the archived V1 digest before measuring. It encodes a single complete line as one section for a stress test. The earlier lab encoding for this line used 6,768,460 bytes. This format adds stricter validation and uses different packing rules.

| Operation | First wall / CPU seconds | Repeat wall / CPU seconds |
| --- | ---: | ---: |
| Encode | 10.41 / 10.40 | 17.53 / 14.30 |
| Validate, stream, hash and compare | 7.83 / 7.61 | 7.03 / 6.86 |

The isolated verification worker used **78,252 KiB peak RSS** and 8.44 elapsed seconds under a 256 MiB address-space limit. Its baseline after reading the frame was 21,620 KiB peak RSS. The benchmark parent held the uncompressed V1 reference and parsed tree, reaching 545,876 KiB peak RSS before encoding. The process high-water mark stayed at that level during both passes. These are Linux process measurements on a shared host. The timings start from memory after input restoration and exclude parent-worker transfer. The cost of serially encoding and checking fifty similar frames would consume roughly 900–1,060 CPU seconds by linear extrapolation alone. This motivates measuring concurrent processing, avoiding duplicate work and considering a compatible native implementation.

Multiplying the measured frame size by 50 gives 357,759,950 bytes before root metadata, shared sections and evidence. This sensitivity estimate covers fifty copies of one aircraft. A joined fleet cut has variable line sizes and shared data. The 512 MiB parent envelope, acquisition budget and 900-second end-to-end requirement remain unverified by this experiment. There is no new pull, solve, schedule validation, typed rehydration, SQL readback, publication, performance grade or display here.

## Wire format

The root object uses the application's exact sorted JSON encoding. It contains only `codec` equal to `focus-section-2`, `schema_version` equal to integer 2, `packed` in standard padded Base64, `packed_sha256` over decoded packed bytes, `raw_bytes` and `raw_sha256` over the canonical source UTF-8. The identity of the entire frame is the lowercase SHA-256 of those root bytes. The expected identity must come from a trusted owner. Embedded hashes alone detect accidental damage. They can be replaced with a substituted frame.

The encoder reads complete tokens from `focus.codec.canonical_chunks`. Structural prefixes are JSON punctuation and keys matching `[A-Za-z_][A-Za-z_0-9]{0,47}` including the colon. Every other key is a regular string token. A scalar plus its preceding prefix forms an event. Any final controls become a tail, including when all containers are empty. All scalar references preserve the exact token bytes, so Boolean, integer, null, string, Unicode normalization and decimal scale follow the existing codec. No text is clipped.

The packed representation uses unsigned little-endian integers, with 32-bit fields unless indicated.

1. Three counts give distinct scalar tokens, distinct prefixes and total events. Scalar and prefix indices are zero-based in first encounter order.
2. Each distinct scalar has one tag byte. A zero tag precedes its length and exact UTF-8 token. A quoted 64-character lowercase hex digest with optional prefix matching `[A-Z0-9]{1,12}-` always uses a tag of one plus prefix length, followed by raw prefix bytes and the 32 digest bytes. Reconstruction restores both quotes.
3. The prefix table and single tail each use length followed by exact bytes.
4. When events exist, one integer series carries the prefix order. A series for each prefix in index order contains its scalar indices. The number of entries must match the occurrences in the order series.
5. A series header has count, width (one byte), local symbol count, block length (one byte) and tile count. Constant series have zero width and store the repeated index in the symbol count field. A nonconstant series uses 1, 2 or 4 bytes per index, choosing the smallest width that fits. A local table, if present, lists global indices in first encounter order. The local candidate is only considered when it narrows the width.
6. For 128 or more entries, the encoder also tries tiles of 8 and 24 indices, padding the final tile with zeroes. The series body after any local table is either the raw indices or the distinct tiles in first encounter order followed by tile indices at minimum width. The shortest eligible encoding wins. Ties prefer global, then raw, then blocks of 8 and 24 in that order. The reader reconstructs each bounded series and compares its canonical representation byte for byte.

## Read and integration contract

Use `iter_decoded(frame, expected_sha256=trusted_digest)` for large values. Before the first chunk it checks header shape, all budgets, both hashes, references, lengths, dictionary order, key order, grammar and completeness. Individual scalar parsing and a bounded stack check the logical JSON without materializing the expanded tree. It then replays verified bytes in chunks of at most 512 KiB. Chunk boundaries can split UTF-8 characters or tokens. `decode_section` joins those chunks and materializes a plain JSON tree for smaller sections. Domain types still need typed validation by the owning schema.

`Limits` defaults cap each frame at 32 MiB packed JSON and 160 MiB expanded, 1 MiB per scalar or prefix, 250,000 distinct tokens, 4,096 distinct prefixes, 5 million events, 1 million containers and depth 96. Trusted callers can tighten these caps. They bound representation sizes, and intermediate Python objects also consume memory. The encoder expects application values and uses the shared canonical writer, which can materialize the largest scalar before its size is checked. Frame readers must bound input reads before passing bytes to the codec.

A future V2 root needs its own cumulative counts, byte budgets, ordered section ranges, scope, source, cutoff, policy, revision and cross-section identity checks before consumption. Preserve all existing V1 readers. Verify typed records, projections, shared constraints and immutable snapshot ownership separately. The section checks alone cannot establish those properties.

## Reproduce

From `focus-app` on Linux using the project verification environment, regenerate the synthetic input only if the ignored local cache is missing. The benchmark uses only the first line and writes its receipt to stdout.

```sh
export PYTHONHASHSEED=0 OPENBLAS_NUM_THREADS=1
.venv/bin/python -B -m evidence.20.scale.fleet 1301 1301
.venv/bin/python -B -m evidence.20.sections.measure > /tmp/focus-sections.json
.venv/bin/python -B -m pytest -q tests/unit/test_section_codec.py tests/unit/test_phase_codec.py tests/unit/test_domain_codec.py tests/unit/test_snapshot_builder.py tests/unit/test_snapshot_store.py tests/unit/test_snapshot_streaming.py tests/unit/test_snapshot_replay.py
```

Compare hashes, counts and sizes with the archived receipt. CPU, elapsed time and RSS vary with the host. The tests include generated nested values, typed scalars, signed integer boundaries, static and dynamic keys, chunk independence, size limits in both directions, re-sealed corrupt bodies and refusal before releasing even one byte.
