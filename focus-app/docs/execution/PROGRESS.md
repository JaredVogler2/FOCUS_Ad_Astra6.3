# Progress

Every session starts by reading this file and `STATUS.json`, and ends by updating both. The owner's words are in
[`OWNER_REQUIREMENTS.md`](OWNER_REQUIREMENTS.md) (verbatim, dated); app-level decisions in [`DECISIONS.md`](DECISIONS.md);
specification inconsistencies in [`SPEC_CONFLICTS.md`](SPEC_CONFLICTS.md); the reconciliation of the owner's brief of
2026-12-04 in [`BRIEF_RECONCILIATION.md`](BRIEF_RECONCILIATION.md).

## Current stage: 00 — READ FIRST (in_progress)

## Last session (2026-12-04)

- Done:
  - Read `AGENTS.md`, `prompts/README.md`, `prompts/00_READ_FIRST.md` and every reference page of `docs/reference/`
    (00–16), `docs/sql/00_SCHEMA_GUIDE.md`, `docs/sql/INDEX.md`, the policy bundles and the economics fixtures
    (list in `evidence/00/REPORT.md`).
  - Recorded the owner's brief of 2026-12-04 verbatim and the owner's two rulings of the same day (A-04 policy id,
    A-01/A-05 application location and CI).
  - Created the application root and the execution register (this file, `STATUS.json`, `OWNER_REQUIREMENTS.md`,
    `DECISIONS.md`, `SELF_CHECK.md`, `ROOTS.md`, `SPEC_CONFLICTS.md`, `BRIEF_RECONCILIATION.md`).
- Measured: (commands, timings, counts)
  - `python tools/schema_tool.py check` in the specification: `OK: 186 tables, 2304 columns`; `generate --check --strict`
    clean; `tools/economics_seed.py --check` current.
  - `tools/verify_sql_server.sh` on SQL Server 2022 `16.0.4325.4` (RTM CU28, Developer): every DDL, programmability and
    seed file applied, SQL test files 01–12 passed, exit 0. Inventory `focus` 105 tables / 19 views / 30 procedures /
    50 triggers; `focus_stage` 24 tables; `gridiron` 26 tables / 12 views / 9 procedures / 22 triggers; `IE787` 3 tables;
    `WEB_APP` 28 tables.
- Blocked (on whom): **the build is paused by the owner's ruling of 2026-12-04 (A-07): no application code and no
  stage 01 until the owner has the complete, verified list of the specification's internal differences and releases the
  build.** The list is being produced (`SPEC_CONFLICTS.md`, `spec_conflicts/`).
- Interrupted: the checking run of 2026-12-04 stopped when the build session reached its weekly usage limit; the checks
  were restarted on 2026-12-11 with findings saved to disk as they are found.
- Next: finish the conflict report; close stage 00 (`evidence/00/REPORT.md`, gate); then wait for the owner's release.

## Open questions for the owner (id, question, default in force)

To be completed from `BRIEF_RECONCILIATION.md` and `SPEC_CONFLICTS.md` at the end of stage 00.

## Deviations from the specification (none without an entry in DECISIONS.md)

| Deviation | Decision | Decided by |
| --- | --- | --- |
| The application root is the folder `focus-app/` inside the specification repository's working tree (prompt 01 line 41: "Never write into the specification repository"). No specification file is edited. | A-01 | Owner, 2026-12-04 |
| One file is created outside `focus-app/`: `.github/workflows/focus-app-ci.yml` at the repository root, so that GitHub runs the application's CI (added in stage 01). | A-05 | Owner, 2026-12-04 |
| `policy_id = "POL-" + content_sha`, semantic hash without `revision` — the schema and registry page reading, not prompt 01's (conflict SC-01). | A-04 | Owner, 2026-12-04 |
| `STATUS.json` carries `spec_repository_commit` and the alias `spec_repository_sha` (two prompts name the field differently, SC-02). | A-03 | Engineering |
