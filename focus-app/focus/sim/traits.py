"""Independent random streams and optional crew behavior experiments (lab §5)."""

import itertools
from collections.abc import Sequence
from dataclasses import dataclass, fields, replace
from math import isfinite
from random import Random

from focus.codec import content_sha256


def stream(seed: int, name: str, *entity: object) -> Random:
    """Common random numbers across paired runs. Never seed by call order or run ID."""
    return Random(content_sha256((seed, name, *entity)))


def _validate(obj):
    for f in fields(obj):
        val = getattr(obj, f.name)
        if f.name in {
            "skip_selector",
            "backfill",
            "claim_behavior",
            "name",
            "pull_horizon_minutes",
            "idle_threshold_minutes",
        } or (val is None and f.name == "completion_target"):
            continue
        if (
            type(val) not in (int, float)
            or not isfinite(val)
            or (val <= 0 if f.name == "efficiency" else not 0 <= val <= 1)
        ):
            raise ValueError(f"INVALID_{f.name.upper()}")


@dataclass(frozen=True, slots=True)
class FloorSpec:
    duration_sigma: float = 0.15
    planned_absence: float = 0.03
    late_absence: float = 0.01
    part_slip: float = 0.15
    qa_reject: float = 0.04
    new_undated: float = 0.02
    dating: float = 0.4
    oos_work: float = 0.15
    oos_discretionary_share: float = 0.6
    deviation: float = 0.05
    pull_ahead: float = 0.35
    idle_threshold_minutes: int = 120
    pull_horizon_minutes: int = 600
    unannounced_slip: float = 0.5
    kit_shortage: float = 0.003
    upstream_defect: float = 0.35
    defect_found: float = 0.0

    def __post_init__(self):
        _validate(self)
        for n in (self.idle_threshold_minutes, self.pull_horizon_minutes):
            if type(n) is not int or n < 0:
                raise ValueError("INVALID_PULL_WINDOW")

    def typical(self):
        return TeamTraits(
            "TB12",
            deviation=self.deviation,
            pull_ahead=self.pull_ahead,
            oos_work=self.oos_work,
            oos_discretionary_share=self.oos_discretionary_share,
        )


@dataclass(frozen=True, slots=True)
class TeamTraits:
    name: str
    deviation: float = 0.0
    skip_share: float = 0.0
    skip_selector: str = "RANDOM"
    pull_ahead: float = 1.0
    backfill: str = "IN_SEQUENCE"
    oos_work: float = 0.0
    oos_discretionary_share: float = 1.0
    claim_behavior: str = "HONEST"
    quality_stop: float = 1.0
    efficiency: float = 1.0
    completion_target: float | None = None

    def __post_init__(self):
        _validate(self)
        if (
            self.skip_selector not in {"RANDOM", "HARDEST", "GATING"}
            or self.backfill not in {"IN_SEQUENCE", "ANY_AVAILABLE", "NONE"}
            or self.claim_behavior not in {"HONEST", "NEVER", "OVERCLAIM"}
        ):
            raise ValueError("INVALID_TEAM_TRAITS")


_DEFAULT = TeamTraits("TB0")
_PRESETS = (
    _DEFAULT,
    replace(_DEFAULT, name="TB1", pull_ahead=0.0, backfill="NONE"),
    replace(_DEFAULT, name="TB2", skip_share=0.27, skip_selector="HARDEST", backfill="ANY_AVAILABLE"),
    replace(_DEFAULT, name="TB3", skip_share=0.15, skip_selector="GATING", backfill="ANY_AVAILABLE"),
    replace(_DEFAULT, name="TB4", oos_work=0.5, backfill="ANY_AVAILABLE"),
    replace(_DEFAULT, name="TB5", claim_behavior="OVERCLAIM"),
    replace(_DEFAULT, name="TB6", claim_behavior="NEVER"),
    replace(_DEFAULT, name="TB7", completion_target=0.90),
    replace(_DEFAULT, name="TB8", quality_stop=0.0),
    replace(_DEFAULT, name="TB9", efficiency=0.7),
    replace(_DEFAULT, name="TB10", efficiency=1.3),
    replace(_DEFAULT, name="TB11", skip_share=0.15, backfill="ANY_AVAILABLE"),
    FloorSpec().typical(),
)
TRAITS = {t.name: t for t in _PRESETS}


def trait_by_name(name: str) -> TeamTraits:
    if name not in TRAITS:
        raise ValueError("UNKNOWN_TEAM_TRAITS")
    return TRAITS[name]


def mixed_assignment(
    team_sizes: dict[str, int], seeds: Sequence[int], cell_seed: int
) -> dict[tuple[int, str], TeamTraits]:
    order = list(_PRESETS)
    stream(cell_seed, "mixed_assignment").shuffle(order)
    teams = sorted(team_sizes, key=lambda t: (team_sizes[t], t))
    n, k = divmod(len(teams), 3)
    boundaries = [i * n + min(i, k) for i in range(4)]
    slots = (
        (seed, team) for a, b in itertools.pairwise(boundaries) for seed in seeds for team in teams[a:b]
    )
    return {slot: order[i % len(order)] for i, slot in enumerate(slots)}
