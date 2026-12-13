"""A shared roster and fifty aircraft, acquired through normal fixture capture at S1 minus 20."""

from dataclasses import replace
from datetime import timedelta
from pathlib import Path
from tempfile import TemporaryDirectory

from focus.clock import FIXTURE_CLOCK, FixedClock
from focus.codec import canonical_bytes, strict_loads
from focus.config import load_settings
from focus.data.acquisition import AcquireRequest, Dependencies, acquire_admit
from focus.data.fixture_store import FixtureStore
from focus.data.registry import REGISTRY
from focus.data.snapshot_builder import Snapshot, rebuild_from_run
from focus.data.snapshot_store import Snapshots
from focus.data.source_store import Sources
from focus.data.sourcetime import parse_datetime
from focus.engine.model import EngineContext
from focus.policy import load_policy_set

CUT = FIXTURE_CLOCK.now() - timedelta(minutes=20)
STAMP = CUT.isoformat().replace("+00:00", "Z")
# These synthetic producers deliver full snapshots as of the cut. A source receipt's
# capture time is separate evidence and never substitutes for producer coverage.
COVERED_SNAPSHOTS = frozenset(
    {
        "inspection_holds",
        "requirement_alternatives",
        "requirement_census",
        "rework_classification",
        "scope_receipt",
        "shift_roster",
        "work_progress",
    }
)
# Repeat the 1303 root with two holds, final QA and its NC + pickup rework.
# Keep the same people, calendars' dates, labor history, cert holdings and support capacity.
CLONE = {
    "master_task_list",
    "buyoff_plan",
    "flow_budget",
    "inspection_holds",
    "neo_graph_rework",
    "rework_classification",
    "scope_receipt",
    "soi_cert_requirements",
    "cday_op_plan",
    "cs_windows",
}


def _clone(row, line):
    result = {k: v.replace("1303", str(line)) if isinstance(v, str) else v for k, v in row.items()}
    result["LINE_NUMBER"] = line
    if "RECORD_KEY" in row:
        result["RECORD_KEY"] += (line - 1303) * 1000
    return result


def _expand(source, target, aircraft):
    target.mkdir(parents=True)
    for path in sorted(source.glob("*.json")):
        document = strict_loads(path.read_bytes())
        rows = document["rows"]
        receipt = document["receipt"]
        spec = REGISTRY[path.stem]
        receipt["captured_at_utc"] = STAMP
        if spec.name in COVERED_SNAPSHOTS:
            if spec.layer != "LANDING" or spec.feed_kind != "SNAPSHOT":
                raise ValueError(f"Unexpected producer contract for {spec.name}")
            receipt["covered_through_utc"] = STAMP
        elif spec.feed_kind == "EVENT" and parse_datetime(receipt["covered_through_utc"]) > CUT:
            # Retain original event timestamps. The demo covers events through 10:00 UTC,
            # but this earlier pull certifies only the portion through 09:40 UTC.
            receipt["covered_through_utc"] = STAMP
        # Base demo snapshot tables normally roll at 06:00 local. For this synthetic
        # pre-shift pull they refresh at 05:35. Leave actual/event timestamps alone
        # so the reader filters future attendance and exception marks itself.
        stamp = receipt["row_clock_column"]
        if stamp and spec.layer == "SOURCE" and not spec.cutoff_column:
            for row in rows:
                if row.get(stamp) == "2026-10-26T06:00:00":
                    row[stamp] = "2026-10-26T05:35:00"
        if path.stem in CLONE:
            seed = [row for row in rows if row.get("LINE_NUMBER") == 1303]
            if not seed:
                raise ValueError(f"Missing template rows in {path.stem}")
            rows.extend(_clone(row, line) for line in range(1307, 1301 + aircraft) for row in seed)
        (target / path.name).write_bytes(canonical_bytes(document))


def _check_capture(sources, snapshot):
    # Inspect the persisted input to catch any change in pre-shift filtering, even
    # when an event would not have changed the roster or the final disposition.
    suppressed = {"attendance_shift", "availability_exceptions"}
    names = COVERED_SNAPSHOTS | suppressed
    inputs = {r.dataset.name: r for r in sources.read_datasets(snapshot.source_run_id, names=names)}
    for name in suppressed:
        ds = inputs[name].dataset
        if ds.rows_captured != 0 or ds.receipt_status != "CERTIFIED_EMPTY":
            raise ValueError(f"Post-cut evidence retained in {name}")
    for name in COVERED_SNAPSHOTS:
        if inputs[name].source_max_load_utc != CUT:
            raise ValueError(f"Missing producer coverage for {name}")
    if any(
        gap.scope in {"RUN", "DATASET"} and gap.effect.startswith("BLOCKS_") for gap in snapshot.gaps
    ):
        raise ValueError("Incomplete pre-shift capture")


def load_cut(root: Path, aircraft: int = 50) -> Snapshot:
    if type(aircraft) is not int or aircraft < 6:
        raise ValueError("This cut includes the six base demo aircraft.")
    cfg = load_settings({})
    policies = load_policy_set(cfg)
    store = FixtureStore(root)
    sources = Sources(store, clock=FixedClock(CUT))
    request = AcquireRequest("fixture", cfg.scope_key, CUT, f"crew-fleet-v2-{aircraft}")
    with TemporaryDirectory() as tmp:
        relative = Path("fixtures/inputs") / request.scenario
        _expand(cfg.app_root / relative, Path(tmp) / relative, aircraft)
        deps = Dependencies(replace(cfg, app_root=Path(tmp)), policies, sources, Snapshots(store))
        result = acquire_admit(request, deps)
    if result.outcome not in ("PROMOTED", "ALREADY_ADMITTED"):
        raise RuntimeError((result.outcome, result.reject_code, result.reject_detail))
    # Regenerate from the immutable source run after deleting the input directory.
    snapshot = rebuild_from_run(
        result.run_id, sources, deps.policy, request.code_ref, settings=cfg, policy_set=policies
    )
    if (
        snapshot.id != result.snapshot_id
        or snapshot.payload.raw != deps.snapshots.get(snapshot.id).payload.raw
    ):
        raise ValueError("Snapshot replay mismatch")
    _check_capture(sources, snapshot)
    if (
        snapshot.cutoff != CUT
        or snapshot.sections["workforce"].attendance
        or set(snapshot.census.lines) != set(range(1301, 1301 + aircraft))
        or len(snapshot.census.jobs) != 19 + 3 * (aircraft - 6)
    ):
        raise ValueError("Unexpected pre-shift inventory")
    for line in (1303, *range(1307, 1301 + aircraft)):
        nc, pickup, parent = (
            snapshot.census.job_index[line, f"DEMO-{line}-{name}"] for name in ("NC3", "PU3", "ROOT3")
        )
        if snapshot.sections["graph"].topology.hard_preds.get(parent) != {nc, pickup} or any(
            snapshot.dispositions[j] != "ADMITTED" for j in (parent, nc, pickup)
        ):
            raise ValueError(f"Unexpected rework dependency or disposition on {line}")
    return snapshot


def _describe(snapshot):
    ctx = EngineContext.from_snapshot(snapshot)
    print(
        f"{snapshot.id} {snapshot.cutoff.isoformat()} aircraft={len(snapshot.census.lines)} "
        f"jobs={len(ctx.jobs)} phases={len(ctx.phases)} attendance=0"
    )
    shifts = [s for s in ctx.line_shifts(1303) if s.start >= ctx.cutoff_minute]
    print(f"1303 available={len(shifts)} shifts {shifts[0].id} to {shifts[-1].id}")
    for shift in shifts[:2]:
        end = max([shift.end, *(b for _, b in shift.ot_windows)])
        for phase in ctx.phases.values():
            if phase.line != 1303:
                continue
            for role in phase.role_demands:
                pool = ctx.pool_for(role.team, shift)
                members = ctx.pool_members(pool.id)
                n = sum(ctx.qualifies(p, role.bundle, shift.start, end) for p in members)
                print(
                    shift.id,
                    phase.key.job.native_id,
                    phase.kind,
                    role.team,
                    f"need={role.count} eligible={n}/{len(members)} cap={ctx.pool_caps[pool.id]}",
                )


if __name__ == "__main__":
    with TemporaryDirectory() as root:
        _describe(load_cut(Path(root)))
