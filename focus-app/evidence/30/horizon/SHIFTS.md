# CS722 across six successive shifts

**Only 28 of 50 aircraft retained a projected finish at all six cuts.** All 12 plans passed independent validation with zero violations and zero required checks skipped. A valid plan can still have missing finish dates. For each shift, report how many aircraft have a forecast alongside the cost for aircraft comparable across cuts.

This [reduced simulation](shifts.json) used 16 baseline orders and 10 potential repairs per aircraft, distributed 1 / 1 / 4 / 4 across positions 0–3. CS722 is position 2. The 80% share at positions 2 and 3 is illustrative. The [larger experiments](CS722.md) use different workloads. Both purposes ran a full solve at each day's first shift and repaired the prior plan at shifts 2 and 3. The simulated cut fell 20 minutes before each shift. These clocks cannot establish processing speed.

| Cut in October 2026 | Orders visible | Open | Newly visible repairs by position | Blocked / deferred in forecast | Priced finishes | Finishes lost / gained since prior cut |
| --- | ---: | ---: | --- | ---: | ---: | ---: |
| 26 S1 | 728 | 728 | 19 / 13 / 22 / 2 | 0 / 0 | 50 | — |
| 26 S2 | 729 | 651 | 0 / 0 / 1 / 0 | 13 / 257 | 31 | 19 / 0 |
| 26 S3 | 729 | 638 | 0 / 0 / 0 / 0 | 0 / 0 | 50 | 0 / 19 |
| 27 S1 | 763 | 634 | 3 / 2 / 6 / 3 | 5 / 201 | 32 | 18 / 0 |
| 27 S2 | 763 | 614 | 0 / 0 / 0 / 0 | 5 / 39 | 46 | 2 / 16 |
| 27 S3 | 763 | 600 | 0 / 0 / 0 / 0 | 5 / 174 | 35 | 14 / 3 |

- **First day.** All initial shortages had synthetic eTRAC dates. The floor simulation introduced a newly undated shortage and a repair at CS722 by S2. One part hold and 12 blocked successors accounted for the 13 blocks. The 257 deferrals comprised 51 jobs whose earliest feasible start exceeded a committed start and 206 with unplaced predecessors. The 31 aircraft priced at both S1 and S2 retained their finishes. Forecast coverage recovered by S3.
- **Next morning.** New work comprised 20 baseline jobs, 13 repairs from the release calendar and one additional defect at position 0. Of 32 aircraft with a known finish at both Oct 26 S3 and Oct 27 S1, four slipped, the largest by 30,265 minutes. All four received new baseline work. Simulated cost on the 32 rose by **$68,010.55**. Eighteen other aircraft lost their forecast finish. Fleet cost therefore remained unknown at the new cut. The changes cannot be attributed to rework alone.
- **Performance and stability.** The [audit](../staggered/simulation/verify_fleet.py) linked 186 team-shift records to their original executable plan and goal identity. Of 497 frozen units, 276 were earned, 169 missed and 52 done before shift. Executable commitment records included 209 kept, three crew changes and one move. Other outcomes include completed, merged, unsafe and outside the protection horizon. These are records across five transitions and can cover the same assignment more than once.

The [comparison](shifts.py) uses each order's first appearance and the source's stable repair flag and station. It retains all finish vectors in synthetic line order 1201–1250 as UTC epoch minutes or null. It checks the [pricing inputs](../dated/audit.py), local CS744 unload plus two full calendar days and every minute-based charge. Each pair of subtotals uses exactly the lines priced at both cuts. Missing dates carry no assumed value. This two-day study measures forecast revisions. It supplies no actual aircraft deliveries or evidence of employee performance.

Two separate runs reproduced the same 12 decision digests and the complete comparison file byte for byte. The second used the simulator CLI at `346bbec`.

## Reproduce

From `focus-app` with the project environment active, run the offline checks alone or rebuild the study in a fresh directory.

```sh
python -m pytest -q evidence/30/horizon/test_shifts.py
work=$(mktemp -d)
python -m focus.sim.runner --db "$work/floor.db" --aircraft 50 --days 2 \
  --baseline-tasks 16 --rework-tasks 10 --release-lead-days 30 --horizon-days 70 \
  --cs722 --rework-weights 1 1 4 4 --complete-etrac --max-moves 0 --max-repairs 0 \
  --seed 2601027 > "$work/run.json"
python -m evidence.30.horizon.shifts "$work/floor.db" "$work/run.json" > "$work/shifts.json"
cmp "$work/shifts.json" evidence/30/horizon/shifts.json
```
