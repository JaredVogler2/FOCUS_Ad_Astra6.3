# Quality holds and release evidence

This [synthetic cut](cut.jsonl) exercised admission, replay, inspection demand and phase dependencies. The [pre-shift file manifest](manifest.json) contains six aircraft, 19 jobs, 44 phases, 25 role demands, 34 phase edges, 41 roster spans, zero attendance marks and 612 qualification decisions. The [SQL test](sql-s05.jsonl) used its own isolated scope and cutoff. It verified every work table against its own sealed manifest. Different snapshot identities yield different table hashes.

## How to read a job

[ROOT3 on aircraft 1303](root3.json) waits for the release of each of NC3 and PU3. Each work segment needs two mechanics from PROD-B with certificate B. Each inspection needs one qualified member of QA. The final inspection and ODA branch may start after the last work segment. Both must finish before release. Work totals 100 minutes and 200 mechanic person-minutes. In-process QA totals 45 minutes. Final QA adds 45 and the parallel ODA buyoff adds 20 inspector minutes. Summing the durations of parallel tasks does not give the delivery time.

| Order | Phase | Expected minutes | Observed minutes | Observed person-minutes | Evidence |
| ---: | --- | ---: | ---: | ---: | --- |
| 0 | Work | 40 | 40 | 80 | Two mechanics |
| 1 | In-process QA | 20 | 20 | 20 | FIXTURE-OP-0040 |
| 2 | Work | 40 | 40 | 80 | Two mechanics |
| 3 | In-process QA | 25 | 25 | 25 | FIXTURE-OP-0080 |
| 4 | Work | 20 | 20 | 40 | Two mechanics |
| 5 | Final QA | 45 | 45 | 45 | Last work to final |
| 6 | ODA buyoff | 20 | 20 | 20 | Last work to parallel branch |
| 7 | Release | 0 | 0 | 0 | Final and ODA required |

[First shift](root3-shift-1.json) and [second shift](root3-shift-2.json) each supplied four qualified mechanics and two qualified inspectors for ROOT3. The eligible inspectors were distinct across shifts. The pre-shift policy uses assigned rosters, known exceptions and one team-shift headcount cap. No attendance marks are needed to create the plan. These are qualification results before time and duty checks. For ROOT5, three mechanics meet the [forecast](root5-FORECAST.json) requirements. Part 50501 leaves [zero executable candidates](root5-EXECUTABLE.json).

## Acceptance

| Case | Expected | Observed |
| --- | --- | --- |
| A31 | Conserve work across two located inspections, total 45 minutes | ROOT3 passed the eight rows above. Unknown locations prevented IP placement and blocked downstream work. |
| A32 | Separate final inspection, parallel buyoff and mandatory release | Five serial edges, one parallel edge and two release inputs. A second test gated two successors and allowed a later start after release. |
| A33 | Require finite, qualified inspectors and retain the previous crew under WAIT | Partial. The demand and retention links passed. Booking one shared inspector without overlap and atomic WAIT duty remain for the ledger and scheduler. |
| A233 | Positive balanced segments, exact effort | 500 minutes split into 167, 167 and 166. With three mechanics that is 501, 501 and 498 person-minutes. Apportioning 101 by 40, 40 and 20 produced 41, 40 and 20. |
| A234 | Source buyoffs from the plan, restrict invalid facts and flag defaults | A missing PARTNER_QT standard used a flagged 20-minute default. Negative counts and invalid standards blocked work. Final count two meant one inspection. Count disagreements only produced diagnostics. |
| A235 | Carve embedded inspection effort once | An embedded 190-minute flow standard left 100 production minutes. A standard of 80 was blocked. Remaining and statistical durations stayed unchanged. |
| A236 | Reject model violations before promotion | Changing 40 to 39 minutes rejected the cut with SNAPSHOT_INVARIANT_FAILED. No snapshot or head was created. SQL rejected three impossible phase shapes. |
| A237 | One writer per work column, match payload and manifest | All twelve S05 work tables matched counts and sealed hashes. The ordinary writer supplied inspection fields and endpoints. The temporary test writer was removed. |

[ROOT4](root4.json) resumed with 60 minutes of work after 40 performed, two mechanics, one final inspection and release. Its incoming PRE4 edge remains binding. On a separate started job with 70 performed and 130 remaining, a hold at 50 became conditional with unknown inspection status. The hold at 120 produced work 50, IP 25 and work 80. An anchor retained one complete release and its known actuals. Missing duration retained a non-executable work placeholder and release.

The [inspection tests](../../tests/unit/test_inspections.py) reject a 45 + 45 allocation, duplicate position 40 and boundary positions 0 and 100 on 100 minutes of work. When several defects coincide, allocation is checked first. The base cut has no QA readiness warning. A missing buyoff row produces a counted informational gap for the line under provisional R12.1. Unapproved live hold sources stayed blocked in the simulated live-rule test.

## Scale and timing

The [phase trial](inspection-scale.json) expanded 375,050 jobs on 50 aircraft, including 150,000 completed anchors. Among 225,050 open jobs, 45,000 each required two IP holds, a final and one parallel buyoff. Expansion produced 870,100 phases and 540,050 internal edges in 42.16 seconds. A separate structural check took 4.93 seconds with zero issues. The process peaked at 1,250 MiB. The timer starts after generating job inputs and excludes external dependencies, SQL, qualification matching, crew assignment, validation of an actual schedule, publication and display. It cannot establish the 900-second target.

On seven trials of 10,000 constructions, median phase time fell from 328 to 163 ms and edge time from 251 to 108 ms using fixed annotation metadata and direct encoding of simple identity tuples. All ordered canonical checksums matched [before](phase_codec_before.json) and [after](phase_codec_after.json). In a separate 30,000-row test, reusing the snapshot identity per provider reduced retained copies from 30,000 to one. [Before](projection_identity_before.json) and [after](projection_identity_after.json) both record the exact row digests. These are small component tests on a shared host.

## Verification

The five specified suites passed 88 tests. The offline suite passed 1,802 with 25 skipped. The separate disposable SQL Server 2022 rehearsal installed all 13 scripts and passed 147 repository tests and 71 further integration tests. The inspection profile query ran on the synthetic source replica.

[The SQL manifest](sql-s05.jsonl) records counts and SHA-256 for each of 6 aircraft, 19 jobs, 44 phases, 34 edges, 90 duration episodes, 9 duration statistics, 138 calendar days, 69 shifts, 12 station facts, 2 rework links, 1 milestone and 1 shortage. The three [SQL errors](sql-constraints.json) were CHECK violations on two inspectors for one IP hold, assigning crew to a release and marking work complete. SQL ran before a final change to reuse the same immutable key in each projection loop. The fixture and hash tests were repeated after that change. [SHA-256 manifest](SHA256SUMS) covers the stored evidence.

```bash
. .venv/bin/activate
python -m pytest -q tests/unit/test_inspections.py tests/unit/test_phase_plan.py tests/unit/test_phase_model.py tests/unit/test_phase_invariants.py tests/unit/test_work_projection.py
python -m pytest -q --tb=short
bash tools/rehearse_sql.sh 1
export FOCUS_ROLE=source FOCUS_RUNTIME_DIR="$(mktemp -d)"
python -m focus.cli acquire --mode fixture --scenario manufacturing_demo --cutoff 2026-10-26T09:40:00Z --idempotency-key gate-12 >/tmp/focus-cut.json
sid=$(python -c 'import json;print(json.load(open("/tmp/focus-cut.json"))["snapshot_id"])')
for n in 3 4; do python -m focus.cli snapshot-graph --snapshot "$sid" --job "130$n/DEMO-130$n-ROOT$n" --phases --json; done
for n in 1 2; do python -m focus.cli eligibility job --snapshot "$sid" --job 1303/DEMO-1303-ROOT3 --date 2026-10-26 --shift "$n" --json; done
for purpose in EXECUTABLE FORECAST; do python -m focus.cli eligibility job --snapshot "$sid" --job 1305/DEMO-1305-ROOT5 --date 2026-10-26 --shift 1 --purpose "$purpose" --json; done
python -m evidence.12.inspection_scale
PYTHONPATH=. python evidence/12/phase_codec.py
PYTHONPATH=. python evidence/12/projection_identity.py
python tools/check_imports.py
python tools/generate_census_fixture.py --check
python tools/write_source_queries.py --check
python -m ruff check .
python -m ruff format --check focus tests evidence/12
python -m focus.cli status
```

## Remaining decisions

Manufacturing and QA must confirm the hold-location producer, roles and ownership of inspector pools (OD-03). The owner must confirm whether a missing buyoff row should continue to mean no known inspections plus a visible warning. The real roster source, production environment and live data remain unverified. This synthetic evidence does not authorize dispatch.
