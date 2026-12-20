# Standalone study evidence integrity

A clean `995cec8` ran the [probe](probe.py) on 14 private copies of the same 42-team-shift synthetic history as the [earlier calibration check](../floor_admission/README.md). The original and the copies were unchanged by the reader. [Every damaged copy](before-995cec8.json) produced the same aggregate as its intact control. Source identity, the FINAL records and frozen goals alone do not establish that the outcomes still bind to the execution log, approved relief, defended prior assignments and exact delivery records.

| Changed on a disposable copy | Observed |
| --- | --- |
| Removed all 48 execution records, changed 27 earned outcomes, changed one assignment identity or inserted an unbound execution | Each admitted unchanged |
| Deleted all six claims, removed approvals or changed evidence references | Each admitted unchanged |
| Removed 544 commitment outcomes, changed one prior identity or shifted offsets | Each admitted unchanged |
| Changed a line penalty, finish or plan total, or removed 147 blocker explanations | Each admitted unchanged |

The initial duplicate-insert probe was rejected by SQLite's primary key. The revised probe uses an unrelated assignment. A second setup error referred to a row ID on a table defined without row IDs. The final version identifies the prior assignment by its composite key and verifies that each probe changed at least one record. These preparation errors are separate from the observed false admissions.

From the clean application directory, set `probe` to the absolute path of this script. Use the earlier independent simulation control and a new output directory.

```sh
PYTHONPATH="$PWD" python "$probe" "$control/a.db" "$new" > "$new.json"
```

The next check must reject these changes before yielding a grade, without rejecting legitimate short shifts, split segments, pull-ahead, earlier completions, missing prices, changed releases, denied claims or expired commitments. Keep actual results immutable and preserve all historical failures. The scope is the offline measurement reader. This study cannot change scheduling, accepted work or the scoring formula.

## Reader corrections

The [cross-checks](../../../tools/scoring_lab/history.py) run entirely inside the reader's single read transaction. They apply to the synthetic floor schema. Stored grade calibration uses its own authorized reads.

- Reconstruct the seeded operator, aircraft mapping, terms and revision from the fixture. Resolve each cut with the [pricing authority](../../../focus/economics/repository.py) and retained CS744 evidence. Derive finishes from the recorded releases. Recompute exact line and aggregate costs, preserving unknowns when even one delivery remains unpriced. Require the reasons for blocked, deferred and conditional work. A conditional disposition cannot appear in an executable plan.
- Walk each prior assignment at its physical local date. Account for every nonpast result in FINAL coverage. Check links, day offsets, reason presence, horizon, named crews and minute deltas for placed commitments. Expired starts do not need a new outcome.
- Bind measured work to the accepted executable for that shift. Pair each segment with the right frozen unit. Match relief decisions to the recorded causes and disruption evidence. Check pull-ahead as a separate multiset of earned future assignments. Check worked time, out-of-sequence counts, capacity, output and coverage. Verify the whole grade series with the existing score reader before allowing a consumer to use its first row.
- Keep whole-database verification for registered studies. Standalone consistency tests cannot detect every coordinated edit, regenerate missing per-shift source snapshots or substitute for the scheduler's independent FINAL validation. This reader has no authority to accept, dispatch or revise a plan.

The first targeted run passed 45 tests. Expanding the coverage produced two failures alongside 185 passes. A test expected a grade digest to survive fabricated controllable costs. That corruption now fails before a digest can be issued. The revised test also mutates an unrelated source counter to keep the original independent database check. Deleting a terms table left the zero-cost outcomes unchanged. Checking the seeded relation digests now detects this loss even when price arithmetic alone would agree.

From `focus-app/`, verify with

```sh
python -m pytest -q --tb=short tests/scoring_lab tests/integration/test_fleet_simulation.py tests/integration/test_staggered_simulation.py
python -m pytest -q --tb=short tests/unit/test_policy_registry.py
python tools/check_imports.py
python -m ruff check .
```

On the trial based on `6b3e888`, the corrected suite passed 195 tests in 349.11 s, including 95 altered histories, two staggered-release cases, a pull-ahead crossing a cutoff, and a concurrent database change. A separate [historical-policy check](../../../tests/scoring_lab/test_measurements.py) then passed for a valid denial and its damaged approval. The 68 policy-registry tests, lint and imports passed. The new checks change only offline measurement and tests. They leave the operational scheduler, validator, policy keys, canonical formula and Gridiron untouched.

## Clean recheck

Clean `1580252` on the same host [rejected all 14 damaged histories](after-1580252.json) before a measurement was issued. The [comparison](test_integrity_proof.py) verifies identical control and damaged-file hashes, mutation counts and control sample size. The [264 tests](tests-1580252.json) passed in 323.71 seconds with zero skips, failures or errors. One Pytest warning concerned a policy test's `record_property` under the xUnit 2 writer. The receipt omits all property values. Run the commands above with `-p no:cacheprovider --junitxml="$out/tests.xml"` for a fresh private result. The same reader checked [two full 14-day sequences](../floor_replay/README.md) at reduced inventory.
