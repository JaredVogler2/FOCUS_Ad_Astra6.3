# FOCUS with Gridiron

FOCUS is being built to plan all open aircraft work across shared resources before each shift and compare actual work with the accepted plan. [Progress](docs/execution/PROGRESS.md) and the [stage register](docs/execution/STATUS.json) distinguish tested features from planned ones.

The local app stores synthetic commands and reads publication heads from the selected scenario under `FOCUS_RUNTIME_DIR`. It shows publication readiness, with role-specific demo access and an API reference. It currently has no live source connection, scheduling engine, accepted shift plan or official grades. The timing check evaluates a supplied engineering trace.

Start with the [step-by-step scheduling plan](docs/execution/SCHEDULING_DELIVERY.md) and [synthetic crew assignment test](evidence/04/ASSIGNMENTS.md). For storage and handoff, see the [synthetic development guide](docs/execution/SYNTHETIC_DEVELOPMENT.md) and [measured SQL rehearsal](evidence/04/REHEARSAL.md).

![FOCUS demo landing page](evidence/03/landing.png)

## Inspect the synthetic fleet

After installation, run the following command from this directory. It reads the master task list and scope receipt without making a schedule or writing any records.

```sh
python -m focus.cli census --dry-run --mode fixture --scenario manufacturing_demo --cutoff 2026-10-26T10:00:00Z
```

Expect six aircraft, 19 jobs and one completed predecessor. [Source and census verification](evidence/05/REPORT.md) explains how to reproduce the SQL and JSON comparison.

## Save and replay a synthetic input cut

Run the same command twice. With the default fixture configuration, the first invocation stores an input snapshot on disk. The second reuses its identity without reading new data.

```sh
FOCUS_ROLE=source python -m focus.cli acquire --mode fixture --scenario manufacturing_demo --cutoff 2026-10-26T10:00:00Z --idempotency-key gate-06
```

[Input recovery and rate verification](evidence/06/REPORT.md) lists the current readiness gaps. [Memory and compression measurements](evidence/06/COMPRESSION.md) compare exact string sharing, SQL Server ROW compression and PAGE compression.

## Check roster capacity and qualifications

[Pre-shift planning](evidence/07/REPORT.md) uses real assigned rosters and the configured team activation fraction. An attendance feed may arrive later. Known absences and leave reduce capacity before the cap is applied.

For the [certification demonstration](evidence/08/REPORT.md), use the snapshot_id returned by acquisition. The last command should return exit 1 because the mechanic lacks B and C is revoked.

```sh
export FOCUS_ROLE=source
python -m focus.cli workforce person --snapshot "$snapshot_id" --person DEMO-A1-08
python -m focus.cli eligibility person --snapshot "$snapshot_id" --person DEMO-A1-08
python -m focus.cli eligibility explain --snapshot "$snapshot_id" --person DEMO-A1-08 --job 1305/DEMO-1305-ROOT5 --start 2026-10-29T10:00:00Z --end 2026-10-29T12:00:00Z
```

Run `python -m evidence.10.roster` for [the pre-shift demonstration](evidence/10/REPORT.md). It compares the assigned roster with a separate test of later availability and reports 171 job and shift combinations using the current crew demand. Calendar eligibility and individual candidates do not reserve labor or authorize work.

Use the run_id and snapshot_id from the same acquisition to inspect the [duration calculation](evidence/09/REPORT.md) and roster. For the 05:40 pre-shift example, acquire with `--cutoff 2026-10-26T09:40:00Z` and a fresh idempotency key.

```sh
python -m focus.cli workforce pools --snapshot "$snapshot_id" --date 2026-10-26 --team PROD-A --json
python -m focus.cli duration-stats --source-run "$run_id" --json
python -m focus.cli duration-stats --source-run "$run_id" --episode UNION-DEMO --json
```

## Install from this directory

Use CPython 3.12. On Linux or macOS run

```sh
python3.12 -m venv .venv
. .venv/bin/activate
python -m pip install -e ".[verify,dev]" -c requirements.lock
```

On Windows PowerShell run

```powershell
py -3.12 -m venv .venv
.\.venv\Scripts\Activate.ps1
python -m pip install -e ".[verify,dev]" -c requirements.lock
```

The [SQL transfer check](evidence/04/REPORT.md) exercises a disposable database only. Live Python SQL connections through `pymssql` are disabled until the certificate and hostname verification profile is proven. The default SQL Server driver is `pymssql`. Use `python -m pip install -e ".[producer]" -c requirements.lock` for `teradatasql` on a producer host. Neither installation needs ODBC. The optional ODBC and solver extras have separate prerequisites and remain unverified. Use [.env.example](.env.example) as a reference for process variables. No file is automatically sourced.

## Inspect an assignment decision

Each synthetic SQL test case has a single shift, five fixed starts and one remaining job per aircraft. The local test exercises a cost-based crew decision. It cannot publish a plan or issue a grade. The optional output file must be new.

~~~sh
python -m evidence.04.assignment_trial --case pair
python -m evidence.04.assignment_trial --case fleet --output fleet.json
python -m evidence.04.assignment_trial --case disruption
python -m focus.cli migrate --dry-run --catalog fixture
~~~

The last command previews the installation manifest against an empty test ledger without contacting SQL Server. Use the [test instructions](evidence/04/ASSIGNMENTS.md#reproduce) to compare the assignment cases with disposable SQL Server.

## Open the demo

```sh
python -m focus.cli serve --bind 127.0.0.1 --port 5055
```

Visit [the local app](http://127.0.0.1:5055/). Choose a demo role and sign in. The two workspace layouts show the same publication status. Without source data and a plan the expected readiness response is HTTP 503. A fresh process resets the in-memory demo repository. The [browser results](evidence/03/REPORT.md) cover the fixture host.

## Try the fixture checks

```sh
python -m focus.cli status
python -m focus.cli preflight --role web
python -m focus.cli policy verify --policy rebuild-v1
python -m focus.cli policy show --policy grading-demo-v1
python -m focus.cli policy diff --policy gridiron-v1 --against gridiron-v1
python -m evidence.01.check_shift_timing --policy rebuild-v1 --target-minutes 15
```

Each ordinary application command prints one JSON object. The optional `mcp-stdio` transport uses one response per JSON-RPC request. Exit code 0 indicates success, 1 a blocked or failed operation, 2 invalid input or result, and 3 an unavailable operation. `status --init` creates missing execution files and preserves existing history. Fixture preflight warns about the temporary session key. `--probe-sql` is unavailable until persistence is built.

The engineering check returns `unknown` without observation data. For the fields and exit codes run `python -m evidence.01.check_shift_timing --help`. Add `--receipt path.json` to compare one supplied trace, including waits, from the earlier of pull and cut through the first usable display. It checks fleet counts and required validation flags. It cannot verify the truth of a trace or authorize a plan. The current step budgets total 900 seconds to validation and 1,080 to acceptance. The 900-second display objective requires saving at least 180 seconds plus waits and display latency.

## Verify locally

```sh
python -m ruff check .
python tools/check_imports.py
python tools/schema_tool.py generate --check --strict
python tools/economics_seed.py --check
python -m pytest -q tests
```

Generate synthetic storage rows without any database or credentials. This prints only the manifest and measurements.

```sh
python -m evidence.04.rehearse --aircraft 1
```

For a fresh SQL Server 2022 Developer container, see the [Linux prerequisites](docs/execution/SYNTHETIC_DEVELOPMENT.md#what-works-today) before running `bash tools/rehearse_sql.sh 1`. For the larger test, use the memory and storage settings in the guide. Both runs use test data only.

The [GitLab file](.gitlab-ci.yml) runs verification jobs only. An optional `sql_server` job runs the full [disposable rehearsal](evidence/04/PERSISTENCE.md) on a protected SQL test runner. Select `focus-app/.gitlab-ci.yml` as the CI configuration path in a parent checkout. The GitHub parent workflow also runs the application SQL scripts, JSON transfers, permission checks and intraday replay in an isolated disposable container. GitLab generates the single-aircraft workload offline, compares it with a checked-in SQL receipt and checks that both Python drivers import without ODBC. Never run the reset script against a shared database.

## Design and evidence

- [Build order and conditions for Rust acceleration](docs/execution/BUILD_PLAN.md)
- [One pre-shift plan and independent intraday observation](docs/execution/PERFORMANCE_GRADING.md)
- [Constraint coverage and optimization safeguards](docs/execution/CONSTRAINT_OPTIMIZATION.md)
- [SQL schema](docs/sql/INDEX.md) and [Python transfer experiment](docs/execution/GITLAB_DATA_PIPELINE.md)
- [Foundation verification](evidence/01/REPORT.md) and [source checksums](docs/execution/ROOTS.md)
