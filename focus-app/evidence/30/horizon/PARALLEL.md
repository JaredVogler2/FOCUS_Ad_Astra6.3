# Running two fleet plans from one cut

The executable plan and the forecast produced the **same decisions in sequential and concurrent runs**. Every worker scheduled the entire synthetic fleet for its purpose, including all 50 aircraft and 3,040 released jobs. Each used its own resource ledger. The two plans describe different conditions for the same work. They cannot both be dispatched.

**These measurements do not establish a speedup.** The four-vCPU, 16 GiB host was shared. A separate Docker test database started during the last sequential run. That overlap was observed during the experiment, and the receipt cannot quantify its effect. Both sequential observations are retained. With two runs per mode and changing contention, assigning the difference to concurrency would be misleading.

## What ran

The [driver](parallel.py) at `d8db0e3` created the [reduced dated fixture](../dated/reduced.json) once. Fixture setup, admission and replay took **71.641 seconds** outside the four measurements below. Each measurement started fresh Linux child processes from the same single-threaded parent, inheriting the verified snapshot through `fork`. The parent froze its existing Python garbage collector objects before starting the trials. In sequential mode the first child finished before the second started. Concurrent mode started both before waiting for either.

The whole 90-day calendar, 6,736 phases and 10,895 dependency edges remained in scope. No work was discarded at a 14- or 21-day boundary. The test kept the optimizer's internal clock fixed to compare candidate bytes, disabled the optional solver and allowed zero improvement moves and repairs. Real elapsed and CPU clocks continued to advance. Rust ran 5,939 executable and 7,879 forecast start searches per pair with no recorded fallbacks. Python handled crew choice, booking and validation.

| Run order | Mode | Pair wall s | Executable wall s | Forecast wall s | Combined child CPU s | Highest sampled PSS KiB | Samples |
| ---: | --- | ---: | ---: | ---: | ---: | ---: | ---: |
| 1 | Sequential | 23.637 | 10.076 | 12.752 | 22.757 | 593,445 | 202 |
| 2 | Concurrent | 17.678 | 15.210 | 17.211 | 32.373 | 779,957 | 145 |
| 3 | Concurrent | 18.753 | 14.904 | 18.241 | 33.063 | 780,063 | 142 |
| 4 | Sequential, overlapping database startup | 36.361 | 12.586 | 22.551 | 35.015 | 591,448 | 302 |

Pair wall time includes process startup, both solves, extra receipt checks, result transfer, polling and joins. Each child measures from context construction through final validation. Its assembly and validation times are already included. In both concurrent samples the pair consumed less wall time than the sum of its child intervals, confirming overlap. The sum of child CPU times measures processor use and can exceed elapsed time.

The parent sampled proportional set size (PSS) from Linux `/proc/*/smaps_rollup` for itself and its running children, pausing 100 ms between polls. Shared pages contribute proportionally. The largest samples were about **580 MiB sequential** and **762 MiB concurrent**. Brief peaks can escape sampling. The separate resident set size high-water marks were 779 MiB for the parent including setup, 378 MiB for each executable worker and 399 MiB for each forecast worker. Summing those would double-count shared pages and combine peaks from different times.

## What matched

The [receipt](parallel.json) covers eight independently validated plans. Both retained candidate and validation hash pairs, the final candidate hash, the final validation hash and the decision digest repeated exactly within each purpose. The [decision digest](../../../focus/engine/projections.py) covers crew, timing, duties, dispositions, delivery economics and commitment outcomes. The digests and check counts match both the [earlier file study](../dated/reduced.json) and the unrestricted cases in the [horizon comparison](paired.json).

| Each run | Executable | Forecast |
| --- | ---: | ---: |
| Jobs placed | 2,299 | 3,040 conditional |
| Assignment segments | 3,087 | 3,991 |
| Duties | 5,376 | 7,164 |
| Aircraft without a known finish | 34 | 0 |
| Violations / required skips | 0 / 0 | 0 / 0 |

The executable plan held 741 jobs. Its known cost subtotal of zero covers only 16 aircraft. The other 34 had rates and lacked supported finishes. All 50 conditional finishes contributed to the forecast total of **$4,614,845.50**, rounded once from 162,442,561,461 / 352 cents. This first cut had no prior commitments. The duty check ran without a tool source, leaving individual tool overlap untested.

The receipt stores hashes and counts. The offline tests cannot revalidate individual assignments from these fields alone. The experiment excludes SQL retrieval, publication, recovery and authorized display. Its 900-second worker guard only bounds each pair. It supplies no full-density timing estimate, operational scheduling change or proof of the pre-shift target. A deployment trial would also need to preserve executable-first publication, independent validation and the same accepted source cut.

## Reproduce in a clean worktree

Run the [offline checks](test_parallel.py) from `focus-app` in the checkout containing this document and the archived receipt.

```sh
python -m pytest -q evidence/30/horizon/test_parallel.py
```

For a new run, use an idle Linux machine with readable process memory counters, CPython 3.12, Cargo and Rust 1.88 or later. The recorded Python version was 3.12.14. Use the locked dependencies or their caches. Keep the new output and build directory outside the measured worktree. No database is needed.

```sh
set -eu
app=$(pwd)
trial=$(mktemp -d)
git worktree add --detach "$trial/source" d8db0e36f9ba77e7999bdf542cb938c413dafe57
cd "$trial/source/focus-app"
python3.12 -m venv "$trial/venv"
. "$trial/venv/bin/activate"
python -m pip install -r requirements.lock maturin==1.9.6
export CARGO_TARGET_DIR="$trial/target"
cargo fetch --locked --manifest-path native/Cargo.toml
maturin build --manifest-path native/Cargo.toml --offline --locked --release -o "$trial/wheels"
python -m pip install --no-deps "$trial"/wheels/focus_native-*.whl
python -c 'import focus_native as n; assert n.PROTOCOL == 3 and callable(n.candidate_starts)'
test -z "$(git status --porcelain)"
PYTHONHASHSEED=42 python -m evidence.30.horizon.parallel > "$trial/parallel.json"
cd "$app"
python -m evidence.30.horizon.test_parallel "$trial/parallel.json"
python -m pytest -q evidence/30/horizon/test_parallel.py
```

The replay check binds the clean revision, source and lock hashes, cut, policy, fleet, run order, native counters, decisions and validation hashes. It permits new timing, memory and host measurements. The worktree and receipt remain under `$trial` for inspection. For a timing comparison, collect more balanced repetitions on a reserved host and record competing workload and memory pressure.
