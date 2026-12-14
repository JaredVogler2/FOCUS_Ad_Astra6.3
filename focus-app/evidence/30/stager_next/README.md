# Reuse one verified staging snapshot for the second plan

**The second file load fell from 493.460 to 12.954 ms** in a six-aircraft synthetic test. The stager reread the sealed source and snapshot bytes both times. When all the inputs matched, it could reuse the typed snapshot it built for the executable plan. It still read back and validated each staged plan separately.

[Driver](compare.py) · [Raw samples and validation records](receipt.json) · [Tests](test_stager.py)

## What ran

One disposable file pipeline ran the source, app, stager, signer and retention roles in a single process. A test override lowered the two snapshot encoding thresholds to force the shared V3 format on a small input. The snapshot contained 19 jobs, 18 admitted and one blocked, across six aircraft. The V3 payload was 259,137 bytes. Scheduling ran with zero improvement moves and the optional solver off.

One stager handled the executable plan and then the forecast under separate first-attempt leases. Each step checked its own lease, staged the actual bytes, compared the returned bytes and ran READBACK. The normal incumbent lookup ran for each purpose. Before each signing step the study also fetched that stage independently and repeated READBACK with a freshly decoded snapshot. Both complete validation receipts matched their respective controls. Each had 15 checked groups, one vacuous commitment group, zero violations and zero required skips. The two plans had distinct candidates, stages, bytes and receipts. Both went through signing and finalization.

## What the timing covers

After publication, eight paired comparisons alternated which arm went first on the same sealed cut. The control loaded two independent snapshots. The trial included creation of the one-use pair, one full load, then a fresh scoped read and equality checks. Each interval timed a loader call in the same warm Python process. The pair statistic is the median of the sums of the two calls within each arm. Validation, scheduling, stage reads, lease operations, signing, cleanup and the comparison of returned objects are outside these timings.

| Median time | Two fresh loads | One load plus recheck |
| --- | ---: | ---: |
| Second call elapsed | 493.460 ms | 12.954 ms |
| Second call CPU | 466.352 ms | 12.960 ms |
| Both calls elapsed | 935.926 ms | 429.982 ms |
| Both calls CPU | 904.538 ms | 426.526 ms |

The second call took 97.4% less elapsed time. All eight trial pairs finished faster. The first calls also varied, with medians of 468.490 and 415.230 ms, so some of the observed 54.1% pair reduction reflects timing variation. Whole-process peak RSS was 203,508 KiB including setup, both roles' plan checks and both measurement arms. This cannot establish peak memory per SQL worker.

## Scope and failure controls

The pair accepts only a file fixture and the same stager service, process, store, policy set, scope, pipeline and snapshot in executable-then-forecast order. It passes the exact first read through the normal typed loader. A second read repeats file lookup, scope checks, decompression and payload integrity checks. It compares the full uncompressed payload and canonical source manifest byte for byte, plus the canonical snapshot header, typed source-run record and policy ID. Only typed reconstruction is skipped. Matching canonical bytes distinguishes a changed integer count from a Boolean. The stager reads the authorized source header and manifest, without querying captured source tables.

The pair is consumed on success or failure. No worker uses it outside this single-threaded experiment. Tests change the source clock and scope, artifact scope and header, count type, manifest, policy, gzip, payload and session identity. They also inject a changed incumbent, a changed forecast readback and lease loss after the executable plan is finalized. A rejected forecast must leave the executable head intact.

## Limits and reproduction

This is a warm file-loader measurement. There is no evidence here for a 50-aircraft SQL speedup, shift deadline, live data, real permission boundaries, simultaneous app and stager memory, incoming commitments or recovery after a process crash. A SQL experiment must preserve independent credentials, full staged plan checks and lease fencing, reauthenticate the sealed cut and source, measure combined peak memory and exercise retry from cold state. No application code or configuration uses this experiment.

Run in the application directory with the verification dependencies installed. This sample used CPython 3.12.14 on a shared Linux Xeon Platinum 8573C, pinned to one allowed core with a 1,363,148 KiB address-space limit. Choose an available logical CPU on another host. Runtime IDs and timings can vary across runs.

```sh
ulimit -v 1363148
export PYTHONHASHSEED=42 PYTHONDONTWRITEBYTECODE=1 PYTHONPATH="$PWD"
taskset -c 3 nice -n 12 python -B -m evidence.30.stager_next.compare
taskset -c 3 nice -n 12 python -B -m pytest -q evidence/30/stager_next
```
