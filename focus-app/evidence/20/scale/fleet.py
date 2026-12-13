"""Offline, per-line admission sizes at the high end of the synthetic workload."""

from __future__ import annotations

import gc
import json
import os
import resource
import sys
from collections import Counter
from dataclasses import replace
from importlib import import_module
from pathlib import Path
from tempfile import TemporaryDirectory
from time import perf_counter_ns, process_time_ns

from focus.calendar import site_timezone
from focus.clock import FixedClock
from focus.codec import content_sha256
from focus.config import load_settings
from focus.data import acquisition as acq
from focus.data.capture_journal import read_journal
from focus.data.fixture_store import FixtureStore
from focus.data.scale_fixture import _mapping, _shortage, build_scale_fixture
from focus.data.snapshot_builder import AdmissionContext, admit, build_snapshot
from focus.data.snapshot_store import Snapshots
from focus.data.source_store import Sources
from focus.data.sourcetime import TimezonePolicy
from focus.policy import load_policy_set
from focus.simulation.position_trial import TRIAL_STATIONS, _calendar, _populate
from focus.simulation.production_workload import WorkloadProfile, build_workload

direct = import_module("evidence.20.direct.codec_trial")
base = direct.base
check = base.check
HERE = Path(__file__).resolve().parent
CACHE = HERE / "__pycache__"
PROFILE = WorkloadProfile(open_rework_percent=100)
NUMBERS = tuple(range(1301, 1351))
MODELS = {n: (10, 9, 8)[i % 3] for i, n in enumerate(NUMBERS)}
RAM = 1_300_000_000
SCRATCH = 5_000_000_000
LIMIT = 512 * 1024 * 1024


def work_limits(first):
    resource.setrlimit(resource.RLIMIT_AS, (RAM, RAM))
    resource.setrlimit(resource.RLIMIT_FSIZE, (SCRATCH, SCRATCH))
    os.nice(15)
    cores = sorted(os.sched_getaffinity(0))
    os.sched_setaffinity(0, {cores[-1] if first == 1301 else cores[0]})
    CACHE.mkdir(exist_ok=True)


def prepare():
    fx = build_scale_fixture(50, PROFILE.seed)
    source = {name: data["rows"] for name, data in fx.datasets.items()}
    aircraft = {
        v["LineNumber"]: (v["CustomerCode"], MODELS[v["LineNumber"]])
        for v in source["econ_aircraft_mapping"]
    }
    # The test's model-8 cohort uses the same synthetic NC distribution with new identities.
    episodes = source["duration_episodes"]
    check({r["MODEL"] for r in episodes} == {"9", "10"}, "source changed")
    episodes.extend(
        [
            dict(r, MODEL="8", EPISODE_KEY=r["EPISODE_KEY"].replace("FX-9-", "FX-8-"))
            for r in episodes
            if r["MODEL"] == "9"
        ]
    )
    mapping = {"econ_aircraft_mapping": [], "econ_mapping_revision": []}
    _mapping(mapping, source, aircraft)
    workload = build_workload(MODELS, PROFILE)
    return fx, source, mapping, aircraft, workload


def line_sources(inputs, line):
    fx, source, mapping, aircraft, workload = inputs
    selected = {line: aircraft[line]}
    model = MODELS[line]
    slate = replace(workload, models={line: model}, templates={model: workload.templates[model]})
    rows = {
        name: []
        for name in (
            "master_task_list",
            "flow_budget",
            "pnet_dag",
            "neo_graph_rework",
            "rework_classification",
            "buyoff_plan",
            "soi_cert_requirements",
            "inspection_holds",
            "cs_windows",
            "cday_op_plan",
            "etracs_active",
            "part_events",
        )
    }
    rows.update(mapping)
    rows["scope_receipt"] = [r for r in source["scope_receipt"] if r["LINE_NUMBER"] in (None, line)]
    targets = _calendar(rows, source, selected, PROFILE, TRIAL_STATIONS)
    _populate(rows, source, selected, slate, targets, TRIAL_STATIONS)
    # _populate sees only one line. Reinstate the two fleet-relative conditions.
    jobs = rows["master_task_list"]
    if line == NUMBERS[-1]:
        hold = next(
            i for i, r in enumerate(jobs) if r["CURRENT_CONTROL_STATION"] == str(TRIAL_STATIONS[-1])
        )
        jobs[hold]["SHOP_ORDER_STATUS"] = "ON HOLD"
        rows["buyoff_plan"][hold]["SHOP_ORDER_STATUS"] = "ON HOLD"
    if line == NUMBERS[-2]:
        _shortage(rows, source, line, model, jobs[0]["SHOP_ORDER_IDENTIFIER"], 1)
    docs = dict(fx.datasets)
    for name, records in rows.items():
        docs[name] = {
            **docs[name],
            "rows": records,
            "receipt": {**docs[name]["receipt"], "certified_empty": not records},
        }
    return replace(fx, size=1, datasets=docs)


def capture(fx, folder, params, line):
    cfg, policies = params
    scenario = "scale"
    fx.write(folder / "fixtures" / "inputs" / scenario)
    store = FixtureStore(folder / "journal")
    sources = Sources(store, clock=FixedClock(fx.cutoff))
    deps = acq.Dependencies(replace(cfg, app_root=folder), policies, sources, Snapshots(store))
    request = acq.AcquireRequest(
        "fixture",
        cfg.scope_key,
        fx.cutoff,
        content_sha256(("scale-v1", line, PROFILE.parameters(), tuple(MODELS.items()))),
        scenario=scenario,
    )
    handle = acq.begin_or_replay(request, fx.cutoff, sources, deps=deps)
    zone = site_timezone(deps.policy)
    tz = TimezonePolicy.from_settings(cfg.source_timezone_map_json, zone, zone)
    handle.tz = tz
    expected = acq.capture_all(handle, acq._reader(handle), acq.REGISTRY, None, tz, retain_rows=False)
    run = sources.read_run(handle.run_id)
    handle.run = run
    journal = read_journal(run, sources)
    check(expected == {k: (v.content_sha, v.status) for k, v in journal.captures.items()}, "journal")
    check(acq.run_rejection(handle, journal.captures, None) is None, "run rejection")
    check(
        len(run.datasets) == 46 and all(v.captured and not v.errors for v in journal.captures.values()),
        "incomplete",
    )
    return AdmissionContext(run, journal.captures, deps.policy, policies, cfg, tz, run.cutoff, run.mode)


def sample(inputs, params, line):
    timings = {}
    wall = perf_counter_ns()
    cpu = process_time_ns()

    def tick(label):
        nonlocal wall, cpu
        now = perf_counter_ns()
        cycles = process_time_ns()
        timings[label] = [now - wall, cycles - cpu]
        wall, cpu = now, cycles

    with TemporaryDirectory(dir=CACHE) as tmp:
        fx = line_sources(inputs, line)
        tick("source")
        ctx = capture(fx, Path(tmp), params, line)
        disk = sum(p.stat().st_size for p in Path(tmp).rglob("*") if p.is_file())
        check(disk < SCRATCH, "scratch")
        del fx
    tick("capture_readback")
    result = admit(ctx)
    check(result.reconciliation.ok and set(result.census.lines) == {line}, "census")
    tick("admit")
    snap = build_snapshot(result, max_bytes=LIMIT)
    tick("v1")
    root = direct.document(snap, ctx.run)
    wire, stats = direct.pack(root, len(snap.payload.raw), snap.content_sha)
    tick("pack")
    restored = base.unpack(wire, snap.payload.raw, snap.content_sha)
    tick("read")
    return snap, ctx, wire, stats, restored, timings, disk


def inspect_line(inputs, params, line):
    started = perf_counter_ns()
    cpu = process_time_ns()
    snap, ctx, wire, stats, restored, timings, disk = sample(inputs, params, line)
    jobs = snap.census.by_id
    ids = stats["typed_digest_counts"]
    topology = snap.sections["graph"].topology
    edges = snap.sections["graph"].edges
    nodes = snap.sections["phases"]
    position = {ident: i for i, ident in enumerate(topology.order)}
    check(
        position.keys() == jobs.keys() and len(jobs) == ids["JOB-"] == 7500 and not topology.cycles,
        "inventory",
    )
    check(
        all(j.key.line == line and j.model == str(MODELS[line]) for j in jobs.values()),
        "line membership",
    )
    repairs = {r.child_job: r.root_job for r in topology.rework_links}
    check(
        len(repairs) == 3000
        and all(
            jobs[child].is_rework
            and jobs[child].parent_soi == jobs[parent].key.native_id
            and child in topology.hard_preds[parent]
            for child, parent in repairs.items()
        ),
        "rework",
    )
    check(
        all(
            e.line == line and position[e.pred_job] < position[e.succ_job] and e.hard
            for e in topology.edges
        ),
        "job dependency",
    )
    anchors = {p.id for p in nodes}
    check(
        len(nodes) == len(anchors) == ids["PHS-"] == 15008
        and all(p.line == line and p.job in jobs for p in nodes),
        "phase",
    )
    releases = {m.id for m in snap.sections["graph"].release_milestones}
    check(
        len(edges) == ids["EDG-"]
        and all(
            e.hard
            and e.succ in anchors
            and (e.pred in releases if e.rule == "PART_RELEASE" else e.pred in anchors)
            for e in edges
        ),
        "phase edges",
    )
    sources = {d.id: d for d in ctx.run.datasets}
    references = 0
    for e in edges:
        for ref in e.evidence:
            d = sources[ref.dataset_id]
            check(0 <= ref.ordinal < d.rows_captured and ref.content_sha == d.content_sha, "provenance")
            references += 1
    econ = snap.sections["economics"][line]
    check(
        econ.minor_model == MODELS[line]
        and econ.daily_rate_cents is not None
        and econ.due_minute is not None,
        "price or due missing",
    )
    check(
        restored == {"restored_bytes": len(snap.payload.raw), "restored_sha256": snap.content_sha},
        "restore",
    )
    model = MODELS[line]
    active = Counter(e.rule for e in edges)
    shared = (
        "shift_roster",
        "mechanic_certs",
        "econ_aircraft_mapping",
        "econ_mapping_revision",
        "econ_rate_table",
        "econ_term",
        "duration_episodes",
    )
    elapsed = [perf_counter_ns() - started, process_time_ns() - cpu]
    meta = {
        "line": line,
        "model": model,
        "source_run_id": snap.source_run_id,
        "policy_id": snap.policy_id,
        "dataset_count": len(sources),
        "source_sha": content_sha256(ctx.run.datasets),
        "shared_sha": {name: ctx.captures[name].content_sha for name in shared},
        "template_sha": ctx.captures["pnet_dag"].content_sha,
        "counts": dict(snap.counts),
        "gaps": dict(snap.gaps_summary),
        "phases": len(nodes),
        "phase_edges": len(edges),
        "rules": dict(active),
        "job_edges": len(topology.edges),
        "rework": len(repairs),
        "edge_provenance_refs": references,
        "estimated_price": "MODEL_RATE_ESTIMATE" in econ.reasons,
        "wire_bytes": len(wire),
        "wire_sha": base.digest(wire),
        "v1_bytes": len(snap.payload.raw),
        "v1_sha": snap.content_sha,
        "event_count": stats["event_count"],
        "timing_pairs_ns": timings,
        "line_wall_cpu_ns": elapsed,
        "journal_and_input_bytes": disk,
    }
    (CACHE / f"{line}.wire").write_bytes(wire)
    return meta


def main():
    first, last = map(int, sys.argv[1:3])
    check(first in NUMBERS and last in NUMBERS and first <= last, "range")
    work_limits(first)
    start = perf_counter_ns()
    cycles = process_time_ns()
    cfg = load_settings({})
    params = cfg, load_policy_set(cfg)
    inputs = prepare()
    for line in range(first, last + 1):
        meta = inspect_line(inputs, params, line)
        gc.collect()
        meta["worker"] = {
            "first": first,
            "pid_initial_monotonic_ns": start,
            "cumulative_wall_ns": perf_counter_ns() - start,
            "cumulative_cpu_ns": process_time_ns() - cycles,
            "peak_rss_kib": resource.getrusage(resource.RUSAGE_SELF).ru_maxrss,
            "core": min(os.sched_getaffinity(0)),
            "nice": os.nice(0),
        }
        (CACHE / f"{line}.json").write_text(json.dumps(meta, sort_keys=True))
        print(
            line,
            meta["wire_bytes"],
            meta["line_wall_cpu_ns"],
            meta["worker"]["peak_rss_kib"],
            flush=True,
        )


if __name__ == "__main__":
    main()
