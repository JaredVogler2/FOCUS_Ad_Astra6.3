# Synthetic SQL Server verification

This Stage 30 check follows the [SQL job](../../../../.github/workflows/focus-app-ci.yml) in a clean checkout. Use the locked verification environment, Docker and a private output directory outside the checkout. The scripts provision fresh disposable SQL Server 2022 instances bound to loopback. No external source or credentials are needed. Keep raw logs and XML private. The [pytest plugin](collect.py) assigns each child suite a separate JUnit file, preserving the job's commands and exit conditions. The launcher records the exit of each phase and continues independent phases after a failure. The offline comparison requires a successful SQL rehearsal.

```sh
cd focus-app
bash evidence/30/sql_recheck/run.sh /path/to/new-private-folder
```

Count each test invocation and inspect every skip, error, failure, unsuccessful phase and missing comparison. A rehearsal covers the fixture and explicit SQL checks alone. It cannot authorize a production installation or replace fresh release verification.
