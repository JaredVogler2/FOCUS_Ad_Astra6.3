# Bounded block verification

All data are synthetic. The [47-frame check](checked.json) reuses the [original probe](../snapshot50/check_frames.py) and V2 frames. Both the logical and V3 SHA-256 values match the original, as do the V2 digest and all lengths. Peak RSS for the entire checking process went from 1,268 to 688 MiB. Measured process CPU fell from 225.624 to 178.767 seconds. This measures reconstruction and verification of frames. Subsequent typed admission, database operations and scheduling are outside this comparison.

## Largest local dictionary

One separate process per operation rebuilt or read block 19, starting at byte 1,811,939,328. This is a V2 frame with 100,663,296 raw bytes and 49,659,159 encoded bytes. The [original reader](before.jsonl) and [revised reader](after.jsonl) produced identical raw bytes. Both writers matched the original frame exactly. These are single observations under a shared CPU quota, with a 2 GiB process limit.

| Operation | Previous peak RSS | New peak RSS | Previous elapsed | New elapsed |
|---|---:|---:|---:|---:|
| Read and verify | 926.9 MiB | 349.8 MiB | 11.020 s | 5.997 s |
| Pack | 732.3 MiB | 420.2 MiB | 5.859 s | 3.374 s |

The writer streams tokens into two buffers, avoiding a large temporary array of fragments. The reader charges the expansion of each token before writing and checks exact EOF, unique dictionary entries and first-use order. Each token must follow a literal quote or dash. The next 64 characters are all lowercase hexadecimal and cannot contain another prefix. Counting all such matches in the reconstructed bytes detects any unencoded digest. Hash, compression and key-order checks are retained. [Tests](../../../tests/unit/test_block_integrity.py) exercise alternate spellings with fresh checksums, including duplicate keys, forward references and partial substitution.

## Reproduce

Follow [snapshot generation](../snapshot50/README.md#reproduce) to populate a fresh `$folder`. From the application directory with the virtual environment active, keep the same scripts and change only the imported library between runs.

```bash
git worktree add --detach "$folder/base" 1968100
frame="$folder/50/0018.frame"
for code in "$folder/base/focus-app" "$PWD"; do
  (ulimit -v 2097152
   export PYTHONPATH="$code"
   python -B evidence/30/blocks/measure.py "$frame" unpack "$folder/block.raw"
   python -B evidence/30/blocks/measure.py "$frame" pack "$folder/block.raw")
done
(ulimit -v 2097152 && PYTHONPATH=. python -B evidence/30/snapshot50/check_frames.py "$folder/50" "$folder/progress.jsonl")
```
