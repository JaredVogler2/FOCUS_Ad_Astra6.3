"""Four-year projection trial at the same grain as evidence/22/range."""

import json
import resource
from importlib import import_module
from pathlib import Path
from tempfile import TemporaryDirectory
from time import perf_counter_ns, process_time_ns
from unittest.mock import patch

from focus.codec import canonical_bytes, content_sha256
from focus.config import load_settings
from focus.data import performance_store
from focus.runtime import build_services
from focus.web.security import DEMO_PERSONAS

from .worker import Assignment, report

trial = import_module("evidence.22.range.trial")


def main():
    with TemporaryDirectory() as root:
        services = build_services(load_settings({"FOCUS_RUNTIME_DIR": root, "FOCUS_ROLE": "app"}))
        db = services.repositories.plans.store
        source = trial.Projections(services)
        roster = tuple(
            Assignment(team, owner, unit, trial.FIRST, trial.LAST) for team, owner, unit in source.teams
        )
        # Exercise real immutable generation checks without creating a multi-GB
        # fixture journal. The tied projections are generated lazily below.
        with db.transaction("history:" + source.scope) as doc:
            doc["synthetic_projection_input"] = content_sha256(roster)

        def read(store, scope, start, end, *, shift_number, business_unit):
            trial.require(
                store is db and scope == business_unit == source.scope and shift_number is None
            )
            return source.generate(start, end)

        def membership(store, scope, start, end, *, shift_number, business_unit):
            trial.require(
                store is db and scope == business_unit == source.scope and shift_number is None
            )
            return source.teams

        events = []
        with (
            patch.object(performance_store, "membership", membership),
            patch.object(performance_store, "iter_rows", read),
        ):
            initial = resource.getrusage(resource.RUSAGE_SELF).ru_maxrss
            cpu = process_time_ns()
            start = perf_counter_ns()
            data = report(
                services,
                DEMO_PERSONAS["manager"],
                roster,
                trial.FIRST,
                trial.LAST,
                progress=events.append,
            )
            wall = perf_counter_ns() - start
            cpu = process_time_ns() - cpu
            peak = resource.getrusage(resource.RUSAGE_SELF).ru_maxrss
        reference = json.loads(Path(trial.__file__).with_name("results.json").read_bytes())
        single = next(case for case in reference["cases"] if case["case"] == "summary")["results"][0]
        trial.require(data["status"] == "complete" and data["expected"] == 140256)
        trial.require([e["days"] for e in events] == [400, 800, 1200, 1461])
        trial.require(trial.check(data["summary"], 1461) == single["totals"])
        digest = content_sha256(data["summary"])
        trial.require(digest == single["response_sha256"])
        out = {
            "synthetic": True,
            "storage": "generated light projections",
            "report": data,
            "progress": events,
            "summary_sha256": digest,
            "wall_ns": wall,
            "cpu_ns": cpu,
            "before_kib": initial,
            "peak_kib": peak,
        }
        print(json.dumps(json.loads(canonical_bytes(out)), indent=2))


if __name__ == "__main__":
    main()
