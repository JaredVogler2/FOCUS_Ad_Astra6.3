# Pull to signed-in display

**Normal pre-shift timing** runs from the earlier of first pull or cutoff through the first verified lead board. The target is 900 seconds. [Initial construction, exceptional recovery and the delivery forecast](../shift_refresh/README.md) are timed separately. The 20-minute operating window remains a separate check. The full-size normal cycle is unverified.

Synthetic Stage 30 • Brief 01 • December 20, 2026 • Partial

[Offline importer](timeline.py) and [rejection tests](test_timeline.py) read either the isolated single-cycle controls or a complete three-sample pipeline receipt. The original worker and signed artifacts stay untouched. Reproduce from `focus-app` with locked Python 3.12 dependencies.

```sh
python -m pytest -q evidence/30/pull_to_display evidence/30/board_time evidence/30/double_sql
python -m evidence.30.pull_to_display.timeline evidence/30/double_sql/receipt.json --pair archived-fresh
python -m evidence.30.pull_to_display.timeline evidence/30/double_sql/recovery.json --pair archived-recovery
python -m evidence.30.pull_to_display.timeline evidence/30/pull_to_display/board-a50a079.json --pair board-01
python -m evidence.30.pull_to_display.timeline evidence/30/board_next/control/native.json --pair archived-pipeline
```

The timeline starts at the earlier pull or cutoff. Each worker's cumulative time minus its outer duration gives its start in the synthetic monotonic clock. Worker spans are clipped separately to each verified display and swept once per endpoint. Worker sums can overlap and exclude gaps. Both millisecond readings truncate independently, so 1 ms overlaps can occur even with serial calls. Nested acquisition and scheduler measurements describe work within these spans. CPU time unavailable in these receipts stays null. Browser teardown and same-key replay remain in the original worker spans, outside the displayed interval when they occur later. The importer records its own elapsed nanoseconds after the cycle and cannot change the cycle.

| Receipt | Jobs | Lead seconds | Manager seconds | Uncovered lead / manager seconds |
| --- | ---: | ---: | ---: | ---: |
| [Archived fresh](../double_sql/receipt.json) | 23,176 | 379.640758 | 630.346744 | 0.243 / 0.268 |
| [Archived interrupted signer](../double_sql/recovery.json) | 23,176 | 419.597219 | 689.376757 | 0.246 / 0.270 |
| [Clean a50a079](board-a50a079.json) | 11,588 | 229.424616 | 366.665733 | 0.087 / 0.100 |

Each row links the full hardware, workload, strategies, hashes, eight proof records and worker measurements. All three used the native sweep with zero extra neighborhood moves. These are diagnostic profiles only. The first row reproduces the 379.641 / 630.347 s illustration. The largest worker intervals in that row were acquisition (136.223 s), forecast validation (73.179 s) and executable scheduling (71.438 s). Investigate projection writes, repeated input reconstruction and forecast first pass before interpreting any of those seconds as removable. The 135,000-job [file study](../released_fleet/README.md) separately reports 161.175 s snapshot storage, 132.506 s rebuilding and 404.231 s forecast first pass across its diagnostics. Neither the timeout nor the zero-move diagnostic establishes a policy baseline.

## New clean control

On clean `a50a079`, run `PYTHONHASHSEED=42 bash evidence/30/board_time/run.sh "$(mktemp -d)/board"` with the native wheel and Docker. SQL Server 2022 Developer used a disposable 4,096 MiB instance on a shared 4 vCPU, 16 GiB Linux machine, Python 3.12.14. The lead saw 44 checked actions (22 dispatchable and 22 blocked). Management saw 50 lines, with 11,588 conditional forecast placements. Both purposes had complete inventory, zero violations and zero required skips. Finalization took 3.42 minutes from cut. Chromium navigation to rows took 1.2339 s and 1.6919 s respectively. The validator checked the full rendered rows separately. The claims apply to this cut and search profile only.

The database lease clock differs from the synthetic cut clock. Keep `ACQUISITION_CLOCK_MISMATCH` visible. Wall times here cannot certify an external producer, approval latency or a live SLA. An unrecognized harness, missing pull or unmatched proof cannot enter a comparison. The importer retains the original file digest and does not rewrite failed observations. Input profile hashes bind generator seed, cut, counts, gaps and dataset inventory. They do not prove row content equivalence. Snapshot hashes include run-specific identities. Exact input comparisons, prior commitments, resource limits, repeated matched arms, concurrent clients and the two 10× tests remain open. The incumbent stays active.

For the primary SQL trial use `--observe-board` with the pipeline only. Inside the [isolated harness](../board_next/README.md#reproduce) replace the last command with `python tools/benchmark.py --suite pipeline --workload released-135000 --sizes 50 --observe-board --engine native --runtime-limit 900 --out "$out"`. This keeps the configured search. A safety timeout is evidence of incomplete work. A longer matched trial must use a separate directory. Omit the flag to revert to the original manager-only measurement.

## 23,176-job rerun

[Clean a50a079 receipt](fresh-a50a079.json) matches the archived fresh decision hashes and the independently regenerated reference. The source worker spent 50.777 seconds storing the snapshot and 13.943 verifying it. The lead took **337.872531 seconds** from cutoff and the manager **596.961664 seconds**, including all intervening waits. The first pull was 0.684528 seconds after cutoff. All eight proofs passed. The executable placed 14,452 jobs and left 40 unknown finishes. The separate conditional forecast placed 23,176. There were 93 frozen goals and 4,139 units. The isolated SQL clock mismatch persists.

These are observed endpoint times on a shared machine with other synthetic trials active. Zero extra moves, the seeded SQL source and the smaller inventory exclude this run from default-policy and 10× qualification. Reproduce on fresh Docker using the board prerequisites above.

```sh
out=$(mktemp -d)
export PYTHONHASHSEED=42
python -B -m evidence.30.double_sql.reference > "$out/reference.json"
bash evidence/30/double_sql/run.sh "$out/fresh"
python -m evidence.30.double_sql.audit "$out/fresh/receipt.json" --reference "$out/reference.json"
python -m evidence.30.pull_to_display.timeline "$out/fresh/receipt.json" --pair fresh-01
```

[Interrupted signer on the same clean revision](recovery-a50a079.json) also matched both decision hashes and the independent reference with eight proofs. Lead **374.214294 seconds** and manager **645.077187 seconds** include the failed attempt. First pull was 0.464419 seconds after cutoff. An additional 13.571-second same-key replay followed the usable screens. The database lease-clock warning remains. Both synthetic windows passed on this restricted case. This one pair supplies no noise estimate or default-policy result.

```sh
bash evidence/30/double_sql/recover.sh "$out/recovery"
python -m evidence.30.double_sql.audit "$out/recovery/receipt.json" --reference "$out/reference.json"
python -m evidence.30.pull_to_display.timeline "$out/recovery/receipt.json" --pair recovery-01
```
