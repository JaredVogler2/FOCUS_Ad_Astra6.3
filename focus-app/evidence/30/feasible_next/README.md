# Can the second pass reuse the first feasible schedule?

**Keep both scheduling passes.** On the same 11,588 released jobs, economic redispatch reduced forecast controllable penalties by **$115,937.58** relative to the first feasible schedule. The penalty fell from $6,890,933.90 to $6,774,996.32. Those are conditional estimates for a synthetic fleet. The executable comparison improved travel plus waiting and retained 40 unknown finishes. It cannot yield a whole-fleet dollar total.

[Paired solves](results.json) · [Driver](compare.py) · [Repeated placement](repeat.json) · [Replay driver](repeat.py) · [Checks](test_feasible.py) · [Related SQL cycle](../denser_sql/README.md)

## Why a second placement matters

The [optimizer](../../../focus/engine/max/optimizer/orchestrator.py) derives the urgency of ready work from projected aircraft completions in the neutral schedule, the marginal costs and remaining slack. These priorities change which work wins a shared crew. The economic pass changed 9,474 executable and 17,067 forecast phase records, including release milestones. Reusing the entire schedule would discard those changes. Reusing the old crew at the same time would also produce a different plan.

The experiment tests a narrower shortcut for ordinary work. It requires an accepted neutral candidate on the same synthetic snapshot and purpose. Take the first shift where the current lower start bound can still meet the shift cutoff. Consider the prior start only if it is the first regular opening on that shift at or after this bound. Require the same assignment, shift and pool, recheck both start and finish limits and refit every segment including breaks and overtime. No earlier minute can win in the normal search order. Ask the current crew selector and duty ledger to book the work from scratch. Success avoids a sweep of possible start minutes. A failed attempt reserves nothing and the complete search restarts, including the initial minute.

Inspection work, retained crews, bounded incumbent moves, repairs and any solve carrying a defense object use the ordinary search. The driver injects this change in one isolated offline process only. It does not enable it in the application.

| Economic pass | Executable | Forecast |
| --- | ---: | ---: |
| Crew bookings | 9,990 | 13,759 |
| First opening booked without another sweep | 4,397 | 4,647 |
| Of those, crew changed | 560 | 1,529 |
| First attempt rejected and retried normally | 247 | 696 |
| All calls using ordinary search, including retries | 5,593 | 9,112 |
| Rust calls for the two passes, ordinary → trial | 22,271 → 17,874 | 30,800 → 26,153 |

## Evidence and timing

All eight full solves matched the [previous fixture](../collection_next/denser.json) on both retained PATH candidate and proof hashes, FINAL candidate, decision digest and proof, known costs, unknown counts and independent checks. The two versions matched on the economic weights. Every result covered all 11,588 jobs, 43,229 dependency edges and 50 aircraft with zero violations and zero required skips. The executable plan has 10,763 assignment segments. The complete forecast has 14,770 segments and no deferred phases. All 50 delivery dates depend on the synthetic assumptions including eTRAC arrival estimates. No part date certifies receipt.

There was no prior commitment in this 50-aircraft input. A separate test supplied three incumbent assignments. The ordinary path retained the KEPT, MERGED and COMPLETED outcomes and checked all three independently. Additional tests cover an invalid neutral seed, repair mode, changed bounds, cross-shift conflicts, an unavailable prior crew and two airlines competing for the same mechanic.

Each paired solve used a fresh context. The clock includes context construction, both decodes, both PATH gates, winner assembly, independent FINAL validation and a full collection with the result still live. The order was ordinary, trial, trial, ordinary for each purpose. Medians below have only two samples per cell on a shared host.

| Solve | Median CPU seconds, ordinary → trial | Median elapsed seconds, ordinary → trial |
| --- | ---: | ---: |
| Executable | 19.811 → 20.719 | 20.078 → 21.094 |
| Forecast | 27.575 → 24.707 | 30.034 → 24.902 |

The paired solve process peaked at 686,784 KiB RSS including input preparation. The executable median increased and the forecast median decreased. Times varied even for the unchanged neutral stage. One forecast control shared a logical CPU with a short test run. These observations cannot establish a reliable overall improvement.

The separate replay times only economic decoding. A checked neutral seed and urgency map are fixed per purpose. The context keeps its static caches. Each decode resets readiness and constructs a fresh ledger. Three blocks in the same order give six observations per arm. Outside the timer, the driver compares ordered placement, deferred work, waits, every original booking, duty, activation and tool reservations. The diagnostic attempt count increases by the reported failed probes. The first replay candidate also passes its PATH check and matches the economic candidate from the full solve.

| Repeated economic decoding | Median CPU seconds, ordinary → trial | Median elapsed seconds, ordinary → trial |
| --- | ---: | ---: |
| Executable | 3.103 → 3.012 | 3.115 → 3.081 |
| Forecast | 4.647 → 4.350 | 4.679 → 4.358 |

The replay process peaked at 712,708 KiB including setup and comparison state. In each purpose the shortcut used less CPU on average in two of three blocks. Individual results overlap. **Keep the ordinary search in the application.** The reductions of roughly 0.09 and 0.30 CPU seconds on these repeated placements are too small and variable to support adopting the shortcut on this evidence. The application worker always passes a [defense object](../../../focus/engine/commitments.py), even on the first cut. This experiment deliberately avoids that path. Before any adoption, measure ordinary uncommitted work with a previously accepted synthetic plan and protect both commitment attempts, prerequisite handling and audited requeue. A lookup hit never authorizes reuse of a crew.

## Scope and reproduction

The fixed cut has 50 synthetic aircraft, 256 baseline and 160 potential rework jobs each, four positions with CS722 at position 2 and rework weights 1, 1, 4, 4. The fixture uses a 30-day release lead and 90-day calendar. The 11,588 visible jobs are 5.66% of the [204,675-job SQL input](../storage_sql/CAPACITY.md). No full-volume speedup follows from these measurements. The study excludes source setup, SQL, approval, publication and display. It neither establishes optimality nor measures the shift deadline.

Both drivers used one logical CPU with Linux niceness 12, a 2 GiB address-space cap and CPython 3.12.14 with cyclic garbage collection enabled at thresholds 70,000, 10, 10. Both arms used the synthetic protocol 3 Rust start search with no fallback. A fixed decision clock allows exact digest checks. External CPU and monotonic timers keep running. The experiment allowed zero improvement moves, zero repairs and no CP-SAT.

Use the application directory, its locked packages and the [native trial wheel](../../../docs/execution/NATIVE_DECISION.md#reproduction). Select an available CPU in place of 4. To preserve archived timings, run in a disposable checkout. The second measurement reads the first receipt and binds its exact bytes.

```bash
export PYTHONHASHSEED=42
nice -n 12 taskset -c 4 python -B -m evidence.30.feasible_next.compare > evidence/30/feasible_next/results.json
nice -n 12 taskset -c 4 python -B -m evidence.30.feasible_next.repeat > evidence/30/feasible_next/repeat.json
nice -n 12 taskset -c 4 python -B -m pytest -q -p no:cacheprovider evidence/30/feasible_next \
  tests/integration/test_economic_steering.py tests/unit/test_{commitments,slot_reuse,decoder}.py
```
