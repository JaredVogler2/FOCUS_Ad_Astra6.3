# A shift plan and delivery forecast for 23,176 released jobs

**Synthetic 50-aircraft trial.** Every released job received a conditional forecast placement. At dispatch, 3,406 jobs still required parts and 5,318 depended on work that was not yet executable. Their holds stayed in place. A forecasted arrival or predecessor finish cannot clear a dispatch hold.

[Fresh run](receipt.json) · [Recovery](recovery.json) · [First audit](summary.json) · [Recovery audit](recovery-summary.json) · [Separate file run](reference.json) · [Offline checker](audit.py)

## Time from the cut to authorized displays

| Cumulative seconds | Fresh SQL Server | Separate server with signing interrupted |
| --- | ---: | ---: |
| Source worker returned | 136.229 | 131.412 |
| Executable validation returned | 255.408 | 260.678 |
| Executable staged and read back | 310.994 | 323.475 |
| Executable signing returned | 341.998 | 380.414 |
| **Lead saw checked actions** | **379.641** | **419.597** |
| Forecast validation returned | 523.030 | 574.872 |
| Forecast staged and read back | 569.075 | 624.258 |
| Both projections, retention and audit returned | 625.003 | 683.444 |
| **Manager saw both plans** | **630.347** | **689.377** |
| Browser closed and any additional replay completed | 630.594 | 699.978 |

The repeat ran on a separate fresh instance. It interrupted the executable signer after durable acceptance and resumed at the read model. Only that step required a second attempt. After both displays an additional 10.248-second same-key replay left the audit unchanged. Each plan had one current version. The 16 distinct validation records reported zero violations and zero required skips. Decisions and published line outcomes matched across independent scopes. Each scope had its own plan IDs.

The respective executable validation steps took 47.420 and 49.957 s against a 60-second allocation. The separate forecast steps took 72.417 and 76.942 s. Neither cycle reported an executable step overrun. Internal search warnings remained. First passes used 26.605 / 43.186 s and 32.912 / 50.048 s for executable / forecast against a 15-second share of the demonstration search budget.

The two scheduling workers used 140.880 s combined in the first cycle and 155.555 s in the repeat. The first cycle spent another 300.714 s in validation, staging, readback and signing. Each staging read covered 36,234,449 bytes. The largest observed worker peaks were 1,002 and 1,030 MiB. The [reader experiment](../plan_decode/README.md) followed these trials.

The clock starts at the earlier of the modeled cut and first pull. The cut is 09:40 UTC and the shift starts at 10:00 UTC on October 26. The workers use elapsed time against that cut. Real database timestamps during the December experiment explain the retained `ACQUISITION_CLOCK_MISMATCH` warning. Creating an empty SQL Server, verifying installation and seeding synthetic source tables precede the cut. Source queries, inventory checks, scheduling, validation, staging, signing, projection and authenticated Chromium views are timed. The audit below independently reads SQL outcomes after the timed cycle.

## What went into the schedule

* Four positions, four working days each. CS722 is position 2. Synthetic rework is concentrated there and later. Released jobs enter up to 30 days ahead of station loading, with a 90-day horizon. Of 41,600 possible lifetime jobs, 21,504 baseline jobs and 1,672 written repairs were visible at this cut. 7,048 were at loaded stations. The other 16,128 could only start after their station loaded.
* 50,542 phases, 90,009 dependencies on the same aircraft and 3,292 eTRAC shortage records with estimated dates. The fixture uses 936 rostered workers and permits 90 virtual people. It used no virtual crew. A production roster and availability feed were outside this trial.
* Source admission used restricted SQL Server 2022 accounts and the fixture source writer. The source staged smaller input batches via the binary transport experiment. The two purposes use a common cut. The stager independently retrieves the entire input twice and only reuses its checked object after byte equality. The scheduler and staging worker each have a private process. The optional synthetic trial sets Python’s first garbage collection threshold to 70,000. The application default is unchanged.
* Both plans use feasible placement and economic redispatch across the fleet. Rust accelerates placement searches and encoding. The optional improvement move limit is zero and the external solver is disabled. There is no proof of optimality. This cut had no prior commitments to defend. It cannot substantiate recovery with commitments from an earlier shift.

## Checks after publication

| Measure | Executable | Forecast |
| --- | ---: | ---: |
| Placed jobs | 14,452 | 23,176 |
| Assignments | 18,619 | 30,478 |
| Named crew entries | 24,527 | 39,606 |
| Distinct synthetic people assigned | 870 | 899 |
| Delivery dates with a priced finish | 10 | 50 |
| Unknown finishes | 40 | 0 |
| Late lines among priced finishes | 0 | 29 |

Each plan passes independent checks as a candidate, a serialized payload, a detached artifact and a staged readback. The [file comparison](reference.py) runs the same scheduling logic independently of SQL. The audit checks its decision digests, work counts, validation coverage and prices against the SQL cycle. A separate read-only query checks published crew counts, source terms, coverage and each line’s finish. Archived aggregates cannot reconstruct actual crew identities or recheck a signature with its signing key.

For the forecast, 158,805 late minutes give **$7,585,456.91** in conditional exposure. Each line uses its customer, operator and minor model. Ten missing pair rates use the documented minor-model estimate. All planning terms are assumptions. Pricing uses the exact daily rate divided by 1,440 for each minute beyond two full local calendar days after the planned CS744 unload date. The combined amount is 36,410,193,187 / 48 cents before display rounding. The executable plan leaves 40 costs unknown. Its ten known outcomes cannot establish zero fleet exposure.

The lead board verified 42 actions with eight named workers, including 28 dispatchable and 14 blocked. The manager saw both plans for all 50 aircraft. Published executable history froze 4,139 earning units across 93 goals for later comparison. The counts cover the goal horizon. This experiment has no observed shop-floor results and awards no performance grade.

## Limits

The published workload is 11.3% of the [204,675 released jobs at full CS722 density](../storage_sql/CAPACITY.md). At that larger volume, acquisition alone took 1,140.253 s on an extended lease. A lower-density synthetic pass cannot establish full-density readiness. The hardware was shared with other tests. Worker memory peaks exclude the database and browser and cannot establish simultaneous total memory. Each timing is one observation.

## Reproduce

Use the locked Linux Python 3.12 environment in the application directory, protocol 3 native wheel, local Docker and Chromium. Use new output directories for the disposable database trials.

```sh
PYTHONHASHSEED=42 nice -n 10 python -B -m evidence.30.double_sql.reference > /tmp/focus-reference.json
bash evidence/30/double_sql/run.sh /tmp/focus-fresh
bash evidence/30/double_sql/recover.sh /tmp/focus-recovery
python -m evidence.30.double_sql.audit /tmp/focus-fresh/receipt.json --reference /tmp/focus-reference.json
python -m evidence.30.double_sql.audit /tmp/focus-recovery/receipt.json --reference /tmp/focus-reference.json
python -m pytest -q evidence/30/double_sql
```

The original fresh harness let its cycle remove private role directories at exit. A regression test showed that the directories needed cleanup when the individual worker stopped. The recovery harness includes this correction. The [audit](audit.py) pins the measured versions and checks the helper used to induce recovery. New runs create new scoped identities and times.
