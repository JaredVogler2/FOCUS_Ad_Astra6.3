# Can one 7,500-job snapshot fit its share of the fleet payload?

**Yes for this synthetic line.** The [offline experiment](pack.py) restores all 114,237,609 original bytes and the original SHA-256 twice. It uses **6,766,576 bytes** of uncompressed canonical JSON including the Base64 payload, header and hashes. The current application still emits V1. This experiment changes no schema, acceptance rule, limit, query or scheduler.

| Representation | One actual synthetic line, bytes | 50 copies by multiplication only, bytes |
| --- | ---: | ---: |
| Current V1 | 114,237,609 | 5,711,880,450 |
| [Stage 19 dictionary](../../19/manifest/CAPACITY.md) | 23,991,331 | 1,199,566,550 |
| Experimental typed JSON | 6,766,576 | 338,328,800 |

The first two representations exceed the **536,870,912-byte** bound under this arithmetic. The third leaves 198,542,112 bytes before fleet-specific content, changes in data distributions and any outer framing. The gzip level 6 transport size of 3,589,564 bytes plays no part in that comparison.

## How it works

* The [source builder](source.py) creates a new admitted synthetic cut through the existing fixture and replay path. The [receipt](source.json) records 4,500 baseline and 3,000 rework jobs on one interwoven line. V1 SHA-256 matches Stage 19 exactly.
* The scanner reads those verified canonical bytes from a memory map. It separates 483 repeated punctuation and field-name patterns from 2,917,769 scalar occurrences. The first appearance assigns a stable dictionary number. One shared dictionary across all sections holds 103,175 distinct values. Type zero carries literal bytes with an explicit length. Typed digests retain the full namespace plus 32 bytes. This keeps 7,500 job, 15,008 phase and 25,874 edge IDs intact, including the exact ordered predecessor and successor references. Text is never truncated.
* Each column and the pattern sequence use constant, global or local unsigned indexes with 1-, 2- or 4-byte elements. When smaller, a dictionary of repeated sequences of 8 or 24 indexes replaces repeated runs. The binary payload has 2,743,887 bytes of values, 2,018,033 bytes of indexes and 295,084 bytes of ordering information. The JSON wrapper adds 1,709,572 bytes including Base64 expansion.
* The reader restores one pattern and value at a time. At a 512 KiB output threshold it compares each buffer directly with the input, updates SHA-256 and clears the buffer. It checks final length and SHA against the verified input. No complete second V1 document or expanded JSON tree is needed. Both packing passes produce wire SHA-256 `784d96173b75538e5a465860abe4b1c6a6bba67377aaef93750a9501fd5384ef`. Both restored hashes equal `616d009ca2f866407384214be4b2efcc6130a6ae00367d1a1eaac4859141c835`.

## Timings and limits

The separate source process took 100.474 s and peaked at 728,960 KiB RSS. Its acquisition and admission took 61.825 s, and rebuild and verification took 37.862 s. The [codec measurements](result.json) use a second process on a shared Linux host. Source verification took 0.111 s and gzip took 0.462 s separately. Each process ran alone within this experiment with an address-space ceiling of 1,950,000,000 bytes. RSS includes resident input pages. Filesystem caches were uncontrolled.

| Codec pass | Pack, s | Decode and compare, s | Peak process RSS through pass, KiB |
| --- | ---: | ---: | ---: |
| First | 7.729 | 1.588 | 208,240 |
| Repeat | 8.292 | 2.250 | 209,200 |

The small edge-case fixture checks distinct namespaces with identical underlying digest bytes, escaped Unicode, nulls, booleans, signed integers, strings and repeated structures. All 12 expected failures were rejected, including a changed payload, an unknown type, a duplicate header key, a Boolean count, truncation, trailing bytes and an out-of-bounds index. This is a trusted fixture experiment. It relies on prior V1 verification and an external reference for exact comparison. The scanner does no general JSON validation. The reader still materializes a whole **packed** document, dictionary and typed columns for one bounded unit. Explicit per-unit limits are in the receipt. Literal length over 65,535 bytes requires a new representation or rejection.

**The 15-minute end-to-end goal remains unproven.** A naïve sequence of 50 copies of even the first pack and check would consume about 466 seconds before acquisition, scheduling, independent validation, publication or display. This single-line test has no mixed-model fleet, shared labor competition, schedule or SQL measurements. Scaling by copying one line cannot predict those costs.

## Direct mixed-model projection

The [second experiment](fleet.py) generates 50 distinct synthetic lines from the actual [workload generator](../../../focus/simulation/production_workload.py). It assigns minor models 10, 9 and 8 cyclically to lines 1301–1350, giving 17, 17 and 16 aircraft respectively. Each has 4,500 common baseline and 3,000 independent line-specific open rework jobs. This mix and the equal four-position distribution are test choices.

The [receipt](fleet.json) measures **130,571,942 raw JSON bytes** including per-line Base64 and manifest for **375,000 jobs, 750,400 phases and 1,295,851 edges**. The 97,920,791 binary bytes contain native names, positions, open flags, same-line parents, phase ownership, kind and ordinal, edge endpoints, rule codes, synthetic ordinals and all 2,421,251 SHA-256 IDs. The graph expands 46,227 template dependencies into 770,451 same-line links plus 150,000 rework gates, 375,000 release edges and 400 internal phase links. This generator only has finish-to-start links with zero lag.

The process holds a line of typed records at a time and streams the JSON into a byte counter and SHA-256. It reads every frame back and compares all decoded records with the in-memory originals. On line 1301 the job IDs and native names, phase identities and owners, and rule, endpoints, relationship and lag of 25,873 non-part edges match the independently admitted V1 cut. The cut's single part-release edge lies outside the projection. Other lines use the generator directly and are unadmitted. These ordinal references identify synthetic positions in the input sequences or the job chain. They do not reproduce the complete captured source evidence.

The first pass uses application identity functions. The replay reuses each serialized job key and constructs the fixed phase and edge identity tuples directly. That shortcut is specific to these ASCII fixture keys, closed phase and rule sets, and zero lag. Both passes produce identical hashes for every ordered frame and root SHA-256 `c2901b335217964067d97f4debf4083e4d03f632683ca8a1ef1f526dffccabdd`. They share graph generation and encoding logic.

| Projection pass | Generate rows and IDs, s | Pack and hash, s | Decode and check, s | Total wall, s | Total CPU, s |
| --- | ---: | ---: | ---: | ---: | ---: |
| Application IDs | 38.003 | 2.868 | 4.027 | 45.820 | 34.365 |
| Specialized IDs | 18.379 | 2.894 | 3.225 | 25.393 | 20.483 |

Both passes, setup and the one-line comparison took 78.387 seconds total, with 528,148 KiB peak RSS including the expanded one-line reference. The process was pinned to one CPU at nice 15 under a 1.9 GB address-space ceiling. The reader ran immediately after each frame was produced. Wall time includes host contention, cleanup, counters and metadata. The second pass used about 40% less CPU. This paired observation suggests testing canonical tuple reuse in real admission. A separate run of the first approach finished in 29.798 s wall under lighter contention.

**Full snapshot sensitivity only.** In the one-line packed dictionary each of the 48,381 comparable job, phase and edge IDs consumes a one-byte namespace and 32 digest bytes, exactly 44 Base64 characters. Removing those leaves 4,637,812 bytes per line. Holding that remainder constant across all 50 lines and inserting the measured number of IDs gives **338,425,644 bytes**. Adding the entire measured projection to that remainder gives **362,462,542 bytes**, double-counting some fields and indexes. Neither is a bound. The sizes of durations, qualifications, evidence, parts, economics, calendars, labor, incumbent commitments and other metadata can change. Neither projection measures acquisition, admission, operational validation, scheduling, publication, SQL transfer or display.

The next step is to benchmark direct generation of typed per-line sections during admission, with shared descriptors and global resources emitted once. An ordered root should bind every section, hash, count, scope, policy, source and cutoff. Bound each read, validate independently and preserve V1 replay and frozen identities. Maintain one global resource ledger with separate per-aircraft dependency networks. Test distinct lines, wider text, changing commitments, faults and full timing before any format rollout.

## Reproduce

From `focus-app` with the project environment on Linux, run these commands in order. The large intermediate file remains under the ignored local `__pycache__` directory. The second command also runs the rejection checks and both timed passes.

```bash
mkdir -p evidence/20/packing/__pycache__
TMPDIR="$PWD/evidence/20/packing/__pycache__" PYTHONHASHSEED=0 OPENBLAS_NUM_THREADS=1 .venv/bin/python -B -m evidence.20.packing.source
PYTHONHASHSEED=0 .venv/bin/python -B -m evidence.20.packing.pack
PYTHONHASHSEED=0 OPENBLAS_NUM_THREADS=1 .venv/bin/python -B -m evidence.20.packing.fleet
```
