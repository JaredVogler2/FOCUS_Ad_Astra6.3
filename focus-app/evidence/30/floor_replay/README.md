# Fourteen days of synthetic floor feedback

Two [identical histories](results.json) from clean `6d7d71b` covered 50 synthetic aircraft, 42 shifts, the autumn clock change and both plan purposes. **This is a reduced-inventory correctness test.** It used 16 baseline tasks and eight possible repairs per aircraft, no neighborhood moves or delay-repair candidates and automatic shift repair. It cannot establish normal search quality, daily throughput, operational display timing or the 135,000-job result.

The [reviewer](verify.py) ran against clean `1580252`. It verified SQLite integrity and compared all 207,625 rows across 68 tables by stable keys, including raw sources. Both database files also had the same byte digest. Neither database changed during review. The signed-in application takes no dispatch authority from this research database.

Each purpose had 14 first-shift full solves and 28 later-shift repairs. All 84 plans had linked FINAL validations with all 15 groups accounted for, no violations and no required skips. The earlier accepted plan for each purpose supplied the next incumbent. Replaying every cut recovered the same decisions, estimates, exact penalties, commitments and grades. The reviewer independently summed all eight score components and used the canonical formula. Of 1,302 team shifts, 389 had demonstration scores and 913 were neutral. No simulated goal was late. The shift start times are simulated.

| Across 42 cuts | Executable | Forecast |
| --- | ---: | ---: |
| Census observations | 32,210 | 32,210 |
| Already verified complete | 10,387 | 10,387 |
| Scheduled | 12,591 | 0 |
| Conditional | 0 | 19,219 |
| Blocked | 7,995 | 659 |
| Deferred | 1,237 | 1,945 |
| Assignment observations | 21,026 | 28,663 |
| Priced deliveries | 438 | 1,608 |
| Unknown deliveries | 1,467 | 297 |
| Late among the priced observations | 10 | 84 |

These are repeated observations of the same work. The total of distinct jobs grew from 750 to 974, including 788 baseline orders, 182 released repairs and four new floor repairs. Active lines fell from 50 to 38. A price for the entire fleet remained unknown at every cut. On the last shift, two forecast finishes were unknown and the **known subset** cost 1,204,152,697 / 144 cents. No conditional assignment supplied an execution record.

| Result for each nonpast prior assignment | Executable | Forecast |
| --- | ---: | ---: |
| Kept time and crew | 1,617 | 2,070 |
| Same slot, alternate crew | 7 | 16 |
| Moved | 1 | 2 |
| Merged | 349 | 361 |
| Completed | 678 | 544 |
| Unsafe | 1,240 | 1,406 |
| Outside protected horizon | 16,614 | 23,554 |

Execution recorded 840 earned units, 380 earlier completions and 425 misses. Of 230 supported relief decisions, 206 involved another team's predecessor and 24 involved capacity. The supply history includes 106 arrivals, 39 datings, 36 new undated shortages, 14 slips and 14 unannounced slips. No off-plan work was earned here. The [cutoff crossing test](../../../tests/integration/test_fleet_simulation.py) separately covers pull-ahead.

## Reproduction

From clean `6d7d71b` in `focus-app/` with the locked environment and a private, empty `out`, run

```sh
for seed in 1 2136; do
    d="$out/floor14-$seed"
    mkdir "$d" || exit 1
    export PYTHONHASHSEED=$seed
    nice -n 7 python -m focus.sim.runner --aircraft 50 --days 14 --cs722 --release-lead-days 30 \
        --baseline-tasks 16 --rework-tasks 8 --horizon-days 70 --max-moves 0 --max-repairs 0 \
        --seed 2601027 --db "$d/fleet.db" > "$d/receipt.json" || exit 1
    nice -n 7 python tools/calibrate_scores.py sim "$d/fleet.db" --lead 20 \
        --out "$d/calibration" > "$d/summary.log" || exit 1
done
```

From clean `1580252` in `focus-app/`, set `proof` to the absolute path of [verify.py](verify.py). Run `PYTHONPATH="$PWD" python "$proof" "$out/floor14-1" "$out/floor14-2136" > "$out/results.json"`. The recorded hardware pertains to this host. Absolute program run time is outside the proof. Keep the private SQLite files outside the checkout.
