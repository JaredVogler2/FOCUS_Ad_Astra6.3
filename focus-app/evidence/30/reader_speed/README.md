# Dense JSON reader comparison

For the seven synthetic collections together, median CPU time fell from **28.827 to 25.398 ms** (11.89%). The revised reader was faster in 19 of 24 alternating pairs. Peak process RSS including extraction was 79,532 KiB. Each collection contributes exactly 256 rows regardless of its total size in the real cut. This is a local parser measurement. It cannot establish full-fleet hydration or end-to-end shift timing.

| Collection | Original median ms | Revised median ms |
| --- | ---: | ---: |
| Census jobs | 1.939 | 1.635 |
| Duration estimates | 4.501 | 3.944 |
| Graph edges | 3.133 | 2.783 |
| Pool members | 2.697 | 2.312 |
| Job requirements | 6.369 | 5.714 |
| Inspection triggers | 3.986 | 3.418 |
| Quality phases | 5.314 | 4.854 |

The [recorded comparison](results.json) measures reader construction, incremental decoding, ordered collection traversal and canonical byte checks. Both implementations reproduce every original collection byte. A separate profile counted 2,567 calls to the exact canonical encoder in each reader. Calls to the Python duplicate-key hook fell from 4,995 to 22. A split row can require another parse, so JSON decoder calls rose from 2,570 to 2,573. Sample extraction, framing, domain conversion, signing, validation and publication are outside the timed region.

## Correctness

For a complete value, the parser accepts the decoded object only if its canonical UTF-8 encoding exactly reproduces the input slice within the existing row limit. A duplicate key cannot survive that check, even when spelled with different JSON escapes. On a mismatch, decoding error or incomplete input the reader discards the attempted value and retries the previous strict parse at the same position before requesting more bytes. This preserves diagnostic priority when a duplicate precedes a malformed value or a damaged later frame. Collection-level key ordering and all source limits still apply.

A separate regression exposed an empty text fragment when an incremental UTF-8 decoder received only leading bytes at a frame boundary. The reader now waits for the continuation. The final decoder flush still rejects incomplete characters. The [tests](../../../tests/unit/test_dense_reader_speed.py) cover all split positions for malformed rows, skipped sections, oversized values, duplicate keys and independently checksummed V2 and V3 frames with valid, invalid and truncated UTF-8.

## Reproduce

Use the existing [synthetic V2 sizing frames](../snapshot50/README.md#reproduce) and run from `focus-app`. The script loads only the original reader module from the named commit using `git show`. The earlier extraction of the framing encoder into `focus/framing.py` is outside the measured path. The same current codec runs both variants. Its hash matches the baseline. One untimed warm-up precedes the recorded pairs. The original reader runs first in odd pairs. Sample SHA-256 values are checked against the [pinned input measurements](../snapshot50/typed30paths.json).

| Source | SHA-256 |
| --- | --- |
| `focus/data/dense_snapshot.py` at `c81bb154b2cf80e926c3a3d5842c39cc840ef723` | `7f573b9083f32bd49fc22a7fab1a1f21062efec934530c46aba124642bc8fbaf` |
| Revised `focus/data/dense_snapshot.py` | `c29955cc333c0ed3cba1d863aa4a12c45c45f0903b425b94e27fb1cf2bde4324` |
| Shared `focus/codec.py` | `fbfd0b01a01a9dbe541b83f65d15b1a3fc3f66d3d2130d0d12016c3ab122f263` |

```bash
(ulimit -v 435000 && PYTHONHASHSEED=42 nice -n 12 .venv/bin/python -B \
  -m evidence.30.reader_speed.compare /tmp/measure30/50)
.venv/bin/python -m pytest -q tests/unit/test_dense_reader_speed.py \
  tests/unit/test_dense_snapshot.py tests/integration/test_dense_staging.py \
  tests/integration/test_plan_wire.py
```
