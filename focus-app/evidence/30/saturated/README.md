# Repeated searches after a shift reaches its activation cap

**On the most crowded synthetic shift the filter made 1,200 worker availability lookups, down from 4,000.** All 2,000 requested sequences of candidate minutes across the four experiments matched the prior uncached implementation exactly. These are single-shift measurements of [the start filter](../../../focus/engine/max/optimizer/slots.py) only. They do not measure the fleet, booking time, publication or dashboard.

## Why a worker can be skipped

On a second visit to unchanged duty, the filter bounds how long a job could fit for each active worker before looking up qualifications and availability. A job can begin in a regular work window only. Between two fixed duties, elapsed time cannot exceed the wall time from the first regular opening after the earlier duty to the next duty's start. A second bound uses all the wall time in the gap and deducts one aircraft transfer when both adjacent lines are known and different and the next duty starts in a regular window. Either arrival or departure must then change aircraft. Taking the smaller bound avoids charging twice for time inside breaks. Derived walks remain movable.

The first and last gaps use the worker's available span. Locks or unknown locations keep only an outer end bound. Other gaps can overestimate available time because they include breaks. The ordinary fit and booking still check physical breaks, credentials, travel, capacity and all other constraints. Equality remains a candidate. A worker is skipped only if *every* gap is shorter than the requested duration. If too few workers remain, the ordinary final-attempt replay still determines the precise failure.

The index requires a single resolved role with positive demand, counted work, no remaining activation room and full regular minutes. Its identity includes the pool, shift geometry, roster and ledger revision. Any relevant change, including removal, uncounted duty, changed activation or rollback, causes another ordinary first visit. It stores upper bounds only and limits both pool entries and indexed seats to 16,384 per decode.

## Measurement

The [script](compare.py) imports the earlier slot code from Git base `b402d180621e0eb8a5f47f1d29d48d8e3817bcb9` and shares every other dependency. Each experiment starts a ten-person shift with a cap of eight. A packed worker has duty across all three work windows, with a change of aircraft at each break. A lightly loaded worker has one 45-minute booking. These alternate requests on one ledger use 50 line numbers and ten durations from 10 to 100 minutes, varying the release and one- or two-seat demand. No request commits additional work.

| Active / packed | Nonempty of 500 | Lookups before | Lookups after | CPU before (ms) | CPU after (ms) |
| --- | ---: | ---: | ---: | ---: | ---: |
| 0 / 0 | 500 | 5,000 | 5,000 | 57.086 | 42.234 |
| 8 / 0 | 500 | 4,000 | 4,000 | 40.907 | 49.358 |
| 8 / 6 | 500 | 4,000 | 1,900 | 56.001 | 34.940 |
| 8 / 8 | 62 | 4,000 | 1,200 | 38.660 | 14.432 |

Each median covers five alternating runs from fresh caches. Lookup counts come from separate instrumented runs. The active but lightly loaded case incurred overhead without reducing lookups. Shared-host timing varied even for the empty control, which never uses the index. The [record](results.json) includes raw times, source and output hashes, hardware and a peak RSS of 65,300 KiB under a 500 MiB address-space limit. No extrapolation to fleet timing is warranted.

The [focused tests](../../../tests/unit/test_saturated_slots.py) cover 1,728 randomized start requests, exhaustive placement decisions, final failures, changed shift geometry, locked breaks, overtime, DST, mixed roles, qualifications, activation, rollback and travel.

## Reproduce

Run from `focus-app` with the verification dependencies and the Git base available. For optional native parity tests include the [trial wheel](../native/SWEEP.md) on the Python import path.

```bash
source .venv/bin/activate
(ulimit -v 512000 && PYTHONHASHSEED=0 PYTHONPATH=. python -B evidence/30/saturated/compare.py) > /tmp/saturated.json
(ulimit -v 512000 && python -m pytest -q tests/unit/test_saturated_slots.py \
  tests/unit/test_outgoing_transfer.py tests/unit/test_slot_empty_sweep.py tests/unit/test_slot_reuse.py \
  tests/unit/test_exact_placement_reuse.py tests/unit/test_exact_shortcuts.py tests/unit/test_crew_selection.py \
  tests/unit/test_ledger.py tests/unit/test_ledger_properties.py tests/unit/test_mixed_duty_insert.py \
  tests/native/test_sweep.py tests/native/test_ledger.py)
```

## Full schedule comparison

[Two synthetic aircraft](plans.json) each carried 7,500 jobs and shared a single production team. The [driver](plans.py) changed only the candidate-start generator between the archived and revised implementations. It used the same in-memory cut, fresh contexts, a fixed clock for algorithm decisions, zero improvement moves and no CP-SAT. The canonical hash of each entire candidate, FINAL proof, accepted moves and retained PATH records matched. Both plans covered all 15,000 jobs and had zero violations and zero required skips.

| Purpose | Assignment segments | CPU before / after | Elapsed before / after |
| --- | ---: | ---: | ---: |
| Executable | 8,298 | 29.829 / 27.711 s | 29.917 / 27.745 s |
| Forecast | 14,574 | 53.810 / 50.460 s | 54.742 / 50.932 s |

Each timing is one observation, with the order reversed for forecast. It includes context construction, both decodes and validation, excluding fixture preparation, persistence and publication. Peak RSS was 511,048 KiB for the experiment. The two-aircraft timing is insufficient to project a fleet runtime.

```sh
PYTHONHASHSEED=42 .venv/bin/python -B -m evidence.30.saturated.plans
```
