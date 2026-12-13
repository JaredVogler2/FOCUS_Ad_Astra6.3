"""Reproduce from focus-app with python -m evidence.09.duration_scale > evidence/09/SCALE.md."""

import json
import os
import platform
import resource
import subprocess
import sys
from datetime import UTC, datetime
from fractions import Fraction
from pathlib import Path
from time import perf_counter

from focus.codec import content_sha256, strict_loads
from focus.data.duration_gauge import Comparable, admit_episodes, compute_statistics, statistic_for
from focus.data.snapshot_builder import AdmissionError
from focus.policy import load_policy

ROOT = Path(__file__).resolve().parents[2]
CUT = datetime(2026, 10, 26, 9, 40, tzinfo=UTC)
WORKLOADS = ((90, 7501, Fraction("51.75")), (4500, 75010, Fraction(52)), (30000, 375050, Fraction(52)))
LEVELS = ("EXACT", "CLASS_TEAM", "CLASS")


def trial(case):
    count, checks, expected = WORKLOADS[case]
    policy = load_policy(ROOT, "rebuild-v1")
    fixture = ROOT / "fixtures/inputs/manufacturing_demo/duration_episodes.json"
    rows = strict_loads(fixture.read_bytes())["rows"]
    assert len(rows) == 90
    offers = [dict(rows[i % 90], EPISODE_KEY=f"synthetic-{i:05}") for i in range(count)]
    # Prebuild one lookup for each class at each supported level.
    probes = [
        tuple(Comparable(cls, team, "9", crew) for cls in ("NC", "PU", "CI"))
        for team, crew in (("PROD-B", 2), ("PROD-B", 3), ("OTHER", 2))
    ]
    before = perf_counter()
    admitted, excluded = admit_episodes(offers, policy, CUT)
    ready = perf_counter()
    stats = compute_statistics(admitted, excluded, policy, CUT, policy.policy_id)
    by_key = {s.key: s for s in stats}
    indexed = perf_counter()
    assert not excluded and len(admitted) == count and len(by_key) == 9
    assert all(s.usable and s.selected_statistic == "P75" and s.scheduled_ticks == 52 for s in stats)
    assert {s.selected_minutes for s in stats} == {expected}
    assert {s.group_level for s in stats} == set(LEVELS)
    assert sum(s.admitted_count for s in stats) == 3 * count

    measured = {}
    for branch, targets in zip(LEVELS, probes, strict=True):
        start = perf_counter()
        passed = 0
        for i in range(checks):
            lookup = targets[i % 3]
            found = statistic_for(lookup, by_key, policy)
            if (
                found.group_level == branch
                and found.cls == lookup.rework_class
                and found.scheduled_ticks == 52
            ):
                passed += 1
        elapsed = perf_counter() - start
        assert passed == checks
        measured[branch] = elapsed
    peak = resource.getrusage(resource.RUSAGE_SELF).ru_maxrss / 1024

    changed = policy.with_overrides({"duration.default_statistic": "P90"})
    try:
        statistic_for(probes[0][0], by_key, changed)
    except AdmissionError as exc:
        assert exc.code == "POLICY_MISMATCH"
    else:
        raise AssertionError("Reused a P75 index under the new P90 policy")

    return {
        "policy": policy.policy_id,
        "digest": content_sha256(stats),
        "admit": ready - before,
        "index": indexed - ready,
        "lookup": measured,
        "peak": peak,
    }


def report():
    if sys.platform != "linux":
        raise RuntimeError("Use Linux for comparable peak resident memory")
    print(f"""# Rework duration lookup at synthetic scale

Each run used a fresh {platform.python_implementation()} {platform.python_version()} process on Linux {platform.machine()}. The two runs for each workload used hash seeds 0 and 1. Each lookup path ran separately against the same nine indexed statistics, cycling among NC, PU and CI. All lookups returned the expected class, level and **52 scheduled minutes**.

| Episodes | Queries per path | Seed | Admit (s) | Statistics and index (s) | Exact (s) | Team fallback (s) | Class fallback (s) | Peak RSS (MiB) |
| ---: | ---: | ---: | ---: | ---: | ---: | ---: | ---: | ---: |""")
    digests = []
    for case, (episodes, checks, expected) in enumerate(WORKLOADS):
        results = []
        for seed in (0, 1):
            r = json.loads(
                subprocess.check_output(
                    [sys.executable, "-m", "evidence.09.duration_scale", "--trial", str(case)],
                    cwd=ROOT,
                    env={**os.environ, "PYTHONHASHSEED": str(seed)},
                    timeout=120,
                )
            )
            results.append(r)
            times = " | ".join(f"{r['lookup'][path]:.4f}" for path in LEVELS)
            print(
                f"| {episodes:,} | {checks:,} | {seed} | {r['admit']:.4f} | {r['index']:.4f} | "
                f"{times} | {r['peak']:.1f} |"
            )
        assert results[0]["digest"] == results[1]["digest"]
        assert results[0]["policy"] == results[1]["policy"]
        digests.append((episodes, expected, results[0]["digest"]))
    print("""
## Reproducibility

| Episodes | P75 in minutes | SHA-256 of all nine statistic records in both runs |
| ---: | ---: | --- |""")
    for count, expected, digest in digests:
        print(f"| {count:,} | {float(expected):.2f} | `{digest}` |")
    print(f"""
The policy was `{results[0]["policy"]}`. Each run also verified that a P90 policy could not reuse the P75 index.

## Scope

The synthetic feed repeats the 90 verified episodes in `manufacturing_demo` with unique episode keys up to the specified count. The cutoff is 26 October 2026 at 09:40 UTC. The 90-row test has 30 observations per class. The larger tests repeat elapsed values, which changes the interpolated P75. Groups above 5,000 observations retain their descriptive statistics and omit confidence bounds as specified.

Admission includes revision selection, visibility, exact decimal parsing and context checks. Statistics include grouping, percentiles, sample checks, evidence hashes and index construction. The exact query uses team PROD-B, model 9 and two mechanics. Changing crew to three exercises team fallback. Using a different team exercises class fallback. Each lookup time includes selecting the query and checking its result. Peak resident memory includes the interpreter, imports, generated inputs and the index.

The largest path makes 375,050 calls, equivalent in count to one check per task for 50 lines of 7,501 tasks. The three paths are separate trials. Timings exclude input generation, query execution, data transfer, flow resolution, schedule construction, validation, publication and display. They establish only the cost of duration calibration and lookup on these synthetic groups.

## Reproduce from focus-app

```sh
python -m evidence.09.duration_scale > evidence/09/SCALE.md
```""")


if __name__ == "__main__":
    if sys.argv[1:2] == ["--trial"]:
        print(json.dumps(trial(int(sys.argv[2]))))
    else:
        report()
