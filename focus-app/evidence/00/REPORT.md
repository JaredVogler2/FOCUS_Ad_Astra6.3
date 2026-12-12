# Stage 00 — READ FIRST — evidence report

Specification commit `d6ba4aaa75095ef674f8a3d517666ab5cae02c31`. Session dates 2026-12-04, 2026-12-11 and 2026-12-12. No application
code was written in this stage (prompt 00 §12).

## 1. What was read

Every file below was read completely (line counts from `wc -l` at the commit above; 12,177 lines in total).

| File | Lines | | File | Lines |
| --- | ---: | --- | --- | ---: |
| `AGENTS.md` | 72 | | `docs/reference/09_DATA_SOURCES.md` | 972 |
| `CLAUDE.md` | 12 | | `docs/reference/10_PIPELINE_AND_OPERATIONS.md` | 372 |
| `README.md` | 87 | | `docs/reference/11_UI_AND_API.md` | 704 |
| `prompts/README.md` | 97 | | `docs/reference/12_GRIDIRON.md` | 937 |
| `prompts/00_READ_FIRST.md` | 237 | | `docs/reference/13_ACCEPTANCE_CATALOG.md` | 331 |
| `docs/reference/00_INDEX.md` | 28 | | `docs/reference/14_SYNTHETIC_FIXTURES.md` | 167 |
| `docs/reference/01_GLOSSARY.md` | 84 | | `docs/reference/15_SCORING_POLICY_DECISION.md` | 588 |
| `docs/reference/02_ARCHITECTURE.md` | 299 | | `docs/reference/16_SCORING_LAB_TESTING_GUIDE.md` | 676 |
| `docs/reference/03_POLICY_REGISTRY.md` | 660 | | `docs/sql/00_SCHEMA_GUIDE.md` | 173 |
| `docs/reference/04_DECISIONS_AND_LESSONS.md` | 568 | | `docs/sql/INDEX.md` | 225 |
| `docs/reference/05_ECONOMIC_OBJECTIVE.md` | 288 | | `fixtures/economics/README.md` | 62 |
| `docs/reference/06_SCHEDULING_CONSTRAINTS.md` | 512 | | `fixtures/economics/*.csv` (3 files) | 137 |
| `docs/reference/07_CERTIFICATION_AND_ELIGIBILITY.md` | 805 | | `fixtures/policies/rebuild-v1.json` | 1,307 |
| `docs/reference/08_SCORING_AND_PERFORMANCE.md` | 443 | | `fixtures/policies/shift-fixture-v1.json`, `grading-demo-v1.json`, `gridiron-v1.json` | 198 / 466 / 670 |

How: twelve readers each read one group of pages line by line and wrote a digest with file-and-line citations
(architecture, index, glossary and pipeline; policy registry; decisions; economics and constraints; certification;
scoring and the scoring decision; the scoring lab guide, fixtures and the economics fixtures; data sources; UI and API;
Gridiron; acceptance catalog; schema guide and dictionary index). The digests were then cross-checked against each
other (section 4) and used, together with the pages themselves, for the self-check (section 3). The generated
dictionary pages `docs/sql/01…14` were skimmed as prompt 00 §7 asks.

## 2. Baseline measured before anything was built

| Command (in the specification repository) | Result |
| --- | --- |
| `python tools/schema_tool.py check` | `OK: 186 tables, 2304 columns` |
| `python tools/schema_tool.py generate --check --strict` | clean (nothing stale, no warnings) |
| `python tools/economics_seed.py --check` | seed file current |
| `tools/verify_sql_server.sh` on a disposable SQL Server 2022 (16.0.4325.4, Developer) | every DDL, programmability and seed file applied; SQL test files 01–12 passed; exit 0 |

Object inventory after installation: `focus` 105 tables / 19 views / 30 procedures / 50 triggers; `focus_stage`
24 tables; `gridiron` 26 tables / 12 views / 9 procedures / 22 triggers; `IE787` 3 tables; `WEB_APP` 28 tables.
Full log: [`baseline_verify_sql_server.log`](baseline_verify_sql_server.log) (186 lines; no credentials in it).

## 3. Self-check

[`../../docs/execution/SELF_CHECK.md`](../../docs/execution/SELF_CHECK.md) answers the twelve questions of prompt 00
§6.3, each with the sections and lines used (209 citations; every one checked by a script against the cited lines).
It was written by one reader, then checked by two independent readers who each recomputed every value: the first
found points to correct, the corrected text passed the second check with no error.

Gate values (prompt 00 §11), recomputed again by hand with exact fractions:

- **Q3** — CS744 unload 2026-03-08 → due proxy 2026-03-10 (+2 calendar days) → late from the next local midnight,
  2026-03-11 00:00 America/New_York = **2026-03-11T04:00Z** (daylight time began on 2026-03-08). $58,282.43 per day =
  5,828,243 cents per 1,440 minutes = **5,828,243/1,440 cents per minute**, kept as an exact ratio.
- **Q4** — expected 900, planned-done 720, extra 80 credited at 0.80 → attainment min(1, (720 + 64)/900) = 784/900;
  adherence 720/900 = 4/5; score = 100 × (0.80 × 784/900 + 0.20 × 4/5) = 784/9 → **87.1**. With one planned
  100-minute job started out of sequence by choice: charge 0.10 × 100/900 × 100 = 10/9 → 774/9 = **86.0**.
- **Q7** — activation cap floor(0.8 × admitted): 10 → **8**; 2 → **1**; 1 → **0**.

## 4. What the reading found beyond the gate

- **The specification disagrees with itself in many places.** A cross-check of the reference pages against each
  other, and a first sweep of stage prompts 01 and 02 against the pages, schema and SQL, found far more differences
  than a build can carry as footnotes. The owner was asked and ruled on 2026-12-04: pause the build and produce one
  complete, verified list first (decision A-07). That list is `docs/execution/SPEC_CONFLICTS.md` with the detail in
  `docs/execution/spec_conflicts/`.
- **The owner's brief of 2026-12-04 differs in places from decisions recorded earlier.** Recorded verbatim in
  `OWNER_BRIEF_2026-12-04.md`; reconciled in `BRIEF_RECONCILIATION.md` and (economics addendum)
  `BRIEF_ADDENDUM_2026-12-04_ECONOMICS.md`; the rule for differences is decision A-02.
- The checking run of 2026-12-04 was cut off when the build session reached its weekly usage limit and was restarted
  on 2026-12-11 (decision A-08); findings are now written to disk as they are established.

### Initial report on 2026-12-12

The initial register covered 102 units and 1,472 second-read reports.
The 1,412 surviving reports have 2,716 primary quote matches (24 within one line) and 108 recorded absences. After folding and judgment, 859 differences stand
(10 owner, 595 behavior and 254 editorial), 63 were refuted and 83 gates or tests cannot pass as written.
The last focused check returned no disagreement. All 48 rulings in the resumed work folders were saved under the
submitted IDs. Historical work folders and some closing summaries are unavailable. See [coverage after
SQ](../../docs/execution/spec_conflicts/out/consistency/POST_SQ.md) and the [owner list](../../docs/execution/OWNER_REVIEW.md).

Run `python3 -I focus-app/evidence/00/check_timing.py` from the repository root to recompute the 900-second
validation budget, 1,080-second publication budget and SR-01 boundary examples. These are policy calculations.
[The timing review](../../docs/execution/OPTIMIZER_TIMING_REVIEW.md) defines the evidence still needed on real workloads.
The SQL results in section 2 are the earlier baseline. No application runs have been timed and stage 01 remains paused.

### Performance and grading follow-up on 2026-12-12

The [current register](../../docs/execution/SPEC_CONFLICTS.md) adds SS-01/02 and ST-01 through ST-04. The 104 units have 1,478 second readings, 1,418 surviving reports with 2,728 matching primary quotes (24 within one line) and 108 recorded absences. Of 865 standing entries, 10 await the owner, 601 change behavior and 254 are editorial. Refuted groups remain at 63 and impossible gates or tests at 83. The six new rulings and the SS-01/Y01-04 reconciliation passed the saved-ID check. The last linked check found no disagreement. As in earlier rounds the collection tool discarded 77 obsolete historical group answers. It retained 95 compatible groups. The follow-up covered the new entries and linked cases only.

All 12 SQL smoke tests passed again against an isolated SQL Server 2022 instance. See [measurements and limits](performance/README.md), [end-to-end performance](../../docs/execution/END_TO_END_PERFORMANCE.md), [the constraint checklist](../../docs/execution/CONSTRAINT_OPTIMIZATION.md) and [performance grading](../../docs/execution/PERFORMANCE_GRADING.md). The arithmetic exercises reproduce the two qualification examples, 146,410 comparisons of coverage, pooled work and a retention boundary. Both bulk paths returned identical digests across 38 trials. At 1,258,325 synthetic edges, JSON took 138.96 seconds and ODBC took 166.37 seconds. Two SQL connections reproduced the ST-04 race. The collection test showed both a late event and a transient inspection hold could be missed. A complete run against real producers remains unmeasured. The application and specification remain unchanged.

The [separate Python-only trial](performance/python-only.jsonl) used a restricted login on another fresh local SQL instance. It verified 5,000 rows and rollback without `pyodbc`. See [the proposed GitLab path](../../docs/execution/GITLAB_DATA_PIPELINE.md) for the import check, packaging differences and workplace tests still required.

## 5. Gate (prompt 00 §11)

| Gate item | Evidence | Met |
| --- | --- | --- |
| The five files of §4 exist; `STATUS.json` validates against §6.2 and lists stages 00–31 | `docs/execution/{PROGRESS.md, STATUS.json, OWNER_REQUIREMENTS.md, DECISIONS.md, SELF_CHECK.md}`; checked by script: the four top-level keys, 32 stages `00`…`31`, the ten fields per stage, statuses from the allowed list | yes |
| `SELF_CHECK.md` answers all twelve questions with citations; Q3, Q4, Q7 exactly right | section 3 above | yes |
| `OWNER_REQUIREMENTS.md` holds §5.3 verbatim | Part 1 of that file; checked by script: all 13 content lines of §5.3 present unchanged | yes |
| Stage 00 marked `fixture_verified` with `evidence/00/REPORT.md` listing what was read | this file; `STATUS.json` | yes — set on 2026-12-11 in the commit that follows `BRIEF_RECONCILIATION.md` |
