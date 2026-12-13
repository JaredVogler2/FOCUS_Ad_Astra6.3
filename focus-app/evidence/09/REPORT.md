# Crew demand and elapsed duration

The [synthetic cut](cut.jsonl) at 05:40 New York time on October 26 covers six aircraft and 19 orders. Seventeen have usable time and crew inputs. DONE1 was complete at the cut. TST6B remains blocked by both an invalid total crew and unknown qualification requirements. Missing day-of attendance is informational under planning policy revision 2. No clock mark was invented. See the [order inputs](FIXTURE.md) and [component timings](SCALE.md).

## Rework

All nine [stored statistics](groups.json) matched their independent SQL calculations. Each of the three classes has an exact group for PROD-B, model 9, crew 2, a class and team group, and a class group. The same 30 episodes contribute to each level within a class. They represent 90 distinct episodes across the three classes.

| Class | Count | Mean | P50 | P55 | P75 | P90 | 90% interval for P75 | Whole minutes |
| --- | ---: | ---: | ---: | ---: | ---: | ---: | --- | ---: |
| NC | 30 | 44.5 | 44.5 | 45.95 | 51.75 | 56.1 | 48 to 56 | 52 |
| PU | 30 | 44.5 | 44.5 | 45.95 | 51.75 | 56.1 | 48 to 56 | 52 |
| CI | 30 | 44.5 | 44.5 | 45.95 | 51.75 | 56.1 | 48 to 56 | 52 |

The two mechanics on NC3 each need the full 52 minutes. The resulting 104 person-minutes measure labor demand. In the separate [UNION-DEMO example](episode.json), two overlapping clocks and a break give 100 active minutes over 110 clock minutes with 110 person-minutes of labor. The voided interval contributes nothing.

## Acceptance results

| Case | Expected | Observed |
| --- | --- | --- |
| A15 | Match exact line and SOI, require total simultaneous crew | FGI 30 and 40, ROOT5 three including assist, invalid and conflicting standards blocked. ROOT4 needs 60 more minutes. |
| A16 | Union overlapping events by running end time | Two islands, 100 active, 10 gap, 110 effort, peak two. |
| A17 | Use verified active elapsed episodes with provenance | All nine groups matched the table. Reopened and unverified episodes stayed excluded with counts. |
| A18 | Reject sparse and stale history, protect old goals on a policy change | A 29-row group and a 366-day-old group were unavailable. P90 changed the snapshot and preserved P75 goal and plan bytes. Mean above P75 was accepted. |
| A221 | Compare all groups within 0.000001 minute, block on disagreement | [SQL parity](view-parity.json) returned no differences at first. A changed NC episode produced three differences. The alert preserved the earlier head. Repair and retry promoted successfully. |
| A222 | Use exact arithmetic and half-even output to six decimal places | Seventh-place ties rounded to even. Whole execution minutes use ceiling. |
| A223 | Effort alone cannot establish elapsed time | Rework stayed unavailable when only labor remained. |
| A224 | Count only the latest episode version | Identical repeats counted once. A voided latest version reduced the NC sample to 29, and the command exited 2. |

## Reproduce

Run from the application root using the locked Python environment. The SQL rehearsal needs a disposable local SQL Server 2022. It also runs the tests marked sqlserver in tests/integration/test_duration_sql_parity.py.

```bash
python -m pytest -q tests/unit/test_durations.py tests/unit/test_duration_gauge.py tests/integration/test_duration_policy.py
python -m pytest -q
bash tools/rehearse_sql.sh 1
export FOCUS_RUNTIME_DIR="$(mktemp -d)" FOCUS_ROLE=source
python -m focus.cli acquire --mode fixture --cutoff 2026-10-26T09:40:00Z --idempotency-key gate-09 >"$FOCUS_RUNTIME_DIR/cut.json"
RUN=$(python -c 'import json,sys; print(json.load(open(sys.argv[1]))["run_id"])' "$FOCUS_RUNTIME_DIR/cut.json")
python -m focus.cli duration-stats --source-run "$RUN" --json
python -m focus.cli duration-stats --source-run "$RUN" --episode UNION-DEMO --json
```

The [SQL rehearsal excerpt](sql-results.txt) includes the original installation, the second version and the case and trailing-space isolation tests. The initial rehearsal's three discovery failures were due to using the v1 definitions to check a current database. Discovery now compares against both updated modules. The v1 manifest and historical admission paths remain reproducible.

## Live dependencies

OD-02 still needs confirmation of simultaneous crew and remaining-time semantics from the flow producer. OD-08 needs verified rework classification and completed active episodes with revision and void semantics. The alert still requires operational routing. No production database was contacted. Placement, shared duty limits and accepted dashboard timing remain open.
