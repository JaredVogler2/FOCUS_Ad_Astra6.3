# 12 · Decide whether FOCUS is 10× faster

Follow the [shared review rules](README.md#rules-shared-by-all-prompts). Review only unless implementation is requested separately.

Act as the independent reviewer of the integrated proposal. Reconstruct both elapsed times using prompt 01’s definitions and original evidence. Review [Stage 30](../../prompts/30_SIMULATION_SCALE_PERFORMANCE.md), [the scale report](../../focus-app/docs/execution/SCALE_REPORT.md) and the [comparison scorecard](../REVIEW.md). Do not change stage status or authorize release.

## Require a comparable test

1. Pin the baseline and candidate revisions and disclose all configuration differences. Use the same synthetic inputs, cut history, engine/search settings, permissions, verification requirements, SQL server settings, resource envelope, network and observer. Retest the integrated path because component savings overlap. Compare software and hardware changes separately.
2. Start with the [browser control](../../focus-app/evidence/30/board_time/README.md), [double-volume fresh and recovery controls](../../focus-app/evidence/30/double_sql/README.md#reproduce) and [capacity diagnostic](../../focus-app/evidence/30/storage_sql/CAPACITY.md#reproduce). These are distinct experiments. Verify commands against the tested revision. Run future SQL studies only on isolated disposable infrastructure with adequate capacity.
3. Require the full 204,675-job CS722 SQL-to-browser path before claiming full-density results for that fixture. Report the 214,697-job dated case and 375,000-job lifetime stress envelope separately. A different inventory, file-only solve or completed source diagnostic cannot fill in a missing end-to-end cell.
4. Compare fresh starts, consecutive changed shifts, warm workers, cold fallback and signer recovery separately. Include a missing part date, new repair, prior commitments, lost qualification, absent inspector, shared tool, source correction, interruption and competing authenticated readers. A same-key replay is a recovery control, never a new plan.
5. Predeclare paired samples and alternate run order. Aim for at least five complete pairs per main scenario for an initial median, with additional runs for tail estimates. Keep all attempts, including timeouts and failed displays, in the record. Report sample counts, ranges and worst cases. Report p95 only with adequate samples and a stated method. Never turn a single run into a percentile.

## Prove equivalence and report the verdict

Reconcile full input census and hashes within each run, then compare normalized scheduling decisions and per-aircraft economics across runs. Allow documented run identities and timing fields to differ. Require unchanged objectives, exact costs, commitments, uncertainty, crew duties, dispatch states and hold reasons. Independently verify all required proofs, no violations or required skips for accepted plans, refusal of invalid mutations, authorized displays, replay safety and unchanged historical heads where applicable.

For each scenario and each endpoint report **median baseline wall seconds divided by median candidate wall seconds** across matched pairs, plus absolute seconds saved. Show individual pairs. Record failed or missing endpoints as failures or unmeasured, never zero. When the baseline times out, report a lower bound if justified and leave the exact ratio unverified. Keep the normal lease and 900-second test distinct from any longer matched diagnostic.

| Workload and condition | Endpoint | Attempts / complete pairs | Baseline median s | Candidate median s | Ratio | Worst candidate s | Correctness | Deadline | Verdict |
| --- | --- | --- | --- | --- | --- | --- | --- | --- | --- |
| Full CS722, fresh | Lead | | | | | | | | |
| Full CS722, fresh | Manager | | | | | | | | |
| Full CS722, changed cut | Lead | | | | | | | | |
| Full CS722, changed cut | Manager | | | | | | | | |

Add recovery, reduced controls and other scenarios as separate rows. Call the full path 10× faster only with both endpoint ratios at least 10 on the declared workload, complete comparable evidence and passing equivalence checks. Report operational deadlines separately. Label synthetic results as synthetic. A company-wide claim requires authorized production-representative evidence including the external pull, waits, realistic load and delivery to users.

Finish with a ranked list of accepted findings, rejected experiments, remaining seconds to target, risks, the next bottleneck and a rollback plan. If the target is unverified, identify the smallest missing measurement that would resolve it.
