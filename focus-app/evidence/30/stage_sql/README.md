# Verifying the same SQL input twice in one pre-shift run

**The lead saw assignments after 287.007 seconds and the manager saw both plans after 442.989 seconds.** This was one fresh synthetic SQL Server 2022 run on 50 aircraft with 11,588 released jobs. The forecast placed every released job. The executable plan placed 8,385 and held 3,203 pending parts or predecessors. This is 5.66% of the [204,675-job CS722 cut](../storage_sql/CAPACITY.md).

[Run receipt](receipt.json) · [Restricted driver](compare.py) · [Readback tests](test_stage_reuse_sql.py) · [Prior cold and recovery cycles](../repeat_sql/README.md)

## What changed

A dedicated staging worker now has an opt-in experiment for one disposable pipeline. It decodes the first independently retrieved snapshot, keeps that object in its own process and queries SQL again for the forecast. Reuse requires equal snapshot ID, complete decompressed bytes, header, source record, policy binding and manifest. Each read returned 229,344,942 bytes of snapshot data. A difference, a different service or a reordered request stops the pair. Signing stays separate. Each plan still goes through its own independent validation, staging, readback and acceptance.

| Time in seconds | Executable | Forecast |
| --- | ---: | ---: |
| Fetch and bind the stored input | 3.350 | 2.741 |
| Verify and decode, or verify equality on the second read | 31.249 | 0.534 |
| Entire staging and readback worker interval, including both rows above | 60.505 | 35.253 |
| Scheduling worker interval | 43.697 | 38.184 |
| Validation worker interval | 39.138 | 42.761 |

The first retrieval with verification took 34.599 s and the second took 3.275 s. The two plans have different assignment counts. This comparison measures two paths inside a single cycle. Host load and caches varied across runs. It does not isolate a causal improvement in total runtime. Staging retained more memory, peaking at 1,470 MiB sampled process RSS compared with 1,258 MiB in the earlier pair. SQL Server, the browser and other processes have separate memory costs. Keep the ordinary worker as the default.

## Evidence and limits

* The 09:40 UTC cut preceded the first query by 0.696 s. The clocks include retrieval, both planning passes and authorized Chromium views. The complete cycle took 443.252 s. Server creation, setup and the independent comparison queries after display are outside that time. The server lease clock differed from the simulated date. The receipt retains `ACQUISITION_CLOCK_MISMATCH`. Neither display missed the 900 s target. Both first passes exceeded the internal 15 s share of the 30 s search allowance.
* A restricted source admitted 25,347 phases, 43,229 dependencies and 1,646 dated shortages. Eight independent validation receipts across both plans show zero violations and zero required skips. This cut had no inherited commitments. The lead saw 44 checked actions for eight people, 22 ready and 22 blocked. The manager saw all 50 aircraft. The signed executable history retained 93 goals and 3,185 earning units.
* The independent SQL readback matched the two prior schedules, with 824 named people and zero virtual seats in the forecast. The 28 late conditional deliveries totaled 142,112 late minutes and $6,774,996.32 under the synthetic rates. Pricing uses the first midnight after two full local days following the CS744 unload date. Forty executable finishes remain unknown.
* This single trial used the working tree based on `8ffdeda` and records its application source digest. The [additional driver and worker hashes](measured.sha256) were collected after the trial from the unchanged harness files. It did not exercise recovery with this worker, full-volume memory, a live feed or another shift. The earlier recovery test used separate staging workers. No operational policy changed.

## Reproduce

Use Linux, Docker, Chromium, the locked Python 3.12 verification dependencies and the [protocol 3 extension](../../../docs/execution/NATIVE_DECISION.md#reproduction). Choose an unused output directory and leave local port 16393 free. The runner provisions and disposes of its own server. The tests below check the archived run and rejection cases without a server.

```sh
bash evidence/30/stage_sql/run.sh /tmp/focus-paired-staging
python -m pytest -q evidence/30/stage_sql tests/bench/test_benchmark_stager.py
```
