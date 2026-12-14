"""Signed-in quarterly jobs API latency for current SQL pages and the original stream."""

import json
import sys
from dataclasses import replace
from datetime import timedelta
from fractions import Fraction
from hashlib import sha256
from importlib import import_module
from pathlib import Path
from resource import RUSAGE_SELF, getrusage
from tempfile import TemporaryDirectory
from time import perf_counter_ns, process_time_ns
from unittest.mock import patch
from uuid import uuid4

from focus.calendar import ShiftPolicy, build_shift
from focus.codec import content_sha256
from focus.config import load_settings
from focus.contracts.evaluation import Components
from focus.data.history_store import JobOutcome, TeamShift
from focus.data.runtime_store import RuntimeRepositories
from focus.data.source_store import Sources
from focus.data.sql import SqlConnectionFactory
from focus.data.sql_store import SqlStore
from focus.performance import history, score
from focus.timebase import from_minute
from focus.web.app import create_app
from tools.benchmark_replica import _target

quarter = import_module("evidence.30.grade_sql.compare")
SIZE = 50
LINES = 50
BASE = 4500
REWORK = 3000
UNITS = BASE + REWORK
BATCH = 1500
ROWS = LINES * UNITS
SHIFTS = ROWS // BATCH
MINUTES = Fraction(30)
GROUPS = {"job_aircraft": ROWS, "job": BASE + LINES * REWORK}
QUERY = {"date": "2026-11-01", "period": "quarter"}
OUTCOMES = ("done",) * 6 + ("missed", "missed", "excused", "unplanned")
MODES = ("stream", "sql_page")


def identity(index):
    line, job = divmod(index, UNITS)
    soi = f"B-{job:04}" if job < BASE else f"R-{1301 + line}-{job - BASE:04}"
    return soi, 1301 + line


def save_shift(svc, batch):
    scope = svc.settings.scope_key
    day = quarter.START + timedelta(days=batch // 3)
    shift = build_shift(
        day, batch % 3 + 1, ShiftPolicy.from_policy(svc.policies.planning), svc.settings.site
    )
    start, end = from_minute(shift.start), from_minute(shift.end)
    team = "PROD-A" if batch % 10 == 0 else f"PROD-{batch % 10:02}"
    jobs = []
    names = {}
    for i in range(batch * BATCH, (batch + 1) * BATCH):
        soi, line = identity(i)
        if line == 1301 and soi.startswith("B-"):
            names[soi] = f"Shared task {soi}"
        code = (i + line) % 20
        outcome = OUTCOMES[code % 10]
        jobs.append(
            JobOutcome(
                soi,
                None,
                outcome,
                MINUTES,
                code == 0,
                line,
                causes={"missed": "NO_REASON_ON_RECORD", "excused": "LATE_PART"}.get(outcome),
                priority_tier="MUST" if code < 10 else "PLAN",
            )
        )
    row = TeamShift(
        day, shift.number, start, end, scope, f"S{batch % 5}", None, None, None, tuple(jobs)
    )
    data = {"shift": row, "coverage": (), "unit_facts": (), "job_names": names}
    tenth = MINUTES * BATCH / 10
    affected = tenth / 2
    components = Components(
        9 * tenth, 9 * tenth, tenth, 8 * tenth, 6 * tenth, tenth, tenth, affected / 10, affected, ()
    )
    evaluation = score.build_evaluation(
        scope_key=scope,
        series_key=history.series(svc, team, shift.id),
        revision=1,
        supersedes=None,
        goal_id=None,
        team=team,
        shift_id=shift.id,
        cutoff_utc=end,
        knowledge_time_utc=end,
        policy=svc.policies.grading,
        goal_set_sha=content_sha256((scope, batch, BATCH)),
        evidence_sha=content_sha256(data),
        components=components,
    )
    quarter.require(history.append(svc, evaluation, data).appended, "duplicate seed")


def seed(writer, svc):
    started = perf_counter_ns()
    for first in range(0, SHIFTS, 5):
        with writer.transaction() as cur:
            bound = replace(svc, repositories=RuntimeRepositories(quarter._SeedDay(writer, cur)))
            for i in range(first, first + 5):
                save_shift(bound, i)
        if first % 50 == 0:
            print("seed", first + 5, "of", SHIFTS, flush=True)
    return perf_counter_ns() - started


def page_ids(group, page):
    """Reconstruct a requested page in byte order, independently of SQL."""
    result = []
    for rank in range((page - 1) * SIZE, min(page * SIZE, GROUPS[group])):
        if group == "job":
            if rank < BASE:
                result.append((f"B-{rank:04}", None))
            else:
                line, j = divmod(rank - BASE, REWORK)
                result.append((f"R-{1301 + line}-{j:04}", None))
        elif rank < BASE * LINES:
            j, line = divmod(rank, LINES)
            result.append((f"B-{j:04}", 1301 + line))
        else:
            line, j = divmod(rank - BASE * LINES, REWORK)
            result.append((f"R-{1301 + line}-{j:04}", 1301 + line))
    return result


def metrics(groups):
    tenth = int(MINUTES * ROWS / 10)
    return {
        "groups": groups,
        **{
            k: {"num": n, "den": 1}
            for k, n in {
                "planned_minutes": 9 * tenth,
                "done": 6 * tenth,
                "missed": 2 * tenth,
                "excused": tenth,
                "unplanned": tenth,
                "open": 0,
                "no_plan": 0,
                "out_of_sequence": tenth // 2,
            }.items()
        },
    }


def read(svc, mode, path, params):
    # A new app and login per request isolate application response caches.
    client = create_app(services=svc).test_client()
    quarter.require(
        client.post("/auth/demo-login", data={"persona": "manager"}).status_code == 303, "login"
    )
    with (
        patch.object(history, "jobs", wraps=history.jobs) as streamed,
        patch.object(
            history,
            "job_page",
            **({"return_value": None} if mode == "stream" else {"wraps": history.job_page}),
        ) as page,
    ):
        start, cpu = perf_counter_ns(), process_time_ns()
        reply = client.get("/api/v1/performance/" + path, query_string={**QUERY, **params})
        body = reply.get_data()
        wall_ns, cpu_ns = perf_counter_ns() - start, process_time_ns() - cpu
        quarter.require(
            reply.status_code == 200, f"{path} HTTP {reply.status_code} {reply.json.get('error')}"
        )
        if path == "jobs":
            page.assert_called_once()
            if mode == "stream":
                streamed.assert_called_once()
            else:
                streamed.assert_not_called()
    print(mode, path, params, round(wall_ns / 1e9, 3), flush=True)
    data = reply.json["data"]
    return data, {"wall_ns": wall_ns, "cpu_ns": cpu_ns, "bytes": len(body), "sha": content_sha256(data)}


def compare(svc):
    results = []
    summary = {}
    for mode in MODES:
        data, summary[mode] = read(svc, mode, "rollup", {"by": "day"})
        official = data["official"]
        quarter.require(
            data["team_shifts"] == SHIFTS
            and data["unscored"] == 0
            and official["score"] == "81.9"
            and official["components"]["b"] == metrics(0)["planned_minutes"],
            "rollup totals",
        )
    quarter.require(summary["stream"]["sha"] == summary["sql_page"]["sha"], "rollup changed")
    for group, groups in GROUPS.items():
        last = groups // SIZE
        for index, page in enumerate((1, last // 2, last)):
            readings = {}
            order = MODES if (index + len(results) // 3) % 2 == 0 else MODES[::-1]
            for mode in order:
                jobs, readings[mode] = read(
                    svc,
                    mode,
                    "jobs",
                    {"outcome": "all", "group": group, "limit": SIZE, "job_page": page},
                )
                rows = jobs["jobs"]
                quarter.require(
                    jobs["revision_stamp"] == data["revision_stamp"]
                    and jobs["team_shifts"] == SHIFTS
                    and jobs["totals"] == metrics(groups),
                    "incorrect totals or revision",
                )
                quarter.require(
                    [(j["soi"], j.get("line")) for j in rows] == page_ids(group, page), "page keys"
                )
            quarter.require(readings["stream"]["sha"] == readings["sql_page"]["sha"], "page changed")
            results.append(
                {
                    "group": group,
                    "groups": groups,
                    "page": page,
                    "size": len(rows),
                    "order": order,
                    "measurements": readings,
                }
            )
    return {
        "score": official["score"],
        "stamp": data["revision_stamp"],
        "summary": summary,
        "pages": results,
    }


def run():
    admin = SqlStore(SqlConnectionFactory(_target()))
    with TemporaryDirectory() as root, quarter.roles(admin) as (writer, reader):
        cfg = load_settings({"FOCUS_RUNTIME_DIR": root, "FOCUS_MODE": "fixture"})
        cfg = replace(cfg, scope_key=cfg.scope_key + ":jobs:" + uuid4().hex)
        svc = quarter.service(cfg, "evaluator", writer)
        Sources(admin).register(svc.policies.grading)
        duration = seed(writer, svc)
        before = getrusage(RUSAGE_SELF).ru_maxrss
        trial = compare(quarter.service(cfg, "web", reader))
        return {
            "synthetic": True,
            "driver_sha": sha256(Path(__file__).read_bytes()).hexdigest(),
            "sql_sha": sha256(
                (cfg.app_root / "focus/data/performance_pages.py").read_bytes()
            ).hexdigest(),
            "policy_sha": svc.policies.grading.semantic_sha,
            "seed_ns": duration,
            "rows": ROWS,
            "shifts": SHIFTS,
            "lines": LINES,
            "process_before_kib": before,
            "process_peak_kib": getrusage(RUSAGE_SELF).ru_maxrss,
            **trial,
        }


if __name__ == "__main__":
    Path(sys.argv[1]).write_text(json.dumps(run(), sort_keys=True, indent=2) + "\n")
