"""Immutable job-level planning facts shared by the graph and release rules."""

from collections.abc import Mapping
from dataclasses import dataclass
from enum import StrEnum
from types import MappingProxyType
from typing import Protocol

from focus.contracts.runs import EvidenceRef, ReworkLink


class Evidence(Protocol):
    def __call__(
        self, dataset: str, ordinal: int, revision: str | int | None = None
    ) -> EvidenceRef: ...


class Side(StrEnum):
    START = "S"
    FINISH = "F"


class EdgeType(StrEnum):
    FS = "FS"
    SS = "SS"
    FF = "FF"
    SF = "SF"
    CONCURRENT = "CONCURRENT"
    NONCONCURRENT = "NONCONCURRENT"


SIDES = MappingProxyType(
    {
        "FS": (Side.FINISH, Side.START),
        "SS": (Side.START, Side.START),
        "FF": (Side.FINISH, Side.FINISH),
        "SF": (Side.START, Side.FINISH),
        "CONCURRENT": (Side.START, Side.START),
        "NONCONCURRENT": (Side.START, Side.START),
    }
)


@dataclass(frozen=True, slots=True)
class JobEdge:
    pred_job: str
    succ_job: str
    line: int
    type: EdgeType
    lag_minutes: int
    hard: bool
    rule: str
    raw_type: str | None
    raw_hard: str | None
    concurrency_mode: str | None
    bridged_task_count: int | None
    evidence: tuple[EvidenceRef, ...]

    @property
    def sides(self) -> tuple[Side, Side]:
        return SIDES[self.type]


@dataclass(frozen=True, slots=True)
class Diagnostic:
    code: str
    scope: str
    entity_key: str | None
    line: int | None
    detail: str
    effect: str = "INFO"


@dataclass(frozen=True, slots=True)
class Topology:
    edges: tuple[JobEdge, ...]
    rework_links: tuple[ReworkLink, ...]
    hard_preds: Mapping[str, frozenset[str]]
    partners: Mapping[str, frozenset[str]]
    edge_types: Mapping[tuple[str, str], frozenset[str]]
    cycles: tuple[tuple[str, ...], ...]
    order: tuple[str, ...]
    diagnostics: tuple[Diagnostic, ...]
    counts: Mapping[str, int]
