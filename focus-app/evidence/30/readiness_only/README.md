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
