"""Opt-in full-fidelity study: pytest -q tests/scoring_lab/full_tiny.py."""

from pathlib import Path

import pytest

from tools.scoring_lab.experiments import load_spec, simulate

pytestmark = pytest.mark.benchmark


@pytest.fixture(scope="module")
def tiny(tmp_path_factory):
    spec = load_spec(Path("tools/scoring_lab/specs/tiny.yaml"))
    (run,) = simulate(spec, tmp_path_factory.mktemp("full-tiny"), workers=1, rerun=True)
    return run


def test_simulation_deterministic(tiny):
    assert tiny["rerun_verified"]
    assert tiny["replay"]["facts_sha"] == tiny["facts_sha"]


def test_archetype_sanity(tiny):
    run = tiny
    assert not run["reduced_diagnostic"]
    assert run["audit"]["plans"] == 12
    behavior = run["audit"]["behavior"]
    assert behavior["passed"] is True, behavior
