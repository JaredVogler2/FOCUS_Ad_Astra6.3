"""Join verified, distinct test packets. This is a sizing envelope with no operational authority."""

import json
import platform
import resource
import sys
from base64 import b64decode, b64encode
from collections import Counter
from hashlib import sha256
from importlib.metadata import version
from pathlib import Path
from time import perf_counter_ns, process_time_ns

from focus.codec import canonical_bytes
from focus.config import load_settings
from focus.data.scale_fixture import CUTOFF
from focus.ids import digest_id
from focus.simulation.production_workload import build_workload

from .fleet import CACHE, HERE, LIMIT, MODELS, NUMBERS, PROFILE, RAM, base, check, work_limits

FIELDS = (
    "line",
    "model",
    "source_run_id",
    "source_sha",
    "template_sha",
    "wire_bytes",
    "wire_sha",
    "v1_bytes",
    "v1_sha",
)
METRICS = (
    "v1_bytes",
    "wire_bytes",
    "job_edges",
    "phases",
    "phase_edges",
    "rework",
    "edge_provenance_refs",
    "event_count",
    "estimated_price",
)
SHARED = {
    "shift_roster",
    "mechanic_certs",
    "econ_aircraft_mapping",
    "econ_mapping_revision",
    "econ_rate_table",
    "econ_term",
    "duration_episodes",
}


def host():
    """Record the aggregation environment without requiring a Git checkout."""
    files = [
        "evidence/20/scale/fleet.py",
        "evidence/20/scale/aggregate.py",
        "evidence/20/scale/bridge.py",
        "evidence/20/scale/economics.py",
        "evidence/20/direct/codec_trial.py",
        "evidence/20/packing/pack.py",
        "evidence/20/packing/fleet.json",
        "focus/codec.py",
        "focus/ids.py",
        "focus/data/acquisition.py",
        "focus/data/capture_journal.py",
        "focus/data/snapshot_builder.py",
        "focus/data/staging_snapshot.py",
        "focus/data/scale_fixture.py",
        "focus/economics/evaluator.py",
        "focus/economics/registry.py",
        "focus/economics/repository.py",
        "focus/simulation/production_workload.py",
        "focus/simulation/position_trial.py",
    ]
    cpu_info = Path("/proc/cpuinfo").read_text()

    def controller(name):
        file = Path("/sys/fs/cgroup") / name
        return file.read_text().strip() if file.is_file() else None

    return {
        "cpu": next(
            (r.split(":", 1)[1].strip() for r in cpu_info.splitlines() if r.startswith("model name")),
            None,
        ),
        "cpu_max": controller("cpu.max"),
        "cpuset": controller("cpuset.cpus.effective"),
        "memory_max": controller("memory.max"),
        "packages": {
            name: version(name) for name in ("Flask", "waitress", "pymssql", "tzdata", "PyYAML")
        },
        "file_digests": {path: base.digest((HERE.parents[2] / path).read_bytes()) for path in files},
    }


def baseline_degrees(rows):
    """Describe the input templates and reconcile their edge counts with each admission."""
    workload = build_workload(MODELS, PROFILE)
    result = {}
    for model, tasks in sorted(workload.templates.items()):
        check(len(tasks) == PROFILE.baseline_tasks, "template size")
        incoming = Counter(len(t.predecessors) for t in tasks)
        outgoing_by_id = Counter(pred.ordinal for t in tasks for pred in t.predecessors)
        outgoing = Counter(outgoing_by_id[t.ordinal] for t in tasks)
        check(set(incoming) == set(outgoing) == {0, 2, 3, 4, 5}, "baseline degrees")
        links = sum(k * n for k, n in incoming.items())
        lines = [r for r in rows if r["model"] == model]
        check(all(r["rules"]["SOURCE_PNET"] == links for r in lines), "network")
        result[str(model)] = {
            "aircraft_count": len(lines),
            "links_per_aircraft": links,
            "baseline_predecessor_histogram": {str(k): n for k, n in sorted(incoming.items())},
            "baseline_successor_histogram": {str(k): n for k, n in sorted(outgoing.items())},
        }
    return result


def total(rows, key):
    out = Counter()
    for r in rows:
        out.update(r[key])
    return dict(sorted(out.items()))


def timings(rows):
    keys = tuple(rows[0]["timing_pairs_ns"])
    return {
        name: {
            "sum_wall_ns": sum(r["timing_pairs_ns"][name][0] for r in rows),
            "sum_cpu_ns": sum(r["timing_pairs_ns"][name][1] for r in rows),
        }
        for name in keys
    }


def manifest(rows):
    """All binding material is deterministic. Do not include host times."""
    check([v["line"] for v in rows] == list(NUMBERS), "missing or unordered line")
    expected = json.loads((HERE.parent / "packing" / "fleet.json").read_bytes())["application_ids"][
        "frame_checks"
    ]
    shared = rows[0]["shared_sha"]
    policy = rows[0]["policy_id"]
    check(set(shared) == SHARED, "shared coverage")
    scope = load_settings({}).scope_key
    by_model = {}
    for r, prior in zip(rows, expected, strict=True):
        check(
            type(r["line"]) is int and type(r["model"]) is int and r["model"] == MODELS[r["line"]],
            "line/model",
        )
        check(r["policy_id"] == policy and r["shared_sha"] == shared, "shared inputs")
        check(
            all(
                isinstance(v, str) and len(v) == 64 and set(v) <= set("0123456789abcdef")
                for v in (
                    r["wire_sha"],
                    r["v1_sha"],
                    r["source_sha"],
                    r["template_sha"],
                    *shared.values(),
                )
            ),
            "invalid digest",
        )
        check(by_model.setdefault(r["model"], r["template_sha"]) == r["template_sha"], "model template")
        key = base.digest(
            canonical_bytes(("scale-v1", r["line"], PROFILE.parameters(), tuple(MODELS.items())))
        )
        check(r["source_run_id"] == digest_id("RUN", (scope, key)), "source binding")
        check(r["dataset_count"] == 46, "datasets")
        check(
            r["counts"]["CensusAircraft"] == 1
            and r["counts"]["CensusJobs"] == 7500
            and r["rework"] == 3000,
            "inventory",
        )
        check(
            sum(
                r["counts"][k]
                for k in ("AdmittedJobs", "BlockedJobs", "QuarantinedJobs", "ExcludedJobs")
            )
            == 7500,
            "dispositions",
        )
        check(type(r["wire_bytes"]) is int and 0 < r["wire_bytes"] <= base.LIMITS["wire"], "frame size")
        check(type(r["v1_bytes"]) is int and 0 < r["v1_bytes"] <= base.LIMITS["raw"], "expanded size")
        check(
            r["phases"] == 15008
            and r["phase_edges"] == sum(r["rules"].values())
            and r["rules"].get("PART_RELEASE", 0) == int(r["line"] in (1301, 1349))
            and r["rules"]["AND_RELEASE"] == 7500
            and r["rules"]["PHASE_CHAIN"] == 8,
            "phase links",
        )
        check(
            prior["line"] == r["line"]
            and prior["model"] == r["model"]
            and prior["edges"] == r["phase_edges"] - r["rules"].get("PART_RELEASE", 0),
            "earlier projection",
        )
        check(
            r["rules"]["SOURCE_PNET"] + r["rework"] == r["job_edges"]
            and r["rules"]["REWORK_INJECTED"] == r["rework"],
            "job edges",
        )
    for field in ("source_run_id", "source_sha", "v1_sha", "wire_sha"):
        check(len({r[field] for r in rows}) == len(rows), "duplicate " + field)
    check(len(set(by_model.values())) == 3, "one template per model")
    return {
        "format": "per-line-synthetic-sizing-1",
        "scope": scope,
        "profile": PROFILE.parameters(),
        "source_mode": "FIXTURE",
        "cutoff_utc": CUTOFF,
        "policy_id": policy,
        "shared_captures": shared,
        "lines": [{k: r[k] for k in FIELDS} for r in rows],
    }


def identities(raw, seen):
    """Inspect each typed digest dictionary without materializing the expanded objects."""
    header = json.loads(raw)
    check(header["version"] == base.VERSION and base.canonical(header) == raw, "frame schema")
    payload = b64decode(header["payload"], validate=True)
    check(
        b64encode(payload).decode() == header["payload"]
        and base.digest(payload) == header["payload_sha256"],
        "frame content",
    )
    n = base.count(header["dictionary_count"], base.LIMITS["dict"])
    size = base.count(header["dictionary_bytes"], len(payload))
    values = base.read_dictionary(base.Reader(memoryview(payload)[:size]), n, header["types"])
    counts = Counter()
    for value in values:
        if len(value) != 70 or value[1:5] not in (b"JOB-", b"PHS-", b"EDG-"):
            continue
        # Namespaces differ even where the digest bytes happen to coincide.
        ident = value[1:2] + bytes.fromhex(value[5:-1].decode())
        check(ident not in seen, "cross-frame duplicate ID")
        seen.add(ident)
        counts[value[1:5].decode()] += 1
    return counts, header["source_sha256"], header["source_bytes"]


def envelope(index, loader, *, audit=False, limit=LIMIT):
    """Hash actual frame bytes and framing. Drop the frame before reading the next."""
    n = 0
    state = sha256()
    seen = set()
    counts = Counter()

    def emit(data):
        nonlocal n
        n += len(data)
        check(n <= limit, "payload too large")
        state.update(data)

    emit(b'{"frames":[')
    for i, row in enumerate(index["lines"]):
        if i:
            emit(b",")
        raw = loader(row["line"])
        check(len(raw) == row["wire_bytes"] and base.digest(raw) == row["wire_sha"], "frame hash")
        if audit:
            tally, sha, count = identities(raw, seen)
            check(sha == row["v1_sha"] and count == row["v1_bytes"], "snapshot header")
            counts.update(tally)
        emit(raw)
        del raw
    emit(b'],"manifest":')
    metadata = canonical_bytes(index)
    emit(metadata)
    emit(b"}")
    return {
        "bytes": n,
        "sha256": state.hexdigest(),
        "manifest_bytes": len(metadata),
        "manifest_sha256": base.digest(metadata),
        "remaining_bytes": limit - n,
    }, dict(counts)


def read_frame(line):
    path = CACHE / f"{line}.wire"
    check(0 < path.stat().st_size <= base.LIMITS["wire"], "file size")
    return path.read_bytes()


def receipt(rows):
    index = manifest(rows)
    degrees = baseline_degrees(rows)
    workers = {}
    for r in rows:
        m = r["worker"]
        workers[m["first"]] = m
    start = perf_counter_ns()
    cpu = process_time_ns()
    wire, counts = envelope(index, read_frame, audit=True)
    middle = perf_counter_ns()
    cpu_mid = process_time_ns()
    repeat, _ = envelope(index, read_frame)
    end = perf_counter_ns()
    cpu_end = process_time_ns()
    check(wire == repeat, "repeat")
    totals = {k: sum(r[k] for r in rows) for k in METRICS}
    check(
        counts == {"JOB-": 375000, "PHS-": totals["phases"], "EDG-": totals["phase_edges"]}, "ID census"
    )
    check(
        totals["job_edges"] == 920451
        and totals["phases"] == 750400
        and totals["phase_edges"] == 1295853,
        "fixtures",
    )
    starts = [m["pid_initial_monotonic_ns"] for m in workers.values()]
    finishes = [m["pid_initial_monotonic_ns"] + m["cumulative_wall_ns"] for m in workers.values()]
    check(len(workers) <= 2 and max(finishes) <= start, "invalid worker clock")
    return {
        "scope": "OFFLINE_SYNTHETIC_50_PER_LINE_ADMISSIONS_NO_FLEET_SOLVE",
        "schedule": {"solver": None, "decision_digest": None, "validity": None, "required_skips": None},
        "source_scope": index["scope"],
        "cutoff_utc": json.loads(canonical_bytes(CUTOFF)),
        "policy_id": index["policy_id"],
        "profile": PROFILE.parameters(),
        "shared_captures": index["shared_captures"],
        "baseline_networks": degrees,
        "totals": totals,
        "distinct_id_counts": counts,
        "job_dispositions": total(rows, "counts"),
        "edge_rules": total(rows, "rules"),
        "gaps": total(rows, "gaps"),
        "packet_cap_bytes": LIMIT,
        "packed": wire,
        "repeat_sha256": repeat["sha256"],
        "summary_timings_ns": {
            "worker_span": max(finishes) - min(starts),
            "launch_stagger": max(starts) - min(starts),
            "cpu_sum": sum(w["cumulative_cpu_ns"] for w in workers.values()),
            "audit_wall": middle - start,
            "audit_cpu": cpu_mid - cpu,
            "repeat_wall": end - middle,
            "repeat_cpu": cpu_end - cpu_mid,
        },
        "stages": timings(rows),
        "workers": list(workers.values()),
        "peak_worker_rss_sum_kib": sum(w["peak_rss_kib"] for w in workers.values()),
        "aggregate_rss_kib": resource.getrusage(resource.RUSAGE_SELF).ru_maxrss,
        "largest_fixture_and_journal": max(r["journal_and_input_bytes"] for r in rows),
        "address_space_limit_per_process": RAM,
        "python": sys.version,
        "platform": platform.platform(),
        "host": host(),
        "lines": [
            {
                k: r[k]
                for k in (
                    *FIELDS,
                    "counts",
                    "rules",
                    "line_wall_cpu_ns",
                    "estimated_price",
                    "phases",
                    "phase_edges",
                    "gaps",
                    "job_edges",
                    "rework",
                    "edge_provenance_refs",
                    "event_count",
                    "dataset_count",
                )
            }
            for r in rows
        ],
    }


if __name__ == "__main__":
    work_limits(NUMBERS[0])
    inputs = [json.loads((CACHE / f"{n}.json").read_bytes()) for n in NUMBERS]
    report = receipt(inputs)
    print(json.dumps(report, indent=2, sort_keys=True))
