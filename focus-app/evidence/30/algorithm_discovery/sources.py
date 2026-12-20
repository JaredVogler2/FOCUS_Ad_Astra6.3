"""Build a sealed synthetic cut before either isolated method can see it."""

from datetime import datetime
from importlib import import_module
from pathlib import Path
from unittest.mock import patch

from focus.clock import FixedClock
from focus.codec import canonical_bytes, content_sha256, strict_loads
from focus.config import load_settings
from focus.data.fixture_store import FixtureStore
from focus.data.runtime_store import RuntimeRepositories
from focus.data.snapshot_store import Snapshots
from focus.data.source_store import Sources
from focus.engine.max.optimizer import orchestrator
from focus.policy import load_policy_set
from focus.runtime import build_services
from focus.simulation.benchmark_receipts import fleet_counts

PRIMARY = ("cold", "changed")
HOLDOUT = ("slack", "unmapped", "absent")
PURPOSES = ("EXECUTABLE", "FORECAST")


def require(ok, code):
    if not ok:
        raise ValueError(code)


def write(path, value):
    with path.open("xb") as output:
        output.write(canonical_bytes(value) + b"\n")


def manifest(snapshot, purpose):
    require(snapshot.namespace == "FIXTURE" and purpose in PURPOSES, "SYNTHETIC_ONLY")
    return {
        "snapshot": snapshot.id,
        "source": snapshot.source_run_id,
        "source_manifest": snapshot.source_manifest_sha,
        "content": snapshot.content_sha,
        "cutoff": snapshot.cutoff,
        "scope": snapshot.scope,
        "purpose": purpose,
        "policy": snapshot.policy.semantic_sha,
        "grading": snapshot.grading_policy.semantic_sha,
        "inventory": fleet_counts(snapshot),
        "accepted": snapshot.sections["incumbent"].get(purpose),
    }


def _steering(root, name):
    from tests.integration import test_economic_steering as steering

    original = steering._steering_cut

    def new_inputs(path):
        original(path)
        if name == "slack":
            file = path / "cs_windows.json"
            data = strict_loads(file.read_bytes())
            for row in data["rows"]:
                if row["LINE_NUMBER"] == 1302:
                    row["CS_OP_UNLOAD"] = "2026-10-24"
            file.write_bytes(canonical_bytes(data))

    with patch.object(steering, "_steering_cut", new_inputs):
        return steering.steering_context(
            root, missing_model=99 if name == "unmapped" else None
        ).snapshot


def _prior(root, name, purpose):
    from tests.integration.test_plan_repair import B1, _withdraw

    previous = import_module("evidence.17.previous_shift")

    def full_prior(ctx, **_fixture_options):
        # The demonstration normally seeds prior history with improvement disabled.
        # Obtain real synthetic history using the configured full solve instead.
        run, candidate, check = orchestrator.solve(ctx)
        require(
            check.valid
            and not check.required_skips
            and not check.violations
            and candidate.receipt["repeatable"]
            and run.stop_reason in {"MOVE_LIMIT", "NO_IMPROVING_MOVE"},
            "INCOMPLETE_PRIOR",
        )
        return run, candidate, check

    with patch.object(previous, "solve", full_prior):
        return previous.trial(
            root,
            purpose,
            late_part=name == "changed",
            change=_withdraw(B1) if name == "absent" else None,
        )


def freeze(root, name, purpose):
    require(name in PRIMARY + HOLDOUT and purpose in PURPOSES, "BAD_CASE")
    root.mkdir(mode=0o700, parents=True)
    prior = None
    if name in {"changed", "absent"}:
        trial = _prior(root, name, purpose)
        snap = trial.cut
        directory = trial.services.settings.scenario_id
        receipt = trial.candidate.receipt
        prior = {
            "id": trial.prior.id,
            "decision": receipt["decision_digest"],
            "moves": receipt["moves"],
            "stop": receipt["stop_reason"],
            "accepted": trial.previous_accepted_at,
            "assignments": content_sha256(trial.prior.assignments),
        }
        require(prior["id"] == snap.sections["incumbent"][purpose], "HISTORY_MISMATCH")
    else:
        snap = _steering(root, name)
        directory = "journal"
    data = {
        "synthetic": True,
        "case": name,
        "purpose": purpose,
        "directory": directory,
        "input": manifest(snap, purpose),
        "prior": prior,
    }
    write(root / "cut.json", data)
    return content_sha256(data)


def restore(root: Path, expected):
    data = strict_loads((root / "cut.json").read_bytes())
    require(data["synthetic"] is True and content_sha256(data) == expected, "CHANGED_SOURCE")
    cfg = load_settings({"FOCUS_RUNTIME_DIR": str(root.resolve()), "FOCUS_ROLE": "app"})
    require(
        cfg.mode == "fixture" and data["directory"] in {"journal", cfg.scenario_id}, "SYNTHETIC_ONLY"
    )
    store = FixtureStore(root / data["directory"])
    clock = FixedClock(datetime.fromisoformat(data["input"]["cutoff"]))
    snap = Snapshots(store).replay_scoped(
        cfg.scope_key,
        data["input"]["snapshot"],
        Sources(store, clock=clock),
        settings=cfg,
        policies=load_policy_set(cfg),
    )
    require(
        canonical_bytes(manifest(snap, data["purpose"])) == canonical_bytes(data["input"]),
        "CHANGED_INPUT",
    )
    services = build_services(cfg, repositories=RuntimeRepositories(store), clock=clock)
    return data, snap, services
