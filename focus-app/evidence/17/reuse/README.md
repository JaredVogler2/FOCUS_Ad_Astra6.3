# Reuse of availability calculations

The Stage 17 scheduler now reuses qualification intervals, possible start ranges and the last shift fit inside one decoder run. Each of the three tables holds at most 16,384 entries. At the bound, the affected table is cleared. A new decoder gets empty tables, including when redispatch follows the neutral pass on the same snapshot.

* Qualification intervals depend on the person, census state, ordered certificate groups and physical time window. Crew selection still checks the complete bundle for the actual assignment.
* Start ranges require the same person, shift, aircraft, duration, window and **identical immutable shift duties**. A booking, lock, removal or rollback changes or restores that tuple. The live ledger still checks cross-shift duties, activation, budget and travel.
* Last fit depends on shift geometry including overtime, the admissible start interval, elapsed minutes, finish floor and deadline. A feasible finish cannot precede the first start. Earlier finish floors therefore share an entry.

No booking, crew, release decision or validation verdict is cached. [Equivalence tests](../../../tests/unit/test_slot_reuse.py) compare enabled, disabled and frequently evicted caches, every-minute search, certificate changes, daylight saving time, overtime and transaction rollback. The direct hint test supplies synthetic decoder inputs. It does not test accepted-head lookup.

## Integrated result

[Measured December 13, 2026](comparison.json) on Stage 17 in progress, based on `73e742b`. The record includes the source hashes of the three optimizer modules at launch. These measurements supersede [the isolated prototype](../../16/profiling/README.md) for this workload. The prototype can be rerun at `73e742b`.

| Variant | Neutral (s) | Economic (s) | Both passes (s) | Solve (s) |
| --- | ---: | ---: | ---: | ---: |
| Reuse disabled | 8.991 | 8.263 | 17.254 | 23.409 |
| Reuse enabled | 3.153 | 2.449 | 5.602 | 12.036 |

Decoder wall time fell 67.5% and solve wall time 48.6%. Fixture setup, acquisition and admission, and reconstruction and verification separately took 0.379, 23.100 and 15.582 seconds. Both passes matched their original fingerprints and attempt counts (13,123 and 7,064). Each final validation ran all 11 required checks with zero violations and zero required skips. There was no tool demand source.

Both variants scheduled 2,146 jobs, deferred 5,354 and produced 2,687 assignments and 4,017 duties. The roster is overloaded. The delivery date and cost remain unknown.

[The integrated repeat](repeat.json) recorded 39.384 and 8.711 seconds across both passes and 49.434 and 17.328 seconds for each solve. Fixture generation, acquisition and admission, and reconstruction and verification took 0.676, 32.412 and 31.081 seconds. This run shared the host with regression tests. The separate attempts reproduced the same decision digest as the earlier comparison. Input preparation took longer than the optimized solve in both trials. No speedup is assumed for a different aircraft mix.

## Reproduce

Run in the application virtual environment with assertions enabled. The combined decoder and reuse suites passed all 29 tests.

```sh
python -m pytest -q tests/unit/test_slot_reuse.py tests/unit/test_decoder.py
python -m evidence.17.reuse.compare
```

The comparison uses one synthetic aircraft with 4,500 baseline and 3,000 open rework tasks, a shared admitted snapshot and two fresh executable contexts. It runs the neutral and economic passes, with optional moves, delay repairs and the external solver disabled. It compares both pass fingerprints, attempt counts, final decision digest, inventory, validator counts and stop reason. Wall time for each solve includes the experimental hashes, assembly and independent validation. Decoder times exclude hashing. Neither includes source retrieval or context creation. Peak RSS is cumulative across the process.

One paired observation on a shared machine is indicative. The study excludes publication, display and live inputs. A full 50-aircraft through-delivery time cannot be inferred from this result.
