# 12 · Prove the integrated result from pull through presentation

[Implementation rules](README.md) · [Original review](../12-acceptance.md)

Build a reproducible comparison report in the fixture harness from 01. Pair each optimized run with the unchanged scheduling core using the same harness version. Start with all options off, enable the individually qualified changes, then remove each one in turn to measure its contribution to the combined result. Include failed variants. The report has no deployment or signing authority.

## Run the controls

Use fresh, isolated SQL Server 2022 test environments with Python 3.12, locked dependencies, matching native extension, Docker, Chromium and independent role accounts. Check [replica prerequisites](../../../focus-app/docs/execution/SYNTHETIC_DEVELOPMENT.md) and [disk requirements](../../../focus-app/evidence/30/storage_sql/CAPACITY.md#reproduce). Run from `focus-app/` with stop-on-error enabled. The first command checks archives. The remaining commands create new synthetic studies and require a disposable machine with no shared production targets. Use separate fresh output paths for each revision and attempt.

```sh
python -m pytest -q evidence/30/board_time evidence/30/double_sql evidence/30/board_next evidence/30/recovery_next
set -euo pipefail
out=$(mktemp -d)
export PYTHONHASHSEED=42
bash evidence/30/board_time/run.sh "$out/board"
python -B -m evidence.30.double_sql.reference > "$out/reference.json"
bash evidence/30/double_sql/run.sh "$out/fresh"
bash evidence/30/double_sql/recover.sh "$out/recovery"
python -m evidence.30.double_sql.audit "$out/fresh/receipt.json" --reference "$out/reference.json"
python -m evidence.30.double_sql.audit "$out/recovery/receipt.json" --reference "$out/reference.json"
```

Keep historical provenance checks intact. If a study pins an older helper revision, create a versioned adapter and verify the pinned control before comparing new artifacts. Verify which experiment switches actually ran. Require a measured nonzero use count for each applicable change. Treat a silent fallback as a control.

For the full CS722 cycle follow [the isolated setup](../../../focus-app/evidence/30/board_next/README.md#reproduce). Use the following invocation inside the disposable environment after schema verification.

```sh
python -m evidence.30.board_next.run --cs722 full --binary-source --engine native --out "$out/full"
```

This runner uses a 900-second limit, zero improvement moves and the optional solver off. Preserve that profile for reproduction. Add a separate paired profile with the configured search, fresh commitments, realistic crew and tool contention, missing dates and consecutive shifts. Carry forward each arm's own accepted history. Keep the fleet equal at each comparison. A warm same-cut replay cannot measure replanning. If a deadline expires, retain the failure and last committed state. Run longer diagnostics only on separate, identically configured comparison arms.

## Compute a defensible result

```text
group by workload, search profile, endpoint, cache condition and failure scenario
for each predeclared baseline/candidate pair:
    verify input lineage, resource limits, completeness and evidence
    compare normalized decisions, commitments, holds, proofs and visible rows
    record both elapsed times or classify the failed attempt
if either arm has unresolved evidence or a mismatch:
    report the reason and withhold a passing verdict
else:
    ratio = median(baseline_us) / median(candidate_us)
    seconds_saved = (median(baseline_us) - median(candidate_us)) / 1_000_000
```

Alternate run order. Use at least five matched pairs per main scenario for an initial median. Report all attempted and completed counts, individual times, ranges, worst case, peak combined memory, SQL log and disk, and any regressions. Withhold p95 when samples are sparse. Sorting k timings costs O(k log k). Stream large artifacts one pair at a time.

Publish an engineering report with separate lead and manager tables, the [original verdict template](../12-acceptance.md), resource costs between shifts, last-panel render time, and the next limiting interval. Require both ratios to reach 10× on full comparable evidence before claiming the end-to-end goal. Report the 900-second lead target and actual shift deadline separately. Label missing upstream, approval or live display evidence as unverified. Disable any failed change, rerun the all-off control, and show the last accepted plan and history remain intact.
