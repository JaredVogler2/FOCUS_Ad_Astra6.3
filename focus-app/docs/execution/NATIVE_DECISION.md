# Acceleration decision in progress

## Scope and evidence

Python remains the scheduling reference and default. The synthetic template, production-shaped and staggered CLI measurements now support explicit `--engine native` or paired `--engine both`. Protocol 3 accelerates single-role candidate start enumeration and dictionary packing and reconstruction when available. Python still owns crew choice, booking, transfer and overtime checks, objectives, compression, independent validation and all live dispatch. The disposable SQL benchmark can also request Rust explicitly. The operational pipeline continues to run in Python.

The [five-aircraft benchmark](../../evidence/30/production/5/python.json) completed both plans, but acquisition, trusted reconstruction and the forecast first pass account for much of the 860.984 seconds. The [50-aircraft benchmark](../../evidence/30/production/50/python.failure.json) did not reach the solver. It spent 859.462 seconds from the fixture pull through rejection during snapshot construction. The 240 second acquisition and admission target is missed. A subsequent [unsealed full-density trial](../../evidence/30/decoder/README.md#executable-final) recorded 1,614.448 engine seconds and validated the executable, exceeding 420 seconds before sealed loading. These are synthetic runs with zero neighborhood moves. The receipts contain each revision, policy, host and configuration.

The application must address admission and persistence regardless of the speed of the scheduling kernel. Removing checks, changing crew search limits, skipping jobs and silently relaxing payload limits are excluded. Measure crew search against the same cuts after improving the input path. No algorithm or scheduling policy change is approved by these tests.

## Independent validation of discarded JSON

The optional [Rust verifier](../../evidence/30/fragment_next/README.md) checks complete ASCII entries in bounded groups within collections the reader discards. It enforces canonical grammar, ordering and lengths separately from the encoder. Python retains the census, validates every unsupported case and verifies document hashes. The native synthetic benchmarks opt in when this export is available. Reports distinguish verified fragments from producer calls. This change does not apply to an ordinary application worker.

A full sizing document took 50.047 seconds to read versus 107.007 with the same Rust dictionary and digest support and Python entry checks. Both yielded matching retained content on 375,000 jobs. This is one paired observation on a shared host. It excludes typed staging and independent source reconstruction. The native verification job also exercised 195 tests and six paired plan comparisons. Keep the full-density performance decision open.

## First implementation

The [Rust crate](../../native/) builds an optional ABI3 extension for CPython 3.12 and above. Protocol 3 exposes bounded canonical encoding and SHA-256 for plain, exact built-in types and a block-local V2 dictionary builder. Unsupported values fall back to Python through the trial adapter. Domain objects, type conversion, validation, compression, framing, content comparisons and promotion stay in Python. The wheel is built offline from cached dependencies in a development environment. The application never installs or compiles a wheel. Python-only consumers have no new dependency.

[Five paired process CPU samples](../../evidence/30/native/results.json) per case used the same synthetic values on the same host. Every paired output matched exactly. The test used parent `38c7ef2` with file hashes in the receipt, Intel Xeon Platinum 8573C, four vCPUs, 16 GiB, Python 3.12.14, Rust 1.100.1 and zlib 1.3.2. These medians exclude scheduling, input normalization into plain types, storage and the network.

| Operation | Python | Rust trial |
| --- | ---: | ---: |
| Encode 256 rows | 1.757 ms | 0.220 ms |
| Encode and hash 256 rows | 2.035 ms | 0.277 ms |
| Encode 7,500 rows | 72.768 ms | 7.211 ms |
| Encode and hash 7,500 rows | 60.679 ms | 9.495 ms |
| Pack 27,076,681 bytes into a V2 frame, including shared compression | 548.541 ms | 154.682 ms |

The [codec tests](../../tests/native/test_codec.py) compare 10,000 random documents directly, independent of the adapter fallback. [Frame tests](../../tests/native/test_frames.py) cover block boundaries, exact ordinals over 65,535 and invalid shapes. The wider native gate still needs paired ledger operations across four seeds, the 20-move demo, the 12-aircraft template and the production-shaped single-aircraft case. `resolve_engine` continues to report Python even with the trial wheel installed.

## Single-role start times

An isolated [Rust start-time sweep](../../evidence/30/native/SWEEP.md) now combines free ranges, qualification windows and activation headroom. The test adapter used Rust 270 times across 469 search operations with all Python crew and booking checks intact. Four seeded sequences totaling 1,800 operations matched exhaustive Python. This is one part of the ledger parity gate. The wheel requires the trial export in addition to protocol 3. Older wheels without that export cannot participate. See the subsequent complete-plan comparisons below. Fleet timing and production dispatch remain open.

## Complete decisions

[Full plan parity](../../evidence/30/native/PLANS.md) passed the 20-move demo, 12-aircraft template and one dense aircraft with both purposes. Retained proofs and candidate bytes matched. The CI verification job requires a compatible binary and actual Rust calls. CPU gains varied by purpose. Keep operational dispatch disabled pending wider performance evidence.

## Dictionary expansion

The [protocol 3 restore trial](../../evidence/30/restore/README.md) verifies the packed stream, all dictionary ordinals, unique keys and complete expansion under the same limits as the Python reference. On two V3 frames together, including the Python outer checks, process CPU fell from 4.571 to 2.666 seconds. CI requires the additional export. The sampled blocks alone cannot establish a fleet speedup.

The [fleet-scale transport comparison](../../evidence/30/restore/README.md#all-47-fleet-frames) passed all 47 frames. Both dictionary operations required the installed Rust extension. The test compared complete V2 bytes and the V2, V3 and logical hashes. Its 127.938 s includes conversion and repacking. It does not test scheduler dispatch or production access.

## Reading the shared dictionary

A [protocol-3 trial](../../evidence/30/window_next/README.md) adds a separate Rust decoder for shared V3 dictionary entries in the synthetic benchmark. The reference writer, JSON checks, frame hashes and limits stay in Python. A wheel without this optional class uses the Python decoder for the entire document. The two-frame measurement reduced median unpacking CPU time from 2.315 to 1.842 seconds with matching dictionaries and expanded checksums. The [133 targeted checks](../../evidence/30/window_next/README.md#reproduce) include randomized streams, collisions, malformed references, wheel fallback and receipt validation. The gain at full density remains unmeasured.

## Opt-in benchmark

The [direct dispatch comparison](../../evidence/30/native/dispatch.jsonl) used the actual fixture-only scheduler integration. The fixed-clock demo, template and dense cases produced identical candidate bytes, retained paths, accepted moves and FINAL proofs for both purposes. Across six pairs, 17,503 Rust sweeps returned validated results. Cached empty results and Python cap and crew gates are counted separately.

A [separate CLI measurement](../../evidence/30/staggered/README.md) on the new released-work profile used one 4,688-job aircraft. The two engines agreed on decisions and validation coverage. Elapsed time increased on the shared runner with the opt-in path. This is a parity result. No end-to-end speedup has been established.

The [benchmark integration tests](../../tests/native/test_benchmark_dispatch.py) force small inputs through both frame formats and reject unsupported protocol claims, inconsistent counts and corruption. A kernel returning `None` declines work. The Python reference handles that input. Frame corruption is fatal. Missing or incompatible wheels are reported by the worker. Frame calls alone never credit Rust with scheduling. For interrupted runs only completed progress checkpoints can be credited. The CLI worker drops the parent environment, so install the wheel into the interpreter used by the CLI. Keep live pipelines and web workers on their existing path.

## Initial JSON encoding

The [first-write trial](../../evidence/30/encode_next/README.md) uses the existing protocol-3 encoder inside an explicit native fixture benchmark. It is scoped to initial dense snapshot batches and scalar projection rows. The default workers use the reference. Unsupported values fall back to Python. Rebuilding the same source and checking the stored JSON use the reference encoder. New counters distinguish Rust JSON dispatch from Python fallback. Native encoding never by itself qualifies as native scheduling. The first full-density dated run predates this change.

## Disposable SQL benchmark

For a synthetic `--suite pipeline --engine native` run, the [worker](../../tools/benchmark_cycle.py) activates the optional wheel on the first acquisition and the two scheduling steps. It records source encoding and reconstruction separately from start-time searches. Python fallback counts are explicit. A worker that only encoded the source cannot claim a Rust scheduling result. Sampling stops before the independent validation step. Staging, readback, signing, publication and retry verification use the reference path.

[Worker tests](../../tests/bench/test_native_sql.py) cover unsupported calls, missing wheels, partial writes and invalid measurements. The [receipt verifier](../../focus/simulation/benchmark_receipts.py) reconciles engine use across all three samples. The [SQL study](../../evidence/30/dated/README.md) reports time from the earlier of the cut and first pull through the authorized browser view.

## Reproduction

From the application directory, in a disposable Python environment with the project dependencies, use a Rust toolchain with rustfmt and Clippy. Cache packages in a build environment. Run the Python fallback checks before installing the optional wheel.

```bash
python -m pytest -q tests/native
python -m pip install maturin==1.9.6
cargo fetch --locked --manifest-path native/Cargo.toml
cargo fmt --manifest-path native/Cargo.toml --check
cargo clippy --offline --locked --manifest-path native/Cargo.toml --release -- -D warnings
maturin build --manifest-path native/Cargo.toml --offline --locked --release -o native/target/wheels
python -m pip install --no-deps native/target/wheels/focus_native-*.whl
python -m pytest -q tests/native tests/unit/test_dense_snapshot.py tests/unit/test_dense_fixture_pages.py tests/unit/test_snapshot_streaming.py
PYTHONPATH=. python evidence/30/native/compare.py
```
