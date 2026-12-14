"""Synthetic inventory and model-level PNET for production-volume experiments.

This module produces inputs, not a scheduling shortcut. A job references a common
minor-model template or identifies a repair of that template on its own aircraft.
Only normal source admission can turn those references into schedule constraints.
"""

from __future__ import annotations

from collections.abc import Iterator, Mapping
from dataclasses import asdict, dataclass, field
from datetime import date, timedelta
from hashlib import sha256
from itertools import pairwise
from random import Random
from types import MappingProxyType
from typing import Literal

from focus.calendar import CalendarService
from focus.codec import canonical_bytes
from focus.ids import JobKey

SYNTHETIC_LOAD = "2026-10-26T05:35:00"  # local fixture source time
_POSITIONS = range(4)


@dataclass(frozen=True, slots=True)
class WorkloadProfile:
    """High end of the requested inventory. Smaller counts enable source-path tests.

    Position shares are synthetic. Repairs follow the baseline weights unless
    separately specified. Hints never alter actual station windows.
    """

    baseline_tasks: int = 4500
    rework_tasks: int = 3000
    workdays_per_position: int = 4
    position_weights: tuple[int, ...] = (1, 1, 1, 1)
    station_hints: tuple[str | None, ...] = ("700", None, None, None)
    open_rework_percent: int = 30
    seed: int = 2601027
    network: Literal["interwoven", "stress"] = "interwoven"
    rework_weights: tuple[int, ...] | None = field(default=None, metadata={"omit_if_none": True})

    def parameters(self) -> dict:
        """Preserve the original 22,000-link stress test's input fingerprint."""
        fields = asdict(self)
        if self.rework_weights is None:
            del fields["rework_weights"]
        if self.network == "stress":
            del fields["network"]
        return fields

    def __post_init__(self):
        if self.network not in ("interwoven", "stress"):
            raise ValueError("INVALID_WORKLOAD_NETWORK")
        if any(
            type(n) is not int
            for n in (
                self.baseline_tasks,
                self.rework_tasks,
                self.workdays_per_position,
                self.open_rework_percent,
                self.seed,
            )
        ) or (
            self.baseline_tasks < 4
            or self.rework_tasks < 0
            or self.workdays_per_position < 1
            or not 0 <= self.open_rework_percent <= 100
        ):
            raise ValueError("INVALID_WORKLOAD_PROFILE")
        if (
            not isinstance(self.position_weights, tuple)
            or len(self.position_weights) != 4
            or any(type(w) is not int or w <= 0 for w in self.position_weights)
        ):
            raise ValueError("INVALID_POSITION_WEIGHTS")
        if self.rework_weights is not None and (
            not isinstance(self.rework_weights, tuple)
            or len(self.rework_weights) != 4
            or any(type(w) is not int or w < 0 for w in self.rework_weights)
            or not any(self.rework_weights)
        ):
            raise ValueError("INVALID_REWORK_WEIGHTS")
        if (
            not isinstance(self.station_hints, tuple)
            or len(self.station_hints) != 4
            or any(
                s is not None and (not isinstance(s, str) or not s.strip()) for s in self.station_hints
            )
        ):
            raise ValueError("INVALID_POSITION_HINTS")

    @staticmethod
    def _apportion(count: int, weights: tuple[int, ...]) -> list[int]:
        """Largest remainder, with ties broken in physical position order."""
        if type(count) is not int or count < 0:
            raise ValueError("INVALID_POSITION_COUNT")
        total = sum(weights)
        shares = [divmod(count * w, total) for w in weights]
        result = [q for q, _ in shares]
        order = sorted(_POSITIONS, key=lambda i: -shares[i][1])
        for i in order[: count - sum(result)]:
            result[i] += 1
        return result

    def split(self, count: int) -> tuple[int, ...]:
        """Keep a baseline parent in every position whenever possible."""
        result = self._apportion(count, self.position_weights)
        if count >= 4:
            for i in _POSITIONS:
                if result[i] == 0:
                    result[result.index(max(result))] -= 1
                    result[i] = 1
        return tuple(result)

    def rework_split(self) -> tuple[int, ...]:
        """Explicit repair weights allow zero repairs at a position, even on small lines."""
        if self.rework_weights is None:
            return self.split(self.rework_tasks)
        return tuple(self._apportion(self.rework_tasks, self.rework_weights))


@dataclass(frozen=True, slots=True)
class PositionTarget:
    line: int
    position: int
    workdays: tuple[date, ...]
    station_hint: str | None

    @property
    def first_day(self) -> date:
        return self.workdays[0]

    @property
    def last_day(self) -> date:
        return self.workdays[-1]


def position_targets(
    service: CalendarService, line: int, start_day: date, profile: WorkloadProfile = WorkloadProfile()
) -> tuple[PositionTarget, ...]:
    """Project a labeled experiment over admitted production days only.

    A weekend shift exception does not make the date a working day. Stop on
    unknown dates, conflicting calendars or insufficient coverage. CS744 remains
    a separate source fact and is never inferred from the end of position 3.
    """
    if type(start_day) is not date:
        raise ValueError("INVALID_POSITION_START")
    bounds = service.bounds(line)
    if not bounds:
        raise ValueError("CALENDAR_NOT_ADMITTED", line)
    targets = []
    day = start_day
    for position in _POSITIONS:
        days = []
        while len(days) < profile.workdays_per_position:
            if not bounds[0] <= day <= bounds[1]:
                raise ValueError("CALENDAR_OUT_OF_BOUNDS", line, day)
            status = service.day_status(line, day)
            if status == "WORKING":
                days.append(day)
            elif status not in ("WEEKEND", "NONWORKING"):
                raise ValueError("CALENDAR_DATE_UNKNOWN", line, day)
            if position == 3 and len(days) == profile.workdays_per_position:
                break
            if day == bounds[1]:
                raise ValueError("CALENDAR_OUT_OF_BOUNDS", line, day)
            day += timedelta(days=1)
        targets.append(PositionTarget(line, position, tuple(days), profile.station_hints[position]))
    return tuple(targets)


@dataclass(frozen=True, slots=True)
class Predecessor:
    ordinal: int
    relationship: Literal["FS", "SS"]


@dataclass(frozen=True, slots=True)
class TemplateTask:
    model: int
    ordinal: int
    native_id: str
    position: int
    predecessors: tuple[Predecessor, ...]


@dataclass(frozen=True, slots=True)
class Task:
    line: int
    template: TemplateTask
    native_id: str
    rework: bool
    open: bool
    site: str
    program: str

    @property
    def model(self) -> int:
        return self.template.model

    @property
    def position(self) -> int:
        return self.template.position

    @property
    def parent_soi(self) -> str | None:
        return self.template.native_id if self.rework else None

    @property
    def key(self) -> JobKey:
        return JobKey(self.site, self.program, self.line, self.native_id, None, None, None, None)

    @property
    def parent_key(self) -> JobKey | None:
        if not self.rework:
            return None
        return JobKey(
            self.site, self.program, self.line, self.template.native_id, None, None, None, None
        )


@dataclass(frozen=True, slots=True)
class TemplateEdge:
    predecessor: TemplateTask
    successor: TemplateTask
    relationship: Literal["FS", "SS"]


@dataclass(frozen=True, slots=True)
class AircraftEdge:
    predecessor: JobKey
    successor: JobKey
    relationship: Literal["FS", "SS"]


def _template(profile, model):
    """Line-local, highly connected baseline. Bounds apply only to generated PNET.

    A pair of overlapping matchings connects every pair of adjacent layers.
    Random additional links can skip layers, including position boundaries.
    Edges always point forward. First and last layers are sources and sinks.
    """
    if profile.network == "stress":
        return _stress_template(profile, model)
    rng = Random(f"interwoven:{profile.seed}:{model}")
    size = profile.baseline_tasks
    width = min(64, max(2, size // 5))
    layer_count = size // width
    base, extra = divmod(size, layer_count)
    layers = []
    start = 0
    for i in range(layer_count):
        end = start + base + (i < extra)
        layer = list(range(start, end))
        rng.shuffle(layer)
        layers.append(layer)
        start = end
    incoming = [set() for _ in range(size)]
    for left, right in pairwise(layers):
        # Consecutive layers have equal size or one fewer task on the right.
        for index, pred in enumerate(left):
            for offset in (0, 1):
                succ = right[(index + offset) % len(right)]
                incoming[succ].add(pred)
    # Interleave the extra links so a later layer can receive predecessors
    # from several earlier layers. No shared mutable state across aircraft.
    extras = [
        (i, pred)
        for i, layer in enumerate(layers[:-1])
        for pred in layer
        for _ in range(rng.randint(0, 3))
    ]
    rng.shuffle(extras)
    for i, pred in extras:
        distance = rng.choice((1, 1, 2, 3, 5, 8))
        right = layers[min(i + distance, layer_count - 1)]
        start = rng.randrange(len(right))
        for j in range(len(right)):
            succ = right[(start + j) % len(right)]
            if len(incoming[succ]) < 5 and pred not in incoming[succ]:
                incoming[succ].add(pred)
                break
    positions = [i for i, count in enumerate(profile.split(size)) for _ in range(count)]
    return tuple(
        TemplateTask(
            model,
            i + 1,
            f"B-{model}-{i + 1:05d}",
            positions[i],
            tuple(Predecessor(p + 1, "FS") for p in sorted(preds)),
        )
        for i, preds in enumerate(incoming)
    )


def _stress_template(profile, model):
    """Layered acyclic PNET. The 4,000–4,500 task variants each have 22,000 edges.

    Only a preceding layer can supply a predecessor. Each incoming set is drawn
    without replacement. Scale edge count down for small materialization trials.
    """
    rng = Random(f"pnet:{profile.seed}:{model}")
    size = profile.baseline_tasks
    width = min(64, max(1, size // 5))
    successors = size - width
    target = 22000 if size >= 4000 else (22000 * size) // 4500
    count = min(successors * width, target)
    degree, extra = divmod(count, successors)
    ss = set(rng.sample(range(count), (count * 2 + 50) // 100))
    edge = 0
    jobs = []
    for position, n in enumerate(profile.split(size)):
        for _ in range(n):
            index = len(jobs)
            predecessors = []
            if index >= width:
                first = (index // width - 1) * width + 1
                k = degree + (index - width < extra)
                for ordinal in sorted(rng.sample(range(first, first + width), k)):
                    predecessors.append(Predecessor(ordinal, "SS" if edge in ss else "FS"))
                    edge += 1
            jobs.append(
                TemplateTask(
                    model, index + 1, f"B-{model}-{index + 1:05d}", position, tuple(predecessors)
                )
            )
    return tuple(jobs)


@dataclass(frozen=True, slots=True)
class Workload:
    profile: WorkloadProfile
    models: Mapping[int, int]
    templates: Mapping[int, tuple[TemplateTask, ...]]
    site: str
    program: str
    synthetic: bool = True

    def _lines(self, line):
        return self.models.items() if line is None else ((line, self.models[line]),)

    def _repairs(self, line, model, *, cohorts=None) -> Iterator[tuple[int, Task]]:
        # Independent per-line streams protect existing aircraft when a line enters or leaves.
        rng = Random(f"repair:{self.profile.seed}:{model}:{line}")
        n = self.profile.rework_tasks
        # A change in completion mix cannot re-parent the same repair. The
        # fixed permutation also makes smaller open fractions strict subsets.
        ranks = list(range(n))
        Random(f"status:{self.profile.seed}:{model}:{line}").shuffle(ranks)
        opened = (n * self.profile.open_rework_percent + 50) // 100
        first = index = 0
        counts = self.profile.split(self.profile.baseline_tasks)
        for position, (size, repairs) in enumerate(
            zip(counts, self.profile.rework_split(), strict=True)
        ):
            if cohorts is not None and not any(cohorts[position:]):
                break
            for local in range(repairs):
                template = self.templates[model][rng.randrange(first, first + size)]
                # Draw each preceding parent in the original order. No object
                # or synthetic SOI is needed for a repair outside the cut.
                if (
                    cohorts is not None
                    and local % self.profile.workdays_per_position >= cohorts[position]
                ):
                    index += 1
                    continue
                job = Task(
                    line,
                    template,
                    f"R-{line}-{index + 1:05d}",
                    True,
                    ranks[index] < opened,
                    self.site,
                    self.program,
                )
                yield self.profile.baseline_tasks + index, job
                index += 1
            first += size

    def iter_jobs(self, line: int | None = None) -> Iterator[Task]:
        """One-pass source inventory, retaining closed repairs and their parent identities."""
        for aircraft, model in self._lines(line):
            for template in self.templates[model]:
                yield Task(aircraft, template, template.native_id, False, True, self.site, self.program)
            for _, job in self._repairs(aircraft, model):
                yield job

    def iter_released_jobs(self, line, windows, *, repairs_only=False) -> Iterator[tuple[int, Task]]:
        """Yield lifetime indices and released jobs for the synthetic station windows."""
        model = self.models[line]
        if not repairs_only:
            for i, template in enumerate(self.templates[model]):
                if windows[template.position][0]:
                    yield (
                        i,
                        Task(line, template, template.native_id, False, True, self.site, self.program),
                    )
        cohorts = tuple(days for _, days in windows)
        if any(cohorts):
            yield from self._repairs(line, model, cohorts=cohorts)

    def iter_network(self, model: int) -> Iterator[TemplateEdge]:
        jobs = self.templates[model]
        for job in jobs:
            for pred in job.predecessors:
                yield TemplateEdge(jobs[pred.ordinal - 1], job, pred.relationship)

    def iter_edges(self, line: int) -> Iterator[AircraftEdge]:
        """Expand just this aircraft's PNET. Rework gates belong to resolve_rework()."""
        jobs = self.templates[self.models[line]]
        keys = [
            JobKey(self.site, self.program, line, j.native_id, None, None, None, None) for j in jobs
        ]
        for index, job in enumerate(jobs):
            for pred in job.predecessors:
                yield AircraftEdge(keys[pred.ordinal - 1], keys[index], pred.relationship)

    def iter_pnet_rows(self, *, load_timestamp: str = SYNTHETIC_LOAD) -> Iterator[dict]:
        """PNET source rows occur once per model. Admission expands on carried successors."""
        for model in self.templates:
            for edge in self.iter_network(model):
                yield {
                    "PREDECESSOR_SOI": edge.predecessor.native_id,
                    "SUCCESSOR_SOI": edge.successor.native_id,
                    "RELATIONSHIP_TYPE": "FINISH <= START"
                    if edge.relationship == "FS"
                    else "START <= START",
                    "IS_HARD": "Y",
                    "PRED_MINOR_MODEL": str(model),
                    "SUC_MINOR_MODEL": str(model),
                    "ORIGINAL_PRED_JOBNUMBER": None,
                    "ORIGINAL_SUC_JOBNUMBER": None,
                    "OFFSET_MINUTES": 0,
                    "LOAD_TIMESTAMP": load_timestamp,
                }

    def iter_rework_rows(
        self, line: int | None = None, *, load_timestamp: str = SYNTHETIC_LOAD
    ) -> Iterator[dict]:
        for aircraft, model in self._lines(line):
            for _, job in self._repairs(aircraft, model):
                yield {
                    "LINE_NUMBER": aircraft,
                    "PARENT_SOI": job.parent_soi,
                    "CHILD_SOI": job.native_id,
                    "CHILD_STATUS": "AVAILABLE" if job.open else "COMPLETE",
                    "SNAPSHOT_TS": load_timestamp,
                }

    def measure(self) -> dict:
        """Read all identities and network references. Retain counts and a content fingerprint."""
        digest = sha256(
            canonical_bytes(
                (self.profile.parameters(), self.site, self.program, tuple(self.models.items()))
            )
        )
        edges = {}
        for model, template in self.templates.items():
            edges[model] = sum(len(t.predecessors) for t in template)
            for task in template:
                digest.update(canonical_bytes(task))
        baseline = [0] * 4
        rework = [0] * 4
        opened = 0
        for job in self.iter_jobs():
            # Generated ASCII IDs contain no tabs or newlines. No field is truncated.
            digest.update(
                f"{job.line}\t{job.native_id}\t{job.parent_soi or ''}\t{int(job.open)}\n".encode(
                    "ascii"
                )
            )
            (rework if job.rework else baseline)[job.position] += 1
            opened += job.open
        return {
            "synthetic": True,
            "aircraft": len(self.models),
            "minor_models": tuple(self.templates),
            "template_tasks": sum(map(len, self.templates.values())),
            "template_edges": sum(edges.values()),
            "aircraft_edges": sum(edges[m] for m in self.models.values()),
            "jobs": sum(baseline) + sum(rework),
            "open_jobs": opened,
            "baseline_tasks": sum(baseline),
            "rework_tasks": sum(rework),
            "open_rework": opened - sum(baseline),
            "baseline_by_position": tuple(baseline),
            "rework_by_position": tuple(rework),
            "sha256": digest.hexdigest(),
        }


def build_workload(
    models: Mapping[int, int],
    profile: WorkloadProfile = WorkloadProfile(),
    *,
    site: str = "DEMO",
    program: str = "787",
) -> Workload:
    """Store one immutable PNET per minor model. The input mapping defines the whole census."""
    if not models:
        raise ValueError("EMPTY_WORKLOAD")
    for line, model in models.items():
        if type(model) is not int or model not in (8, 9, 10):
            raise ValueError("INVALID_MINOR_MODEL")
        # Same line/site/program and length checks as the real census. Never clip source text.
        JobKey(site, program, line, f"R-{line}-{profile.rework_tasks:05d}", None, None, None, None)
    selected = MappingProxyType(dict(sorted(models.items())))
    templates = MappingProxyType({m: _template(profile, m) for m in sorted(set(selected.values()))})
    return Workload(profile, selected, templates, site, program)
