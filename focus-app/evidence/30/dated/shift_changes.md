# A later kit estimate followed by early receipt

The [three-shift test](../../../tests/integration/test_etrac_shift_changes.py) uses two synthetic model 10 aircraft. Both carry A → B → C, with a named mechanic for each 20-minute job. Only 1302/A needs the kit. Each successor starts the minute its predecessor finishes. Line 1301 completes its chain on shift 1 and leaves the open inventory by shift 2.

## What changes at each cut

All times are local to New York in October 2026. Each source cut precedes its shift by 20 minutes. The same event history is available to the fixture reader at all three cuts. The reader must exclude observations later than the cut, even if the event is present in the input file.

| October 26 cut | Latest visible evidence for 1302/A | Executable work on 1302 | Accepted forecast for 1302 | Late minutes | Forecast cost |
| --- | --- | --- | --- | ---: | ---: |
| 05:40 | At 05:35 the kit was expected October 29 at 00:10:05 | All three held | Oct 29, 00:11–01:11 | 71 | $3,918.31 |
| 14:10 | At 14:09 the supplier moved delivery to October 30 at 00:10:05 | All three held | Oct 30, 00:11–01:11 | 1,511 | $83,388.35 |
| 22:40 | Receipt at 22:35 was recorded at 22:39 | A → B → C, Oct 26 at 23:15 to Oct 27 at 00:15 | Oct 30, 00:11–01:11 | 1,511 | $83,388.35 |

The scheduled CS744 unload date is October 26. The two full grace days are October 27 and 28. The penalty clock starts October 29 at 00:00. The test compares exact fractions of the UA model 10 daily rate of $79,470.04, multiplied by late minutes and divided by 1,440. Only the displayed dollars are rounded. The revised ETA adds one full day of exposure. The blocked executable has unknown completion and cost on shifts 1 and 2.

**Why the final forecast and executable differ.** Under [R17.4](../../../../prompts/17_PLAN_REPAIR_AND_SEARCH_BUDGET.md), shift repair keeps feasible accepted slots and crew. The later ETA invalidates the first forecast. Early receipt clears the kit condition while leaving the revised slots feasible. The executable had no reserved slots for this aircraft, so it can use the newly available time and project zero late cost. The test also requests an unpublished full forecast on the same third cut and prior forecast. It finds the earlier finish with zero late minutes. The accepted forecast stays in place. Its projected penalty reflects the retained schedule and is avoidable in this example.

## Reproduce the checks

Run from the application directory with the test dependencies installed.

```sh
python -m pytest -q tests/integration/test_etrac_through_delivery.py tests/integration/test_etrac_shift_changes.py
```

- Each cut is admitted and rebuilt byte for byte from its retained source run. The same fixture journal carries both plan histories through all three shifts.
- The executable is published before the forecast. Six accepted publications pass independent validation, detached checks and stored readback with zero violations and zero required skips. Each later cut uses the correct previously accepted plan for each purpose.
- Forecast dispatch is rejected at every cut. On shift 3 the executable permits A. Dispatch still holds B for actual A completion, even though its future slot follows A in the schedule.
- The original acceptance record, stored stage bytes and three frozen team goals remain unchanged. Shift 2 adds no goals. Shift 3 adds three separate goals. Each original goal covers 20 minutes on line 1301. Forecasts create no performance obligations.

This is a synthetic fixture test with fixed clocks, a local store and fixture signing. Search moves and the optional solver are disabled. It checks release logic, plan stability and preservation of the grading baseline. It does not measure elapsed time, demonstrate production connectivity, test the dashboard or establish fleet-scale performance.
