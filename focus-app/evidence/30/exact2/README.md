# Duty ledger replay for dense single-aircraft work

**Synthetic crew-selection experiment.** The [full-density reference](../pipeline-1/1/python.md) took 14.47 seconds for the forecast first pass on one aircraft, with 10,166 forecast crew rows across 7,500 inventory jobs. The [decoder profile](../exact/after.json) points to repeated duty probes. This experiment isolates the cost of replaying other bookings within each probe. It does not remeasure that first pass or establish a 50-aircraft time.

## What was measured

A ten-person pool has one, two and three-certificate holders in the same proportions as the dense source generator. A single line has zero same-aircraft travel, an activation cap of eight people and a 200-minute window. Each trial asks the real crew selector to fill 900 one-, two- and three-seat requests for 15 minutes. Each person already active has either nine or eighteen five-minute bookings. A control starts with nobody active. These are alternative read-only probes on the same ledger within each trial.

Each case alternates base commit `59d0a9587201f4c22031ee17c4a0efd5423d2157` and the [revised implementation](../../../focus/engine/ledger.py) four times with fresh ledgers. A fifth pair collects cProfile call counts. Both implementations made 6,960 calls to `DutyLedger.plan` per trial. The script compared every choice, including the exact diagnostic, ordering preference, booking and proposed duties.

| Prior bookings per active person | Median CPU seconds before → after | Median elapsed seconds before → after | Window overlap calls before → after |
| ---: | ---: | ---: | ---: |
| 0 | 0.2175 → 0.1854 | 0.2175 → 0.1885 | 15,000 → 15,000 |
| 9 | 0.4243 → 0.2716 | 0.4250 → 0.2761 | 236,400 → 15,144 |
| 18 | 0.5214 → 0.2504 | 0.5216 → 0.2532 | 457,800 → 15,288 |

The deterministic overlap counts measure repeated summation of regular and overtime minutes. Conflict checks run separately against every relevant physical duty. CPU and elapsed times vary with shared host load. The [measurements](results.json) record each trial, host platform, policy SHA, base Git revision and both source hashes. Host hardware was an Intel Xeon Platinum 8573C with a four-CPU quota and 16 GiB memory limit.

## Safety and limits

A cached summary is valid only for the same committed person-shift and immutable availability window. All existing duty must be unlocked, located on one aircraft and free of derived transfers. The new segments must use that same aircraft with zero travel time between consecutive tasks. Every new segment still undergoes conflict, window and cumulative budget checks. Tool and activation gates remain unchanged. Any change of shift contents, including rollback, discards its summary. The physical timeline retains an unchanged prefix of identical immutable objects and updates the rest in end-time order.

Mixed lines, nonzero same-line transfers, unlocated work and locked histories still take the full replay path. The optimization reduces repeated probes on an unchanged shift. It does not eliminate all linear scans, tuple copies or storage of historical booking rows. Commit still rechecks the selected booking.

[The differential tests](../../../tests/unit/test_exact_duty_insert.py) compare 1,000 seeded operations to full replay. They also reconstruct the physical index after changes and cover nested rollback, replacement windows, caps, OT, multiple aircraft, travel, carry-in and unknown origins. The targeted suite below passed 95 tests.

## Reproduce

From `focus-app` with the verification environment and Git history available, run the following. The benchmark loads both ledgers from Git in the same process. The revised ledger and shared crew selector come from commit `c4c8b753462663aa942ef6c8c4c3d7532f33892a`, preserving the measured API for both cases.

```bash
PYTHONHASHSEED=0 .venv/bin/python -B -m evidence.30.exact2.compare > /tmp/focus-duty-probes.json
.venv/bin/python -m pytest -q tests/unit/test_exact_duty_insert.py tests/unit/test_ledger.py \
  tests/unit/test_ledger_properties.py tests/unit/test_exact_shortcuts.py tests/unit/test_crew_selection.py \
  tests/unit/test_slot_reuse.py tests/engine/test_qa_inspector_competition.py
```
