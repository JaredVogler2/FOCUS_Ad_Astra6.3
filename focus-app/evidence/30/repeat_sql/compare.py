"""Two independent pre-shift scopes on one disposable, identically seeded SQL server."""

import json
import sys
from hashlib import sha256
from pathlib import Path
from tempfile import TemporaryDirectory
from time import perf_counter_ns
from types import SimpleNamespace
from unittest.mock import patch

from focus.codec import canonical_bytes, strict_loads
from focus.simulation.benchmark_failures import Progress, config
from focus.simulation.benchmark_receipts import provenance
from tools import benchmark_cycle as cycle
from tools.benchmark_cycle import _require
from tools.benchmark_replica import sample_config

from ..denser_sql import compare as base


def evidence(store, scope, sample):
    """Read each finalized purpose through the restricted reader, after the timed cycle."""
    results = {}
    for purpose in ("EXECUTABLE", "FORECAST"):
        pid = sample["report"][purpose.lower() + "_plan_id"]
        sid = sample["receipts"]["acquire_admit"]["snapshot_id"]
        with store.transaction() as cur:
            cur.execute(
                f"""SELECT p.SnapshotId, p.SourceRunId, h.Version
                      FROM {store.resolve("focus.PlanHeadHistory")} h
                      JOIN {store.resolve("focus.PublishedPlan")} p
                        ON p.PlanId=h.PlanId AND p.ScopeKey=h.ScopeKey AND p.Purpose=h.Purpose
                     WHERE h.ScopeKey=%s AND h.Purpose=%s AND h.PlanId=%s""",
                (scope, purpose, pid),
            )
            _require(list(cur.fetchall()) == [(sid, sample["report"]["source_run_id"], 1)])
            cur.execute(
                f"""SELECT o.LineNumber,o.CustomerCode,o.MinorModel,e.OperatorName,e.Cs744UnloadDate,
                           o.DueUtc,o.FinishUtc,o.FinishState,o.MinutesLate,o.RateAuthority,
                           o.DailyRateCentsDisplay,o.CostState,o.CostUnknownReason,
                           o.ControllableCostCentsDisplay,o.UnavoidableCostCentsDisplay,
                           o.OpenJobs,o.UnplannedOpenJobs,j.N,j.LastRelease,j.Placed
                    FROM {store.resolve("focus.PlanAircraftOutcome")} o
                    JOIN {store.resolve("focus.SnapshotAircraftEconomics")} e
                      ON e.SnapshotId=%s AND e.LineNumber=o.LineNumber
                    JOIN (
                      SELECT LineNumber,COUNT_BIG(*) AS N, MAX(ReleaseUtc) AS LastRelease,
                             COUNT_BIG(ReleaseUtc) AS Placed
                      FROM {store.resolve("focus.PlanJobDisposition")}
                      WHERE PlanId=%s GROUP BY LineNumber
                    ) j ON j.LineNumber=o.LineNumber
                    WHERE o.PlanId=%s ORDER BY o.LineNumber""",
                (sid, pid, pid),
            )
            names = [col[0] for col in cur.description]
            rows = [
                dict(zip(names, (None if v is None else str(v) for v in row), strict=True))
                for row in cur.fetchall()
            ]
            cur.execute(
                f"""SELECT c.IsSynthetic,COUNT_BIG(*) AS Members, COUNT(DISTINCT c.PersonId),
                          COUNT(DISTINCT a.LineNumber), COUNT(DISTINCT c.AssignmentId)
                      FROM {store.resolve("focus.PlanCrewMember")} c
                      JOIN {store.resolve("focus.PlanAssignment")} a
                        ON a.PlanId=c.PlanId AND a.AssignmentId=c.AssignmentId
                     WHERE c.PlanId=%s GROUP BY c.IsSynthetic ORDER BY c.IsSynthetic""",
                (pid,),
            )
            crews = [[int(n) for n in row] for row in cur.fetchall()]
            cur.execute(
                f"""SELECT COUNT_BIG(*) FROM (
                       SELECT a.AssignmentId FROM {store.resolve("focus.PlanAssignment")} a
                       LEFT JOIN {store.resolve("focus.PlanCrewMember")} c
                         ON c.PlanId=a.PlanId AND c.AssignmentId=a.AssignmentId
                       WHERE a.PlanId=%s GROUP BY a.AssignmentId, a.CrewSize
                       HAVING COUNT_BIG(c.PersonId)<>a.CrewSize
                     ) unmatched""",
                (pid,),
            )
            errors = cur.fetchone()[0]
            _require(len(rows) == 50 and crews and errors == 0)
            results[purpose] = {"lines": rows, "crews": crews, "crew_errors": errors, "plan": pid}
    return results


def run(out):
    start = perf_counter_ns()
    driver = sha256(Path(__file__).read_bytes()).hexdigest()
    with TemporaryDirectory() as tmp, base.replica(Path(tmp)) as replica:
        cfg, policies, stores, cut, empty, release, shortages = replica
        setup = perf_counter_ns() - start
        origin = provenance()
        for index in (0, 1):
            current = sample_config(cfg, index)
            options = dict(base.OPTIONS, sample=index)
            progress = Progress(out / f"progress-{index}.json")
            seals = []

            def launch(request, home, timeout, observe, *, module, env, seals=seals):
                result = base.isolated(request, home, timeout, observe, module=module, env=env)
                if request["role"] == "source" and (home / "source-sealed").is_file():
                    seals.append(request["step"])
                return result

            with patch.object(cycle, "_child", launch):
                sample = cycle.execute(
                    current,
                    policies,
                    stores,
                    cut,
                    empty,
                    runtime_limit=900,
                    progress=progress,
                    options=options,
                )
            _require(seals == ["acquire_admit"])
            doc = {
                "synthetic": True,
                "driver_sha": driver,
                "setup_ns": setup,
                "trial": options,
                "release": release,
                "shortages": shortages,
                "config": config(SimpleNamespace(**options, max_repairs=None), policies.planning),
                "seal_observed": True,
                "sample": sample,
                **origin,
            }
            doc = strict_loads(canonical_bytes(doc))
            (out / f"cycle-{index}.json").write_bytes(canonical_bytes(doc))
            base.verify(doc)
            doc["external_readback"] = evidence(stores["reader"], current.scope_key, sample)
            (out / f"receipt-{index}.json").write_text(json.dumps(doc, sort_keys=True, indent=2) + "\n")
            print("verified", index, sample["engineering"]["elapsed_seconds"], flush=True)


if __name__ == "__main__":
    run(Path(sys.argv[1]))
