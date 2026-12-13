"""Bounded, deterministic proposals for whole-fleet redispatch (R15.7–R15.11)."""

from __future__ import annotations

from collections.abc import Callable, Iterable, Mapping, Sequence
from dataclasses import dataclass, field
from random import Random
from types import MappingProxyType
from typing import TYPE_CHECKING

from focus.policy import Policy, PolicyError

if TYPE_CHECKING:
    from focus.engine.model import EngineContext


def seed(policy: Policy) -> int:
    return policy.int("optimizer.seed")


def max_moves(policy: Policy) -> int:
    limit = policy.int("optimizer.max_neighborhood_moves")
    if limit < 0:
        raise PolicyError("POLICY_VALUE_FORBIDDEN", "optimizer.max_neighborhood_moves")
    return limit


@dataclass(frozen=True, slots=True)
class Move:
    kind: str
    jobs: tuple[str, ...]
    note: str = ""

    def __post_init__(self):
        object.__setattr__(self, "jobs", tuple(self.jobs))
        if (
            not self.jobs
            or self.kind not in {"swap", "boost", "line"}
            or (self.kind == "swap" and len(self.jobs) != 2)
            or (self.kind == "boost" and len(self.jobs) != 1)
            or len(set(self.jobs)) != len(self.jobs)
        ):
            raise ValueError("INVALID_SEARCH_MOVE")


class Competition:
    """An index of job memberships, never the quadratic list of peer pairs."""

    def __init__(self, team_jobs: Mapping[str | None, Iterable[str]]):
        # Unresolved role demands can occur on blocked jobs. They do not form
        # an additional team or make otherwise unrelated jobs competitors.
        groups = {
            team: tuple(sorted(set(team_jobs[team]))) for team in sorted(t for t in team_jobs if t)
        }
        self.teams = MappingProxyType({key: jobs for key, jobs in groups.items() if jobs})
        self.swaps = tuple(jobs for jobs in self.teams.values() if len(jobs) > 1)
        by_job = {}
        for team, jobs in self.teams.items():
            # Share the common one-team tuple across all members of that team.
            # A job with additional roles retains every competing team.
            singleton = (team,)
            for job in jobs:
                by_job[job] = by_job[job] + singleton if job in by_job else singleton
        self.by_job = MappingProxyType(by_job)

    def rivals(self, job: str):
        for team in self.by_job.get(job, ()):
            for rival in self.teams[team]:
                if rival != job:
                    yield rival

    def compete(self, first: str, second: str) -> bool:
        return first != second and any(
            t in self.by_job.get(second, ()) for t in self.by_job.get(first, ())
        )


@dataclass(frozen=True, slots=True)
class PriorityState:
    """Only change dispatch rank. The decoder still checks all dependencies and resources."""

    ranks: Mapping[str, int] = field(default_factory=dict)

    def __post_init__(self):
        object.__setattr__(self, "ranks", MappingProxyType(dict(self.ranks)))

    def rank(self, job: str) -> int:
        return self.ranks.get(job, 0)

    def apply(self, move: Move, peers: Competition) -> PriorityState:
        ranks = dict(self.ranks)
        if move.kind == "swap":
            first, second = move.jobs
            if not peers.compete(first, second):
                raise ValueError("JOBS_DO_NOT_COMPETE")
            a, b = self.rank(first), self.rank(second)
            if a == b:
                # Break an initial tie in the drawn direction. Otherwise a
                # first swap on an unperturbed schedule would never do work.
                a, b = a + 1, b - 1
            ranks[first], ranks[second] = b, a
        elif move.kind == "boost":
            (job,) = move.jobs
            ranks[job] = (
                min(self.rank(job), min((self.rank(p) for p in peers.rivals(job)), default=0)) - 1
                if self.ranks
                else -1
            )
        else:
            ahead = min(0, min(ranks.values(), default=0)) - 1
            ranks.update(dict.fromkeys(move.jobs, ahead))
        return PriorityState(ranks)

    def priority(
        self, ctx: EngineContext, urgency: Mapping[str, int] | None = None
    ) -> Callable[[str], tuple]:
        """Retain a deterministic phase-id tie break on neutral, economic and disturbed passes."""

        def key(phase_id: str) -> tuple:
            job = ctx.phases[phase_id].job
            tail = -ctx.tails[phase_id]
            floor = ctx.job_floor(job)[0]
            base = (tail, floor, phase_id)
            if urgency is not None:
                base = (-urgency.get(phase_id, 0), *base)
            return (self.rank(job), *base) if self.ranks else base

        return key


def generate(
    rng: Random,
    team_jobs: Mapping[str, Iterable[str]] | Competition,
    line_jobs: Mapping[int, Iterable[str]],
    focus_jobs: Sequence[str],
    wait_jobs: Sequence[str],
) -> Move | None:
    """Draw a proposal using canonical team and line order, retaining longest wait first."""
    peers = team_jobs if isinstance(team_jobs, Competition) else Competition(team_jobs)
    if not peers.swaps:
        return None
    if wait_jobs and rng.randrange(2) == 0:
        return Move("boost", (wait_jobs[0],), "long wait")
    draw = rng.randrange(3)
    if draw == 0:
        return Move("swap", tuple(rng.sample(rng.choice(peers.swaps), 2)), "team competition")
    if draw == 1 and line_jobs:
        line = rng.choice(sorted(line_jobs))
        jobs = tuple(sorted(set(line_jobs[line])))
        if jobs:
            return Move("line", jobs, f"line {line}")
    if focus_jobs:
        return Move("boost", (rng.choice(focus_jobs),), "resource or continuity")
    return Move("boost", (rng.choice(rng.choice(peers.swaps)),), "team competition")
