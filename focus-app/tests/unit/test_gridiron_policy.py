"""Stage 24. Exercise all 60 projected settings, semantic guards and optional imports."""

import sys
from collections.abc import Mapping
from dataclasses import FrozenInstanceError, replace
from decimal import Decimal, localcontext

import pytest

from focus.cli import gridiron_policy_projection
from focus.config import load_settings
from focus.gridiron.policy import GridironPolicy, gridiron_policy_errors
from focus.policy import load_policy_set
from focus.retention import run
from tests.integration.test_pipeline_retention import _services


@pytest.fixture(scope="module")
def bundle():
    return load_policy_set(load_settings({})).gridiron


@pytest.fixture(scope="module")
def policy(bundle):
    return GridironPolicy.from_values(bundle.values)


def _same(actual, expected):
    if isinstance(expected, Mapping):
        assert actual.keys() == expected.keys()
        for name, value in expected.items():
            _same(actual[name], value)
    elif isinstance(expected, tuple):
        assert isinstance(actual, tuple)
        for a, e in zip(actual, expected, strict=True):
            _same(a, e)
    elif isinstance(expected, str) and expected.removeprefix("-").replace(".", "", 1).isdigit():
        assert type(actual) is Decimal and actual.as_tuple() == Decimal(expected).as_tuple()
    else:
        assert type(actual) is type(expected) and actual == expected


def test_all_keys_are_typed_and_exact(bundle, policy):
    assert len(bundle.values) == 60
    for key, row in bundle.values.items():
        name = key.removeprefix("gridiron.").replace(".", "_")
        _same(getattr(policy, name), row.value)
    assert gridiron_policy_errors(policy) == []
    assert policy.policy_id is None
    assert GridironPolicy.from_policy(bundle) == replace(policy, policy_id="GPO-" + bundle.content_sha)
    with pytest.raises(FrozenInstanceError):
        policy.enabled = False
    with pytest.raises(TypeError):
        policy.positions_fit_weights["QB"]["PLAYBOOK"] = Decimal(1)
    with pytest.raises(TypeError):
        policy.sim_ranges["tick_seconds"]["incomplete"] = (0, 0)


def test_missing_unknown_or_mistyped_key_rejected(bundle):
    values = dict(bundle.values)
    del values["gridiron.player_cards.opt_in_required"]
    for malformed in (values, {**values, "gridiron.extra": bundle.values["gridiron.enabled"]}):
        with pytest.raises(ValueError, match="GRIDIRON_POLICY_INVALID"):
            GridironPolicy.from_values(malformed)
    with pytest.raises(ValueError, match="GRIDIRON_POLICY_REQUIRED"):
        GridironPolicy.from_policy(load_policy_set(load_settings({})).grading)
    for key, bad in (
        ("gridiron.enabled", 1),
        ("gridiron.season.playoff_franchises", False),
        ("gridiron.ratings.initial", "NaN"),
        ("gridiron.ratings.initial", 70.0),
        ("gridiron.sim.probabilities", {"sack": {"base": True}}),
        ("gridiron.sim.ranges", {"a": [1, 2, 3]}),
        ("gridiron.positions.fit_weights", {"QB": {"PLAYBOOK": 0.1}}),
    ):
        with pytest.raises(ValueError, match="GRIDIRON_POLICY_INVALID"):
            GridironPolicy.from_values({**bundle.values, key: replace(bundle.values[key], value=bad)})


def test_confirmation_requires_independent_owner_decisions(bundle, policy):
    assert policy.enabled and not policy.live_confirmed
    assert not policy.player_cards_confirmed and not policy.individual_leaderboard_confirmed
    values = dict(bundle.values)
    switch, cards = "gridiron.enabled", "gridiron.player_cards.enabled"
    values[switch] = replace(values[switch], authority="owner_decision")
    values[cards] = replace(values[cards], value=True)
    blocked = GridironPolicy.from_values(values)
    assert blocked.live_confirmed and not blocked.player_cards_confirmed
    assert "player_cards_enabled" in gridiron_policy_errors(blocked)
    values[cards] = replace(values[cards], authority="owner_decision")
    approved = GridironPolicy.from_values(values)
    assert approved.player_cards_confirmed and not approved.individual_leaderboard_confirmed
    assert gridiron_policy_errors(approved) == []


@pytest.mark.parametrize(
    ("field", "invalid"),
    (
        ("season_regular_weeks", 0),
        ("season_regular_weeks", 53),
        ("season_playoff_franchises", 1),
        ("season_playoff_franchises", False),
        ("week_evidence_lag_hours", 8),
        ("worker_max_attempts", 4),
        ("worker_max_attempts", 0),
        ("sim_max_plays", 199),
        ("retention_player_evidence_days", 29),
        ("retention_replay_days", 89),
        ("criticality_weighting", True),
        ("labor_efficiency_measures", True),
        ("player_cards_opt_in_required", False),
        ("player_cards_visibility", "PUBLIC"),
        ("lineup_allow_two_way", "ALWAYS"),
        ("individual_leaderboard_enabled", True),
        ("ratings_initial", Decimal("NaN")),
        ("player_attributes", ("DRIVE",)),
        ("positions_fit_weights", {}),
    ),
)
def test_semantic_invalid(policy, field, invalid):
    assert field in gridiron_policy_errors(replace(policy, **{field: invalid}))


def test_edges_inclusive(policy):
    for n in (0, 2, 4):
        candidate = replace(
            policy,
            season_regular_weeks=52 if n else 1,
            season_playoff_franchises=n,
            week_evidence_lag_hours=9,
            worker_max_attempts=3,
            sim_max_plays=200,
            retention_player_evidence_days=30,
            retention_replay_days=90,
        )
        assert gridiron_policy_errors(candidate) == []


@pytest.mark.parametrize(
    "field", ("attributes_weights_overall", "units_offense", "units_defense", "player_weights_overall")
)
def test_unavailable_or_inexact_weights_rejected(policy, field):
    original = getattr(policy, field)
    with localcontext() as ctx:
        ctx.prec = 2
        assert gridiron_policy_errors(policy) == []
        first = next(iter(original))
        # Increasing a weight by far less than context precision still breaks exact unity.
        changed = {**original, first: Decimal(str(original[first]) + "000000000000000000000001")}
        for weights in ({**original, "SPEED": Decimal("0.1")}, changed):
            assert field in gridiron_policy_errors(replace(policy, **{field: weights}))


def test_each_position_fit_must_validate(policy):
    for name, vector in policy.positions_fit_weights.items():
        bad = {**policy.positions_fit_weights, name: {**vector, "PLAYBOOK": Decimal("-0.1")}}
        assert "positions_fit_weights" in gridiron_policy_errors(
            replace(policy, positions_fit_weights=bad)
        )


def test_formation_must_work_with_avatar_squad(policy):
    offense = {**policy.lineup_formation["OFFENSE"], "QB": 2, "OL": 4}
    bad = {**policy.lineup_formation, "OFFENSE": offense}
    assert "lineup_formation" in gridiron_policy_errors(replace(policy, lineup_formation=bad))


def test_signed_coefficients_are_not_probabilities(policy):
    probs = policy.sim_probabilities
    assert probs["sack"]["per_tenth"] < 0
    assert not gridiron_policy_errors(
        replace(policy, sim_probabilities={**probs, "pat": 1_000_000, "fumble": 0})
    )
    for update in (
        {"pat": False},
        {"pat": 1_000_001},
        {"touchback": -1},
        {"sack": {**probs["sack"], "min": 500, "max": 499}},
        {"completion": {**probs["completion"], "base": 1_000_001}},
    ):
        assert "sim_probabilities" in gridiron_policy_errors(
            replace(policy, sim_probabilities={**probs, **update})
        )
    for change in (
        {"sim_run_yards": {**policy.sim_run_yards, "min": 42, "max": 40}},
        {"sim_ranges": {**policy.sim_ranges, "completion_yards": (9, 8)}},
        {
            "sim_ranges": {
                **policy.sim_ranges,
                "tick_seconds": {**policy.sim_ranges["tick_seconds"], "punt_field_goal": (9, 8)},
            }
        },
    ):
        assert "sim_ranges" in gridiron_policy_errors(replace(policy, **change))


def test_optional_package_removed_preserves_retention(tmp_path, monkeypatch, bundle):
    services = _services(tmp_path / "with")
    expected = run(services, apply=True, key="same")
    monkeypatch.delitem(sys.modules, "focus.gridiron.policy")
    monkeypatch.delitem(sys.modules, "focus.gridiron")

    # Exclude all alternate package locations, including editable installs.
    class RemovedPackage:
        def find_spec(self, fullname, path, target=None):
            if fullname == "focus.gridiron":
                raise ModuleNotFoundError(name=fullname)

    monkeypatch.setattr(sys, "meta_path", [RemovedPackage(), *sys.meta_path])
    assert run(_services(tmp_path / "without"), apply=True, key="same") == expected
    with pytest.raises(ModuleNotFoundError):
        gridiron_policy_projection(bundle)
    key = "gridiron.retention.replay_days"
    malformed = replace(bundle, values={**bundle.values, key: replace(bundle.values[key], value=True)})
    with pytest.raises(ValueError, match="GRIDIRON_POLICY_INVALID"):
        gridiron_policy_projection(malformed, allow_retention_fallback=True)


def test_broken_installation_is_not_an_absent_package(monkeypatch, bundle):
    monkeypatch.setitem(sys.modules, "focus.gridiron.policy", None)
    with pytest.raises(ModuleNotFoundError):
        gridiron_policy_projection(bundle, allow_retention_fallback=True)
