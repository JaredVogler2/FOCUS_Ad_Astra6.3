# When a roster can support work

The October 26 [05:40 cut](cut.jsonl) uses the assigned roster. [PROD-A](pools.json) has eight people in shift 1 and a cap of six. Zero have confirmed attendance. The [comparison](roster.json) uses the same synthetic inputs with a separate 06:00 observation test. Seven people have confirmed attendance and one absence reduces the cap to five. The known leave for October 28 first entered the source at 06:00. It cannot change the earlier baseline. Both tests use the configured 85% activation cap once. The second cut is a test of knowledge at a later instant. Operations still call for one pre-shift plan.

The pre-shift capture supplies 2,790 membership rows across the horizon. The 06:00 test has 2,788 and two exclusions. Four jobs reference virtual support capacity, which is forecast only. None of the virtual workers can execute work. Seventeen jobs have known crew demand, including a three-person job with three eligible candidates for shift 1 at the early cut. Candidate lists check roster, calendar and overlapping qualification coverage. A booking still requires a common interval, full credential coverage, duty and resource checks, dependency release and independent validation.

## Shift checks

All minutes are elapsed UTC minutes. Each shift uses its start date in New York. The cutoff is the last permitted start, subject to an open window and sufficient time for the work. Overtime requires authorization.

| Start date | Shift | Physical minutes | Open | Regular cap | Cutoff coordinate | Last start local |
| --- | --- | ---: | ---: | ---: | ---: | --- |
| Oct 26 | 1 | 510 | 430 | 430 | 400 | 13:45 EDT |
| Oct 26 | 2 | 510 | 430 | 430 | 400 | 22:15 EDT |
| Oct 26 | 3 | 420 | 340 | 340 | 310 | 05:15 EDT |
| Oct 31 | 3 | 480 | 400 | 340 | 310 | 04:15 EST |
| Nov 1 | 1 | 510 | 430 | 430 | 400 | 13:45 EST |
| Mar 7 | 3 | 360 | 300 | 300 | 270 | 05:15 EDT |

## Due dates

All six aircraft have generation 7001 with a station-744 load at 04:00 UTC on October 26. The last grace day is the planned unload date plus two calendar days. Its next local midnight is the last instant that incurs no late cost. Each additional minute costs the applicable daily rate divided by 1,440.

| Aircraft lines | Planned unload | Last grace day | Due in UTC |
| --- | --- | --- | --- |
| 1301 and 1302 | Oct 28 | Oct 30 | Oct 31 at 04:00 |
| 1303 and 1304 | Oct 29 | Oct 31 | Nov 1 at 04:00 |
| 1305 and 1306 | Oct 30 | Nov 1 | Nov 2 at 05:00 |

The [two SQL readbacks](projections.jsonl) show equality with the fixture store, including station evidence for both raw 0744 and due key 744. Each set of rows was also compared with its reconstructed snapshot and manifest. The altered input removes a working day, conflicts two loads, shortens a calendar, preserves signed offsets and omits an earliest start.

## Acceptance results

| Case | Expected | Observed |
| --- | --- | --- |
| A19 | Follow each line's actual working days | Working Saturday allowed. Weekday holiday, hole and out-of-bounds date denied. |
| A20 | Overnight exception only on evidence from that line | Seven boundary cases passed, including missing next date and nonworking weekend. |
| A21 | Apply protected time and DST in each shift | Six vectors above matched. Working Saturday night remained eligible before nonworking Sunday. |
| A22 | Permit cutoff equality only in an open window | 13:45 valid, 13:46 invalid. The break extended 120 minutes of work starting at 08:20 to 10:40. |
| A23 | Separate earliest start, station gate and due | Past station gate preserved with no forced hard latest. Only the due station priced. |
| A24 | Preserve station text and reject conflicting loads | Two loads produced CS_LOAD_CONFLICT. Duplicate disagreements produced CS_ROW_CONFLICT. Open date semantics blocked live execution in a simulated admission. |
| A74 | Keep unambiguous unload even when load is absent | Missing earliest blocked its jobs and retained the due. Missing unload left cost unknown. DST vectors matched. |
| A88 | Detect inadequate horizon | Expired calendar blocked work, shortened calendar reported CALENDAR_ENDS_BEFORE_DUE. No extension. |
| A203 | Preserve site dates under a UTC dataset map | October 26 became 04:00 UTC. Date-only part release is covered by the source-time tests. |
| A225 | Resolve date-only columns in the site zone | UTC dataset zone left the October 26 floor at 04:00 UTC. |
| A226 | Rebuild exact projection records | Both SQL variants matched the file store. Demo totals included 138 dates, 69 shifts, 12 station facts and 384 pools. |
| A227 | Keep the shift start-date label across midnight | At 02:00 October 27 local, the containing shift was DEMO:2026-10-26:S3. |
| A228 | Use one authority for shift rules | Static test passed. Fixture helpers now call build_shift and the standard shift projection. |

## Reproduce

Run in the application directory with the locked Python environment. The rehearsal uses a new disposable SQL Server 2022 and includes the SQL-marked work projection tests.

```bash
python -m pytest -q tests/unit/test_calendar.py tests/unit/test_shifts.py tests/unit/test_cs_windows.py tests/integration/test_calendar_coverage.py tests/unit/test_pools.py
python -m pytest -q
bash tools/rehearse_sql.sh 1
export FOCUS_RUNTIME_DIR="$(mktemp -d)" FOCUS_ROLE=source
python -m focus.cli acquire --mode fixture --scenario manufacturing_demo --cutoff 2026-10-26T09:40:00Z --idempotency-key calendar-10
python -m evidence.10.roster
```

The [SQL checks](sql-results.txt) include a clean rerun after the original temporary server session was interrupted. The original container was stopped before the rerun. The [calendar benchmark](SCALE.md) measures calendar operations in isolation.

## Live dependencies and limits

OD-04 still needs the site's protected windows, overtime authority and DST handling. OD-05 needs confirmation that the source dates are resolved site dates and that the offsets have the documented meaning. OD-10 still needs real roster and assignment evidence. SQL permits two date modes. A third value blocks projection. The mapper also stops if distinct station texts would alias under the SQL key. All records in this test are synthetic. No operational release, cost optimization, full-fleet resource assignment or accepted display timing was tested here.
