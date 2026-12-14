# Can we reprice one missed inspection without searching all the work choices?

**Yes in this inspection model.** A repair of the existing bookings returned the same minimum fleet penalty as a fresh solve for each of 145 possible work records. Median matching time fell from 11.390 ms to 1.505 ms. This experiment measures a shared QA calendar with 50 aircraft, 56 available inspection slots and six mechanic jobs that can change. The method does not solve the multi-phase aircraft schedule.

[Algorithm](rebook.py) · [Results](rebook.json) · [Independent checks](test_rebook.py) · [Original calendar](SLOTS.md) · [All verified work vectors](CHECKPOINTS.md)

## Why a fixed value for each job can mislead

Both choices below use 95 verified standard minutes. A and F have no progress. B and C are planned work. D and E are eligible substitutions. All other aircraft compete for exactly the same reservations under both choices. With progress on B and C exchanged, a cheap-looking assignment needs a different combination of slots. The lower bound reverses the ordering.

| B, C, D, E verified minutes | Bound from frozen slot prices | Fleet cost after rebooking |
| --- | ---: | ---: |
| 20, 30, 30, 15 | $584,052.71 | **$584,052.71** |
| 40, 10, 30, 15 | **$583,490.84** | $590,323.40 |

The wrong choice adds **$6,270.69** of conditional penalty in this example. Across 10,083 pairs with unequal penalty, the lower bound favored the costlier choice 352 times. It equaled the final cost on just 10 of 145 work records. The fixed prices describe the value of inspection capacity in one schedule. They cannot guarantee the order of alternatives after several releases change.

## What one comparison costs

1. Start from the original shared QA bookings for the accepted work vector. For this reduced matching problem alone, the rows and slots carry exact integer prices and a certificate that they sum to the matching cost. Check the certificate before using it. For each aircraft and legal slot the row price plus the slot price cannot exceed the cost of that pairing.
2. For the one observed set of verified milestones, reconstruct earliest legal inspection starts. A missed or partial mechanic job uses its protected backup time. Keep each unchanged aircraft's booking initially. Release only the rows whose eligible options changed.
3. With slot prices fixed, update each changed row price to the minimum eligible cost minus its slot price. The sum of all row and column prices is a valid lower bound. Only use this amount as a check.
4. For each released row, find an alternating path to an available slot. This can displace previously unaffected aircraft. As many as ten of the other 44 lines changed slots on a single repair. Charge the entire updated fleet. Verify the finished assignment and an equal cost bound before reporting any amount. An infeasible calendar or invalid certificate stops the comparison.

The measured repair includes checking the frozen certificate, the reassignments and the final price certificate. The fresh Hungarian solve also generates and verifies a certificate. Both receive the same prepared integer matrix. The driver alternates timing order and excludes input generation, SQL and display. The full archive of alternatives is used only for testing. A separate test enumerates all slot assignments in 200 random small calendars, including scarce, unavailable and surplus slots. All 200 costs matched.

## Decision for FOCUS

A feasible pre-shift aircraft schedule can supply the obligations for a team execution grade. There is no need for it to be globally optimal. Updating this grade uses reconciled facts. No second shift plan, job subset search or inspection solve is required. The ordinary grade remains a demonstration.

If someone asks how much one verified substitution changed projected penalties, this experiment shows how a small, fully modeled queue could be repriced offline. Use the original, observed and idle windows only when the [comparison requirements](SCALE.md#testing-economic-order-with-only-three-prices) hold. A feasible but nonoptimal fleet forecast cannot supply this certificate. The [delay experiment](IMPACT.md) shows how changes in heuristic search can otherwise masquerade as performance. Do not assign avoided dollars or dispatch priority from this experiment.

Run from the application directory with the project environment.

```sh
python -m evidence.30.points_next.rebook
python -m pytest -q evidence/30/points_next/test_rebook.py
```
