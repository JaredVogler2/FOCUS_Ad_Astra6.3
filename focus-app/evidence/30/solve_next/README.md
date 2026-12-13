# Exact start minutes for shared crews

For a single role requiring one, two or three people, the Python candidate generator can count available seats across a shift with three temporary integers. Each bit represents one potential UTC start minute. Ranges for one person are combined first, so overlapping qualifications or duty gaps can never provide two seats. Updating the three-person count before the two-person count, then the one-person count, prevents double counting. Once every minute has enough people, remaining people cannot add any starts.

The shortcut requires constant qualifications throughout the shift and either enough available activations for the entire crew or a pool restricted to already active people. Changing qualifications, mixed activation limits and windows wider than 4,096 minutes retain the event sweep. Regular windows still filter starts. All original finish, qualification, crew selection, travel and ledger checks run before every booking. A mask lasts one request and contains no chosen crew. The optional native trial still runs first when explicitly enabled.

## Reproduce

From `focus-app` with the verification environment and Git history present, run the following commands.

```sh
PYTHONHASHSEED=42 .venv/bin/python -B -m evidence.30.solve_next.compare > /tmp/solve-next.json
.venv/bin/python -m pytest -q tests/unit/test_slot_masks.py tests/unit/test_saturated_slots.py \
  tests/unit/test_slot_empty_sweep.py tests/unit/test_slot_reuse.py tests/unit/test_free_geometry.py \
  tests/unit/test_outgoing_transfer.py tests/unit/test_exact_placement_reuse.py \
  tests/unit/test_exact_shortcuts.py tests/unit/test_decoder.py \
  tests/unit/test_crew_selection.py tests/unit/test_crew_probe_reuse.py
```

The [driver](compare.py) changes only `_possible` between the version archived at `a377947` and the revised generator. Both use the same cache class, including the existing filter for fully activated teams. The [record](results.json) includes hardware, code hashes, raw CPU and elapsed times, start or booking digests and independent validation results. All inputs are synthetic. The process used a 1 GiB address-space limit on a shared worker.

## Start generation and booking

The first experiment varies the aircraft line across 50 identifiers for 500 fixed requests on one shared team. The second repeatedly books one 30-person team with 25 allowed activations across those lines. Each timed sample starts with a fresh cache and ledger. Medians cover six repetitions alternating order. A separate instrumented run compares crew probes and counts calls to the underlying free-range calculation. A cache hit avoids that calculation.

| Requests | People | Active / packed at start | Free-range calculations before / after | Median CPU before / after (ms) |
| --- | ---: | ---: | ---: | ---: |
| 500 fixed | 10 | 0 / 0 | 100 / 76 | 53.551 / 42.868 |
| 500 fixed | 30 | 0 / 0 | 300 / 216 | 45.706 / 35.600 |
| 500 fixed | 10 | 8 / 0 | 160 / 160 | 22.650 / 19.367 |
| 500 fixed | 10 | 8 / 6 | 112 / 112 | 18.251 / 17.692 |
| 500 fixed | 10 | 8 / 8 | 96 / 96 | 7.636 / 4.205 |
| 50 changing | 30 | 0 / 0 | 602 / 420 | 23.084 / 19.175 |
| 200 changing | 30 | 0 / 0 | 1,977 / 1,795 | 135.758 / 142.342 |
| 1,000 changing | 30 | 0 / 0 | 2,879 / 2,697 | 307.718 / 330.643 |

All start streams matched. The changing workloads placed 50, 154 and 173 requests in their one shift. Every crew probe, placement, failure and residual ledger matched. CPU improved in each fixed case and the first changing case. The two overloaded booking cases took 5% and 7% more CPU despite fewer free-range calculations.

## Paired Python schedules

Two synthetic aircraft shared a production team. Each carried 7,500 jobs. The comparison used one in-memory cut, fresh contexts, a fixed clock for algorithm decisions, zero improvement moves and no CP-SAT. Independent validation covered all 15,000 dispositions in both purposes with zero violations and zero required skips. Canonical hashes of the entire candidate, FINAL proof, accepted moves and retained PATH records matched within each pair.

| Purpose | Assignments | CPU before / after (s) | Elapsed before / after (s) |
| --- | ---: | ---: | ---: |
| Executable | 8,298 | 22.383 / 27.183 | 26.337 / 28.934 |
| Forecast | 14,574 | 61.282 / 50.751 | 65.847 / 53.587 |

Each timing is one observation, with order reversed for forecast. It includes context construction, solve and validation. Fixture preparation, persistence, publication and display are outside these timers. Peak process RSS was 511,944 KiB. The executable run slowed while the forecast improved. The mixed results and shared-worker variability limit any inference about whole-fleet speed.
