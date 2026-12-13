# A146 whole-plan sweep comparison

[Six pairs](plans.jsonl) exercised the optional Rust interval sweep inside the Python scheduler on a clean synthetic build at `d77b36b`. The test fixed the search clock at zero and used identical seeds and policies. Each pair compared complete canonical bytes of the plan, retained candidates, accepted moves, associated path proofs and the FINAL receipt. All six pairs matched. Every plan passed FINAL with zero violations and zero required skips. Python performed all final crew selection, actual bookings, eligibility checks and independent validation. The research overrides do not establish a search budget.

| Synthetic case | Purpose | Moves | Assignments | Rust sweeps | Python elapsed | Trial elapsed |
|---|---|---:|---:|---:|---:|---:|
| Manufacturing demo | Executable | 20 | 23 | 440 | 831 ms | 453 ms |
| Manufacturing demo | Forecast | 20 | 30 | 594 | 576 ms | 522 ms |
| 12-aircraft template | Executable | 0 | 190 | 312 | 320 ms | 343 ms |
| 12-aircraft template | Forecast | 0 | 218 | 352 | 385 ms | 420 ms |
| 7,500-job aircraft | Executable | 0 | 1,345 | 2,469 | 5,956 ms | 6,456 ms |
| 7,500-job aircraft | Forecast | 0 | 7,232 | 13,638 | 25,523 ms | 46,938 ms |

Each time is a single wall measurement, Python first, on a shared host. The 17,805 Rust calls exclude cached empty results and early checks. No unsupported inputs went to fallback. Neither demo accepted a move. These tests measure parity for this sweep, including the order of proposed decisions in the test scenarios. An accepted move sequence with actual changes still needs separate coverage.

## Timing investigation

A [separate instrumented comparison](decoder.json) alternated order for three pairs per purpose on the same dense aircraft. It timed the first neutral decode only. Each pair matched the complete hash of placements, deferrals, completions, milestones, waits, commitments, duties and bookings. The generator measurements include the Python adapter and all necessary lookups. Time suspended during a booking is excluded. Medians are process CPU.

| 7,500-job aircraft | Python | Trial |
|---|---:|---:|
| Executable generator | 115 ms | 125 ms |
| Executable decode | 751 ms | 806 ms |
| Forecast generator | 967 ms | 553 ms |
| Forecast decode | 4,215 ms | 2,886 ms |

Only 1,235 sweeps ran on the executable pass and 6,890 on the forecast pass. Both implementations have large run-to-run variation. The observed generator costs are small relative to the 21.415 second difference on the single whole forecast pair. That difference cannot be attributed to the sweep on these data. Keep Python as the default and collect paired full-stage CPU and collection timings before any promotion.

## Reproduce

Run in a disposable environment with the [test wheel](SWEEP.md) installed. Both scripts ran from a clean worktree with the scripts outside it. The native CI gate requires all exports and a compatible protocol. Missing or older wheels cannot report a successful native comparison. The GitLab job requires an isolated prebuilt test environment. GitHub builds the wheel in a separate synthetic job with read-only repository access.

```bash
bash tools/verify_native.sh
PYTHONPATH=. python -B evidence/30/native/paired_speeds.py
```

The scripts log host data, source and policy identities, and the SHA-256 of the loaded binary. The normal candidate schema remains unchanged. This experiment provides no production deployment, SQL publication or 50-aircraft assurance.
