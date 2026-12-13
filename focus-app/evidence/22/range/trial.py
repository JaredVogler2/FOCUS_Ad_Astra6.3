"""Profile synthetic historical team, shift and job reads through the application services."""

import json
import platform
import resource
import subprocess
import sys
from dataclasses import replace
from datetime import UTC, date, datetime, timedelta
from fractions import Fraction
from pathlib import Path
from time import perf_counter_ns, process_time_ns
from unittest.mock import patch

from focus.calendar import ShiftPolicy, build_shift
from focus.codec import canonical_bytes, content_sha256
from focus.config import load_settings
from focus.contracts.evaluation import decode_loss
from focus.contracts.events import OffplanFact, UnitFact
from focus.data.history_store import JobOutcome, TeamShift
from focus.data.performance_store import StoredJob, StoredShift
from focus.ids import JobKey, PhaseKey, digest_id
from focus.performance import diagnostics, history, rollup, score
from focus.runtime import build_services
from focus.timebase import from_minute
from focus.web.performance_api import get_performance_rollup
from focus.web.security import DEMO_PERSONAS

FIRST = date(2023, 1, 1)
LAST = date(2026, 12, 31)
DAY = timedelta(days=1)
TEAMS = tuple(f"TEAM-{n:02d}" for n in range(32))
SHIFTS = (1, 2, 3)
ANCHOR = datetime(2026, 12, 31, tzinfo=UTC)
PHASE = PhaseKey(JobKey("DEMO", "787", 1301, "TEST", None, None, None, None), "WORK", 1)


def require(condition):
    if not condition:
        raise ValueError("RANGE_TRIAL_MISMATCH")


def template(svc, index):
    """One distinct effort mix per team, rotated among teams on every shift."""
    policy = svc.policies.grading
    goal = digest_id("GOAL", index)
    missed = 200 + 20 * index
    extra = 60 + 10 * index
    facts = (
        UnitFact(goal, "A", "EARNED", Fraction(4140 - missed), ()),
        UnitFact(goal, "B", "MISSED", Fraction(missed), ("NO_REASON_ON_RECORD",)),
        UnitFact(goal, "C", "DONE_BEFORE_SHIFT", Fraction(60), ()),
    )
    added = (OffplanFact("event", PHASE, TEAMS[index], None, Fraction(extra), (), True),)
    metrics = score.components(facts, added, (), policy)
    payload = {
        "swap": diagnostics.swap_watch(facts, added, tiers={"B": "MUST" if index % 4 == 0 else "PLAN"}),
        "executability": diagnostics.shift_executability(facts, (), ()),
    }
    base = score.build_evaluation(
        scope_key=svc.settings.scope_key,
        series_key="template",
        revision=1,
        supersedes=None,
        goal_id=goal,
        team=TEAMS[index],
        shift_id="DEMO:2026-12-31:S1",
        cutoff_utc=ANCHOR,
        knowledge_time_utc=ANCHOR,
        policy=policy,
        goal_set_sha=content_sha256(goal),
        evidence_sha=content_sha256(payload),
        components=metrics,
    )
    return base, canonical_bytes(payload)


class Projections:
    """Generate the historical repository output lazily in production-day/shift/team order."""

    def __init__(self, svc):
        self.calendar = ShiftPolicy.from_policy(svc.policies.planning)
        self.site = svc.settings.site
        self.scope = svc.settings.scope_key
        self.teams = tuple((t, f"SUP-{i // 8}", self.scope) for i, t in enumerate(TEAMS))
        self.templates = tuple(template(svc, i) for i in range(len(TEAMS)))
        self.read_ns = 0

    def generate(self, first, last, *, evaluations_only=False):
        for offset in range((first - FIRST).days, (last - FIRST).days + 1):
            day = FIRST + offset * DAY
            for number in SHIFTS:
                shift = build_shift(day, number, self.calendar, self.site)
                start, end = from_minute(shift.start), from_minute(shift.end)
                plan_id = digest_id("PLN", shift.id)
                for i, (team, owner, unit) in enumerate(self.teams):
                    base, loss = self.templates[(offset * 3 + number + i) % len(self.teams)]
                    key = f"GOAL:{team}:{shift.id}:{base.policy_id}"
                    goal = digest_id("GOAL", (plan_id, team))
                    evidence = content_sha256((goal, base.evidence_sha))
                    e = replace(
                        base,
                        series_key=key,
                        team=team,
                        shift_id=shift.id,
                        goal_id=goal,
                        goal_set_sha=content_sha256(goal),
                        evidence_sha=evidence,
                        evaluation_id=digest_id("EVL", (self.scope, key, 1, evidence)),
                        cutoff_utc=end,
                        knowledge_time_utc=end,
                        components=replace(base.components),
                        result=replace(base.result),
                    )
                    if evaluations_only:
                        yield e
                        continue
                    row = TeamShift(
                        day,
                        number,
                        start,
                        end,
                        unit,
                        owner,
                        None,
                        plan_id,
                        False,
                        (),
                        Fraction(70),
                        Fraction(80),
                        decode_loss(loss),
                    )
                    yield StoredShift(e, row, (LAST - day).days > 90)

    def membership(self, svc, first, last, *, shift_number):
        require(svc.settings.scope_key == self.scope and shift_number is None)
        require(FIRST <= first <= last <= LAST)
        return self.teams

    def iter_rows(self, svc, first, last, *, shift_number, business_unit):
        require(business_unit == self.scope == svc.settings.scope_key and shift_number is None)
        require(FIRST <= first <= last <= LAST)
        # Count only generator work in this sub-timer. The caller consumes one row at a time.
        stream = self.generate(first, last)
        while True:
            start = perf_counter_ns()
            row = next(stream, None)
            self.read_ns += perf_counter_ns() - start
            if row is None:
                return
            yield row


def check(data, days):
    count = days * len(SHIFTS) * len(TEAMS)
    require(data["team_shifts"] == count and data["unscored"] == 0)
    result = data["official"]
    require(result["status"] == "demonstration")
    # Exactly one of every mix on each shift. No rounding or score implementation here.
    expected = {"b": 4200, "d": 4140, "e": 60, "cp": 3630, "u": 215, "uc": 215, "o": 0}
    require(all(result["components"][k] == v * count for k, v in expected.items()))
    return {k: str(result["components"][k]) for k in expected}


def report(svc, params, days):
    data = get_performance_rollup(svc, DEMO_PERSONAS["manager"].scope, by="month", **params)
    totals = check(data, days)
    require(len(data["children"]) == 4 and len(data["spread"]["teams"]) == 32)
    require(sum(item["team_shifts"] for item in data["series"]) == data["team_shifts"])
    details = data["diagnostics"]
    require(details["swap"]["possible_swap"]["exact"] == totals["uc"])
    require(details["executability"]["plan_quality_alarm"] is True)
    return {
        "period": params,
        "rows": data["team_shifts"],
        "totals": totals,
        "months": len(data["series"]),
        "score": str(data["official"]["score"]),
        "response_sha256": content_sha256(data),
    }


def run(name):
    svc = build_services(load_settings({}))
    source = Projections(svc)
    if name == "quarter":
        queries = [({"period": "quarter", "date": "2026-11-10"}, 92)]
    elif name == "custom":
        queries = [({"period": "custom", "from": str(LAST - 399 * DAY), "to": str(LAST)}, 400)]
    elif name == "years":
        queries = [
            (
                {"period": "year", "date": f"{year}-01-01"},
                (date(year + 1, 1, 1) - date(year, 1, 1)).days,
            )
            for year in range(FIRST.year, LAST.year + 1)
        ]
    else:
        require(name == "summary")
        queries = []
    with (
        patch.object(history, "membership", source.membership),
        patch.object(history, "iter_rows", source.iter_rows),
    ):
        before = resource.getrusage(resource.RUSAGE_SELF).ru_maxrss
        cpu = process_time_ns()
        start = perf_counter_ns()
        if queries:
            results = [report(svc, params, days) for params, days in queries]
        else:
            data = rollup.summarize(
                source.generate(FIRST, LAST, evaluations_only=True), svc.policies.grading
            )
            results = [
                {
                    "rows": data["team_shifts"],
                    "totals": check(data, 1461),
                    "score": str(data["official"]["score"]),
                    "response_sha256": content_sha256(data),
                }
            ]
        wall = perf_counter_ns() - start
        cost = process_time_ns() - cpu
        peak = resource.getrusage(resource.RUSAGE_SELF).ru_maxrss
    return {
        "case": name,
        "wall_ns": wall,
        "cpu_ns": cost,
        "generate_rows_ns": source.read_ns,
        "before_kib": before,
        "peak_kib": peak,
        "increase_kib": peak - before,
        "rows": sum(r["rows"] for r in results),
        "results": results,
    }


def jobs():
    """Sorted stream of distinct job/line pairs, including shared baseline SOIs."""
    for index in range(7500):
        for line in range(1301, 1351):
            missed = index % 10 == 0
            job = JobOutcome(
                f"WORK-{index:04d}",
                None,
                "missed" if missed else "done",
                Fraction(60),
                index % 71 == 0,
                line,
                causes="LATE_PART" if missed else None,
            )
            yield StoredJob("test", TEAMS[index % 32], "DEMO:2026-12-31:S1", LAST, None, job, None)


def job_report():
    before = resource.getrusage(resource.RUSAGE_SELF).ru_maxrss
    start = perf_counter_ns()
    result = rollup.job_patterns(jobs(), group="job_aircraft", limit=50)
    wall = perf_counter_ns() - start
    peak = resource.getrusage(resource.RUSAGE_SELF).ru_maxrss
    totals = result["totals"]
    require(totals["groups"] == 375000 and totals["planned_minutes"] == 22500000)
    require(totals["missed"] == 2250000 and len(result["jobs"]) == 50)
    return {
        "case": "jobs",
        "wall_ns": wall,
        "before_kib": before,
        "peak_kib": peak,
        "increase_kib": peak - before,
        "returned": len(result["jobs"]),
        "totals": {k: str(v) for k, v in totals.items()},
    }


def verify(cases):
    """Compare output content with the recorded pre-streaming measurements."""
    reference = json.loads(Path(__file__).with_name("baseline.json").read_text())["cases"]
    for previous, current in zip(reference, cases, strict=True):
        require(previous["case"] == current["case"])
        if current["case"] == "jobs":
            require(previous["totals"] == current["totals"])
            require(previous["returned"] == current["returned"])
        else:
            require(previous["rows"] == current["rows"])
            require(previous["results"] == current["results"])
    years, summary = cases[2]["results"], cases[3]["results"][0]
    for key, expected in summary["totals"].items():
        require(sum(Fraction(row["totals"][key]) for row in years) == Fraction(expected))


if __name__ == "__main__":
    if sys.argv[1:] == ["--check"]:
        verify(json.loads(Path(__file__).with_name("results.json").read_text())["cases"])
        print("Recorded response hashes and component totals agree.")
    elif sys.platform != "linux":
        raise SystemExit("Run on Linux for ru_maxrss in KiB")
    elif len(sys.argv) == 1:
        cases = []
        for name in ("quarter", "custom", "years", "summary", "jobs"):
            print(f"Measuring {name}", file=sys.stderr)
            result = subprocess.check_output([sys.executable, "-m", __spec__.name, name])
            cases.append(json.loads(result))
        verify(cases)
        print(json.dumps({"python": platform.python_version(), "cases": cases}, indent=2))
    else:
        print(json.dumps(job_report() if sys.argv[1] == "jobs" else run(sys.argv[1]), indent=2))
