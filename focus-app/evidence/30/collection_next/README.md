# How often to scan Python objects while scheduling

Eight disposable workers solved the same 50-aircraft snapshot at two collection settings. Increasing the first threshold on CPython 3.12 left the chosen crews, plans, costs and validation results identical for each purpose. This is a laboratory setting only. Keep the application defaults pending a memory and latency trial with much larger inputs and repeated cycles.

| Purpose | First threshold | Median CPU s | Median collector CPU s | Median elapsed s | Maximum resident KiB |
| --- | ---: | ---: | ---: | ---: | ---: |
| Executable | 700 | 14.372 | 2.958 | 14.975 | 454,124 |
| Executable | 70,000 | 9.654 | 0.760 | 9.845 | 454,556 |
| Forecast | 700 | 17.734 | 3.672 | 17.864 | 487,176 |
| Forecast | 70,000 | 15.373 | 1.244 | 15.606 | 487,200 |

The higher threshold used 32.8% less median CPU on the executable pass and 13.3% less on forecast. Only two observations per cell, on a shared host with concurrent SQL work. Collector callback totals account for part of the observed time change. The small differences in resident peaks (432 and 24 KiB) do not predict how much a large long-running worker might retain.

## Twice as many jobs per aircraft

A [second run](denser.json) doubled each input to 256 baseline and 160 potential repairs per aircraft, with the same date, seed and memory limit. The 11,588 released jobs spanned 25,347 phases and 43,229 edges. Forty aircraft had unknown executable finishes. All 50 had conditional forecast finishes. The four observations in each group again matched exactly on decisions and validation facts. Other tests, including browser checks, shared this host.

| Purpose | First threshold | Median CPU s | Median collector CPU s | Median elapsed s | Maximum resident KiB |
| --- | ---: | ---: | ---: | ---: | ---: |
| Executable | 700 | 24.437 | 4.954 | 24.486 | 632,904 |
| Executable | 70,000 | 21.320 | 1.966 | 21.389 | 632,908 |
| Forecast | 700 | 36.907 | 6.905 | 37.667 | 684,300 |
| Forecast | 70,000 | 27.117 | 2.187 | 27.266 | 684,472 |

The second trial used 12.8% less median CPU for executable and 26.5% less for forecast at the higher threshold. The reductions vary with the workload. The [second entry point](denser.py) sets the two input counts before calling the same measured driver. The receipt identifies the common driver's hash and the actual input specification.

## Scope

- The parent materialized a synthetic cut once before timing. Per aircraft the generator allows 128 baseline jobs and 80 repairs with weights 1, 1, 4, 4 for positions 0 through 3 and CS722 in position 2. It used a 30-day lead, 90-day horizon and dated material estimates. This gives 5,794 visible jobs, 12,685 phases and 21,308 same-line edges. The executable plan left 38 delivery dates unknown. The conditional forecast covered all 50.
- The single-threaded parent forked a new worker for each observation in default, higher, higher, default order. Each worker had a 2 GiB address space limit and used the protocol 3 Rust start search. Python retained the rest of the scheduling and checking path. Only the first threshold changed. Cyclic collection stayed enabled. The driver charges both arms for resetting the thresholds and running a full collection with the result still live.
- Each clock covers context construction, both priority paths, validation, final selection and cleanup. A fixed decision clock and zero moves and repairs keep the comparison reproducible. No CP-SAT. Each worker verified inventory and the binding of two PATH records and one FINAL record, zero violations and zero required skips. The driver stores one common set of facts only after checking equality across all four workers per purpose. No incoming commitments. No claim of optimality.
- File preparation, admission, parent memory, post-run comparisons, SQL writes, publication and display are outside the solve timing. No 900-second acceptance claim.

## Reproduce

From the application directory with the project environment, the matching optional native module, and Linux CPython 3.12, run

```sh
PYTHONHASHSEED=42 nice -n 10 python -B -m evidence.30.collection_next.compare > /tmp/collection.json
PYTHONHASHSEED=42 nice -n 10 python -B -m evidence.30.collection_next.denser > /tmp/denser.json
python -m pytest -q evidence/30/collection_next
```

[Driver](compare.py) · [Measurements](results.json) · [Receipt checks](test_collection.py) · [Independent acceptance checks](../horizon/parallel.py)
