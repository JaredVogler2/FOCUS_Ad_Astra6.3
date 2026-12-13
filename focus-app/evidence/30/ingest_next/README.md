# Fixture source reads and readiness-gap writes

Both measurements use one synthetic dated line with 4,688 released orders,
46 datasets and 30,733 readiness gaps. Its gap list accounts for 7,677,056 of
7,802,710 bytes in the sealed source state measured here. Profiling the
fixture replay found that it decoded and authenticated that entire state
three times before admission to retrieve the run, evidence and dataset
metadata. The initial write also encoded and immediately decoded the full
gap array before the repository wrote it.

| Operation | Median CPU before → after | Reduction | Median elapsed before → after | Peak RSS including setup |
| --- | ---: | ---: | ---: | ---: |
| Replay inputs through verified readback | 2,014.389 → 1,254.952 ms | 37.7% | 2,048.822 → 1,270.366 ms | 426,808 KiB |
| First fixture gap transaction | 608.668 → 361.878 ms | 40.5% | 776.811 → 514.121 ms | 416,540 KiB |

Each comparison discards a warmup pair, alternates execution order and
reports ten measured pairs. In both comparisons the trial used less CPU in
all ten pairs. Other processes shared the machine. These are isolated
fixture operations. They do not establish whole-fleet time, SQL performance
or production readiness.

## Integrity checks

- [Replay](results.json) binds a single fresh, verified source revision to
  one reconstruction. It discards that revision's detached gap rows before
  loading captures. All 23 nonempty blobs are read and verified on every
  pass. Each sample compares all decoded rows, order, receipts, run metadata
  and restored admission settings. A complete rebuild on each path also
  reproduces the original snapshot SHA outside the timed region. The
  independently authorized outer read and final seal check remain separate.
  The input SHA includes a manifest digest covering acquisition timings, so
  compare it within each paired run. Fresh setups can change this SHA.
- [First write](gaps.json) copies fields from exact immutable scalar records
  into detached dictionaries. Other record types and non-ASCII text retain
  the canonical codec. Each measured transaction starts from an identical
  copy of the pre-write journal. Timing includes all display pages and
  synchronization through HEAD. Every sample matches all 266 files by
  name and SHA, including the revision, headers and display pages. Both
  variants also read back every typed gap during warmup.

## Reproduce

Run from `focus-app` in a checkout containing commit
`8ea0a68695eac9fbde5766109148cc60de69f990`. Both scripts extract that
revision to a temporary directory, enable dense encoding for this one
line, then load only the measured source files from the current checkout.
They cap address space at 716 MiB and record the trial source hashes.

```sh
PYTHONHASHSEED=42 .venv/bin/python evidence/30/ingest_next/compare.py
PYTHONHASHSEED=42 .venv/bin/python evidence/30/ingest_next/compare_gaps.py
.venv/bin/python -m pytest -q tests/unit/test_{fixture_rebuild,fixture_gap_wire,snapshot_replay,fixture_seal,verified_capture,admission_readback,snapshot_builder,fixture_decode,acquisition}.py tests/sql/test_repository_contract.py
```

The regression selection passed 132 tests with the fixture repository.
It covers changed source metadata and blobs, scope enforcement, extended
rows, Unicode rejection, duplicate gaps, failed writes and idempotent retries.
