# Large snapshot and plan transport

On the 58,268,321-byte synthetic sample, gzip level 3 took **279 ms of CPU**, down from **1,232 ms** at level 9. The compressed output grew by **1,514,941 bytes** (17%). Level 1 saved only another 15 ms on this sample and produced 327,079 more bytes. Level 3 was also the fastest on the middle sample. The application uses level 3 for raw payloads of at least 1 MiB and retains the previous gzip default for smaller inputs. The threshold limits the change to large transfers.

The compression setting affects transport only. The canonical UTF-8 bytes, SHA-256 identity, timestamp of zero in the gzip header, single-member rule, CRC check, byte comparisons and caller-specified decompression limits remain in force. An oversized **raw** payload will still fail. This change does not remove the 512 MiB default raw limit for snapshots and plans or reduce their in-memory representation. It trades extra stored bytes and network traffic for lower compression CPU.

## Measurements

On 2026-12-13, with Python 3.12.14 and zlib 1.3.2, four trials per level rotated the starting level to vary the order. Each cell reports median process CPU milliseconds and compressed bytes. The timer covers only `gzip.compress`. Every trial passed bounded hash verification and exact byte readback.

| Input | Raw bytes | Level 1 (ms / bytes) | Level 3 (ms / bytes) | Level 6 (ms / bytes) | Level 9 (ms / bytes) |
| --- | ---: | ---: | ---: | ---: | ---: |
| Synthetic candidate | 1,820,884 | 7.65 / 336,863 | 8.38 / 326,590 | 19.64 / 287,638 | 37.44 / 279,460 |
| Array of 8 copies | 14,567,081 | 72.48 / 2,693,296 | 67.01 / 2,611,669 | 161.15 / 2,298,300 | 309.85 / 2,232,989 |
| Array of 32 copies | 58,268,321 | 263.64 / 10,773,102 | 278.83 / 10,446,023 | 635.43 / 9,191,637 | 1,232.12 / 8,931,082 |

The [synthetic executable candidate](../worker-50.json) contains 700 jobs and 997 assignment segments across 50 aircraft. The larger inputs repeat its bytes in JSON arrays to test transport. They do not represent larger valid plans. The trial measures local compression CPU only. It excludes SQL, network, production data, scheduling and publication.

A separate single observation on a synthetic 50-aircraft template snapshot (12,121,639 raw bytes, `focus.simulation.scheduler_benchmark.load_cut`) yielded 37.83 ms / 1,621,571 bytes at level 1, 40.50 ms / 1,594,750 bytes at level 3, 106.42 ms / 1,403,028 bytes at level 6 and 197.63 ms / 1,382,707 bytes at level 9.

| Input | SHA-256 of raw bytes |
| --- | --- |
| Candidate | `5c7d205b70945ec28d621e9fb39a950e6675303d029449ecfc6307cd72e3a1c5` |
| Array of 8 | `6bbdad40268a103babdedd22144b72c9d947716199592169fb5b3e0adaa5b65a` |
| Array of 32 | `783291c4cc749197e8e06903b7f3888f52d3d42bcd8d2b17928dc0c58b1b21fd` |
| Snapshot | `ad2ecb470e940a7ddd34b587479db3f0dc3d34d4b194fa1e4f02fb13fcb210b1` |

## Reproduction

Run from the application directory in its virtual environment. If the original synthetic export is unavailable, `python -m evidence.15.worker_trial --export /tmp` generates a fresh candidate. A new worker receipt can change the digest and sizes. Match the input SHA-256 before comparing byte counts.

```sh
python - <<'PY'
from collections import defaultdict
from hashlib import sha256
from pathlib import Path
from statistics import median
from time import process_time_ns
import gzip
import sys
import zlib

from focus.data.payloads import decode_gzip, verify_readback

base = Path("/tmp/s15workplan.json").read_bytes()
print(sys.version.split()[0], zlib.ZLIB_RUNTIME_VERSION)
for n in (1, 8, 32):
    raw = base if n == 1 else b"[" + b",".join([base] * n) + b"]"
    digest = sha256(raw).hexdigest()
    print(n, len(raw), digest)
    samples = defaultdict(list)
    sizes = {}
    levels = (1, 3, 6, 9)
    for offset in range(4):
        for level in levels[offset:] + levels[:offset]:
            start = process_time_ns()
            blob = gzip.compress(raw, compresslevel=level, mtime=0)
            samples[level].append((process_time_ns() - start) / 1e6)
            assert sizes.setdefault(level, len(blob)) == len(blob)
            assert decode_gzip(blob, digest, max_bytes=len(raw)) == raw
            assert verify_readback(blob, raw) == raw
    for level in levels:
        print(level, sizes[level], round(median(samples[level]), 2))
PY
```

`python -m pytest -q tests/unit/test_large_payloads.py tests/unit/test_sql_payloads.py tests/unit/test_snapshot_builder.py` passed all 45 tests, including boundary selection, legacy replay, exact multibyte content, corruption, concatenated members, mismatched digests and size limits. Ruff lint and format checks passed on both changed Python files.
