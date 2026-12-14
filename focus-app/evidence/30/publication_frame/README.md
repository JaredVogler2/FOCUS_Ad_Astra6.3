# Strict reads of framed plans

The [plan reader](../../../focus/data/plan_reader.py) checks complete groups of up to 256 rows against the original JSON bytes. The [shared reader](../../../focus/data/dense_snapshot.py) enforces the item limit, key ordering within and across groups, and the existing limit on each encoded row. It compares every key, separator and value inside each group. Branches such as the plan receipt still descend into their individual collections. A partial row or spelling mismatch goes back through the existing per-value checks. Incumbent-only reads still verify the entire envelope.

[Fixed CPU](receipt.json) · [Shared host](shared.json) · [Driver](compare.py) · [Archive checks](test_publication_frame.py) · [Adversarial tests](../../../tests/unit/test_plan_group_validation.py)

## Results

Grouping reduced median parser CPU by **24.2% for the executable publication and 32.6% for the forecast**. The [isolated driver](parse.py) replayed already verified logical bytes through the parser with the complete JSON spelling, ordering and row checks enabled. Framing, domain conversion and validation are outside this isolated comparison. [Parser observations](parse.json) show 14 CPU wins in 16 paired reads.

| Document | Individual CPU ms | Grouped CPU ms | CPU change | CPU wins | Individual wall ms | Grouped wall ms |
| --- | ---: | ---: | ---: | ---: | ---: | ---: |
| Executable publication | 85.742 | 65.027 | -24.2% | 7/8 | 102.751 | 67.179 |
| Forecast publication | 103.001 | 69.425 | -32.6% | 7/8 | 111.953 | 84.737 |

The two complete-reader comparisons below show **84 CPU wins in 128 pairs**. Each row reports medians in milliseconds. CPU change compares the median of each arm. Fixing the process to virtual CPU 3 still allowed other workloads on that CPU. Both runs used a busy host. In the two Python forecast publication comparisons, the grouped reader consumed 8.3% and 6.7% more CPU at the median. Other complete-reader results varied across runs. The largest process high-water mark including setup was 185,740 KiB.

The isolated parser improvement warrants retaining grouping. The evidence does not establish a uniform improvement for the full reader. Repeat with exclusive resources at full density before estimating elapsed time saved in the pipeline.

### Fixed CPU

| Document | Frame code | Individual CPU ms | Grouped CPU ms | CPU change | CPU wins | Individual wall ms | Grouped wall ms |
| --- | --- | ---: | ---: | ---: | ---: | ---: | ---: |
| Executable publication | Python | 480.164 | 361.189 | -24.8% | 7/8 | 481.860 | 363.515 |
| Executable publication | Native | 263.244 | 246.246 | -6.5% | 6/8 | 275.401 | 247.857 |
| Executable candidate | Python | 190.764 | 183.450 | -3.8% | 6/8 | 191.823 | 184.313 |
| Executable candidate | Native | 214.207 | 232.259 | +8.4% | 3/8 | 215.442 | 233.508 |
| Forecast publication | Python | 757.603 | 820.366 | +8.3% | 4/8 | 771.083 | 825.286 |
| Forecast publication | Native | 575.227 | 534.061 | -7.2% | 7/8 | 756.890 | 637.540 |
| Forecast candidate | Python | 442.996 | 427.706 | -3.5% | 6/8 | 463.684 | 477.848 |
| Forecast candidate | Native | 363.274 | 352.582 | -2.9% | 4/8 | 443.075 | 425.660 |

### Shared host without CPU affinity

| Document | Frame code | Individual CPU ms | Grouped CPU ms | CPU change | CPU wins | Individual wall ms | Grouped wall ms |
| --- | --- | ---: | ---: | ---: | ---: | ---: | ---: |
| Executable publication | Python | 829.316 | 784.635 | -5.4% | 6/8 | 1,097.667 | 1,128.645 |
| Executable publication | Native | 568.615 | 438.379 | -22.9% | 6/8 | 691.937 | 464.983 |
| Executable candidate | Python | 443.409 | 404.197 | -8.8% | 5/8 | 515.106 | 502.143 |
| Executable candidate | Native | 192.492 | 169.182 | -12.1% | 5/8 | 193.290 | 174.170 |
| Forecast publication | Python | 1,209.643 | 1,290.225 | +6.7% | 4/8 | 1,492.677 | 1,516.146 |
| Forecast publication | Native | 430.610 | 441.303 | +2.5% | 2/8 | 435.871 | 449.434 |
| Forecast candidate | Python | 311.546 | 305.647 | -1.9% | 5/8 | 312.485 | 328.839 |
| Forecast candidate | Native | 350.695 | 280.489 | -20.0% | 8/8 | 384.477 | 303.868 |

## What remained independent

Each complete-reader measurement decodes a complete candidate or publication from immutable bytes. No plan, digest, validation decision or group crosses read boundaries. Every read checks the frame layout, first-use dictionary, canonical compressed bytes, frame digests and final length and digest. The domain constructor reconstructs the normalized candidate hash. The publication reader also reproduces the entire frame sequence from the typed document and compares each byte. Retaining this last comparison avoids depending on a logical digest alone.

The adversarial tests cover alternate zlib compression of identical data, different frame boundaries, resealed duplicate and unsorted keys, noncanonical scalar spellings, invalid Unicode, item and row limits, and corruption in discarded sections. Other tests force multiple small frames through the complete publication checks and exercise retries on a second cut.

## Workload and limits

Two synthetic aircraft shared 860 released jobs, 1,864 phases and 3,014 edges. The driver forced the large-cut frame encoding on the small workload. All publications fit in one 8 MiB frame. It kept the search clock fixed, with zero improvement moves and CP-SAT disabled. The Python scheduler generated both decisions. One trial used Python frame operations. The other explicitly enabled the protocol 3 Rust token operations for both readers. The ordinary application still uses its prior native dispatch settings.

One untimed pair preceded eight measured pairs in alternating order for each document and mode. Garbage collection and complete output equality checks occur outside the timers. Before measurement, the full FINAL, DETACHED and READBACK receipts had to agree across the individual reader and both grouped modes, with no violations or required skips. The READBACK exercise bound a synthetic stage identifier to the same in-memory publication. It performed no SQL staging. Timers exclude scheduling, constraint validation, database calls, signing and display. These samples cannot establish a 50-aircraft deadline.

## Reproduction

Run in the application directory using the locked Python 3.12 environment and protocol 3 native wheel. Select an available CPU for the fixed run. Compare each new receipt with the recorded one using the workload counts, candidate and document checks and decision digests. Hardware, revision details and timings may change.

```sh
PYTHONHASHSEED=42 nice -n 6 python -B -m evidence.30.publication_frame.compare > /tmp/publication-frame-shared.json
PYTHONHASHSEED=42 taskset -c 3 nice -n 6 python -B -m evidence.30.publication_frame.compare > /tmp/publication-frame-fixed.json
PYTHONHASHSEED=42 taskset -c 3 nice -n 6 python -B -m evidence.30.publication_frame.parse > /tmp/publication-frame-parse.json
python -m pytest -q evidence/30/publication_frame tests/unit/test_plan_group_validation.py tests/unit/test_plan_batches.py tests/unit/test_dense_group_validation.py tests/unit/test_dense_reader_speed.py tests/unit/test_dense_snapshot.py tests/integration/test_plan_wire.py tests/integration/test_incumbent_publication_reader.py tests/integration/test_graph_publication.py tests/integration/test_publication_serializer.py tests/integration/test_validation_artifact.py tests/native/test_token_restore.py
```
