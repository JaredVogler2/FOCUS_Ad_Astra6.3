"""Run from focus-app with python -m evidence.07.pool_scale > evidence/07/POOL_SCALE.md."""

import argparse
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
from statistics import median
from time import perf_counter_ns

from focus.codec import canonical_bytes
from focus.data.datasets import CaptureResult
from focus.data.pools import build_pools
from focus.data.scope import ScopeConfig, build_census, reconcile
from focus.data.workforce import (
    AttendanceMark,
    EffectiveAssignment,
    LeaveMark,
    OtAuthorization,
    Person,
    RosterSpan,
    WorkforceFacts,
)
from focus.ids import PersonKey, digest_id
from focus.policy import load_policy
from tests.support.shifts import Requirements, fixture_shift

ROOT = Path(__file__).resolve().parents[2]
CUT = datetime(2026, 10, 26, 10, tzinfo=UTC)
DAY = CUT.date()
PER_LINE = 7_501
COMPLETE = 3_000
TEAMS = ("PROD-A", "PROD-B", "QA")
SUPPORT = ("MHE", "PSC", "TST")
SHIFTS = (1, 2, 3)
GROUPS = len(TEAMS) * len(SHIFTS)
# Line count, roster size per team and shift, calendar days.
CASES = ((1, 110, 90), (10, 110, 90), (25, 110, 90), (50, 110, 90), (50, 10, 90), (50, 110, 7))
SEEDS = (0, 1)


def _source(lines):
    for line in range(lines):
        for index in range(PER_LINE):
            open_job = index >= COMPLETE
            group = (index - COMPLETE) % 30
            team = SUPPORT[group - 1] if open_job and group in (1, 2, 3) else TEAMS[index % 3]
            yield {
                "LINE_NUMBER": line,
                "SHOP_ORDER_IDENTIFIER": f"JOB-{index}",
                "SHOP_ORDER_STATUS": "AVAILABLE" if open_job else "COMPLETE",
                "TEAM": team,
            }


def _workforce(group_size, end):
    people, native, marks = {}, {}, {}
    assignments, roster, leave, auth = [], [], [], []
    start = CUT - timedelta(days=1)
    for team in TEAMS:
        for n in SHIFTS:
            auth.append(OtAuthorization(team, n, DAY, end, 30, None, None))
            for i in range(group_size):
                key = PersonKey(f"S{len(people):08d}", "fixture-demo")
                person = key.id
                people[person] = Person(
                    person,
                    key,
                    key.native_id,
                    key.namespace,
                    "FIXTURE_DEMO",
                    False,
                    "ANY",
                    frozenset(
                        {"ATTENDANCE", "ROSTER", "ASSIGNMENT"} if i else {"ATTENDANCE", "ROSTER"}
                    ),
                )
                native[key.namespace, key.native_id] = person
                if i:
                    assignments.append(
                        EffectiveAssignment(
                            person,
                            1,
                            team,
                            "MECHANIC",
                            None,
                            start,
                            None,
                            "UTC",
                            start.replace(tzinfo=None),
                            None,
                            "DEMO",
                        )
                    )
                roster.append(RosterSpan(person, 1, team, n, "MECHANIC", "DEMO", DAY, None, "scale"))
                marks[DAY, n, person] = AttendanceMark(person, DAY, n, i != 1, None, "DEMO", CUT)
                if i == 2:
                    leave.append(LeaveMark(person, DAY, n, "scale"))
    assignments.sort(key=lambda a: a.person)
    return WorkforceFacts(
        people,
        native,
        tuple(assignments),
        tuple(roster),
        marks,
        frozenset({DAY}),
        frozenset((row.person, row.day, row.shift_number) for row in leave),
        (),
        tuple(auth),
        {},
        {},
        (),
        DAY,
        (),
        tuple(leave),
    )


def _peak_mib():
    return round(resource.getrusage(resource.RUSAGE_SELF).ru_maxrss / 1024, 1)


def _expected(lines, size, days):
    physical = GROUPS * (size * days - 2)
    return {
        "tasks": lines * PER_LINE,
        "pools": GROUPS * days * 2,
        "members": physical + GROUPS * days * 10,
        "executable": physical - GROUPS * days,
        "excluded": GROUPS * 2,
        "support_flags": lines * 450,
    }


def _verify(result, census, lines, size, days):
    book = result.book
    totals = {
        "tasks": len(census.by_id),
        "pools": len(book.pools()),
        "members": len(book.member_rows),
        "executable": sum(m.executable for m in book.member_rows),
        "excluded": sum(len(p.excluded) for p in book.pools()),
        "support_flags": len(result.executable_only),
    }
    if totals != _expected(lines, size, days):
        raise RuntimeError(f"Pool totals differ {totals}")
    if result.gaps or result.conflicts or result.notes or len(result.support.people) != 90:
        raise RuntimeError("Unexpected readiness or virtual identities")
    if result.support.union_codes != {"MHE": {"MHE-OP"}, "PSC": set(), "TST": {"TST-1"}}:
        raise RuntimeError("Required support code union mismatch")
    if any(
        reason != "SUPPORT_RESOURCE_UNAVAILABLE" or census.by_id[job].team not in SUPPORT
        for job, reason in result.executable_only
    ):
        raise RuntimeError("Unexpected support flags")
    expected_teams = Counter({team: len(SHIFTS) * days for team in (*TEAMS, *SUPPORT)})
    if Counter(p.team for p in book.pools()) != expected_teams:
        raise RuntimeError("Missing team or shift")
    for pool in book.pools():
        virtual = pool.team in SUPPORT
        n = 10 if virtual else size - (2 if pool.key.shift_date == DAY else 0)
        for purpose, count in (
            ("EXECUTABLE", 0 if virtual else n - 1),
            ("FORECAST", n),
            ("SCENARIO", n),
        ):
            if (
                len(book.members(pool.id, purpose)) != count
                or pool.cap_denominator_n[purpose] != count
                or pool.activation_cap[purpose] != count * 85 // 100
            ):
                raise RuntimeError("Incorrect purpose membership or cap")
        for person in pool.members:
            member = book.member(pool.id, person)
            if (
                book.person_pool(person, pool.shift_id) != pool.id
                or member.ot_cap != (0 if virtual else 30)
                or not member.forecast
                or (member.executable and virtual)
            ):
                raise RuntimeError("Incorrect availability")
    # Stream records after measuring RSS. No second copy of the entire book is necessary.
    digest = sha256()
    for rows in (book.pool_rows, book.member_rows, result.executable_only):
        for row in rows:
            digest.update(canonical_bytes(row))
            digest.update(b"\n")
    return totals, digest.hexdigest()


def _worker(case):
    lines, size, days = CASES[case]
    policy = load_policy(ROOT, "rebuild-v1")
    source = CaptureResult("master_task_list", "ROWS", tuple(_source(lines)))
    census = build_census(source, ScopeConfig("DEMO", "787"), policy)
    check = reconcile(census, ((job.key, job.disposition) for job in census.jobs.values()))
    if (
        not check.ok
        or len(census.lines) != lines
        or check.counts
        != {"VERIFIED_COMPLETE": lines * COMPLETE, "ADMITTED": lines * (PER_LINE - COMPLETE)}
    ):
        raise RuntimeError("Unexpected census")
    requirements = Requirements(
        {
            job: frozenset({"MHE-OP" if entry.team == "MHE" else "TST-1"})
            for job, entry in census.by_id.items()
            if entry.team in ("MHE", "TST")
        }
    )
    shifts = tuple(fixture_shift(DAY + timedelta(days=d), n) for d in range(days) for n in SHIFTS)
    end = shifts[-1].start_date
    facts = _workforce(size, end)
    run_id = digest_id("RUN", ("pool_scale", lines, size, days))
    before = _peak_mib()
    start = perf_counter_ns()
    result = build_pools(
        facts,
        shifts,
        end,
        requirements,
        census,
        policy,
        cutoff=CUT,
        run_id=run_id,
        site="DEMO",
    )
    elapsed_ms = (perf_counter_ns() - start) / 1_000_000
    peak = _peak_mib()
    totals, digest = _verify(result, census, lines, size, days)
    return {
        "elapsed_ms": elapsed_ms,
        "before_mib": before,
        "peak_mib": peak,
        "observed": totals,
        "sha256": digest,
    }


def _run():
    samples = [[] for _ in CASES]
    for seed in SEEDS:
        for case in range(len(CASES))[:: -1 if seed else 1]:
            child = subprocess.run(
                [sys.executable, "-m", "evidence.07.pool_scale", "--worker", str(case)],
                cwd=ROOT,
                env={**os.environ, "PYTHONHASHSEED": str(seed)},
                timeout=180,
                check=True,
                stdout=subprocess.PIPE,
                text=True,
            )
            sample = json.loads(child.stdout)
            if samples[case] and samples[case][0]["sha256"] != sample["sha256"]:
                raise RuntimeError("Pool evidence differs between hash seeds")
            samples[case].append(sample)
    return samples


def _report(samples):
    print(f"""# Synthetic workforce pool scaling

Measured with {platform.python_implementation()} {platform.python_version()} on Linux {platform.machine()}.
Each row uses two fresh processes, run sequentially in opposite orders with Python hash seeds 0 and 1.
Only `build_pools` is timed. Both runs include the complete in-memory census, roster and shift inputs.
This measures shared workforce capacity preparation. It provides no end-to-end scheduling or publication time.

| Lines | Tasks | Rostered people | Days | Run 1 ms | Run 2 ms | Median ms | Peak before MiB | Peak through build MiB |
| ---: | ---: | ---: | ---: | ---: | ---: | ---: | ---: | ---: |""")
    for (lines, size, days), pair in zip(CASES, samples, strict=True):
        times = [sample["elapsed_ms"] for sample in pair]
        before = max(s["before_mib"] for s in pair)
        peak = max(s["peak_mib"] for s in pair)
        print(
            f"| {lines} | {lines * PER_LINE:,} | {size * GROUPS} | {days} | {times[0]:,.1f} | {times[1]:,.1f} | {median(times):,.1f} | {before:,.1f} | {peak:,.1f} |"
        )
    print("""
Peak columns are the larger Linux process high-water marks from `getrusage` at each checkpoint.
They include the interpreter, imports, retained four-column source rows and census indexes.
The difference between peaks does not measure allocations attributable to pool construction.

## Expected / observed counts

Both processes must match the independent counts, per-purpose caps and virtual support rules.
The final column is the first 16 hex digits of SHA-256 over ordered canonical pool, member and support flag records.
The script checks the complete digest across seeds after timing and memory sampling.

| Lines | People | Days | Tasks | Pools | Member rows | Executable rows | Exclusions | Support flags | Digest prefix |
| ---: | ---: | ---: | ---: | ---: | ---: | ---: | ---: | ---: | --- |""")
    for (lines, size, days), pair in zip(CASES, samples, strict=True):
        first = pair[0]
        counts = " | ".join(
            f"{count:,} / {first['observed'][name]:,}"
            for name, count in _expected(lines, size, days).items()
        )
        print(f"| {lines} | {size * GROUPS} | {days} | {counts} | `{first['sha256'][:16]}` |")
    print(
        """
## What the benchmark checks

- Each synthetic line contributes 7,501 unique tasks, with 3,000 complete and 4,501 open. The largest case reconciles 150,000 complete and 225,050 admitted jobs. The same people serve all lines.
- Three shifts per local day each have three rostered teams and three virtual teams. One member per rostered group lacks an assignment and stays forecast only. On the first day one other person is absent and another is on leave in each group. Each rostered member has 30 authorized overtime minutes. Virtual members have zero.
- For group size G and D days, expect 18D pools, 9(GD − 2) physical and 90D virtual member rows. Subtract 9D roster-only rows from physical rows for executable membership. Each cap is the floor of 85% of the distinct membership for that purpose. Scenario counts equal forecast counts.
- Of each line's open tasks, 450 are split evenly across MHE, PSC and TST. They remain visible with an executable resource gap. The test checks the union of required codes for each of those teams.
- The four fleet sizes hold workforce and horizon constant. The last two cases independently shorten the roster and horizon at full census size. The fixture shift and requirements adapters supply geometry and codes. Data transfer, census preparation, real calendar and qualification processing, crew selection, optimization, validation, SQL writes and publication are outside the timer.

## Reproduce from focus-app

```bash
python -m evidence.07.pool_scale > evidence/07/POOL_SCALE.md
```
""",
        end="",
    )


def main():
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("--worker", type=int, choices=range(len(CASES)), help=argparse.SUPPRESS)
    args = parser.parse_args()
    if sys.platform != "linux":
        parser.error("Linux is required for comparable RSS measurements")
    if args.worker is not None:
        print(json.dumps(_worker(args.worker)))
    else:
        _report(_run())


if __name__ == "__main__":
    main()
