# Normal pre-shift refresh study

[Owner clarification, December 20](../../../docs/execution/OWNER_REQUIREMENTS.md) · [A-100](../../../docs/execution/DECISIONS.md) · Synthetic only. No change to production settings or operational behavior.

## Timing and comparison

The **900-second target** is for a normal pre-shift cycle. Start at the earlier of the cutoff and the first pull of any inputs for this cycle. Include every remaining scan and digest, data transfer, verification, correction, removal, fallback, reconstruction, queue wait, scheduling pass, validation, durable write, readback, signing, acceptance, publication, dispatch check and signed-in render through the **first verified lead board**. In particular, do not subtract work performed by the producer for the measured cut. Record any genuinely prior preparation, background costs and starting storage separately.

Maintain distinct observations for the initial snapshot and exceptional recovery. They may exceed 900 s. If an ordinary refresh has to fall back, its entire elapsed time stays on that cycle. The 20-minute operating window, first lead display, delivery forecast completion and usable manager fleet remain separate measures. Show forecast work duration and cumulative time from the same start. No conditional placement supplies a dispatch action.

| Normal-cycle arm | Input at cutoff | Derived data |
| --- | --- | --- |
| Full | Complete fresh, independently censused read | Rebuild all rows |
| Changes | Authenticate the base, explicit before-images, additions, corrections and deletes against an independent current census | Rebuild all rows |
| Changes and reuse | Same authenticated refresh | Reuse only unchanged, verified rows with all dependencies bound to the current cut. Recompute changed or unproven rows |

For each arm, start from equivalent prior state, keep the same released work, timing policy, whole-fleet solver, scope, protections and independent checks. Exercise quiet and high-change shifts. Include a retroactive correction, an explicit deletion, an aircraft entering scope and one leaving it. Reconcile the complete job set, held orders, prior commitments, roster, dated and unknown delivery costs, decision digests, validation coverage, signed manifests and browser values against the full control. Register and retain failed trials. Reject missing revisions, untrusted caches and divergent decisions. A separate verified full export remains available after unusable incremental input. Fail closed if that export cannot be verified.

The primary scale is 135,000 released baseline and written rework orders across 50 aircraft. Any smaller integration control must identify its scale. A pre-shift result requires usable signed-in rows. A query profile, an initial load, the earlier order-only [source exchange](../verified_refresh/README.md) and the [resident worker experiments](../resident_cut/README.md) each answer a narrower question. The three-arm endpoint comparison is pending. No strategy is selected.

## Matched experiment

Use the locked verification dependencies, optional native wheel, Chromium and Docker. Start in a clean application checkout and use a new private folder for each trial. The observer limit is 14,400 seconds per cycle. The application policy and shift deadline stay unchanged.

```sh
python -m pytest -q evidence/30/shift_refresh tests/unit/test_order_refresh.py tests/unit/test_order_history.py tests/unit/test_order_delta.py
bash evidence/30/shift_refresh/run.sh /path/to/new-pilot-folder 389
bash evidence/30/shift_refresh/run.sh /path/to/new-primary-folder 135000
```

1. [Generate](scenario.py) two consecutive cuts with the same shift calendar, year, seed, shared workers and 50 active lines. The pilot reduces the inventory to exercise the full integration. The initial run establishes real accepted executable and forecast history at S1. The next shift uses automatic planning, including the ordinary repair or full-solve decision. Each run retains 400 moves, 20 repairs and the policy time budgets.
2. [Restore the same signed prior state](replica.py) for every arm. Business events occur at the synthetic origin before cutoff. The harness verifies all old rows, advances the external inputs in one transaction and checks the resulting population. Record simulated source setup and resets separately. The economic register covers all 51 lines across time. Line 1251 leaves and 1250 enters. One withdrawn repair is replaced, a baseline order completes, and a retroactive correction keeps its old load time. A busy shift revises about 60% of descriptions and changes additional durations.
3. [Measure](run.py) each cut with isolated role workers. The direct full arm uses SQL capture without a simulated wire exchange. [Changes](orders.py) reconstructs the master order feed using a signed interval, canonical before-images and versioned history. It charges regeneration of the producer's old and new populations, transfer encoding, reconciliation, export, byte comparison and typed reconstruction to this shift. Every arm still pays for a complete independent SQL census and full reads of all other inputs. Payload bytes cover only the exchange. They cannot establish lower database traffic. The prior digest is verified after refresh. A fourth trial truncates the signed change stream and counts both the failed attempt and the full reload as exceptional recovery.
4. [Derived reuse](derived.py) applies only to census-owned job columns that depend on the same current inputs. Bind the previous snapshot, policy, scope, schema, code, count and order digest. Authenticate the entire cache before yielding a row. Recompute missing or changed jobs, rebind every source evidence ordinal and persist a new cache. Rebuild the rest of admission, the schedule, dispatch decisions and both read models. Full manifest verification remains mandatory.
5. [Compare](verify.py) the 46 captured dataset records, all typed job columns from this provider, inventory, exact costs, both decision digests, prior accepted plans, goal contents, validation counts, search work and rendered values. Each role keeps its original access and display checks. Times and plan-specific identities must match their own durable receipts. The earlier of first pull and cutoff starts the shared clock. Report the first verified board, verified forecast publication, and signed-in manager fleet separately. Retain expired, unequal and failed trials. No speed claim from a single comparison.

The preflight suite passed 177 checks including these new cases. The first attempt found that a damaged full recovery export fails earlier at input digest verification. It also caught a change to the hashed source of an older study. The older study remains byte-identical and both regression checks now pass. Endpoint observations are pending.

## Retried observations

The [first pilot](pilot-1.failure.json) on d6fcc97 reached source verification in 51.285 seconds on the initial cut. The trial rejected its own missing derived observation. The original hook only saw the ordered projection for shared snapshots at or above 100,000 jobs. The smaller fixture took the ordinary mapping path. The observer now covers both and tests identical values against the original provider. The new test initially modeled the census map with ID keys. It now uses the actual job key for the census and a separate ID index. The failed attempt produced no usable display.

The [independent source check](scale.py) runs on the same 135,000-order fixtures using `python -m evidence.30.shift_refresh.scale /path/to/new-source-folder`. It checks order keys, baseline and written rework counts, all bytes in each reconstructed cut, rejection of a damaged exchange and recovery against the full export. This narrower check provides no scheduling, SQL or display result.

## Primary source verification

The [clean e492c13 replay](primary-input/checkout.json) used 124,706 released baseline orders and 10,294 written repairs across 50 aircraft per cut. The [independent reader](test_primary_input.py) checks the pinned order digests, interval counts and full fallback accounting. The `direct_sql` control label in this source-only replay identifies the direct bypass of exchange. Its input came from the synthetic generator in memory. These observations contain **no SQL, scheduling or display timings**.

| Shift | Unchanged | Updated | Deleted | Inserted | Complete export bytes | Change payload bytes | Damaged attempt and full fallback bytes |
| --- | ---: | ---: | ---: | ---: | ---: | ---: | ---: |
| [Quiet](primary-input/quiet-changes.json) | 134,254 | 2 | 744 | 744 | 60,529,452 | 487,786 | [61,017,238](primary-input/quiet-bad-delta.json) |
| [High change](primary-input/high-changes.json) | 53,703 | 80,553 | 744 | 744 | 61,339,442 | 48,102,495 | [109,441,937](primary-input/high-bad-delta.json) |

The payload counter charges the entire encoded stream before the one-byte simulated loss. Each interval proof took another 1,724 bytes. Both reconstructions of each cut matched the full census, including the repair withdrawal, scope turnover, completion and backdated correction. The previous generation was reconciled after each attempt. A smaller transfer alone cannot establish a faster pre-shift cycle. The producer regenerates both populations and the consumer verifies a full independent census.

## Pilot 2 and controlled retry

The [initial cycle on e492c13](pilot-2.initial.json) used all 389 jobs on 50 active aircraft. The first verified restricted PROD-01 board appeared at 147.519 s. The delivery forecast took 80.001 s, with publication at 228.529 s from the cut. The signed-in manager fleet followed at 239.160 s. Independent checks reported zero violations and zero required skips. The initial full solve hit its search deadline. The initial cycle has no 900-second verdict and supplies no speed baseline.

[All eight consecutive cycles](pilot-2.failure.json) stopped at board dispatch with `BOARD_CREW_MISSING`. No ranking is possible. In the quiet reuse attempt, SQL showed one second-shift assignment and none on PROD-01. A separate aggregate read of the high-change full arm at executable publication identified PROD-09. Of the 389 jobs, 138 were scheduled, one was complete, 60 awaited parts, 45 had a non-executable predecessor, 67 had a floor after their protected start and 78 had an unplaced predecessor. An offline repair diagnostic reproduced those counts in both workloads. The [safety rule](../../../../prompts/16_COMMITMENTS.md#L100-L106) forbids forcing a placement past the committed slot. Those outcomes remain visible. The derived row digests matched within each cut. The reuse arm rebuilt five quiet and 237 high-change rows.

For the next integration pilot register a **separate scope** for the PROD-09 lead on both shifts and every arm before scheduling. Keep the previous observations, all source records, repair mode selection and every dispatch check. The original and primary scopes keep PROD-01. There is no runtime search for a team with favorable results. A missing crew or unchecked action still fails. A second-cut board must show the exact prior forecast header as historical metadata until replacement. Its actions, criticality and scoped fleet may never use that prior forecast. Require a verified current executable header, correct goal, no forecast-derived criticality, current executable fleet only, no economic amounts and explicit cross-team denial. The previous and new accepted heads are verified again in the independent history audit.

## Pilot 3 and delivery turnover

The [initial cycle on 5f5b2c6](pilot-3.initial.json) reached the verified PROD-09 lead at 158.514 s, finished forecast projection at 231.990 s and reached the manager at 241.996 s. All eight [second-cut attempts](pilot-3.failure.json) reached a board, then failed the delivery audit. The retained frames are partial. None supplies an accepted comparison or a 900 s verdict.

The [disposable SQL observations](pilot-3.diagnostic.json) explain the failed assumption. Fifty active lines can produce **51 observations** because line 1251 left with a commitment. Line 1250 entered, 30 retained dates and 19 had unknown finishes. The quiet reuse and high full samples each had one verified completion, 186 conditional placements, 70 holds at protected starts and 132 jobs deferred behind unplaced predecessors. These counts are diagnostic. They cannot establish matching decisions.

The [replay](../../../focus/simulation/benchmark_delivery.py) verifies both accepted forecasts, every active line, each justified departure, recorded events and resulting state. The old signed receipt must still match. [Safety checks](safety.py) follow each deferred phase to its protected start and recompute the first unplaced job on each affected line from the published census. An unavailable forecast stays unknown. [R16.5](../../../../prompts/16_COMMITMENTS.md#L100) and [G25](../../../../docs/reference/06_SCHEDULING_CONSTRAINTS.md#L316) still govern the hold. The checks leave scheduling, search limits, policy and dispatch unchanged. [Turnover tests](../../../tests/bench/test_benchmark_delivery.py) include a departed line that never had a date. The next pilot must retain all four independent validation receipts per purpose and compare every arm.
