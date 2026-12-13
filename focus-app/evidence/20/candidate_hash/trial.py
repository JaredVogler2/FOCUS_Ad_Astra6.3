"""Linux subprocess comparison of two digest encodings on identical synthetic projections."""

import json
import platform
import resource
import subprocess
import sys
from datetime import UTC, datetime, timedelta
from fractions import Fraction
from hashlib import sha256
from time import perf_counter_ns, process_time_ns
from unittest.mock import patch

from focus.codec import canonical_bytes, content_sha256
from focus.contracts.planning import Assignment, CandidatePlan, CrewRole, Duty
from focus.engine import projections
from focus.ids import JobKey, PersonKey, PhaseKey, PoolKey, digest_id


def make_payload(per_line):
    """Typed, unique assignments for hashing only. No solver or feasibility assumptions."""
    assignments, duties, dispositions, outcomes = [], [], [], []
    start = datetime(2026, 10, 26, 13, tzinfo=UTC)
    end = start + timedelta(minutes=15)
    shift = "DEMO:2026-10-26:S1"
    pool = PoolKey("DEMO", "A", start.date(), 1, digest_id("RUN", "synthetic"))
    for line in range(1301, 1351):
        crew = tuple(
            CrewRole(
                PersonKey(f"demo-{line}-{n}", "fixture-demo"),
                "MECHANIC",
                "0" * 64,
                digest_id("AVL", (line, n)),
            )
            for n in (1, 2)
        )
        for index in range(per_line):
            job = JobKey("DEMO", "787", line, f"demo-{index}", None, None, None, None)
            phase = PhaseKey(job, "WORK", 1)
            aid = digest_id("ASG", phase)
            assignments.append(
                Assignment(aid, phase, 1, start, end, shift, pool, crew, "EXECUTABLE", (), None, ())
            )
            for role in crew:
                duties.append(Duty(role.person, start, end, "WORK", line, line, aid, 15, 0, shift))
            dispositions.append(
                {
                    "job": job.id,
                    "disposition": "PLACED",
                    "reason": None,
                    "release_minute": 15,
                    "deferred": (),
                }
            )
        outcomes.append(
            {
                "line": line,
                "completion": {
                    "state": "KNOWN",
                    "finish_minute": 15,
                    "last_job": job.id,
                    "first_unplaced": None,
                },
                "cost": {"penalty_cents": Fraction(line, 9)},
            }
        )
    return {
        "snapshot_id": digest_id("SNP", "synthetic"),
        "purpose": "EXECUTABLE",
        "mode": "FULL_SOLVE",
        "assignments": tuple(assignments),
        "duties": tuple(duties),
        "dispositions": tuple(dispositions),
        "aircraft_outcomes": tuple(outcomes),
        "commitment_results": (),
        "objective_key": (),
        "receipt": {},
        "global_optimality_proven": False,
    }


def measure(mode, per_line):
    payload = make_payload(per_line)
    streamed = mode == "streamed"

    def materialized(*sections):
        return sha256(canonical_bytes(tuple(tuple(section) for section in sections))).hexdigest()

    def rss():
        return resource.getrusage(resource.RUSAGE_SELF).ru_maxrss

    with patch.object(
        projections, "rows_sha256", projections.rows_sha256 if streamed else materialized
    ):
        before = rss()
        cpu = process_time_ns()
        start = perf_counter_ns()
        decision = projections._digest(
            payload["assignments"],
            payload["duties"],
            payload["dispositions"],
            payload["aircraft_outcomes"],
            (),
            {},
        )
        split = perf_counter_ns()
        payload["receipt"]["decision_digest"] = decision
        digest = content_sha256(payload, stream=streamed)
        stop = perf_counter_ns()
        elapsed_cpu = process_time_ns() - cpu
        peak = rss()

    # Check the constructor independently after capturing the measurements.
    plan = CandidatePlan(id="CND-" + digest, sha=digest, **payload)
    if projections.decision_digest(plan) != decision:
        raise ValueError("DECISION_DIGEST_MISMATCH")
    return {
        "decision_sha256": decision,
        "candidate_sha256": digest,
        "before_high_water_kib": before,
        "peak_kib": peak,
        "extra_high_water_kib": peak - before,
        "decision_wall_ns": split - start,
        "payload_wall_ns": stop - split,
        "total_cpu_ns": elapsed_cpu,
    }


def compare(per_line):
    rows = {}
    for mode in ("materialized", "streamed"):
        cmd = [sys.executable, "-m", __spec__.name, mode, str(per_line)]
        rows[mode] = json.loads(subprocess.check_output(cmd))
    for key in ("decision_sha256", "candidate_sha256"):
        if rows["materialized"][key] != rows["streamed"][key]:
            raise ValueError("DIGEST_MISMATCH")
    return dict(aircraft=50, assignments=50 * per_line, duties=100 * per_line, **rows)


if __name__ == "__main__":
    if sys.platform != "linux":
        raise SystemExit("Use Linux for ru_maxrss in KiB")
    if len(sys.argv) == 1:
        print(
            json.dumps(
                {"python": platform.python_version(), "cases": [compare(20), compare(400)]}, indent=2
            )
        )
    elif len(sys.argv) == 3 and sys.argv[1] in ("streamed", "materialized"):
        print(json.dumps(measure(sys.argv[1], int(sys.argv[2]))))
    else:
        raise SystemExit("Run without arguments to compare both modes")
