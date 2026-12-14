# When the shared QA calendar changes the answer

**Two 60-minute choices reverse order when aircraft share inspectors.** In this synthetic example the team has 100 available standard person-minutes. Completing A and B beats completing A, C and F by **$1,425.12** across the fleet. Giving each aircraft an independent inspector on the same calendar makes A, C and F appear **$9,240.77** better. Both choices do 60 minutes of planned work. Counting jobs, using standard minutes alone or pricing each line separately misses this difference.

The [study](slots.py) asks which subset of six ready mechanic jobs to complete now. At each of 40 feasible subsets it finds the least expensive assignment of 50 aircraft to shared inspection slots. Across 780 pairs of subsets, 19 pairs tied on cost in at least one model. **95 of the 761 remaining pairs reversed preference** when we removed contention. These are related choices on one constructed fleet. The fraction does not estimate a factory error rate.

| Completed now | Standard minutes | Shared QA fleet cost | Increase from best | Other 44 lines with changed finishes |
| --- | ---: | ---: | ---: | ---: |
| ABCF | 100 | $558,101.12 | $0.00 | 0 |
| ABC | 90 | $558,101.12 | $0.00 | 0 |
| ADE | 95 | $566,602.60 | $8,501.48 | 17 |
| AB | 60 | $572,865.11 | $14,763.99 | 12 |
| ACF | 60 | $574,290.22 | $16,189.11 | 21 |
| BD | 100 | $577,537.89 | $19,436.77 | 14 |
| CDF | 100 | $579,047.00 | $20,945.89 | 22 |
| None | 0 | $611,506.19 | $53,405.08 | 25 |

Differences use exact costs before rounding. At the minimum, 34 aircraft are late. ABCF wins the economic tie with ABC by doing more planned minutes. In this fixture F reaches QA at the same time even if deferred. Changed finishes include earlier and later assignments and can vary across equally good matchings. For CDF, 18 of the 44 background lines change penalty and their combined cost falls by $911.86. That offset is already included in the net $20,945.89 increase.

## Inputs held fixed

The clock starts at noon on October 26, 2026 in New York. One mechanic can do any combination of ready jobs fitting in the first 100 minutes. Each job has a reserved backup window after minute 520. Unneeded backup slots remain reserved so the alternatives change only which mechanic jobs finish now. The 44 other lines have staggered release times. The unit of comparison is the entire completed subset.

| Job | Line | Standard minutes | Other prerequisites ready | Backup finish | Tail after QA | QA start in best plan |
| --- | ---: | ---: | ---: | ---: | ---: | ---: |
| A | 1201 | 20 | 100 | 540 | 600 | 100 |
| B | 1202 | 40 | 160 | 580 | 460 | 240 |
| C | 1203 | 30 | 140 | 610 | 500 | 140 |
| D | 1204 | 60 | 120 | 670 | 580 | 1,020 |
| E | 1205 | 15 | 260 | 685 | 320 | 720 |
| F | 1206 | 10 | 320 | 695 | 240 | 1,080 |

* Each aircraft needs one 20-minute inspection. The shared QA calendar contains 60 consecutive slots from minute 100 with four fixed reservations removed. The other 56 slots compete across all lines. QA starts no earlier than completion of that line's mechanic work and other prerequisites. A finish exactly at the QA start is legal. The final tail uses independent capacity.
* The [price reconstruction](../dated/audit.py) uses the repository customer and minor model tables with seed 2601027. This sample has 25 model 9 and 25 model 10 aircraft. Ten use the same-model mean for a missing pair. All 50 retain the same rate, unload date, deadline and tail across every alternative. The deadline is local midnight after two full calendar days following CS744 unload. Penalty is the daily rate times positive minutes late divided by 1,440.
* The independent-inspector comparison gives each line its earliest legal calendar slot, even if another aircraft uses it. Only the shared calendar supplies feasible costs for evaluation.

## How the minimum is verified

[slots.json](slots.json) records all inputs, exact costs and a certificate per feasible set. Each cost matrix has 50 rows and 56 columns. Costs are integers in units of 1/15,840 cent. We solve with the [integer Hungarian implementation](../../../focus/gridiron/roster.py). Unavailable cells are excluded from the proof. Every aircraft receives one legal slot and no slot appears twice.

A separate difference-constraint pass constructs row values `u` and nonpositive column values `v`. For every allowed cell, `u[row] + v[col]` is at most its cost. Summing all row and column values therefore gives a lower bound on any feasible assignment. All 40 assignment totals meet their bounds exactly. The [tests](test_slots.py) independently reprice the assignments and bounds from the stored facts. They also try all assignments for 32 small rectangular matrices and reject invalid certificates. Repeating the study produced identical JSON bytes.

The optimum applies only to this reduced window with fixed backup bookings, one QA operation per aircraft and fixed remaining tails. It provides a controlled scoring test. It establishes no operational grade, actual savings, full FOCUS scheduling optimum or production runtime.

From the app root, in the project environment, run the following commands.

```sh
python -m evidence.30.points_next.slots > /tmp/slots.json
cmp /tmp/slots.json evidence/30/points_next/slots.json
python -m pytest -q evidence/30/points_next/test_slots.py
```
