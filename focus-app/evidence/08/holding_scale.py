"""Run from focus-app with python -m evidence.08.holding_scale > evidence/08/HOLDING_SCALE.md."""

import json
import os
import platform
import resource
import subprocess
import sys
from collections import Counter
from datetime import UTC, datetime, timedelta
from hashlib import sha256
from pathlib import Path
from time import perf_counter

from focus.contracts.runs import RequirementBundle
from focus.data.datasets import CaptureResult
from focus.data.holdings import build_holdings, build_revocations
from focus.data.source_values import RowHasher
from focus.eligibility import Eligibility, HoldingIndex
from focus.ids import PersonKey, digest_id
from focus.policy import load_policy
from focus.timebase import to_minute

ROOT = Path(__file__).resolve().parents[2]
CUT = datetime(2026, 10, 26, 10, tzinfo=UTC)
PEOPLE = 990
CHECKS = 50 * 7501
CODES = tuple(f"CERT-{n:02d}" for n in range(10))


def source():
    people = {}
    rows, events = [], []
    for i in range(PEOPLE):
        key = PersonKey(f"S{i:08d}", "fixture-demo")
        people[key.namespace, key.native_id] = key.id
        for j, code in enumerate(CODES):
            rows.append(
                {
                    "BEMS_ID": key.native_id,
                    "CERT_CODE": code,
                    "STATUS": (
                        "SUSPENDED" if j == 7 and i % 2 else "PENDING" if j == 8 and i % 3 else "ACTIVE"
                    ),
                    "LAST_CERT_DATE": "2026-11-02" if j == 0 else "20260101",
                    "CERT_EXP_DATE": {1: "", 4: "2026/12/12", 9: "99991231"}.get(j, "2028/12/31"),
                    "SNAPSHOT_TS": "2026-10-26T06:00:00.000",
                }
            )
        for n, (j, day, kind) in enumerate(
            ((2, 20, "REVOKED"), (3, 40, "REVOKED"), (3, 60, "REINSTATED"))
        ):
            events.append(
                {
                    "BEMS_ID": key.native_id,
                    "CERT_CODE": CODES[j],
                    "EVENT": kind,
                    "EFFECTIVE_AT_UTC": CUT + timedelta(days=day),
                    "OBSERVED_AT_UTC": CUT,
                    "EVIDENCE_REF": f"{i}-{n}",
                    "HOLDING_EVENT_KEY": f"E{i}-{n}",
                    "SOURCE_REVISION": "1",
                    "IS_VOIDED": False,
                }
            )
    hashed = RowHasher(tuple(rows[0]))
    for row in rows:
        hashed.add(row)
    capture = CaptureResult(
        "mechanic_certs",
        "ROWS",
        tuple(rows),
        content_sha=hashed.hexdigest(),
        receipt={"source_timezone": "America/New_York"},
    )
    return people, capture, events


def trial():
    before = perf_counter()
    people, capture, events = source()
    policy = load_policy(ROOT, "rebuild-v1")
    run = digest_id("RUN", ("holdings-scale", capture.content_sha))
    bundles = tuple(
        RequirementBundle(
            ((code,), (CODES[(j + 1) % 10], CODES[(j + 2) % 10])), "MECHANIC", 1, "required", ()
        )
        for j, code in enumerate(CODES)
    )
    ids = tuple(people.values())
    ready = perf_counter()
    windows = build_revocations(events, people, cutoff=CUT)
    holdings, notes = build_holdings(capture, people, windows, policy, run)
    authority = Eligibility(digest_id("SNP", run), policy.content_sha, HoldingIndex(holdings), {}, {})
    indexed = perf_counter()
    assert len(holdings) == 9900 and len(notes) == 990 and len(windows) == 1980
    assert sum(w.end is None for spans in windows.values() for w in spans) == 990
    outcomes = Counter()
    reasons = Counter()
    digest = sha256()
    base = to_minute(CUT)
    start = perf_counter()
    for n in range(CHECKS):
        round_no, person = divmod(n, PEOPLE)
        first = base + round_no * 335 + person % 300
        last = first + 30 + 15 * (n % 17)
        bundle = bundles[(round_no + person) % len(bundles)]
        decision = authority.check_bundle(ids[person], bundle, first, last)
        outcomes[decision.code] += 1
        reasons[decision.reason] += 1
        digest.update(f"{decision.code}|{decision.reason}\n".encode())
    elapsed = perf_counter() - start
    peak = resource.getrusage(resource.RUSAGE_SELF).ru_maxrss / 1024
    assert sum(outcomes.values()) == CHECKS and set(outcomes) == {
        "CERT_BUNDLE_HELD",
        "CERT_BUNDLE_NOT_HELD",
    }
    return {
        "source": ready - before,
        "setup": indexed - ready,
        "checks": elapsed,
        "peak": peak,
        "outcomes": dict(outcomes),
        "reasons": dict(reasons),
        "digest": digest.hexdigest(),
    }


def report():
    if sys.platform != "linux":
        raise RuntimeError("Use Linux for comparable peak resident memory")
    results = [
        json.loads(
            subprocess.check_output(
                [sys.executable, "-m", "evidence.08.holding_scale", "--trial"],
                cwd=ROOT,
                env={**os.environ, "PYTHONHASHSEED": str(seed)},
                timeout=120,
            )
        )
        for seed in (0, 1)
    ]
    a, b = results
    assert all(a[k] == b[k] for k in ("digest", "outcomes", "reasons"))
    print(f"""# Synthetic certificate checks

Two fresh sequential {platform.python_implementation()} {platform.python_version()} processes on Linux {platform.machine()} used hash seeds 0 and 1. Each built 9,900 holdings for 990 people and evaluated {CHECKS:,} distinct person and interval combinations. The check count equals 50 lines × 7,501 tasks. One candidate was tested per call.

| Run | Generate inputs (s) | Build index and holdings (s) | Holdings/s | Check bundles (s) | Checks/s | Peak RSS (MiB) |
| --- | --- | --- | --- | --- | --- | --- |""")
    for i, r in enumerate(results, 1):
        print(
            f"| {i} | {r['source']:.3f} | {r['setup']:.3f} | {9900 / r['setup']:,.0f} | {r['checks']:.3f} | {CHECKS / r['checks']:,.0f} | {r['peak']:.1f} |"
        )
    print("""
## Outcomes in each run

| Decision | Calls |
| --- | --- |""")
    for code, count in sorted(a["outcomes"].items()):
        print(f"| `{code}` | {count:,} |")
    print(f"""
Both runs produced {len(a["reasons"])} distinct explanations and the same SHA-256 of ordered decision codes and explanations, `{a["digest"]}`.

## Scope

Generation includes the policy, inputs, captured row hash and ten bundles. Setup includes 2,970 events yielding 990 open and 990 closed revocations, site-local certificate dates, evidence references and construction of a fresh `Eligibility` with a `HoldingIndex`. Each person has ten codes. Cases include a future start, inclusive expiry, perpetual validity, suspended and unknown statuses, and one missing expiry per person.

Every bundle requires a specific code plus either of two other codes. The same person's start advances by 335 minutes on each pass. Durations range from 30 to 270 minutes. Timing includes generating intervals, calling `check_bundle`, tallying outcomes and hashing results. Peak RSS includes the interpreter, imports, live inputs, index and decision cache.

This isolates individual certificate decisions. It excludes the full job census, crew search, scheduling, SQL transfer, validation and publication. The real candidate count per task remains unmeasured.

## Reproduce from focus-app

```sh
python -m evidence.08.holding_scale > evidence/08/HOLDING_SCALE.md
```""")


if __name__ == "__main__":
    if sys.argv[1:] == ["--trial"]:
        print(json.dumps(trial()))
    else:
        report()
