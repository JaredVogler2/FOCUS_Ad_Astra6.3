# A pre-shift SQL cycle with 11,588 released jobs

**The lead saw a verified assignment board at 4 min 33 s. The manager saw both plans at 7 min 26 s.** This was a single fresh synthetic run on 50 aircraft with four times the released work in the [earlier SQL dashboard trial](../board_next/README.md). It contained 5.66% of the jobs in the [full CS722 SQL input](../storage_sql/CAPACITY.md). The larger 204,675-job target is still open.

[Timed receipt](receipt.json) · [Driver](compare.py) · [Verification](test_denser.py) · [File comparison](../collection_next/README.md#twice-as-many-jobs-per-aircraft) · [Independent recovery study](../seal_sql/README.md)

## Results from one clock

The synthetic data cut was 09:40 UTC, 20 minutes before the target shift. First pull began 0.749 s later. All elapsed times below start at the earlier cut. A separate SQL Server clock governs leases. Its calendar date differed from the synthetic cut, which is recorded as ACQUISITION_CLOCK_MISMATCH. No SQL timestamp was subtracted from a fixture timestamp to measure elapsed time. The dashboard workers observed authorized views using the common monotonic clock.

| Boundary | From cut, seconds |
| --- | ---: |
| Source queries, admission, snapshot write and verification complete | 92.499 |
| Executable schedule and validation workers complete | 167.352 |
| Executable plan staged and read back | 226.422 |
| Executable plan finalized | 245.020 |
| Lead sees 44 checked actions, 8 named people | **273.147** |
| Full delivery forecast and validation workers complete | 348.273 |
| Forecast staged and read back | 408.432 |
| Forecast finalized | 430.760 |
| Both read models, retention and audit complete | 439.378 |
| Manager sees the plan pair and 50 aircraft | **446.470** |

The timed trial started after Docker provisioning, SQL installation, restoration and 5.192 s of fixture, rate and role setup. The SQL instance was new. Its operating system and SQL caches were not explicitly flushed. An application worker reused the immutable input for dispatch checks and the second schedule. Source, staging, signing, reading and retention used their own restricted roles. Peak observed worker RSS was 1,345 MiB for source, 891 for scheduling, 1,258 for staging and 65 for web. These are separate worker peaks and exclude SQL Server and browser subprocesses.

## Work and constraints

The source included 10,752 baseline jobs and 836 released repairs across 50 lines. Of the 11,588 jobs, 8,064 awaited station load and 3,524 had reached it. The lifetime fixture holds 20,800 potential jobs. Release lead time was 30 days. Four positions use four working days each. The synthetic repair distribution favors CS722 at position 2 and the final position. Every one of 1,646 material shortage records had an eTRAC estimate. The input had 918 rostered people, 90 virtual support records, 1,998 qualification records, 25,347 phases and 43,229 same-aircraft dependencies.

| Outcome | Executable | Conditional forecast |
| --- | ---: | ---: |
| Jobs placed | 8,385 | 11,588 |
| Jobs held | 3,203 | 0 |
| Assignments | 10,763 | 14,770 |
| Duties | 18,818 | 26,809 |
| Aircraft with unknown finish | 40 | 0 |
| Independent violations / required skips | 0 / 0 | 0 / 0 |

The executable plan kept 1,702 jobs waiting for parts and 1,501 awaiting a predecessor. The observed team had 22 dispatchable actions and 22 held. Each hold can have several causes. The forecast retained 50 conditional finishes and full price coverage. The signer preserved 93 executable goals and 3,185 earning units. The worker checked exact frozen membership on readback. The archive contains digests and counts, without credentials or a login to a persistent server.

Each purpose passed candidate, serialized, detached and staged readback checks. All eight inventories covered every job and dependency. The decision digests, assignment and duty counts and candidate check counts matched the earlier file run. No incoming commitments occurred here. Both plans used the native start search, with 22,271 executable and 30,800 forecast Rust calls. The optional solver and improvement moves were disabled. Both first passes exceeded the internal 15 s share of the 30 s search allowance, taking 15.786 and 21.679 s. Neither exceeded the shift window. These are feasible schedules without a global optimum certificate.

The source used a fixture-only [transaction](../seal_sql/README.md) to overlap readiness writes with preparation. The cycle did not introduce a failure or repeat a request. Its timings cannot establish standalone savings from this change, recovery at this volume or completion under a full-density load. The largest measured worker intervals included source acquisition, staging and independent checks. The two scheduling steps alone consumed 71.875 s of recorded step time.

## Reproduce

Use the locked Python 3.12 environment, synthetic protocol 3 wheel, Docker and Chromium. From the application directory choose an unused destination for the runner. It creates and discards a local SQL Server 2022. The archived tests also reject a mismatched source cut, missing forecast coverage, a tampered clock and a changed validation count.

```sh
bash evidence/30/denser_sql/run.sh /tmp/cs722-fourfold
python -m pytest -q evidence/30/denser_sql
```
