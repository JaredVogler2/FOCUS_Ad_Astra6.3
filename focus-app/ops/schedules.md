# Pre-shift runs and evaluation

The checked-in jobs install no schedule. Pushes and reviews run synthetic verification.
The role templates are disabled by default. They describe an **isolated nonproduction**
rehearsal. They cannot authorize production access. Stage 20 still refuses a live store.
The data owner, CI administrator and security owner must supply and verify the external
loader, role grants, policy decisions, approval service and protected environments before
such a rehearsal. No live pull, deployment or alert delivery has been tested here.

## Dependency refresh

The [PNET producer example](../docs/execution/GITLAB_DATA_PIPELINE.md#model-level-job-dependencies) recommends a nightly full refresh, then a revision check covering every correction and deletion before each shift. If a complete as-of revision cannot be established, refresh the whole relation for that cut. Preserve the original load clock and reject unconfirmed reuse. This is upstream data preparation. It adds no scheduling runs and installs no timers.

## Plant clock

Use `America/New_York` for both the scheduler and its holiday and shift calendar.
Set `FOCUS_PIPELINE_PART` once per GitLab schedule. Run exactly one plan before each
working shift. Intraday evidence collection must leave that plan frozen. Evaluation
waits for the credit deadline. These are daily trigger definitions, subject to the
plant calendar.

| Part | Local trigger | Local cron | UTC during EDT | UTC during EST |
| --- | --- | --- | --- | --- |
| plan | 05:40 | `40 5 * * *` | 09:40 | 10:40 |
| plan | 14:10 | `10 14 * * *` | 18:10 | 19:10 |
| plan | 22:40 | `40 22 * * *` | 02:40 next day | 03:40 next day |
| evaluate | 15:35 | `35 15 * * *` | 19:35 | 20:35 |
| evaluate | 00:05 | `5 0 * * *` | 04:05 | 05:05 |
| evaluate | 07:05 | `5 7 * * *` | 11:05 | 12:05 |

GitHub exposes only a protected manual dispatch with a `part` choice. A future internal
scheduler should dispatch from plant time. If using a UTC scheduler instead, compute
each occurrence from its local date and time with the current IANA zone database. Check
the next six occurrences on both sides of each March and November time change.
Update the UTC configuration before the first affected trigger, then retire the old
mapping and compare the upcoming run list against the local calendar. Midnight on
transition day can still use the previous offset. Never enable both offsets or both
providers for the same scope. Use the local shift date for overnight work.

## Verification path

Run from the app directory with the locked verification dependencies installed.
Use a fresh local directory and leave all live settings unset.

```bash
FOCUS_RUNTIME_DIR="$(mktemp -d)"
export FOCUS_RUNTIME_DIR FOCUS_MODE=fixture
python -m focus.cli demo-bootstrap --scenario manufacturing_demo --reset
FOCUS_ROLE=app python -m focus.cli pipeline --key ci --role all --budget-seconds 30 --max-moves 0 --solver off
FOCUS_ROLE=app python -m focus.cli pipeline --key ci --status
FOCUS_ROLE=retention python -m focus.cli retention --kind ALL --apply
```

The fixture driver launches separate role processes. Bootstrap verifies all 45
packaged planning inputs. No signed incumbent is bundled. Acquisition looks up any
incumbents through accepted heads. Repeating bootstrap without reset leaves the
journal intact. Stop all writers before an explicit reset. It moves only a marked
demo journal into the returned backup directory beneath `FOCUS_RUNTIME_DIR`.
To restore, stop writers, preserve the current journal separately and move
`<backup>/manufacturing_demo` back to the same runtime root. Retain the matching
synthetic signer key. Unknown files and links block rotation. Reset never erases
or rotates neighboring directories or signing keys.

The application SQL check creates its own disposable SQL Server 2022 Developer
service with a random password, loopback binding and in-container sqlcmd.
`tools/rehearse_sql.sh` runs the schema, grant, migration and repository checks
against that same service. GitHub uses a hosted runner. GitLab requires a protected
`focus-synthetic-sql` shell runner and `FOCUS_SQL_VERIFY_RUNNER=enabled`, separate
from the role runners. Ordinary merge request jobs never get access to that socket.
Actionlint checks both workflow layouts. UI checks follow the locked Playwright
version when their tests exist. Native parity and the full acceptance command
remain gated by the later native and acceptance stages.

## Protected nonproduction runner contract

1. Restrict jobs to the reviewed default branch, protected refs, protected environments
   and dedicated ephemeral runners. Disable user overrides for protected variables,
   runner identities and provider CI metadata. Restrict the runner group to reviewed
   workflows. For GitLab use a protected shell executor. For GitHub use dedicated
   self-hosted Linux runners. The templates run the prebuilt Python 3.12 package
   in isolated mode. Provision its matching resources, the native wheel when
   available and the locked Python drivers on the runner image. The application
   uses `pymssql`. An upstream producer can use `teradatasql`. No ODBC is needed.
2. The owner-only project variable `ASTRA_NONPRODUCTION=owner-enabled` and the
   runner-only `ASTRA_ISOLATED_RUNNER=nonproduction` are both required. The
   immutable runner metadata `ASTRA_INSTALLED_REVISION` must equal the protected
   commit. Restrict network access and SQL grants to the isolated replica. Require
   `FOCUS_SQL_DATABASE=FOCUS_VERIFY` and configure the SQL-backed settings
   `FOCUS_MODE=live` only there. The database name alone cannot establish isolation.
   Supply no secrets at project, workflow or global runner scope.
3. Lock each project to one `FOCUS_SCOPE_KEY`. GitLab also needs a unique,
   resource-group-safe slug `ASTRA_SCOPE_LOCK` for that scope. The app-role
   alert watcher uses a separate group. The durable scope lock guards the whole
   run across role changes. GitHub workflow concurrency disables cancellation
   of an active run. Do not start another run while manual acceptance is pending.
4. Each protected environment supplies **one** SQL identity. Set
   `ASTRA_RUNNER_ROLE` in isolated runner configuration to the role below.
   The wrapper refuses mismatches. Reserve at least 4 vCPU and 16 GB for the
   scheduler and a separate app runner slot for alerts. The producer holds only
   its staging identity.

| Environment | Runner tag | Role and responsibility |
| --- | --- | --- |
| focus-staging | focus-staging | `staging` external loader and schema check |
| focus-source | focus-source | `source` acquisition and admission |
| focus-app | focus-scheduler | `app` schedule, validate, project and check late risk |
| focus-stager | focus-stager | `stager` stage and verify readback |
| focus-signer | focus-signer | `signer` review, accept, verify read model and finalize |
| focus-retention | focus-retention | `retention` policy cleanup |
| focus-evaluator | focus-evaluator | `evaluator` collect and evaluate closed work |
| focus-gridiron | focus-gridiron | `gridiron` closed-week processing when installed |

5. Supply the external producer as `/opt/focus/bin/stage-nonproduction`. It must
   honor `--check-schema --key K --part PART --receipt FILE`, validate the mapped
   staging schema, publish atomically, and replay the original receipt for retries.
   Exit 2 permits optional gaps. Exit 1 or 3 blocks consumption. Keep the private
   per-run receipt under `/var/opt/focus/receipts` with read access limited to
   the consuming source or evaluator. Include per-dataset provenance. Intake
   binds the cut to `extraction_instant_utc` and verifies the receipt digest.
   For timing, also supply the optional top-level `first_pull_utc` as an
   RFC 3339 instant and `duration_seconds` as an integer or an exact decimal
   string. Numeric floats are rejected. A missing aggregate duration remains
   unknown because individual dataset pulls can overlap.
   Never transfer SQL credentials, full plans or keys as CI artifacts.
6. Use blocking GitLab manual approvals and required reviewers on the GitHub
   `focus-signer` environment for **both** promotions. Prevent self-approval.
   Only those jobs may resolve `FOCUS_SIGN_KEY_REF` and `FOCUS_SIGN_KEY_ID`.
   The operator-provided `/opt/focus/bin/approved-actor` must verify approval
   for the current provider job, key, step and revision and return the named
   approver. Absence or failure stops acceptance. Automatic signing stays off.
   Read FINAL and READBACK before approval. The forecast can continue after an
   executable failure only when admission succeeded and the executable signing
   step has reached a terminal state. Failed attempts do not move the head.

## Schedule and validate each plan

The protected `schedule` and `forecast` jobs each use one app worker to
schedule a single plan and run its independent validation. The runner invokes
`bash ops/pipeline_role.sh schedule_executable --through-validation` or
`bash ops/pipeline_role.sh schedule_forecast --through-validation`.
Each pair stops before staging. The validation step keeps its own status,
attempts and receipt. The separate stager and signer jobs still require
their own identities and approvals.

For a retry, use the original provider run ID and revision. If scheduling
completed before the worker stopped, retry the same pair to resume validation.
For single-step recovery, omit `--through-validation` and supply the exact
step, such as `bash ops/pipeline_role.sh validate_forecast`. The equivalent
app CLI accepts `python -m focus.cli pipeline --key K --role app --part plan
--step schedule_forecast --through-validation` using the original key `K`.

## Timing, failures and evidence

The target is 15 minutes from the earlier of the first pull and the cut to
authorized display. A scheduled start exactly at the cut leaves five minutes
inside the 20-minute pre-shift window. Include the loader's `first_pull_utc`
as a UTC instant and its total `duration_seconds` as an integer or decimal
string. Concurrent dataset pulls overlap. Sum their durations only when
measuring total work. The window needs the elapsed duration of the loader.
Queueing, manual review and read-model finalization count toward elapsed time.
A plan finalized exactly at shift start is on time. A later plan is a proposal
for the shift. Keep the earlier frozen plan for grading and retain evidence of
actual work and blockers.

The independent `late_risk` app job starts alongside staging and polls every minute
for the 20-minute window. Before the run exists the keyed check reports
`target_found=false` and tries again on the next tick. The unkeyed check
selects the newest plan attempt in the alert interval, including failures,
even if an evaluation is running. Reserve capacity for it even while signing waits.
An operator should separately monitor loader failure or queue delay before
intake. The app emits the deduplicated `pipeline.late_risk` event if the
executable is still unfinalized in the policy alert interval. An outbox entry
does not prove delivery. Delivery requires the separate dispatcher.

Retry the failed job using the **same** provider run ID and protected commit.
The key is `gitlab-<pipeline_id>` or `github-<run_id>`. Inspect
`python -m focus.cli pipeline --key K --status`. Check attempts, the original
cut, stage and publication receipts, source gaps and window. An app operator
can run `python -m focus.cli pipeline --key K --reconcile-outbox` to restore
missing completion events. Never recut data during recovery.

Missing evidence remains unknown. An unavailable observation store (exit 3)
is flagged separately from evaluation errors. GitLab starts downstream jobs
after an allowed exit. Its evaluation job first resumes collection with the
same key and stage receipt. A completed collection replays without a fresh
pull. A still-unavailable store stops evaluation with exit 3. GitHub skips
dependent jobs when the evaluator reports that condition. Gridiron and retention are
nonblocking. The retention command defaults to preview. Only synthetic stores
can apply it here. It protects authoritative history and reports legacy retention
settings excluded by D-21. Gridiron-specific cleanup belongs to Stage 25.
