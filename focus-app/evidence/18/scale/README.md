# Stage 18 independent validation at 51, 100 and 150 aircraft

All six synthetic candidates passed with **zero violations and zero required skips**. A second FINAL validation, including an independent rebuild of the validation indexes, took **0.188 to 0.730 seconds** and produced byte-identical canonical receipts for all six candidates.

Each aircraft has 14 synthetic operations. The fixture includes intentional holds, incomplete evidence, part dependencies, shared crews and inspections. Aircraft with unresolved work keep unknown completion times. The benchmark uses the owner rate table and stops before publication, readback, dispatch and display. It gives no timing guarantee for a 375,000-job cut or live systems.

| Aircraft | Purpose | Jobs | Segments | Known / unknown aircraft | Cut (s) | Solve (s) | Cached FINAL (s) | Fresh FINAL (s) | Peak MiB |
| ---: | --- | ---: | ---: | ---: | ---: | ---: | ---: | ---: | ---: |
| 51 | EXECUTABLE | 714 | 1,025 | 41 / 10 | 8.786 | 2.910 | 0.170 | 0.214 | 130.6 |
| 51 | FORECAST | 714 | 1,114 | 47 / 4 | 8.786 | 2.997 | 0.165 | 0.188 | 130.6 |
| 100 | EXECUTABLE | 1,400 | 2,047 | 81 / 19 | 15.248 | 8.545 | 0.578 | 0.552 | 210.2 |
| 100 | FORECAST | 1,400 | 2,192 | 94 / 6 | 15.248 | 9.195 | 0.642 | 0.730 | 210.2 |
| 150 | EXECUTABLE | 2,100 | 3,095 | 122 / 28 | 19.272 | 12.257 | 0.691 | 0.635 | 272.7 |
| 150 | FORECAST | 2,100 | 3,357 | 142 / 8 | 19.272 | 15.244 | 0.786 | 0.692 | 272.7 |

Each size ran in its own Linux process, sequentially. Cut includes fixture generation, acquisition, admission and replay from the sealed inputs. Both purposes use that cut. Peak RSS is the whole process high-water mark across both purposes. The same cut time and process peak appear on both rows.

Solve includes the two candidate paths and the cached FINAL. Context construction is measured separately in JSON. Fresh FINAL includes rehashing the plan and rebuilding the input directly from the snapshot. Times are single observations on a shared host. The solver reports integer milliseconds for cached FINAL. Additional measurements use wall-clock nanoseconds.

## Validation coverage

- All 12 search candidates ran all 14 PATH checks. The observer calls the independent validator, records its original receipt and checks that the neutral seed, economic redispatch and first FINAL share one validation input per solve.
- All six final plans and their six repeats covered all 15 required groups. Each recorded 14 CHECKED groups and one justified VACUOUS group. No accepted plan precedes these cuts, so E_COMMITMENT has no rows. V6 checked personnel duties. Its tool subcheck was vacuous because this fixture has no tool feed.
- Graph and parts validation (V2 and V9) shares one topological traversal in `focus/validation/dependencies.py`. Their combined time was 6.1 to 31.6 ms. Plan hashing took 67.4 to 268.2 ms. Assignment, calendar, windows and qualification checks combined took 59.3 to 231.5 ms.
- The JSON files record candidate and validation IDs, receipt hashes, each group's count and status and the independent timing of each validation function. Grouped checks share a pass. The remainder includes receipt construction. Timing stays outside the canonical validation receipt. Equality applies to the same candidate bytes. A new solve may contain different timing fields and identifiers.

## Reproduce

From `focus-app` on Linux with the project virtual environment installed, run the following commands. Each invocation replaces its own JSON measurement.

```bash
. .venv/bin/activate
PYTHONHASHSEED=0 python -m evidence.18.scale.bench 51
PYTHONHASHSEED=0 python -m evidence.18.scale.bench 100
PYTHONHASHSEED=0 python -m evidence.18.scale.bench 150
```

`study_cut` uses the deterministic template seed 2601027 with owner rates. Each solve disables optional solver search and sets maximum moves and repairs to zero. Both heuristic candidate paths still run through the independent gate.
