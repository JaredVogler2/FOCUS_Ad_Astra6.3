"""Typed Gridiron policy reads for the immutable SQL policy projection."""

from dataclasses import dataclass

from focus.policy import Policy


@dataclass(frozen=True, slots=True)
class GridironPolicy:
    player_cards_enabled: bool
    individual_leaderboard_enabled: bool
    sim_engine_version: str
    retention_replay_days: int
    retention_player_evidence_days: int

    @classmethod
    def from_policy(cls, policy: Policy) -> "GridironPolicy":
        if policy.purpose != "GRIDIRON":
            raise ValueError("GRIDIRON_POLICY_REQUIRED")
        return cls(
            policy.bool("gridiron.player_cards.enabled"),
            policy.bool("gridiron.individual_leaderboard.enabled"),
            policy.str("gridiron.sim.engine_version"),
            policy.int("gridiron.retention.replay_days"),
            policy.int("gridiron.retention.player_evidence_days"),
        )
