"""Challenge the first-opening experiment and pin the paired decision receipts."""

from collections import Counter
from dataclasses import replace
from hashlib import sha256
from importlib import import_module
from pathlib import Path
from unittest.mock import patch

import pytest

from focus.codec import strict_loads
from focus.engine.defense import defense_for
from focus.engine.max.optimizer.greedy import DecodeResult
from focus.engine.max.optimizer.orchestrator import _finalize, solve
from focus.engine.max.optimizer.slots import Bounds, SlotSearch
from focus.engine.model import EngineContext
from tests.unit.test_commitments import _plan, _row
from tests.unit.test_decoder import _decode, small
from tests.unit.test_engine_context import S1, _phase, snapshot

__all__ = ["small", "snapshot"]
study = import_module("evidence.30.feasible_next.compare")
HERE = Path(__file__).parent
OPTIONS = {"clock": lambda: 0, "max_moves": 0, "max_repairs": 0, "solver_enabled": False}


@pytest.fixture
def probe(small):
    ctx = EngineContext.from_snapshot(small)
    phase = _phase(ctx, 1301, "A1")
    old = _decode(ctx).placements[phase.id]
    first = ctx.shifts[S1].regular_windows[0][0]
    assert old.start == first and not old.committed
    bounds = Bounds(first, first, None, None)
    result = DecodeResult(ctx.new_ledger())
    search = study.FirstOpening(ctx, result, False, neutral={phase.id: old}, counts=Counter())
    return search, phase, old, bounds


def test_first_opening_selects_a_fresh_crew(probe):
    search, phase, old, bounds = probe
    search.neutral[phase.id] = replace(old, crew=("unqualified",))
    booking, reason = search.find(
        phase, replace(bounds, last=old.start, latest=old.end), old.assignment_id
    )
    assert not reason and booking.segments == old.segments and booking.crew == old.crew
    assert search.counts == {"same_time": 1, "different_crew": 1}


def test_all_four_bounds_and_stale_proposals(probe):
    search, phase, old, bounds = probe
    for limit in (
        replace(bounds, start=old.start + 1),
        replace(bounds, end=old.end + 1),
        replace(bounds, last=old.start - 1),
        replace(bounds, latest=old.end - 1),
    ):
        assert search.opening(phase, limit, old.assignment_id) is None
    for prior in (
        replace(old, committed=True),
        replace(old, assignment_id="unrelated"),
        replace(old, start=old.start + 1),
        replace(old, pool_id="different"),
        replace(old, shift_id="later"),
        replace(old, segments=()),
    ):
        search.neutral[phase.id] = prior
        assert search.opening(phase, bounds, old.assignment_id) is None
    assert not search.ledger.bookings()


def test_cross_shift_duty_retries_the_full_search(probe):
    search, phase, old, bounds = probe
    ordinary = SlotSearch(search.ctx, DecodeResult(search.ctx.new_ledger()), False)
    for choice in (ordinary, search):
        choice.ledger.add_locked(
            "carry", old.crew[0], old.start - 10, old.start + 30, "TOOL", 1302, "previous", None
        )
    trial = search.find(phase, bounds, old.assignment_id)
    assert trial[0].segments[0][0] == old.start + 30
    assert trial == ordinary.find(phase, bounds, old.assignment_id)
    assert search.counts == {"probe_failed": 1, "ordinary_search": 1}
    assert search.ledger.all_items() == ordinary.ledger.all_items()


def test_commitments_stay_on_the_normal_path(snapshot):
    ctx = EngineContext.from_snapshot(snapshot)
    prior = _plan(ctx, [_row(1), _row(2, wall="08:00"), _row(3, soi="DEMO-1301-DONE1")])
    defense = defense_for(ctx, prior)
    _, expected, checked = solve(ctx, defense=defense, **OPTIONS)
    trial = study.Study(EngineContext.from_snapshot(snapshot), defense=defense, **OPTIONS)
    trial.arm, trial.times, trial.counts = "first", [], Counter()
    with patch.object(study, "FirstOpening", side_effect=AssertionError):
        _, actual, proof = _finalize(trial, trial.run(), None)
    assert not trial.counts and (actual, proof) == (expected, checked)
    assert proof.valid and proof.required_skips == 0 and not proof.violations
    assert proof.check_counts["E_COMMITMENT"] == 3
    assert {row.outcome for row in actual.commitment_results} == {"KEPT", "MERGED", "COMPLETED"}


def test_steering_still_protects_the_higher_rate_aircraft(small):
    ctx = EngineContext.from_snapshot(small)
    trial = study.Study(ctx, **OPTIONS)
    trial.arm, trial.times, trial.counts = "first", [], Counter()
    run, actual, proof = _finalize(trial, trial.run(), None)
    _, expected, checked = solve(EngineContext.from_snapshot(small), **OPTIONS)
    assert (actual, proof) == (expected, checked)
    assert proof.valid and proof.required_skips == 0 and not proof.violations
    assert run.best.summary.controllable_known_cents < run.baseline.summary.controllable_known_cents
    assert trial.counts["ordinary_search"] > 0


def test_measured_runs_match_both_original_candidates_and_proofs():
    data = strict_loads((HERE / "results.json").read_bytes())
    original = strict_loads((HERE.parent / "collection_next/denser.json").read_bytes())
    assert sha256((HERE / "compare.py").read_bytes()).hexdigest() == data["driver_sha"]
    assert data["synthetic"] and not data["published"]
    assert not data["solver"] and data["max_moves"] == data["max_repairs"] == 0
    assert data["hardware"]["vcpu"] == 1 and data["address_limit"] == 2 << 30
    for key in ("cut", "snapshot", "spec", "fleet", "policy"):
        assert data[key] == original[key]
    for run, expected in zip(data["trials"], original["trials"], strict=True):
        assert run["purpose"] == expected["purpose"]
        assert run["facts"] == expected["facts"]
        facts, info = run["facts"], run["profile"]
        assert facts["violations"] == facts["required_skips"] == 0
        assert facts["checks"]["V2"] == 43229 and facts["checks"]["E_INVENTORY"] == 11588
        assert facts["checks"]["E_ECONOMICS"] == 50 and len(facts["retained"]) == 2
        assert facts["checks"]["E_COMMITMENT"] == 0
        if run["purpose"] == "EXECUTABLE":
            assert info["improved"] == "travel_plus_wait_minutes"
            assert len(info["unknown_lines"]) == facts["unpriced"] == 40
            expected_probes = (4397, 560, 247)
        else:
            assert info["improved"] == "controllable_known_cents"
            assert info["base_cents"] == {"num": 1091523929657, "den": 1584}
            assert info["best_cents"] == facts["known_cents"] == {"num": 2146318832759, "den": 3168}
            assert not info["unknown_lines"] and not facts["unpriced"]
            expected_probes = (4647, 1529, 696)
        assert [r["arm"] for r in run["samples"]] == list(study.ORDER)
        control = run["samples"][0]
        for row in run["samples"]:
            engine, probes = row["engine"], row["probes"]
            assert engine["protocol"] == 3 and engine["used"] == "native" and engine["fallbacks"] == 0
            assert 0 < row["peak_rss_kib"] * 1024 < data["address_limit"]
            assert len(row["decode_cpu_wall_ns"]) == 2
            for i, key in enumerate(("cpu_ns", "wall_ns")):
                assert 0 < sum(pair[i] for pair in row["decode_cpu_wall_ns"]) < row[key]
            if row["arm"] == "ordinary":
                assert not probes and row["attempts"] == info["bookings"]
                assert engine == control["engine"]
                continue
            assert (
                tuple(probes[k] for k in ("same_time", "different_crew", "probe_failed"))
                == expected_probes
            )
            assert probes["same_time"] + probes["ordinary_search"] == info["bookings"]
            assert engine["calls"]["rust"] + probes["same_time"] == control["engine"]["calls"]["rust"]
            assert row["attempts"] == control["attempts"] + probes["probe_failed"]


def test_repeated_placement_scope_and_samples():
    data = strict_loads((HERE / "repeat.json").read_bytes())
    assert sha256((HERE / "repeat.py").read_bytes()).hexdigest() == data["driver_sha"]
    assert sha256((HERE / "results.json").read_bytes()).hexdigest() == data["paired_sha"]
    assert [r["purpose"] for r in data["trials"]] == ["EXECUTABLE", "FORECAST"]
    for group in data["trials"]:
        assert len(bytes.fromhex(group["state_sha"])) == 32
        assert [r["arm"] for r in group["samples"]] == list(study.ORDER) * 3
        assert all(row["cpu_ns"] > 0 and row["wall_ns"] > 0 for row in group["samples"])


@pytest.mark.parametrize("mode", ["invalid_seed", "repair"])
def test_stale_seed_and_repair_require_ordinary_search(small, mode):
    opt = study.Study(EngineContext.from_snapshot(small), repair=(mode == "repair"), **OPTIONS)
    opt.arm, opt.times, opt.counts = "first", [], Counter()
    gate = opt._gate

    def checked(run, ev, path):
        return None if path == "neutral_seed" else gate(run, ev, path)

    with (
        patch.object(opt, "_gate", checked),
        patch.object(study, "FirstOpening", side_effect=AssertionError),
    ):
        run, _, proof = _finalize(opt, opt.run(), None)
    assert not opt.counts and proof.valid and not proof.violations and proof.required_skips == 0
    assert run.stages[0].accepted == (mode == "repair")


def test_worker_with_no_incumbent_also_uses_unmodified_search(small):
    ctx = EngineContext.from_snapshot(small)
    defense = defense_for(ctx, None, status="NO_INCUMBENT")
    opt = study.Study(ctx, defense=defense, **OPTIONS)
    opt.arm, opt.times, opt.counts = "first", [], Counter()
    with patch.object(study, "FirstOpening", side_effect=AssertionError):
        _, actual, proof = _finalize(opt, opt.run(), None)
    _, expected, checked = solve(EngineContext.from_snapshot(small), defense=defense, **OPTIONS)
    assert proof.valid and not proof.required_skips and not proof.violations
    assert not opt.counts and (actual, proof) == (expected, checked)
