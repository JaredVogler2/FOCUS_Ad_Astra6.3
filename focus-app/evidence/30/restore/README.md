# Verify restored digest references

**All seven sampled frames matched the Python reader byte for byte.** Five V2 frames came from the [50-aircraft synthetic snapshot diagnostic](../snapshot50/README.md), including the largest encoded frame and the shorter final block. The first two were also converted to V3, with separate Python dictionary windows for the reference and trial. The second V3 sample had to reuse at least one earlier key.

| Format and zero-based frames | Python CPU (s) | Trial CPU (s) | Python elapsed (s) | Trial elapsed (s) |
| --- | ---: | ---: | ---: | ---: |
| V2, 0, 1, 5, 18, 46 | 12.067 | 3.246 | 12.186 | 3.308 |
| V3, 0, 1 | 4.571 | 2.666 | 4.609 | 3.341 |

Each row sums one paired visit per sample. Measurement order alternated between samples. [Results](results.json) record input and output hashes, environment, files, module and individual timings. The shared Linux process peaked at 725,520 KiB (708.5 MiB) under a 1 GiB address-space limit, including both reader windows and simultaneous reference and trial outputs. These timings cover `_unpack` only. They exclude frame generation and conversion, wire parsing, the full document checks, scheduling and publication. They cannot establish a fleet timing target.

## What was checked

The [isolated Rust function](../../../native/src/tokens.rs) accepts a resolved local dictionary, decompressed token stream and expected length. It verifies the 96 MiB limit, exact expansion count, prefixes, complete 24-bit indices, first-use order and use of every unique key. It writes one bounded output buffer. Any leftover eligible literal digest is invalid. Each expansion starts after a literal quote or dash and contains only hex characters, so any additional digest must be entirely in an untouched literal region. The verifier scans those regions directly.

Unsupported ABI types return `None`. Invalid data raises a typed error and the trial never falls back after corruption. The [test adapter](../../../tests/native/test_token_restore.py) requires native verification, keeping the frame size, canonical Base64 and zlib checks, SHA-256 comparison and V3 shared dictionary resolution in Python. Offset and document canonicality tests use the original Python outer reader. Production dispatch is unchanged.

The targeted suite passed 57 tests, including exact and excessive frame sizes, malformed and duplicate keys, skipped ordinals, leftover literals, 500 randomized valid streams, prior-window V3 references and existing dense replay tests.

## All 47 fleet frames

The [full trial](fleet.json) read the existing 47 synthetic 50-aircraft V2 frames in order. It converted each dictionary to V3, used Rust to validate and expand the references, and called Rust to rebuild the original V2 token stream. Each complete V2 frame matched byte for byte. The logical, V2 and V3 document SHA-256 values matched the [earlier independent check](../snapshot50/checked.json), covering 4,699,515,131 logical bytes and a 393,077,416-byte V3 envelope.

The [driver](fleet.py) invokes the actual extension for every block. It rejects unsupported input during this test. Python owns the limits, shared dictionary, zlib, ordering and outer checks. The combined trial took 127.938 s elapsed at 697,164 KiB peak RSS. Of 126.025 CPU seconds, V3 restoration including outer frame checks took 54.672 s and V2 repacking took 42.299 s. Generation of the original input, object parsing, scheduling, SQL and publication are separate. The original frame measurement did different work, so elapsed times are not a matched speed comparison.

After preparing the trial wheel and [the sizing frames](../snapshot50/README.md#reproduce), run the following command with the project environment active.

```sh
(ulimit -v 1310720 && python -B -m evidence.30.restore.fleet /tmp/measure30/50)
```

## Reproduce

Run in `focus-app` with the Python verification dependencies, Rust, maturin, locked dependencies and a synthetic frame directory from the [snapshot generator](../snapshot50/README.md#reproduce). Set `FRAMES` to its `50` directory. No real manufacturing records are required.

```bash
source .venv/bin/activate
out="$(mktemp -d)"
cargo fmt --manifest-path native/Cargo.toml --check
cargo clippy --locked --offline --manifest-path native/Cargo.toml --release -- -D warnings
maturin build --manifest-path native/Cargo.toml --offline --locked --release -i .venv/bin/python -o "$out"
python -m pip install --no-index --no-deps --target "$out/trial" "$out"/*.whl
(ulimit -v 1048576 && PYTHONPATH="$out/trial:." python -m pytest -q \
  tests/native/test_token_restore.py tests/native/test_frames.py tests/unit/test_dense_snapshot.py)
(ulimit -v 1048576 && PYTHONPATH="$out/trial:." python -B evidence/30/restore/compare.py "$FRAMES") > "$out/results.json"
```
