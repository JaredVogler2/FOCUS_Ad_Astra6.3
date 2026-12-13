# 50-aircraft SQL and browser rehearsal

These are synthetic first-shift rehearsals with **5,000 tasks across 50 aircraft**. Each aircraft has 60 baseline and 40 line-specific repair jobs across four positions, each with four scheduled workdays. The job stream includes work already complete, work in progress and work still to start. A single fleet solve shares rosters across lines. Both cycles use the [same dynamic workload](../../20/dynamic/README.md) and the same synthetic shift so the decisions can be compared.

**Scope limit.** This is a reduced-density timing result. The target volume of 6,500–7,500 jobs per aircraft means 325,000–375,000 tasks at this fleet size. See [the full-density source audit and size limits](../../20/dynamic/README.md). Neither the elapsed times nor the resident memory measurements here establish performance at that density, on GitLab runners, against production data or over a company network.

## From the first pull to a usable display

The cut is 05:40 Eastern on October 26, 2026. Shift 1 starts at 06:00. Measured elapsed time begins at the cut, just before the first producer SQL reads. It includes receipt checks, query and retrieval, snapshot admission, both schedules, their independent validation gates, signing, publication, readback, projection checks, retention, current readiness checks, web server and browser launch, HTTP authentication, actual dashboard requests and rendering. Each display time includes a screenshot and checks of the visible contents. The second display includes the first session and additional access-control checks.

| Cumulative wall seconds unless marked | Cold | Repeat with signer recovery |
|---|---:|---:|
| Admitted inventory | 51.597 | 31.943 |
| Executable schedule calculated | 74.495 | 53.886 |
| Executable validated and staged | 118.160 | 89.984 |
| Executable signed and finalized | 129.639 | 103.506 |
| Executable projection verified | 130.883 | 104.681 |
| Forecast projection verified | 217.283 | 181.234 |
| All twelve steps including retention | 218.036 | 181.554 |
| **Team lead display** | **240.941515** | **201.710692** |
| **Manager display** | **243.040929** | **203.609069** |
| Browser and server closed | 243.180 | 203.750 |
| Same-key replay and post-display audits complete | 266.443 | 224.413 |
| Separate source generation and setup, seconds | 57.720 | 0.869 |
| Python runner peak RSS through audit, MiB | 459.0 | 450.7 |
| Web process peak RSS, MiB | 57.7 | 57.6 |

The runner shares a four-CPU quota and 16 GiB memory limit with other work. SQL Server 2022 Developer has a 4,096 MiB configured memory limit. Python 3.12.14, pymssql 2.4.7, Flask 3.1.3 and Playwright 1.66.0 drive Chromium 156.0.8078.79 at 1,440 × 960. Peak resident sizes are measured separately for the planning Python process and the web Python process. SQL Server, Chromium and concurrent test processes are excluded. Setup in the table includes generating the workload, activating rates and provisioning users, plus loading empty replica tables on the cold run. It excludes container and database installation.

The clock advances from the synthetic cut using Linux monotonic elapsed time. SQL Server also records host UTC in December, so the pipeline window can flag `ACQUISITION_CLOCK_MISMATCH` and leave its derived overhead unknown. The benchmark never subtracts these two clocks. A stored projection alone has no browser observation. The immutable pipeline status therefore retains `AUTHORIZED_DISPLAY_UNOBSERVED`. The separate `timed.lead` and `timed.manager` results pair actual rendered timestamps with copies of the verified step receipts and apply the existing engineering test. Both the 900-second target from the earlier of first pull or cut and the shift-start deadline must pass.

The cold process starts with no published plans in a newly installed disposable SQL Server. Synthetic source generation, database installation and checks, loading replica tables, creating logins and activating the rate table are upstream setup. The repeat uses the same populated SQL instance, new processes, new sign-in sessions, a new scope and new login credentials. Filesystem and database page caches may be warm. Both runs requery the source. Each executes one pre-shift plan cycle with an executable schedule and conditional forecast. Both schedules use the Python engine with a full initial global solve and zero subsequent improvement moves. It makes no claim of global optimality.

## Reconciliation

* The source worker checks all 11 intentionally empty source relations against the fixture and actual SQL counts. A missing certification blocks release. The captured inventory includes 33,667 rows across 30 source feeds, 15 landing feeds and one derived feed. The 5,000 jobs include 2,354 verified completions. This includes 1,399 baseline and 955 rework completions. The 38 in-progress tasks use 1,120 remaining minutes. All jobs receive explicit dispositions.
* The executable plan schedules 2,644 jobs and leaves two blocked. Line 1302 lacks a received part. Line 1303 has a hold. The forecast can place the part-dependent work conditionally. The executable branch has 48 known finishes and two unknown. Forecast outcomes are 49 conditional and one unknown.
* The 3,483 assignment segments include 3,333 production segments, 36 in-process inspection segments and 114 final QA segments. They use 4,946 crew seats. The four workday windows are planned station dates. A total of 316 jobs have a segment starting after planned station unload. The sample has no hard latest station cutoff. Its 34 unknown in-process hold locations remain data gaps.
* There are 8,982 job edges and 11,783 phase edges. All endpoints of each precedence edge are on one aircraft. Shared capacity is capped at six of eight rostered people per production team per shift and three of four in QA. The executable plan uses 95 named synthetic workers across multiple lines. These identities represent simulated roster membership. No claim is made about actual daily attendance.
* Each plan has four separate validation receipts. The candidate requires 15 groups. The serialized plan, detached artifact and staged readback each require 16. Every applicable group must pass with zero violations and zero required skips. There is no incumbent in these first-cut samples. Commitment preservation is vacuous here, and tool overlap lacks a source. [Separate incumbent coverage](../../19/fleet/README.md) remains relevant.
* Each signed plan and its display manifest are rechecked with the fixture signer. The read model must match the signed manifest, the correct source, the current head and the candidate. The executable plan freezes 14 team-shift goals containing 397 earning units. An extra audit after display rederives each goal from the signed document and checks it against the persisted original. The conditional forecast creates no goals.
* Dispatch is a separate readiness check. The scoped app worker checks every assignment on the selected team and shift. All 36 verdicts persist with their own independent checks. The browser must show each assignment, job number, line, time interval, named crew and decision, including each blocking reason. Of 36 checks, 24 passed. Seven refusals record insufficient time remaining and five record an incomplete predecessor. Each refusal produces a repair request without changing the accepted schedule. This is a pre-shift assessment. A fresh release check is needed when work starts.
* Anonymous access returns HTTP 401. A PROD-A lead requesting PROD-B receives HTTP 403. Costs are withheld from the lead. A separate authenticated manager session renders all 50 aircraft with authorized economic fields. The local Flask server runs in a fresh process with only the reader SQL login. Sign-in uses the normal fixture persona flow. The HTTP test does not exercise enterprise single sign-on.

## Late cost

The offline audit reads the [mapping and public proxy rates](../../../fixtures/economics/) independently. It looks up the exact customer, operator and minor model for each line and checks the matched price. The 16 missing exact prices use the arithmetic mean of all rates for the same model. There are 31 rates for 787-8, 52 for 787-9 and 11 for 787-10. All 50 lines have a rate. The rates and planning terms are assumed proxies. Actual contractual liability remains undetermined.

Charges begin at local midnight after the planned CS744 unload date plus two full local calendar days. The check uses the New York time zone and exact fractions of the daily rate over 1,440 minutes. A line with no finish has unknown delay and unknown cost even if its daily rate is known. Known subtotals exclude unknowns. For example, line 1304 has an October 27 unload and an October 30 midnight deadline. At 425 minutes late, an assumed daily rate of $54,029.44 gives $15,946.19 rounded for display.

## Failure and retry

The repeat injects a signer exception at the post-accept checkpoint. The test verifies that no executable head and no plan-accepted event are visible, then reopens the request and retries using the same durable key. The signer resumes at `READ_MODEL`, retaining the accepted bytes. Only this step takes two attempts. Head versions end at one per purpose. In both cases all twelve steps then replay under the same key without executing any completed step. Stored receipts and status must be unchanged and exactly two accepted events must exist. This exercises an interrupted signer and effective replay. Other outage modes require separate tests.

## Reproduce

Run from `focus-app` with Python 3.12, the project verification dependencies, Chromium and local Docker configured for the disposable SQL Server harness. The online exercise binds SQL Server 2022 Developer only to loopback port 16393 and uses `pymssql`. It needs a free port, a fresh output path and a Linux host with cgroup v2. The harness installs and tests a disposable database, creates restricted logins and stops its container on exit. Each web server uses an ephemeral loopback port.

```bash
python -m evidence.26.fleet.compare evidence/26/fleet/results
python -m pytest -q evidence/26/fleet/test_trial.py
bash evidence/26/fleet/sql.sh /tmp/focus-26-pair
```

The first two commands run offline. The pair was recorded on December 13, 2026. Before the successful pair, a pilot uncovered eight missing certifications, and an initial browser run failed an assertion comparing Python tuples with JSON arrays. The harness now verifies all 11 empty source relations and normalizes reason arrays before checking them. Both archived cycles ran from their own fresh cut with these checks enabled. See the [cold result](results/cold/result.json), [cold team lead](results/cold/team-lead.png), [cold management](results/cold/management.png), [repeat result](results/repeat/result.json), [repeat team lead](results/repeat/team-lead.png) and [repeat management](results/repeat/management.png) captures. The offline comparison checks their hashes and the recorded validation, economic and timing facts. The online harness verifies actual signatures with ephemeral keys and explicit SQL grants. Fresh IDs and keys will differ. Decision digests for both purposes must agree between runs, and the executable decision digest must match the earlier independent fixture run.
