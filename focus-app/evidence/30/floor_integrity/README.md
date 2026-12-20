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
