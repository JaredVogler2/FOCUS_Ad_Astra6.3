"""Evaluate illustrative RELEASE times against a replayed cut. No scheduling here."""

from dataclasses import replace
from fractions import Fraction
from importlib import import_module
from pathlib import Path
from tempfile import TemporaryDirectory
from types import SimpleNamespace

from focus.clock import FixedClock
from focus.codec import canonical_bytes, strict_loads
from focus.config import load_settings
from focus.data import projections
from focus.data.acquisition import AcquireRequest, Dependencies, acquire_admit
from focus.data.fixture_store import FixtureStore
from focus.data.snapshot_builder import rebuild_from_run
from focus.data.snapshot_store import Snapshots
from focus.data.source_store import Sources
from focus.economics.evaluator import (
    JobDisposition,
    JobRelease,
    aircraft_completions,
    line_costs,
    objective_status,
    summarize,
)
from focus.economics.registry import EconomicsRegistry
from focus.policy import load_policy_set
from focus.timebase import to_minute
from focus.valuation.criticality import aircraft_criticality, report
from tools.demo_economics import mapping_rows

base = import_module("evidence.13.crew_cut")
CUT = base.CUT
LINE_TABLE = "focus.SnapshotAircraftEconomics"
SUMMARY = "focus.SnapshotEconomicsSummary"


def expand(source, target, count):
    base._expand(source, target, count)
    path = target / "master_task_list.json"
    document = strict_loads(path.read_bytes())
    jobs = document["rows"]
    pairs = sorted(
        {(j["CUSTOMER_CODE"], j["MINOR_MODEL_IDENT"]) for j in jobs if j["LINE_NUMBER"] < 1307}
    )
    # Cycle the synthetic register's explicit pairs across additional aircraft.
    for job in jobs:
        if (line := job["LINE_NUMBER"]) >= 1307:
            job["CUSTOMER_CODE"], job["MINOR_MODEL_IDENT"] = pairs[(line - 1307) % len(pairs)]
    path.write_bytes(canonical_bytes(document))
    mappings = {(j["LINE_NUMBER"], j["CUSTOMER_CODE"], int(j["MINOR_MODEL_IDENT"])) for j in jobs}
    assert len(mappings) == count
    for name, rows in mapping_rows(mappings).items():
        path = target / (name + ".json")
        document = strict_loads(path.read_bytes())
        document["rows"] = rows
        path.write_bytes(canonical_bytes(document))


def load_cut(root, count):
    cfg = load_settings({})
    policies = load_policy_set(cfg)
    store = FixtureStore(root)
    sources = Sources(store, clock=FixedClock(CUT))
    req = AcquireRequest("fixture", cfg.scope_key, CUT, f"economics-fleet-v1-{count}")
    with TemporaryDirectory() as tmp:
        relative = Path("fixtures/inputs") / req.scenario
        expand(cfg.app_root / relative, Path(tmp) / relative, count)
        deps = Dependencies(replace(cfg, app_root=Path(tmp)), policies, sources, Snapshots(store))
        result = acquire_admit(req, deps)
    assert result.outcome in ("PROMOTED", "ALREADY_ADMITTED"), result
    snap = rebuild_from_run(
        result.run_id, sources, deps.policy, req.code_ref, settings=cfg, policy_set=policies
    )
    assert snap.id == result.snapshot_id and snap.payload.raw == deps.snapshots.get(snap.id).payload.raw
    base._check_capture(sources, snap)
    assert snap.cutoff == CUT and not snap.sections["workforce"].attendance
    rows = projections.projection_rows(snap)
    manifest = projections.projection_manifest(rows)
    assert (
        manifest.sha256
        == strict_loads(sources.read_evidence(result.run_id).manifest)["snapshot"][
            "projection_manifest_sha"
        ]
    )
    deps.snapshots.verify(snap.id, manifest)
    assert len(rows[LINE_TABLE]) == rows[SUMMARY][0]["PricedKnown"] == count
    econ_rows = projections.projection_fixture_rows({k: rows[k] for k in (LINE_TABLE, SUMMARY)})
    return snap, policies, econ_rows, manifest.sha256


def evaluate(count):
    with TemporaryDirectory() as tmp:
        s, policies, econ_rows, sha = load_cut(Path(tmp), count)
    economics = s.sections["economics"]
    registry = EconomicsRegistry(economics, s.policy)
    disps, releases = {}, {}
    offsets = {1301: 1, 1302: 360, 1303: 2160, 1304: -1440, 1305: -720}
    for key, job in s.census.by_id.items():
        line = job.key.line
        if s.dispositions[key] == "VERIFIED_COMPLETE":
            disps[key] = JobDisposition("VERIFIED_COMPLETE")
        elif s.dispositions[key] != "ADMITTED":
            assert job.key.native_id == "DEMO-1306-TST6B"
            reason = next(
                g.code for g in s.gaps if g.entity_key == key and g.effect.startswith("BLOCKS_")
            )
            disps[key] = JobDisposition("BLOCKED", reason)
            releases[key] = JobRelease(None, False, reason)
        else:
            candidate = economics[line].due_minute + offsets.get(line, 0)
            disps[key] = JobDisposition("CONDITIONAL" if line == 1305 else "SCHEDULED")
            releases[key] = JobRelease(candidate, line == 1305)
    comps = aircraft_completions(s.census.by_id.values(), s.dispositions, releases, s.census.lines)
    costs = line_costs(registry, comps, to_minute(CUT))
    summary = summarize(costs)
    assert summary.unknown_lines == {1306} and summary.conditional_lines == {1305}
    assert summary.controllable_known_cents == Fraction(8437207 + 5526443 * 360 + 7596007 * 2160, 1440)
    assert summary.unavoidable_known_cents == 0
    obj = objective_status(
        SimpleNamespace(purpose="FORECAST", completions=comps, costs=costs, dispositions=disps), s, CUT
    )
    assert (
        obj["cost_known"] == count - 1
        and obj["rate_known"] == count
        and obj["cost_steering"] == "partial"
    )
    criticality = report(aircraft_criticality(costs, comps, CUT, grading_policy=policies.grading))
    return {
        "purpose": "Synthetic cost evaluation using illustrative release times only. No scheduler, feasibility or publication claim.",
        "snapshot": s.id,
        "source_run": s.source_run_id,
        "cutoff": s.cutoff,
        "verified_projection_manifest_sha256": sha,
        "jobs": len(disps),
        "attendance_marks": 0,
        "s07": econ_rows,
        "objective": obj,
        "criticality": criticality,
        "known_controllable_cents": summary.controllable_known_cents,
        "known_unavoidable_cents": summary.unavoidable_known_cents,
        "lines": [{"completion": comps[k], "cost": costs[k]} for k in sorted(costs)],
    }


if __name__ == "__main__":
    for count in (6, 50):
        result = evaluate(count)
        out = Path(__file__).with_name(f"cost-{count}.json")
        out.write_bytes(canonical_bytes(result) + b"\n")
        print(count, result["objective"], result["known_controllable_cents"])
