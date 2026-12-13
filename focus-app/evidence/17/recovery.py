"""Exercise a rejected repair and the opportunity cost of a valid one on synthetic cuts."""

from dataclasses import fields, replace
from importlib import import_module
from pathlib import Path
from tempfile import TemporaryDirectory
from unittest.mock import patch

from focus.codec import canonical_bytes, content_sha256, strict_loads
from focus.engine.max.optimizer import orchestrator
from focus.engine.model import EngineContext

prepare = import_module("evidence.17.previous_shift").prepare


def earlier_release(folder, _prior):
    changes = {
        "etracs_active": ("USED_ON", "DEMO-1301-A1", "ETRAC_ECD", "2026-10-27"),
        "master_task_list": ("SHOP_ORDER_IDENTIFIER", "DEMO-1302-B1", "FIRST_AVAILABLE", None),
        "cs_windows": ("LINE_NUMBER", 1301, "CS_OP_UNLOAD", "2026-10-26"),
    }
    for dataset, (key, chosen, field, value) in changes.items():
        path = folder / (dataset + ".json")
        data = strict_loads(path.read_bytes())
        next(r for r in data["rows"] if r[key] == chosen)[field] = value
        path.write_bytes(canonical_bytes(data))


def remove_seat(candidate):
    """Damage the physical assignment after the PATH gates, then recompute its envelope."""
    target = next(
        a
        for a in candidate.assignments
        if a.phase.job.native_id == "DEMO-1301-A1" and a.phase.kind == "WORK"
    )
    assert len(target.crew) == 2
    payload = {
        f.name: getattr(candidate, f.name)
        for f in fields(candidate)
        if f.name not in candidate.__hash_exclude__
    }
    payload["assignments"] = tuple(
        replace(a, crew=a.crew[:1]) if a.id == target.id else a for a in candidate.assignments
    )
    digest = content_sha256(payload)
    return replace(candidate, id="CND-" + digest, sha=digest, **payload)


def run(root):
    options = {"max_moves": 0, "max_repairs": 0, "solver_enabled": False}
    services, _, snapshot = prepare(root / "rejected")
    ctx = EngineContext.from_snapshot(snapshot, "FORECAST")
    original = orchestrator.build_candidate
    before = services.repositories.heads(snapshot.scope)

    def damage(*args, **kwargs):
        candidate = original(*args, **kwargs)
        return remove_seat(candidate) if candidate.mode == "REPAIR" else candidate

    with patch.object(orchestrator, "build_candidate", damage):
        winner, valid, mode = orchestrator.plan(ctx, services, requested_mode="auto", **options)
    direct, check, _ = orchestrator.plan(ctx, services, requested_mode="full", **options)
    assert valid.valid and check.valid and mode.reason == "REPAIR_INVALID"
    assert winner.receipt["decision_digest"] == direct.receipt["decision_digest"]
    assert services.repositories.heads(snapshot.scope) == before
    rejected = winner.receipt["planning"]["repair_rejection"]
    assert any(v.code == "CREW_SIZE_MISMATCH" for v in rejected["rejections"][0]["sample"])
    services, _, snapshot = prepare(root / "earlier", shift=1, change=earlier_release)
    ctx = EngineContext.from_snapshot(snapshot, "FORECAST")
    daily, gate, decision = orchestrator.plan(ctx, services, requested_mode="auto", **options)
    drift = daily.receipt["planning"]["drift"]
    assert gate.valid and decision.reason == "FULL_SOLVE_SHIFT"
    assert drift["costs_comparable"] and drift["controllable_delta_cents"] > 0
    return {
        "synthetic": True,
        "rejected_repair": {
            "cause": "One seat deliberately removed from a crew of two after both PATH checks.",
            "snapshot": winner.snapshot_id,
            "planning": winner.receipt["planning"],
            "fallback_digest": winner.receipt["decision_digest"],
            "direct_full_digest": direct.receipt["decision_digest"],
            "fallback_validation": valid,
            "head_unchanged": True,
        },
        "earlier_release": {
            "snapshot": daily.snapshot_id,
            "planning": daily.receipt["planning"],
            "daily_validation": gate,
        },
    }


if __name__ == "__main__":
    with TemporaryDirectory() as directory:
        print(canonical_bytes(run(Path(directory))).decode())
