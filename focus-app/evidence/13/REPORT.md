# Crew availability and shared equipment

A [synthetic cut](crew_cut.py) at 05:40 Eastern on October 26, 2026 contains 50 aircraft and 151 jobs. The source includes 44 copies of aircraft 1303 with new identifiers and the same shared workforce. The producer certified seven snapshot feeds at the cut. Future attendance and absence observations were excluded. Captured inputs rebuilt the identical snapshot after the temporary source was removed.

The [fixed booking requests](crew_trial.py) use one ledger across all aircraft. The [result](crew-trial.json) has 143 jobs with named bookings on 48 aircraft. One job was already complete. The remaining seven keep their reasons. Three on 1305 depend on a missing part or its predecessor. Four on 1306 lack executable support. One of those four also lacks usable demand and qualification evidence. There are zero attendance marks.

The 414 bookings include 233 production, 90 in-process, 46 final QA and 45 other buyoff phases. The trial used 22 distinct people across 90 team-shift pools and 44 shift labels. Checks on individual occupied minutes, eligibility, transfer paths, duty totals, stand occupancy and distinct people per pool passed. Work and inspection used 24,505 person-minutes. Transfers used 1,440 person-minutes. One synthetic test stand had 91 reservations over 6,080 minutes. Competing proposals failed with TOOL_UNAVAILABLE and CREW_UNAVAILABLE before later requests succeeded. The second ledger gave identical duties.

Preparing, capturing and replaying this fixture took 2.873 seconds. Booking and checking fixed requests took 71 ms and 67 ms on repeat. This experiment prescribes start times. It excludes economic order, start search, a complete constraint validator, SQL publication, dashboard and end-to-end timing. It does not establish the 900-second target. The larger [inspection workload](../12/inspection-scale.json) tested phase construction separately.

## Acceptance

| Case | Expected | Observed |
| --- | --- | --- |
| A22 | Start at the cutoff, refuse one minute later even with OT | Shift coordinate 400 at elapsed minute 465 was valid and booked. Minute 466 was invalid for a start. V4 belongs to independent validation. |
| A33 | Inspector capacity and all-or-nothing WAIT | Two eligible inspectors took parallel bookings on 1303. The next aircraft waited for the first available inspector and a 15-minute transfer. Both retained mechanics used 40 work and 40 wait minutes. A 79-minute cap restored the prior ledger and tool. The scheduler integration is pending. |
| A34 | Fill every demanded seat from the same qualified pool or wait | Two free people for three seats gave CREW_UNAVAILABLE. Repeated people, wrong team, wrong shift and expired credentials failed. Three distinct qualified people booked together when free. |
| A35 | Count two transfers once per person | 420 work and 30 travel gave 430 regular and 20 OT. Removing OT permission gave OUTSIDE_ADMITTED_WINDOW. |
| A36 | Respect physical limits across shifts | 490 minutes fit. Minute 491 lay outside the windows. A longer artificial window still hit OT_CAP. Carry-in through 06:20 blocked a 06:10 start. |
| A37 | Floor 85% of each distinct admitted pool once | Sizes 0, 1, 2 and 10 gave 0, 0, 1 and 8. Eight scheduled people gave six active slots and 430 regular minutes apiece before attendance. |
| A38 | No ninth head in a pool capped at eight | Direct, swap and repair-style attempts failed with ACTIVATION_CAP. Active sets, tool state and bookings stayed intact. |
| A39 | Two separate transfers on a round trip | Both mechanics moved from 1301 to 1302 at offsets 135–150 and back at 330–345. Lunch stayed protected. |
| A40 | Rederive both adjacent journeys and restore resources exactly | Inserting B replaced A to C with A to B and B to C. Removing B restored the original. No travel through a break. A contested tool left both people free. |
| A41 | Protect scarce qualifications, then prefer fewer applicable certificates and same aircraft | A3-01 and A3-02 booked while A3-03 stayed available for B. At equal credentials the prior aircraft won before duty minutes. |

The [independent minute-grid comparisons](../../tests/unit/test_ledger_properties.py) use seeds 13017, 13018 and 13019 for 800 overlap and availability probes, 800 activation comparisons and 600 full booking trials with removals. Qualification memoization used 500 intervals each at 130017 and 13017. Crew combinations used 100 cases at 130034. The 25-person limit case stopped after 2,000 unique triples and asserted no crew. Travel and tool tests ran 500 operations each at 13040, 13, 39, 40 and 1305 and 30,600 exhaustive tool comparisons. A regression covers a locked transfer that ends just before a new journey.

The [SQL rehearsal](sql-replay.txt) retained the two signed ledger identities and applied version 3 once. It rejected a missing predecessor and wrong approval. Verification and retries showed no drift. An unknown travel origin round-tripped with its destination. Discovery and [the seven-table storage receipt](sql-1.json) now use the current schema. The receipt verified 56,021 rows on one aircraft and rolled back. The rehearsal uses SQL Server 2022 and pymssql only in a throwaway fixture. Live roster, timing and travel metrics still require OD-10 and OD-11 checks. The typed Phase currently admits one role demand. Multiple-role matching has an isolated test with synthetic role inputs.

## Reproduction

The four requested suites passed 86 checks. The acceptance filter passed 60. Four further suites passed 47 checks. The overlapping subsets are not additive. The complete offline run passed 1,940 tests with 25 skipped. Disposable SQL Server passed 149 repository and 71 source-integration tests.

```bash
python -m pytest -q tests/unit/test_travel.py tests/unit/test_ledger.py tests/unit/test_crew_selection.py tests/integration/test_named_crew.py
python -m pytest -q -k "a34 or a35 or a36 or a37 or a38 or a39 or a40 or a41"
python -m pytest -q tests/unit/test_inspection_duty.py tests/unit/test_ledger_properties.py tests/unit/test_engine_context.py tests/unit/test_tool_calendar.py
python -m pytest -q --tb=short
python -m evidence.13.crew_cut
python -m evidence.13.crew_trial
python tools/schema_tool.py generate --check --strict
python tools/check_imports.py
python -m ruff check .
python -m ruff format --check focus tests evidence/13
bash tools/rehearse_sql.sh 1
```
