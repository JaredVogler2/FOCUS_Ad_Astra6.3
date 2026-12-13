# Dependencies for weekly team ratings

The first check found two issues. The worker could update more tables than the lifecycle allowed. The schema accepted a player-evidence retention receipt, but the CLI could not request one. The application now implements these prerequisites. The original specification is preserved outside the application directory.

| Producer | Verification |
| --- | --- |
| P-01 | A planned job retains its unit ID. The read-only job view exposes the same key. |
| P-02 | Two canonical shift totals pooled to adherence 3/5. The affected sequence share was 1/10. When sequence evidence was absent the ratios remained unavailable. |
| P-03 | The worker reads authorized views and uses lifecycle procedures. The new grant matrix restricts direct inserts to 24 league tables, direct updates to WeekRun and StandingRow and three set-once columns. A real test principal could neither edit franchises nor insert roster entries directly, change week state, read raw job or crew tables, read recognition history or purge data. |
| P-04 | The pipeline and command registry recognize the league worker. Registration alone does not run a weekly job. |
| P-05 | The retention command accepts replay and player-evidence requests. The default is a preview. Tests cover exact scope, another scope, missing setup, hard minimum windows, live rejection, dry run, explicit application, immutable receipts, atomic rollback, retry, and erasure through a separate authorized procedure. Synthetic players require effective consent. |
| P-06 | Identity configuration takes a secret reference and masks it from public settings. The test uses a synthetic reference only. |

The planning policy supplies the existing foreign key for a retention run. The Gridiron policy ID identifies the retention window in both the request and receipt. Cleanup ignores every other scope. The adapter refuses external targets. The 400-day and 800-day fixture windows are demonstration values. Removing the optional league package preserves those two retention settings.

## Verification on synthetic data only

The [installation and migration check](sql.sh) creates a private, disposable SQL Server 2022 database, installs every application object and restores a clean copy for each smoke test. The scoped Python checks run with temporary database principals. The [seven-table reference](sql-1.json) verified all 56,021 rows, 953 direct grants and no residual projection rows or temporary users after rollback. The [migration replay](migration.json) uses a second empty test database, exercises versions 1 through 10, rejects a changed approval digest and checks an unchanged retry. The schedule clock is outside this exercise.

```sh
python -m pytest -q tests/unit/test_gridiron_prerequisites.py tests/integration/test_gridiron_retention.py tests/integration/test_pipeline_retention.py tests/integration/test_migration_plan.py tests/unit/test_projection_rehearsal.py
bash evidence/24/preflight/sql.sh > /tmp/focus-gridiron-projection.json
```

These are producer checks only. League calculations, weekly ratings and access-controlled cards have their own acceptance cases. No live enrollment or personal ratings are authorized.
