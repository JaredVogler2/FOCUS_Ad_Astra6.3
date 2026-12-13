# Three signed publications across 50 synthetic aircraft

The first shift's executable plan reached verified publication in **93.702 seconds**. The next cut included 12 completed jobs, one reported absence and a newly qualified backup. The repaired executable reached verified publication in **79.702 seconds**. Completing the same cut's conditional forecast and its 50 delivery commitments brought the total to **167.047 seconds**. The two shifts used different input data and different planning modes. Both retained all 800 jobs and returned zero plan validation violations and zero required skips.

| Result | Shift 1 executable | Shift 2 executable | Shift 2 forecast |
|---|---:|---:|---:|
| Scheduled / conditional / already complete | 800 / 0 / 0 | 788 / 0 / 12 | 0 / 788 / 12 |
| Assignment segments | 1,416 | 1,402 | 1,404 |
| Crew seats | 1,987 | 1,959 | 1,961 |
| Duty records | 3,303 | 3,255 | 3,256 |
| Named synthetic workers | 105 | 105 | 105 |
| Frozen team goals / earning units | 7 / 121 | 6 / 107 | 0 / 0 |
| Known / unknown finishes | 50 / 0 | 50 / 0 | 50 / 0 |
| Prior segments reviewed | 0 | 1,416 | 0 |

The second executable retained the accepted plan as its prior. Of 1,416 previous segments, 230 stayed unchanged, 14 were complete, 48 merged and 1,116 fell outside the three-day commitment horizon. Eight crew changes preserved their original start times. The relief worker `FX-A2-007` replaced `FX-A2-001` on eight aircraft after a new SKILL record. No personal attendance list was required. In each executable 104 workers served more than one aircraft, with no crew overlap. The first forecast used scheduled rosters and marked every open job conditional. The forecast created no executable goals.

Each plan had 40 exact prices, ten model estimates and no unpriced lines. The only late finish was synthetic line 1301, model 10. Its CS744 unload date was November 10, 2026. Two full local calendar days elapsed before the penalty began at midnight November 13 in New York. The projected finish was 520 minutes late at an estimated daily rate of 70,874,150/11 cents. Each plan's fleet total was 460,681,975/198 cents, or **$23,266.77** for display. These are alternative projections for one fleet. The trial covers models 9 and 10 and keeps unknown finishes separate from priced subtotals.

## Measured wall seconds

| Step | Shift 1 executable | Shift 2 executable | Shift 2 forecast |
|---|---:|---:|---:|
| Generate, acquire, admit and replay | 24.777 | 16.175 | Same cut |
| Worker scheduling, validation and persistence | 27.771 | 15.948 | 21.796 |
| Prepare publication | 17.798 | 16.613 | 18.462 |
| Stage and read back | 13.184 | 13.824 | 19.429 |
| Sign, accept, finalize and record applicable delivery observations | 6.757 | 10.942 | 19.747 |
| Verify stored results independently | 3.388 | 6.177 | 7.907 |
| Elapsed from start of cut, including earlier steps | **93.702** | **79.702** | **167.047** |
| Process peak through verification, MiB | 220.8 | 226.1 | 250.6 |

The scheduling measurement includes worker-side input reconstruction and storage. The first executable's worker reported 7.100 seconds in loading, 5.277 seconds in storage and verification, and 0.646 seconds in FINAL validation. Signing and acceptance called the full publication document reader 11 times per executable and 16 times for the forecast, including its delivery observations. The counts exclude reads internal to transactions and checks of the revision pointer.

Dispatch ran separately at each simulated shift start. The first and last planned segments for PROD-B on shift 1, then PROD-A on shift 2, all passed their 12 dispatch check groups. The two batches took 9.541 and 20.411 seconds, respectively. The checks cover four sampled actions at those instants. Conditions can change before each planned start.

## Method and limits

[The trial](trial.py) reuses the [Stage 18 workload](../../18/fleet/README.md) with 12 baseline and four aircraft-specific rework jobs per line. Each of four positions has four workdays. Station 700 is followed by synthetic station identifiers 9901–9903. CS744 is a separate delivery milestone. The trial includes dated part receipt evidence and release of a hold. It omits a tooling feed. The validator reports the tool overlap subcheck as vacuous.

Each shift starts a fresh Python process against the same temporary fixture journal. The clock starts before generating fixture sources and includes acquisition, admission, replay, scheduling, validation, persistence, staging, exact readback, signing, acceptance, finalization and the independent checks below. Configuration and interpreter startup precede the timer. One logical CPU, a 4,000,000 KiB address-space limit and other concurrent tests affected wall time. The recorded memory value is the process peak resident set in KiB. The scheduler used automatic full or repair mode with a 90-second search budget, zero improvement moves and the optional solver disabled.

The synthetic source cutoff is 20 minutes before shift start. The application clock is fixed ten minutes after the cutoff for publication and advances to the nominal shift start for dispatch. Elapsed times use the monotonic host clock. Publication does not prove that a live deadline was met. These measurements exclude dashboard display, SQL Server, production feeds and the Stage 20 pre-shift coordinator. The sample has 800 jobs across all 50 aircraft. The requested full workload is roughly 325,000–375,000 jobs.

### Integrity checks

- Each original candidate passes 15 required validation groups. Serialized FINAL, DETACHED and READBACK receipts each cover 16 groups, including artifact identity. A missing prior plan leaves the commitment check vacuous with a recorded reason. The second executable must account for every prior assignment.
- Workers read back identical stage bytes and verify both the accepted plan signature and the signed digest of six display tables. A changed display digest fails authentication. The fixture signer uses an ephemeral test key stored only in the temporary runtime.
- The trial reconstructs the frozen executable goals, compares each to the stored copy and checks the goal digest. A separate digest over the accepted executable, staged bytes, display model and goals stays unchanged through dispatch and the following shift.
- The executable checks recount each aircraft's jobs, prohibit cross-line dependencies and scan named crews for overlaps. The independent verifier also compares scheduling summaries, assignment counts by line, source facts and all executable price records to Stage 18. The forecast may include conditional work and never freezes executable goals.

## Reproduce

Use Python 3.12 or newer on Linux from `focus-app`. Choose an available CPU in place of 3 when needed.

```sh
.venv/bin/python evidence/19/fleet/verify.py
(ulimit -v 4000000 && taskset -c 3 .venv/bin/python -m evidence.19.fleet.trial) > /tmp/focus-shifts.jsonl
.venv/bin/python evidence/19/fleet/verify.py /tmp/focus-shifts.jsonl
```

[The saved output](shifts.jsonl) has one canonical JSON record per shift. The [verifier](verify.py) checks relationships and recomputes prices without importing the scheduling engine. New keys, run identifiers and measured timings can change between trials.
