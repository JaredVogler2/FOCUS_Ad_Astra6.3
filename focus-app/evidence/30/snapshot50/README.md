# Full-density snapshot sizing and integrity

The [failed benchmark](../production/50/python.failure.json) stopped at admission. This separate synthetic diagnostic identifies the size guard, builds the new representation from the same logical data and checks all the frames. It stops before sealing, projection storage, scheduling or publication. It does not count toward either required timed run.

## Results

The [source progression](progress.jsonl) and [frame checks](checked.json) cover 50 aircraft with 225,000 baseline and 150,000 rework jobs, 270,000 open, seed 2601027. All 47 frames reconstructed in order with unchanged logical SHA-256. The [independent encoder](independent.py) produced the same V2 and V3 wire hashes in a separate process. The [cross-check](independent.json) also verified that the application decoder restored every local dictionary byte.

| Representation | Bytes | Result |
| --- | ---: | --- |
| Canonical job, constraint and evidence document | 4,699,515,131 | Within the 8 GiB expansion bound |
| V2 with block-local dictionaries | 576,974,888 | Exceeds the 512 MiB guard at block 44 |
| V3 with bounded reuse across blocks | 393,077,416 | 137.13 MiB spare, 31.87% smaller than V2 |

Only the transport changes. Each literal carries a complete 32-byte digest. Repeated values may refer to an occupied slot only after comparison of all 32 bytes. When two different values share a prefix, the second writes a new literal and replaces the slot. The window holds at most 4,194,304 slots of 33 bytes, 132 MiB per writer or reader. Empty, out-of-range, incomplete and noncanonical references are refused. The reader checks frame order, exact token stream, compressed bytes, size, actual dictionary contents and hashes.

The [alternative size trial](alternatives.json) counted 9,179,482 local dictionary entries, 4,903,418 exact hits and 2,150,156 replacements due to prefix collisions. V2 with stronger zlib level 6 would have left only 6,314,364 bytes free. V3 retains the original token compression at level 1. Newly admitted revision 10 cuts at 100,000 jobs or more use V3. Historical V1 and V2 cuts retain their original wire identity. Neither size guard was increased.

## Timing boundaries

The host had a four-vCPU quota on an Intel Xeon Platinum 8573C, 16 GiB, CPython 3.12.14 and zlib 1.3.2. The diagnostic began on the development tree based on `38c7ef2` with the adapter, release and experimental tokenizer changes committed in `4f7a718`. It ran with the Rust extension from the [codec trial](../native/results.json) for dictionary tokenization only. The frame checker ran on parent `4f7a718` plus the individual changes hashed in its receipt. The host was shared. These samples provide a profile, separate from the verified workflow. The diagnostic used 8 GiB of address space as an upper limit. It did not use an 8 GiB allocation.

| Step | Observed seconds |
| --- | ---: |
| Fixture generation before first pull | 24.446 |
| Capture | 99.332 |
| Independent capture readback | 42.595 |
| Admission including reconciliation | 302.386 |
| Of which quality admission | 165.002 |
| Overall diagnostic wall through V2 sizing, including setup | 788.587 |

The independent V3 frame checker used 225.624 seconds of process CPU and peaked at 1,268 MiB, including both windows. Its work overlapped generation. Adding these times would double count wall time. No timing here includes a SQL or browser run. The [quality admission experiment](../quality/README.md) was performed separately.

## Reproduce

Use a fresh destination and the [development wheel](../../../docs/execution/NATIVE_DECISION.md#reproduction). Run from the application directory. The diagnostic substitutes a measuring function for the snapshot writer inside its own process, uses synthetic inputs and stops before publication. The checker needs no native package. Large temporary frames are deliberately absent from Git.

```bash
folder=$(mktemp -d)
(ulimit -v 8388608 && PYTHONPATH=. python evidence/30/snapshot50/measure.py 50 "$folder") > "$folder/progress.jsonl"
(ulimit -v 2097152 && PYTHONPATH=. python evidence/30/snapshot50/check_frames.py "$folder/50" "$folder/progress.jsonl") > "$folder/checked.json"
PYTHONPATH=. python evidence/30/snapshot50/independent.py "$folder/50" "$folder/progress.jsonl" "$folder/checked.json"
```

Each run regenerates its own observations and verifies them internally. The progress log uses milliseconds for steps, wall seconds from startup for elapsed time and KiB for peak RSS. The loader and CPU changes since the original experiment may change timing. Reproduction scripts accept explicit paths and require an unused frame directory.
