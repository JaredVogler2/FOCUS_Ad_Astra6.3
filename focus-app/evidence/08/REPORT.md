# Stage 08 · Who qualifies for each job

December 13, 2026 · Synthetic inputs and disposable SQL Server 2022

**All 342 comparisons matched.** The [SQL view and CLI check](view-parity.json) compared the Python authority with both purposes on 19 jobs across nine shifts. See [all 171 job and shift pairs, requirements and individual holdings](eligibility.json). These are candidate sets. Assignment still requires the entire crew at a common legal time with enough capacity.

## What changes the decision

Job 1305/DEMO-1305-ROOT5 requires three mechanics. Each must hold A and either B or C for the full interval. The first-shift example on October 26 permits DEMO-A1-05, DEMO-A1-06 and DEMO-A1-07. The absence of DEMO-A1-03 and the revocation below are already accounted for. On October 28, approved leave removes DEMO-A1-06. Only two candidates remain on that shift. Nobody is borrowed from another team.

| Synthetic key | Stored requirement or evidence | Outcome |
| --- | --- | --- |
| DEMO-A1-05 | A and B through Dec 31, 2027 | Both groups pass |
| DEMO-A1-08 | A and C, with C revoked effective Oct 25, 2026 at 04:00 UTC | Missing (B:NOT_HELD OR C:REVOKED) |
| DEMO-1306-PSC6 | Affirmative waiver with evidence | Certification test passes, all other constraints apply |
| DEMO-1306-MHE6 | MHE-OP | Ten candidates in virtual forecast support, zero executable |
| DEMO-1306-TST6A | TST-1 | Ten candidates in virtual forecast support, zero executable |
| DEMO-1306-TST6B | No positive requirement and no waiver | Blocked with REQUIREMENTS_UNKNOWN |

The 19 jobs include ten with requirements, eight affirmative waivers and one unknown. Admission leaves 17 open, one verified complete and one blocked. The [paired projection test](../../tests/support/eligibility.py) supplies three days of synthetic shifts, one out-of-window shift and explicit test phases. Seven test roles use one seat to exercise the views where crew size is missing. Those are the two FGI jobs, PRE4, CHILD5, NEXT5, MHE6 and TST6A. Each is flagged as a stub in the comparison file. No synthetic role count is written to source data or used for planning.

The paired snapshots contain 41 real-roster identities, 90 virtual identities, 55 real-roster holdings, 60 synthetic holdings, 1 revocation, 526 qualification decisions and 546 reason rows. The 05:40 cut uses assigned rosters without requiring confirmations. The data for the projected role comparison use the separate 06:00 test cut. Before calendar and phase admission are ready, ordinary acquisition persists requirements and holdings in the immutable snapshot, with dependent SQL tables explicitly deferred.

## Acceptance observations

| Cases | Checks and outcome |
| --- | --- |
| A11, A12, A34 | Each member held the full bundle independently. Combining two people's certificates or using one mechanic for two seats failed. Different teams and shifts stayed separate. |
| A13, A243 | Dates used site time including daylight saving transitions. Inclusive Oct 27 expiry ended Oct 28 at 04:00 UTC. Blank, malformed and unrecognized sentinel dates stayed unknown. A revocation exactly at the interval end passed. |
| A14, A244 | Unknown evidence blocked work. Positive B plus approved B or B2 accepted either. Unapproved alternatives and matrix suggestions conferred no qualification. Invalid mandatory codes could not produce a partial pass. |
| A41 | Scarcity counts used only valid demanded codes. Preference with travel and economic overrides remains in later stages. |
| A64 | Synthetic holdings came from the support team's own union. Their origin survived the projection and prevented executable membership. |
| A245 | Constrained-first search used distinct people, respected a feasibility veto, and returned UNKNOWN at its search limit. |
| A246 | All five views exercised. [SQL results](sql-checks.txt) include the procedure and schema checks. The role view reported CREW_UNQUALIFIED for two seats with only one qualifying person. |
| A248, A249 | Oversize codes remained unholdable. Case and trailing spaces remained distinct through real SQL readback. |

Following the [reviewed corrections](../../docs/execution/spec_conflicts/corrections/prompts_08_CERTIFICATIONS_AND_ELIGIBILITY_md.md), bundle identity includes evidence origin. A non-active status at the latest parsed certification date vetoes that code, including a tie. This conservative reading of Y01-04 needs production confirmation. Intersections retain maximal continuous coverage by an individual option and holding. Adjacent alternatives do not create a longer credential. Two thousand randomized windows were checked against exhaustive subintervals.

## Reproduce

Run from focus-app with the project Python environment. The [captured CLI output](cut.jsonl) includes an intentional denial, exit 1. The SQL harness invokes the same command for the job comparison on the paired snapshot with role slots.

```sh
export FOCUS_ROLE=source
export FOCUS_RUNTIME_DIR="$(mktemp -d)"
python -m focus.cli acquire --mode fixture --cutoff 2026-10-26T09:40:00Z --idempotency-key gate-08
# Use the returned snapshot_id in the next two commands.
python -m focus.cli eligibility explain --snapshot "$snapshot_id" --person DEMO-A1-08 --job 1305/DEMO-1305-ROOT5 --start 2026-10-29T10:00:00Z --end 2026-10-29T12:00:00Z
python -m focus.cli eligibility person --snapshot "$snapshot_id" --person DEMO-A1-08
python -m pytest -q tests/unit/test_{qualifications,eligibility,role_matching,eligibility_properties}.py
python -m evidence.08.eligibility
python -m evidence.08.holding_scale
bash tools/rehearse_sql.sh 1
```

The four named test modules passed 52 checks. The full offline suite passed 1,300 tests with 20 SQL cases skipped. A filesystem access timestamp changed when reading a historical migration checksum. Its regression test now compares actual bytes, identity, metadata and nanosecond modification timestamps while allowing read access. The disposable server ran 13 schema and behavior scripts with OK, 147 repository tests and 50 integration tests. The integration harness issued `python -m focus.cli eligibility job --snapshot "$projected_id" --job 1305/DEMO-1305-ROOT5 --purpose EXECUTABLE --compare-sql` and repeated it for every job and purpose. The Python-only check produced identical comparison files on repeat.

The [isolated benchmark](HOLDING_SCALE.md) measured 375,050 individual certificate checks in 2.645 and 2.530 seconds. These measurements exclude the number of candidates per task, joint crew selection, full scheduling, queries, validation and publication. OD-09 still requires a verified requirement census. OD-10 requires actual assigned rosters. Production applicability, multi-role demand evidence, roster withdrawals and current revocations at dispatch need live sources.
