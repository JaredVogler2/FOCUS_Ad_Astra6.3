# Team recognition after a closed shift

The [six-aircraft replay](receipt.json) earned 48 XP for PROD-A and 0.4 XP for PROD-B. The latter team still has a withheld grade because one sequence event needs classification. A verified completion is enough for its own recognition. A team result requires broader evidence. These demonstration awards have no effect on qualifications, pay, the schedule or the canonical team result.

The [50-aircraft replay](fleet.json) starts with a separate signed plan covering 800 jobs. The first shift contains 14 units on 12 aircraft, all assigned to one team. At close, 1,248 credited standard person-minutes earned 249.6 XP. Twelve prerequisite releases earned zero points. Voiding one completion reduced the credited effort to 1,144 and XP to 228.8. The two new entries reverse exactly the original completion and its release. The original events and evaluation remain queryable. Both retries added zero entries. The executable signature, plan manifest and frozen goals checked out before and after.

[Open the preview](../../docs/execution/dashboard/README.md) as the building director or planning staff. Select **Recognition**, choose either sample and inspect a weekly event to see its job, line and underlying decision. Both samples show the original closed shift. The subsequent void is a separate test. Filtering to a week changes the activity and alert rows. The level uses the cumulative balance.

![Team recognition, level progress and evidence links](../../docs/execution/dashboard/recognition.png)

## Acceptance results

| Case | Expected | Observed |
| --- | --- | --- |
| A61 | Gate age at acceptance fixes the bonus. Missing dates remain unavailable. | The factors for 0, 2, 3, 5 and 7 days were 0, 0.4, 0.6, 1 and 1. A future date gave zero. A missing gate gave no factor. A proxy dated October 20 moved to October 22 once. Previously adjusted dates stayed fixed. |
| A62 | An earned unit stops aging. A void appends an exact reversal. | The 300-minute example earned 60 base plus 8.4 recovery XP even when completed two days later. A void and subsequent completion restored the exact balance. The six-aircraft replay removed 48 XP and a zero-value release from PROD-A. PROD-B retained 0.4 XP. |
| A63 | Use one stored stream for team reads. Protect reviewed obligations and require complete evidence across month boundaries. | Role-scoped service and CLI reads matched the stored stream. Replays appended nothing. A synthetic tie selected one team, a later correction revoked that badge and issued its replacement. A missing ancestor, outstanding added work or the final overnight window deferred the decision. No scheduling code reads XP. Visual layout parity remains in stage 27 under P23-02. |
| A127 | Dedupe awards, keep immutable history, allow one reversal, and tie badge revocations to the original award. | SQL Server 2022 rejected edits, deletes, repeat reversals, stale new batches and invalid evidence. The controlled full reversal left exactly zero XP. File and SQL event types, earning counts and values agreed on the common producer cut. |

The [storage notes](sql-notes.md) describe the role checks, exact arithmetic and key limits. The [SQL comparison](sql.json) fixes both pre-shift sources at 09:40 UTC. The standalone six-aircraft scenario uses 10:00 UTC. Seven checks passed in the disposable server run. One earlier negative test exercised a foreign key by deleting a parent record. The corrected test targets the leaf and observes the append-only trigger directly.

## Interpretation and limits

* A reviewed excusal, commitment, prerequisite release or badge carries zero XP. A 120-minute amendment earns 24 base XP without a new gate valuation. Off-plan work earns none. A planned out-of-sequence completion keeps its frozen value. A charge belongs in the evaluation only.
* The [badge rules](../../focus/analytics/badges.py) cover Recovery, CommitmentKeeper, SkillSteward, Firebreak, SteadyShift and MonthlyChampion. Tests cover three distinct successors versus two, a 90 threshold versus 89.9, a month ending across a daylight-saving change and incomplete evidence. The demo threshold of 40 counts per team-week warns on 41. Alerts leave points intact.
* A failed award write leaves committed grades available. The next evaluation pass reconciles even an unchanged head. Missing evidence defers unresolved transitions. The worker checks evaluation heads and the stream version before committing new awards. It keeps one accepted plan cached for reuse between observation cuts and drops the unearned job details after each comparison. Long histories still require the selected recognition stream and prior team-shift summaries in memory. This is separate from the [streaming performance report](../22/range/README.md).
* The [offline browser checks](dashboard-browser.json) cover 14 roles and seven widths, plus both recognition archives at each width. The file contains synthetic data. Its persona switcher demonstrates layout only. Server authentication, live data, full-density scheduling and the 900-second end-to-end target remain open.

## Reproduce from focus-app

Use the application Python 3.12 environment. The fleet command builds a fresh fixture when no existing plan is supplied. SQL checks need the disposable test server described in the [application setup](../../README.md).

```sh
python -m evidence.23.replay --out /tmp/recognition-six.json
python -m evidence.23.fleet --out /tmp/recognition-fleet.json
python -m pytest -q tests/unit/test_points.py tests/unit/test_progression.py tests/unit/test_badges.py tests/unit/test_recognition_month.py tests/unit/test_recognition_reads.py tests/integration/test_recognition.py tests/integration/test_recognition_inputs.py
python docs/execution/dashboard/recognition_data.py --check
bash evidence/23/sql.sh
```

On a retained synthetic runtime with completed evaluations, use the following read-only command.

```sh
FOCUS_ROLE=web python -m focus.cli recognition --scope 'SITE=DEMO;PROGRAM=787' --week 2026-W44
```
