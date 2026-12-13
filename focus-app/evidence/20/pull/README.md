# Reading a 50-aircraft cut

One synthetic pre-shift cut at 09:40 UTC on 26 October includes 375,000 jobs on 50 aircraft. [The first measurement](original.json) covers capture of all 45 fixture feeds plus one derived dataset and verification of all 46 persisted receipts. It reads 574,127,340 input bytes and counts 2,225,310 rows. Of the 46 datasets, 25 have rows and 21 certify an empty result. The stored journal takes 22,761,493 bytes.

Elapsed time was **302.642 seconds** with 275.664 seconds of process CPU and a 1,349,124 KiB process high-water mark. Verified journal readback alone took 76.175 seconds. This first measurement used the development tree based on 66b6b8d during fixture-store optimization. Individual stage counters include preceding work since the previous checkpoint. Host contention and file caching can change these timings.

The timer starts before creating the acquisition run and stops after checking the journal against capture receipts and counting all aircraft. File generation and a separate integrity check against the [source manifest](../dynamic/source-only.json) happen before the timer. All hashes and counts were checked. The journal stays in CAPTURING with no promoted head. This leaves admission, a complete schedule, SQL publication, and authorized display **unmeasured** at this density. See [the size limit and smaller scheduling checks](../dynamic/README.md).

## Reproduction

Run from focus-app with the development environment activated on Linux. Each trial requires a new journal directory. The harness applies a 4,000,000,000 byte address-space limit and a nice increment of 10.

```sh
work=$(mktemp -d)
python -B -m evidence.20.dynamic.stream --lines 50 --density dense --keep "$work/fixtures/inputs/dynamic" > "$work/source-only.json"
python -B -m evidence.20.pull.trial "$work" "$work/pull-first" > "$work/first.json"
python -B -m evidence.20.pull.trial "$work" "$work/pull-repeat" > "$work/repeat.json"
```

Compare the datasets, statuses and journal_sha with the recorded file. The digest of the ordered receipt entries is `4924743335c1f6f1968dea3e36a1dbc301c50c3cebc4c1c502f2b374ba765535`. Only manifests and measurements are versioned. Keep scratch feeds and incomplete journals outside the repository.

## Two optimized passes on the same files

| Trial | Wall seconds | Process CPU seconds | Verified readback seconds | Peak KiB |
|---|---:|---:|---:|---:|
| [Initial](original.json) | 302.642 | 275.664 | 76.175 | 1,349,124 |
| [Revised](revised.json) | 160.123 | 156.551 | 36.355 | 1,326,816 |
| [Repeat](repeat.json) | 189.743 | 179.620 | 43.961 | 1,326,928 |

Run `python -m evidence.20.pull.verify` to compare all recorded fields other than timings and peak memory. Both optimized trials read the original files into a new directory. Both matched every receipt, every dataset digest and the journal size. Elapsed time fell 37–47% under varying shared-host load. Neither pass controls OS cache state. The response to memory pressure is still untested.

The fixture reader releases each privately decoded input row after taking it for normalization. Both fixture and SQL capture reuse up to 8,192 conversions of short strings per dataset, keyed by type, nullability, column and value. Time-zone conversions and exceptions remain per row. The encoder avoids copying scalar dictionaries, while invalid or complex evidence goes through full normalization. The strict JSON reader reuses a decoder per thread and still checks duplicate keys, non-integer numbers, UTF-8, escaped surrogate pairs and exact wire bytes. There is no silent truncation or SQL schema change.

The 229 [focused regression checks](../../../tests/unit/test_source_encoding.py) include multithreaded error recovery, UTC conversion, character width and the existing acquisition, capture, codec, fixture and source tests. This evidence covers only local synthetic files.

## Follow-up with the depth check restored

The revised and repeat trials correspond to d4ac285. Its fast JSON path changed the failure classification of inputs nested 4,096 levels deep. Commit 057b226 restored recursive checking for nested containers. The [new capture](checked.json) on the corrected path took **182.538 seconds**, including 42.452 seconds of readback. Process CPU was 175.986 seconds and peak memory was 1,326,772 KiB. All counts, bytes on disk, dataset hashes and the ordered receipt digest matched the original again. The broader source and candidate-decoder suite passed 261 tests, including excessive nesting in arrays and objects.
