# Initial readiness cost

Brief 05, synthetic offline only. [The existing reuse study](../released_fleet/README.md) combines initial state, assignment identifiers and qualification data. Measure the initialization alone before extending it.

[This clean control](control.json) used `45e0c5c` on a shared host. It exercised the ordinary Python decoder on 50 small aircraft with 700 jobs and 1,587 phases. Both initial passes ran for each purpose. All four fresh PATH checks and both FINAL checks succeeded with no violations or required skips. Zero repairs and moves with a 120 s guard are explicit diagnostic overrides. Keep this run out of configured controls.

| Purpose and pass | Initial readiness including keys, CPU ms | Decode, CPU ms | Slot search inside decode, CPU ms | Booking inside search, CPU ms | PATH gate, CPU ms |
| --- | ---: | ---: | ---: | ---: | ---: |
| Executable neutral | 2.51 | 276.59 | 211.79 | 102.30 | 353.23 |
| Executable redispatch | 2.27 | 359.11 | 288.28 | 203.12 | 293.31 |
| Forecast neutral | 1.90 | 235.61 | 177.17 | 94.15 | 404.23 |
| Forecast redispatch | 3.33 | 374.64 | 303.99 | 213.09 | 352.90 |

The inclusive measurements overlap and include instrumentation overhead. Readiness represented less than 1% of decode on this small case. Copying, rebuilding the priority heap and caching each add work. A 10× improvement cannot come from readiness alone here. These data do not establish the cost at 135,000 jobs. The comparison must still verify configured search, all current evidence and the roster before making a performance claim. The separate crew experiment cannot claim saved initialization time.

For reproduction, copy [profile.py](profile.py) outside the repository. From clean `45e0c5c` with the locked environment at `focus-app/`, run

```sh
PYTHONPATH=. PYTHONHASHSEED=1 python "$out/profile.py" "$out/control-05.json"
```

The probe hashes the ordered heap pops. The normal clock and validation gates remain active. It has no publication path. Leave the existing trial disabled.

## Isolated experiment

The [fixture-only readiness trial](../../../focus/engine/max/optimizer/decode_trial.py) keeps seven ordered tuples after the existing initialization. This preserves release ordering, first blocking causes and separate typed and partner tokens. Each later pass creates new maps, part floors, heap keys, demand lists, ledgers, resource caches and validation state. The original assignment hashing and eligibility paths still run. The previous combined experiment is available separately. No static prefix of bookings is reused. Even a one-line change can affect the next line through a shared resource.

Each run starts cold. Cancellation, exception, completion or a changed authority clears the binding. The guard checks process, thread, optimizer, context, purpose, graph indexes, planning and commitment inputs. It binds references to the existing context for that run. Unsupported contexts fall back to normal initialization. Only fixture snapshots can participate. A conservative allocation estimate checks the 64 MiB limit before copying. A larger approved experiment can request up to 128 MiB. The original decoder runs on overflow. The comparison refuses to measure unexercised reuse.

[Tests](../../../tests/unit/test_initial_readiness.py) inspect ordered pops and PATH coverage for both purposes. They include duplicate and signed relationships, unresolved cycles, completed anchors, material without an arrival, conflicting repair hints, ledger isolation and cancellation. [The independent probe](candidate.py) counts initialization and restore costs with every outgoing visit charged to its own pass. Its extra counters are absent in the paired timings.

Use a new private directory outside a clean checkout. These are research controls, with the first two probes limited to both mandatory passes and the final study retaining the configured 400 moves and 20 repairs. Extended monotonic guards permit fixed-work comparisons only. The reported times do not represent the 30-second operational policy.

```sh
python -m pytest -q --tb=short tests/unit/test_decoder.py tests/unit/test_commitments.py tests/integration/test_line_precedence_decoder.py tests/integration/test_economic_steering.py tests/integration/test_plan_repair.py tests/integration/test_path_rejection.py tests/unit/test_decode_trial.py tests/bench/test_compare_decodes.py tests/unit/test_initial_readiness.py
out=/path/to/new/private/directory
mkdir "$out"
for arm in control reuse; do PYTHONHASHSEED=1 python -m evidence.30.readiness_only.candidate "$arm" "$out/$arm.json"; done
python -m tools.compare_decodes --template --trial readiness --pairs 5 --max-moves 0 --max-repairs 0 --budget-seconds 120 --runtime-limit 480 --records "$out/zero-records" --out "$out/zero.json"
python -m tools.compare_decodes --template --trial readiness --pairs 5 --budget-seconds 3600 --runtime-limit 7800 --records "$out/full-records" --out "$out/full.json"
```

[Pair records](../../../tools/trial_records.py) preserve whole groups with linked digests. Three controls measure noise before five alternating pairs. An interrupted group needs a fresh pair. If a failure report exists, retain it and use a fresh output name with the same records directory to continue. Hardware, code, settings and previous measurements must match. These private records detect accidental changes and confer no authority. The two purpose measurements include engine construction, selection and independent FINAL validation. Whole-process measurements additionally cover startup, capture, reconstruction, verification of the selected digest and shutdown. No SQL or display path runs here. Keep the incumbent pending review. To roll back, leave the context and use ordinary scheduling.
