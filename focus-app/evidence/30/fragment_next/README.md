# Checking discarded snapshot values without constructing objects

A Rust verifier cut median parser CPU time by **82.2%** on seven synthetic samples. The [16 alternating pairs](paired.json) measured 23.100 → 4.106 ms CPU and 23.607 → 4.110 ms elapsed per pass across all seven samples. The trial used less CPU in every pair. Peak process RSS was 86,236 KiB including sample extraction on a shared four-vCPU host.

The opt-in synthetic native benchmark now enables the verifier and reports groups, entries and bytes. Standard application reads retain their Python checks. The [full SQL attempt](../board_next/README.md) predates this change. No end-to-end speedup has been established.

## One full inventory read

At `890182a`, [the trial](fleet-trial.json) took **50.047 s** elapsed and 49.901 s CPU. [The control](fleet-control.json) took 107.007 s elapsed and 106.702 s CPU. This is one observation per arm, trial first on a shared host, a **53.2%** decrease in both measures. Peak process RSS through the read was about 1.50 GiB in both arms. Each fresh process had a 4 GiB address-space limit.

The [runner](fleet.py) verified the same 393,077,416-byte V3 envelope and used identical Rust token and dictionary handling for all 47 frames. The timer covers the generic document read including decompression and logical verification of 4,699,515,131 bytes. The trial checked 6,450,358 entries in 32,740 groups (4,365,246,832 bytes), with five declined attempts. The retained data hashes matched. The census included 375,000 distinct jobs on 50 aircraft, of which 105,000 were complete, 251,778 admitted and 18,222 blocked. This is a lifetime sizing dataset, separate from a released-job cut. File I/O, initial wire digest, final census comparison, typed reconstruction, seal, SQL and scheduling are outside this timer.

This experiment runs only inside the [offline comparison](compare.py) and [focused tests](test_fragment.py). The native CI job exercises the differential suite. Scheduling, ordinary native benchmarks and stored readback retain their existing behavior. End-to-end timing remains untested with this trial.

## What the measurement covers

The input consisted of [seven pinned collections](../snapshot50/typed30paths.json) of 256 entries each, wrapped at their original paths in separate documents. They totaled 1,647,349 bytes. Python retained and checked all 256 census jobs. Of the remaining 1,536 entries, Rust checked 1,533 and Python handled three split entries. The reader discarded those six collections in both measurements. The two versions produced identical retained bytes. Both included incremental UTF-8 decoding and traversal, with the same bounds on each item. Input selection, frame decompression, hashing, typed reconstruction, scheduling and SQL were outside the timer. The measurements use the source hashes listed in the receipt on top of the recorded base commit.

## Rules for this experiment

The [verifier](../../../native/src/fragment.rs) has no dependency on the producer's serializer. It recognizes a subset of canonical JSON with only one valid spelling per accepted value.

* Strings contain printable ASCII characters without escapes. Numbers are zero or signed or unsigned nonzero integers with at most 18 digits, no plus sign, no negative zero and no leading zero. Literal values spell `true`, `false` or `null` exactly.
* Arrays and objects have exact separators without additional whitespace. Object keys must be strictly increasing, including nested objects. For these unescaped keys, ASCII byte order is Python string order. Duplicate keys cannot pass.
* Rust checks complete entries within one ASCII fragment at a time, up to 256 entries, 1 MiB of input, and 16 levels below the outer entry. It checks the quoted key width and value width separately against the supplied row limit. A returned prefix ends immediately before a comma or the expected closing delimiter.
* The [Python adapter](../../../focus/data/dense_snapshot.py) calls the verifier only for collections that the plain snapshot reader would discard. It checks the previous group's last key against the new first key, owns the separator, and retains the cursor on a declined attempt. Python handles ambiguous, escaped, Unicode, split, overly deep, oversized and malformed input using the existing reader. It also handles every retained value, batch callback, branch, subclass, frame and document checksum.

The differential suite includes 1,500 randomized sets of original, truncated, substituted and deleted-character cases, plus directed boundary, ordering, duplicate, malformed-number, UTF-8, callback, scope and error-priority checks. A canonical re-encoding of every accepted randomized prefix must match the consumed text exactly. The trial requires the protocol-3 extension with the additional `checked_ascii_group` function.

## Reproduce

Build the [offline wheel](../../../docs/execution/NATIVE_DECISION.md#reproduction) with these changes and install it in the isolated verification environment. From the application directory, set `FRAMES` to the synthetic [sizing frames](../snapshot50/README.md#reproduce) directory for 50 aircraft.

```sh
python -c 'from focus_native import checked_ascii_group'
python -B -m pytest -q evidence/30/fragment_next/test_fragment.py \
  tests/unit/test_dense_group_validation.py tests/unit/test_dense_reader_speed.py \
  tests/unit/test_dense_snapshot.py tests/unit/test_shared_digests.py tests/native/test_digest_window.py
(ulimit -v 460000 && nice -n 19 python -B -m evidence.30.fragment_next.compare "$FRAMES" > /tmp/focus-fragments.json)
```

For the full inventory use [the staging instructions](../staging50/README.md#reproduce) to assemble the synthetic envelope, then run each arm separately in the same environment.

```sh
for mode in trial control; do
  (ulimit -v 4194304 && nice -n 19 python -B -m evidence.30.fragment_next.fleet /tmp/ownerV350.wire "$mode" > "/tmp/fleet-$mode.json")
done
python -m pytest -q evidence/30/fragment_next/test_fleet.py
```
