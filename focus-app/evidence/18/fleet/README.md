# Two shifts across 50 synthetic aircraft

**All 12 executable candidates passed independent validation with zero violations and zero required skips.** Each of three absence scenarios ran twice in separate processes. All scheduling decisions matched the repeats and the [Stage 17 trials](../../17/fleet/README.md).

The first shift scheduled 800 jobs with 1,416 assignment segments. The second cut recorded 12 completed jobs and one reported absence. It used the existing rosters without requiring a daily attendance list.

| Second shift | Scheduled | Deferred | Assignment segments | Known finishes | Workers assigned across aircraft |
| --- | ---: | ---: | ---: | ---: | ---: |
| [Inspector absent](inspector.json) | 788 | 0 | 1,403 | 50 | 104 |
| [Mechanic absent](mechanic.json) | 700 | 88 | 1,235 | 42 | 103 |
| [Same mechanic absent, backup newly qualified](contingency.json) | 788 | 0 | 1,402 | 50 | 104 |

The validator covered 15 required groups. The first shift had no prior commitments. For every second shift it checked all 1,416 prior segments against the accepted fixture assignments. A separate scan found no worker overlaps.

With the mechanic absent, eight jobs moved beyond their original inspection starts. The rules leave those unsafe inspections unplaced. Eight jobs deferred directly and another 80 depended on them. The eight affected aircraft have unknown costs. Adding only a verified synthetic SKILL record for an existing roster member preserved all eight starts through crew changes. The complete cases each had 40 exact rates and ten model estimates. Their fleet penalty was 460,681,975/198 cents ($23,266.77 for display).

## Measured seconds per cut

| Scenario | Full | Repair | Full repeat | Repair repeat |
| --- | ---: | ---: | ---: | ---: |
| Inspector | 15.672 | 16.573 | 21.344 | 30.104 |
| Mechanic | 12.140 | 12.459 | 28.581 | 30.371 |
| Qualified backup | 19.588 | 20.593 | 24.208 | 17.764 |

Fixture generation, acquisition, admission and verified snapshot replay accounted for 69% of the summed cut times. The balance included context construction, scheduling and final validation. Concurrent tests affected timings. Recording the first fixture head took another 0.458–1.598 seconds.

Each synthetic cut was set 20 minutes before shift start. The trials use 16 jobs per aircraft, zero improvement moves, no optional solver and no tool feed. They stop before publication and display. They cannot establish the 15-minute end-to-end target at production volume.

## Reproduce from the application directory

Run `python evidence/18/fleet/verify.py` to check the saved files. The following commands generate fresh files in a temporary directory. Verification compares every recorded field except timings and the identifiers that depend on them. It excludes coverage only when comparing against the previous validator.

```sh
set -e
. .venv/bin/activate
out="$(mktemp -d)"
for suffix in "" "_repeat"
do
    python -m evidence.17.fleet.trial --role inspector > "$out/inspector$suffix.json"
    python -m evidence.17.fleet.trial --role mechanic > "$out/mechanic$suffix.json"
    python -m evidence.17.fleet.contingency > "$out/contingency$suffix.json"
done
python evidence/18/fleet/verify.py "$out"
```
