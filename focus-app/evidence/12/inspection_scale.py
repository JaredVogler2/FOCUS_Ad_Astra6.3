"""Synthetic 50-line inspection load. Isolate phase expansion and checks from placement."""

import resource
from collections import Counter
from fractions import Fraction
from hashlib import sha256
from time import perf_counter_ns

from focus.clock import FIXTURE_CLOCK
from focus.codec import canonical_bytes
from focus.config import load_settings
from focus.contracts.runs import DurationEstimate, RequirementBundle
from focus.data.datasets import CaptureResult
from focus.data.graph import check_phase_model, expand_phases
from focus.data.inspections import Hold, InspectionTrigger
from focus.data.readiness import DispositionBook
from focus.data.scope import ScopeConfig, build_census
from focus.policy import load_policy_set


def run():
    policy = load_policy_set(load_settings({})).planning
    names = [f"DEMO-J{i:05d}" for i in range(7501)]
    rows = tuple(
        {
            "LINE_NUMBER": line,
            "SHOP_ORDER_IDENTIFIER": name,
            "SHOP_ORDER_STATUS": "COMPLETE" if i < 3000 else "AVAILABLE",
            "TEAM": "PROD-A",
        }
        for line in range(1201, 1251)
        for i, name in enumerate(names)
    )
    census = build_census(
        CaptureResult("master_task_list", "ROWS", rows), ScopeConfig("DEMO", "787"), policy
    )
    del rows
    req = RequirementBundle((("B",),), "MECHANIC", 0, "required", ())
    holds = (Hold(1, 40, 20, "DEMO-40"), Hold(2, 80, 25, "DEMO-80"))
    durations, requirements, triggers = {}, {}, {}
    for job, fact in census.by_id.items():
        open_job = job not in census.verified_complete
        quality = open_job and int(fact.key.native_id[-5:]) % 5 == 1
        if open_job:
            durations[job] = DurationEstimate(
                job,
                100,
                Fraction(100),
                2,
                200,
                "FLOW_CRITICAL_MINUTES",
                None,
                None,
                None,
                policy.policy_id,
                "0" * 64,
                (),
            )
        requirements[job] = req
        triggers[job] = InspectionTrigger(
            job,
            True,
            quality,
            quality,
            ("ODAUNITMEMBER",) if quality else (),
            holds if quality else (),
            "SOURCED" if quality else "NOT_REQUIRED",
            {},
            (),
        )
    book = DispositionBook.from_census(census)
    minutes = {"ODAUNITMEMBER": 20}
    t0 = perf_counter_ns()
    phases, index, edges = expand_phases(
        census, durations, requirements, triggers, minutes, policy, book, cutoff=FIXTURE_CLOCK.now()
    )
    t1 = perf_counter_ns()
    issues = check_phase_model(
        phases,
        triggers,
        durations,
        policy,
        census=census,
        requirements=requirements,
        buyoff_minutes=minutes,
        edges=edges,
        index=index,
    )
    t2 = perf_counter_ns()
    assert not issues, issues[:2]
    counts = Counter(p.kind for p in phases)
    assert counts == {
        "RELEASE": 375050,
        "WORK": 315050,
        "IP_QA": 90000,
        "FINAL_QA": 45000,
        "OTHER_BUYOFF": 45000,
    }
    assert len(edges) == len(phases) - 375050 + 45000
    assert sum(p.elapsed_minutes for p in phases if p.kind == "WORK") == len(durations) * 100
    digest = sha256()
    for p in phases:
        digest.update(p.id.encode())
    return {
        "aircraft": len(census.lines),
        "jobs": len(census.jobs),
        "open_jobs": len(durations),
        "phases": len(phases),
        "internal_edges": len(edges),
        "by_kind": counts,
        "phase_model_issues": len(issues),
        "phase_order_sha256": digest.hexdigest(),
        "expand_us": (t1 - t0) // 1000,
        "check_us": (t2 - t1) // 1000,
        "peak_rss_kib": resource.getrusage(resource.RUSAGE_SELF).ru_maxrss,
    }


if __name__ == "__main__":
    print(canonical_bytes(run()).decode())
