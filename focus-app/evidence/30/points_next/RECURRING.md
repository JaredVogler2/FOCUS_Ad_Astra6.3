# What if both shifts forecast the same 50 deliveries?

**Price each delivery once at the end of the period.** In this synthetic study, adding both forecasts against the original plan counted the first shift's cost increase twice in 45 of 57 histories. That mistake reversed 174 of the 1,533 comparisons with unequal delivery costs.

[Exact results and assignment certificates](recurring.json) · [Study](recurring.py) · [Independent checks](test_recurring.py) · [Point calculation](DECISION.md#calculation)

[Try both shifts](period.html) and [compare job contributions](CREDIT.md). The prerequisite and successor can share credit while the total grade stays fixed.

## A $15,291.28 reversal

The first shift's plan is B and G. The second shift expects A and D if G finishes. Both histories below satisfy that prerequisite. Values are extra conditional fleet penalties above the same $558,745.50 starting forecast.

| Shift one completed | Shift two completed | Forecast increase after shift one | Further increase in shift two | Incorrect sum of both forecasts above baseline | Final increase | Joint points |
| --- | --- | ---: | ---: | ---: | ---: | ---: |
| G | A and D | $16,286.62 | $0.00 | $32,573.25 | **$16,286.62** | **69.0** |
| B and G | E | $0.00 | $31,577.90 | $31,577.90 | $31,577.90 | 39.5 |

The first crew misses B in the first history. The next crew completes its plan. B's delay remains in the forecast, so the second crew adds no further cost. Counting the same delay again would make the second history look cheaper. This is the largest such reversal. All arithmetic uses exact fractional cents before display rounding.

## Two shifts, one delivery ledger

Use the [same shared inspection calendar](SLOTS.md) on the same 50 aircraft, with the same rates, tails, prerequisites, protected bookings and 56 usable QA slots. The [input facts](slots.json) include 44 background lines. Charge minutes after two full local calendar days following planned CS744 unload at each aircraft's daily proxy rate divided by 1,440. The same-model fallback applies where the customer rate is missing.

* **Shift one** has a single mechanic available for the final 60 minutes before the shift boundary. B takes 40 minutes, C takes 30 and gate G takes 20. The crew can complete any combination that fits.
* **Shift two** has a single mechanic for its first 80 minutes. A takes 20 minutes, D takes 60, E takes 15 and F takes 10. A on line 1201 can start only after G on that line finishes. G can finish precisely at the shift boundary and A can start then. Without G, 15 otherwise capacity-feasible histories are unavailable. This prerequisite never crosses aircraft.
* **Reserved work** remains protected. Minute zero is the shift boundary. Missed G runs at minutes 500–520, ending exactly at the start of A's backup at 520–540. All other missed work keeps its original backup. Unused reservations cannot be reassigned. Each selected job finishes before the fixed handoff at minute 100. Later prerequisites can delay QA further. No work is split, no overtime or travel is added, and downstream QA assignments remain forecasts until the end of the study.

Before observing shift one, price all six possible first-shift outcomes assuming the best feasible continuation. Freeze B and G as the first obligation. Preserve its score for every later continuation. At the second cut, use only the verified first-shift outcome to determine eligible work. The second frozen obligation is A and D if G finished, otherwise D and E. The earlier forecast never becomes an additional labor obligation. For example, completing B alone followed by D and E earns all 75 second-shift planned minutes. The period still carries $13,777.82 of extra projected cost from the first shift.

Define C0 as the starting forecast, C1 as the best continuation after shift one and C2 as the terminal fleet price. Every forecast covers the same deliveries. The exact change is

```
(C1 − C0) + (C2 − C1) = C2 − C0
```

The incorrect sum is (C1 − C0) + (C2 − C0). The identity for changes does not establish who caused a delay. It needs consistent scope and pricing. A changed forecast from new defects or an external part delay needs evidence and review before attributing responsibility.

## How we checked the score

An independent test tries all 128 subsets of the seven jobs. Capacity and precedence leave 57 feasible histories, 36 distinct sets of early releases and 21 exact price levels. Each saved matching assigns every delivery to one allowed QA slot, with no slot reuse. The test reprices all 50 deliveries in every history and verifies the matching's dual lower bound. The proof applies only to this fixed inspection problem.

The [independent-period composer](PERIOD.md) rejects these overlapping delivery identifiers. A flat menu of independent jobs would also be invalid because removing G while keeping A violates precedence. Instead, each frozen shift uses its own validated menu. The complete history uses the same cost intervals and 80% output, 20% adherence formula once across the reachable terminal prices. Expected minutes total 140 when G finishes and 135 when it does not. Each job contributes standard minutes only in its eligible shift. The test reconstructs the intervals and score independently, including all 63 equal-cost pairs. Adding verified work never lowered the result in the 393 feasible subset comparisons in this fixture.

| Comparison across 1,533 unequal-cost pairs | Costlier choice preferred | Tied |
| --- | ---: | ---: |
| Sum of both forecasts relative to the first plan | 174 | 0 |
| Average of exact shift points | 114 | 1 |
| Average weighted by expected standard minutes | 94 | 0 |
| Pooled execution alone | 296 | 12 |
| One score at terminal fleet cost | 0 | 0 |
| Same score displayed to tenths | 0 | 0 |

Economic order is built into the formula. The comparisons share inputs and do not estimate a factory error rate. This is a bounded test of two decision windows with unchanged assumptions, verified completions and no disputed blockers. The figures are conditional estimates, with no claim of realized savings, production validation or an optimum for the full scheduler. Live use would need stable delivery and job IDs, preserved original shift plans, dated evidence of changes, and review of any missing or changed commitments. A period ending before delivery would still show forecast exposure. No issued assignment, D-27 demonstration score or award changed.

## Reproduce

Run from the application directory. The 15 selected tests passed and the repeat output matched byte for byte.

```sh
python -m evidence.30.points_next.recurring > /tmp/recurring.json
cmp /tmp/recurring.json evidence/30/points_next/recurring.json
python -m pytest -q evidence/30/points_next/test_recurring.py evidence/30/points_next/test_slots.py evidence/30/points_next/test_period.py
```
