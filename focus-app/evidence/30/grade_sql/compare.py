"""Bounded, signed-in rollup reads against a quarter of synthetic evaluation history."""

import json
from contextlib import contextmanager
from dataclasses import replace
from datetime import UTC, date, datetime, timedelta
from decimal import ROUND_HALF_UP, Decimal
from hashlib import sha256
from itertools import groupby
from pathlib import Path
from resource import RUSAGE_SELF, getrusage
from statistics import median
from tempfile import TemporaryDirectory
from time import perf_counter_ns
from uuid import uuid4

from focus.clock import FixedClock
from focus.config import load_settings
from focus.data.runtime_store import RuntimeRepositories
from focus.data.source_store import Sources
from focus.data.sql import SqlConnectionFactory
from focus.data.sql_store import SqlStore
from focus.runtime import build_services
from focus.web.app import create_app
from tests.integration.test_performance_rollup import _save
from tests.sql.test_pipeline_grants import _Principal
from tools.benchmark_replica import _target

START = date(2026, 10, 1)
STAMP = datetime(2027, 1, 2, 12, tzinfo=UTC)
TEAM = "PROD-A"
ENDPOINT = "/api/v1/performance/rollup"
DAY = "2026-11-01"
READS = {
    "one_shift": ({"period": "shift", "date": DAY, "shift": "1"}, 31, 31, 1),
    "one_day": ({"period": "day", "date": DAY}, 31, 31, None),
    "week": ({"period": "week", "date": DAY}, 25, 31, None),
    "team_quarter": ({"period": "quarter", "date": DAY, "node": TEAM, "level": "team"}, 0, 91, None),
    "owner_quarter": (
        {"period": "quarter", "date": DAY, "node": "S1", "level": "superintendent"},
        0,
        91,
        None,
    ),
    "range": ({"period": "custom", "from": "2026-10-20", "to": "2026-11-16"}, 19, 46, None),
    "quarter": ({"period": "quarter", "date": DAY}, 0, 91, None),
}


def require(ok, reason):
    if not ok:
        raise ValueError(reason)


def cases():
    for d in range(92):
        for n in (1, 2, 3):
            for i in range(30):
                team = TEAM if not i else f"PROD-{i:02}"
                b = (2 + (d + i + n) % 9) * 60
                done = b * (5 + (i * 5 + 3 * d + n) % 6) // 10
                yield d, n, team, f"S{i // 6}", b, done


def reference(params, first, last, shift, *, revised=False):
    count = planned = earned = 0
    for day, n, team, owner, b, done in cases():
        if not first <= day <= last or (shift and n != shift):
            continue
        if params.get("node") not in (None, team, owner):
            continue
        count += 1
        planned += b
        earned += 0 if revised and day == 31 and n == 1 and team == TEAM else done
    # No extras, relief or penalties. Both demonstration components equal done/planned.
    value = (Decimal(100 * earned) / planned).quantize(Decimal("0.1"), rounding=ROUND_HALF_UP)
    return {
        "team_shifts": count,
        "job_groups": count if shift else count // 3,
        "planned_minutes": planned,
        "earned_minutes": earned,
        "score": str(value),
    }


def service(cfg, role, store):
    return build_services(
        replace(cfg, role=role), clock=FixedClock(STAMP), repositories=RuntimeRepositories(store)
    )


@contextmanager
def roles(admin):
    users = {name: "grade_" + uuid4().hex for name in ("evaluator", "app_reader")}
    with admin.transaction() as cur:
        for role, name in users.items():
            cur.execute(
                f"CREATE USER [{name}] WITHOUT LOGIN; ALTER ROLE [focus_{role}] ADD MEMBER [{name}]"
            )
    try:
        yield tuple(_Principal(admin, name) for name in users.values())
    finally:
        with admin.transaction() as cur:
            for name in users.values():
                cur.execute(f"DROP USER [{name}]")


class _SeedDay(SqlStore):
    """Seed a disposable day in one evaluator transaction. All measurements use normal connections."""

    def __init__(self, store, cursor):
        super().__init__(store.factory, store.catalog)
        self.cursor = cursor

    @contextmanager
    def transaction(self):
        yield self.cursor


def measure(client, spec, times=4, *, revised=False):
    expected = reference(*spec, revised=revised)
    timings = []
    jobs_ns = []
    result = None
    for _ in range(times):
        t = perf_counter_ns()
        response = client.get(ENDPOINT, query_string={**spec[0], "by": "day"})
        raw = response.get_data()
        timings.append(perf_counter_ns() - t)
        require(response.status_code == 200, f"GET failed {response.status_code}")
        data = response.json["data"]
        t = perf_counter_ns()
        jobs = client.get(
            "/api/v1/performance/jobs",
            query_string={**spec[0], "group": "job_aircraft", "outcome": "all"},
        )
        detail = jobs.get_data()
        jobs_ns.append(perf_counter_ns() - t)
        require(jobs.status_code == 200, f"jobs failed {jobs.status_code}")
        page = jobs.json["data"]
        require(
            page["revision_stamp"] == data["revision_stamp"]
            and page["team_shifts"] == expected["team_shifts"]
            and page["totals"]["done"] == {"num": expected["earned_minutes"], "den": 1}
            and page["totals"]["missed"]
            == {"num": expected["planned_minutes"] - expected["earned_minutes"], "den": 1}
            and page["totals"]["groups"] == expected["job_groups"]
            and len(page["jobs"]) == min(50, expected["job_groups"])
            and data["unscored"] == 0
            and data["official"]["components"]["b"] == {"num": expected["planned_minutes"], "den": 1}
            and data["official"]["components"]["cp"] == {"num": expected["earned_minutes"], "den": 1},
            "stale or incorrect outcomes",
        )
        actual = {
            "job_groups": page["totals"]["groups"],
            "team_shifts": data["team_shifts"],
            "score": data["official"]["score"],
            "grade": data["official"]["grade"],
            "stamp": data["revision_stamp"],
        }
        require(
            actual["team_shifts"] == expected["team_shifts"] and actual["score"] == expected["score"],
            f"wrong rollup {actual['score']} / {actual['team_shifts']} expected {expected}",
        )
        require(result is None or result == actual, "inconsistent repeat")
        result = actual
    return {
        **expected,
        **result,
        "elapsed_ns": timings,
        "repeat_median_ns": median(timings[1:]) if times > 1 else None,
        "response_bytes": len(raw),
        "jobs_bytes": len(detail),
        "jobs_ns": jobs_ns,
        "jobs_repeat_median_ns": median(jobs_ns[1:]) if times > 1 else None,
    }


def run():
    target = _target()
    admin = SqlStore(SqlConnectionFactory(target))
    with TemporaryDirectory() as root, roles(admin) as (writer, reader):
        cfg = load_settings({"FOCUS_RUNTIME_DIR": root, "FOCUS_MODE": "fixture"})
        cfg = replace(cfg, scope_key=cfg.scope_key + ":quarter:" + uuid4().hex)
        ev = service(cfg, "evaluator", writer)
        Sources(admin).register(ev.policies.grading)
        start = perf_counter_ns()
        for day, batch in groupby(cases(), key=lambda item: item[0]):
            with writer.transaction() as cur:
                writer_day = replace(ev, repositories=RuntimeRepositories(_SeedDay(writer, cur)))
                for _, number, team, sup, b, done in batch:
                    _save(
                        writer_day,
                        team,
                        day=START + timedelta(days=day),
                        number=number,
                        sup=sup,
                        b=b,
                        done=done,
                        soi=f"JOB-{day:02}-{team}",
                    )
            if not day % 14:
                print("seeded through day", day, flush=True)
        seed_ns = perf_counter_ns() - start
        client = create_app(services=service(cfg, "web", reader)).test_client()
        require(
            client.post("/auth/demo-login", data={"persona": "manager"}).status_code == 303, "login"
        )
        before = getrusage(RUSAGE_SELF).ru_maxrss
        reads = {}
        for name, spec in READS.items():
            reads[name] = measure(client, spec)
            print(name, reads[name]["elapsed_ns"][0], flush=True)
        changed = next(row for row in cases() if row[:3] == (31, 1, TEAM))
        _save(
            ev,
            TEAM,
            day=date.fromisoformat(DAY),
            number=1,
            sup=changed[3],
            b=changed[4],
            done=0,
            soi=f"JOB-31-{TEAM}",
        )
        revised = measure(client, READS["one_shift"], times=1, revised=True)
        require(
            revised["stamp"] != reads["one_shift"]["stamp"]
            and revised["score"] != reads["one_shift"]["score"],
            "stale revision",
        )
        scoped = create_app(services=service(cfg, "web", reader)).test_client()
        require(
            scoped.post("/auth/demo-login", data={"persona": "lead-prod-a"}).status_code == 303,
            "lead login",
        )
        own = measure(scoped, READS["team_quarter"], times=1, revised=True)
        for endpoint in (ENDPOINT, "/api/v1/performance/jobs"):
            forbidden = scoped.get(
                endpoint, query_string={**READS["team_quarter"][0], "node": "PROD-01"}
            )
            require(
                forbidden.status_code == 403 and forbidden.json["error"]["code"] == "OUT_OF_SCOPE",
                "scope leak",
            )
        return {
            "synthetic": True,
            "driver_sha": sha256(Path(__file__).read_bytes()).hexdigest(),
            "seed_ns": seed_ns,
            "process_kib_before": before,
            "process_kib_peak": getrusage(RUSAGE_SELF).ru_maxrss,
            "reads": reads,
            "revised_shift": revised,
            "other_team_status": forbidden.status_code,
            "lead_quarter": own,
        }


if __name__ == "__main__":
    import sys

    Path(sys.argv[1]).write_text(json.dumps(run(), sort_keys=True, indent=2) + "\n")
