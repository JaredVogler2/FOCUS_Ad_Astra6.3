"""Synthetic whole-fleet source documents for the scheduling window and floor studies.

Owner mode (D-36–38) uses interwoven FS templates, 700 plus three experiment-only
position codes, four working dates each, and a separate CS744 delivery reference.
Reference mode preserves the §8a stress network, exact-price-only order population,
and seven calendar days per station at 740–744. Neither mode supplies a schedule.

Use iter_rows(name) or write(path) for full fleets. Looking up datasets[name] is
the explicit, list-backed compatibility interface for small, mutable experiments.
"""

from __future__ import annotations

from collections import Counter
from collections.abc import Iterator, Mapping
from dataclasses import dataclass
from datetime import date, timedelta
from fractions import Fraction
from math import ceil
from pathlib import Path
from random import Random
from types import MappingProxyType
from typing import Literal

from focus.calendar import ShiftPolicy
from focus.codec import _Rows, canonical_chunks
from focus.config import load_settings
from focus.data.scale_fixture import (
    CUTOFF,
    SEED,
    FixtureSources,
    _customers,
    _mapping,
    build_scale_fixture,
)
from focus.economics.model_rates import ModelRates
from focus.economics.rate_file import (
    MODELS,
    load_customer_map,
    load_rate_table,
    revision_matches,
)
from focus.policy import load_policy_set
from focus.simulation.production_workload import Task, WorkloadProfile, build_workload

_FIRST_DAY = date(2026, 10, 26)
_PRICES = Path(__file__).resolve().parents[2] / "fixtures/economics"
_GENERATED = frozenset(
    {
        "master_task_list",
        "flow_budget",
        "buyoff_plan",
        "inspection_holds",
        "soi_cert_requirements",
        "pnet_dag",
        "neo_graph_rework",
        "rework_classification",
        "etracs_active",
    }
)


@dataclass(frozen=True, slots=True)
class FleetSpec:
    aircraft: int = 50
    seed: int = SEED
    mode: Literal["owner", "reference"] = "owner"
    baseline_tasks: int = 4500
    rework_tasks: int = 3000
    horizon_days: int = 120
    staffing: Literal["demand", "control"] = "demand"
    first_line: int = 1201
    open_rework_percent: int = 30
    late_part_percent: int = 20
    utilization: Fraction = Fraction(9, 10)
    team_count: int | None = None

    def __post_init__(self):
        if (
            any(
                type(x) is not int
                for x in (
                    self.aircraft,
                    self.seed,
                    self.baseline_tasks,
                    self.rework_tasks,
                    self.horizon_days,
                    self.first_line,
                    self.open_rework_percent,
                    self.late_part_percent,
                )
            )
            or (
                self.team_count is not None
                and (type(self.team_count) is not int or not 1 <= self.team_count <= 30)
            )
            or self.aircraft < 1
            or self.first_line < 1
            or self.horizon_days < 1
            or self.mode not in ("owner", "reference")
            or self.staffing not in ("demand", "control")
            or not 0 <= self.late_part_percent <= 100
            or not isinstance(self.utilization, Fraction)
            or not 0 < self.utilization <= 1
        ):
            raise ValueError("INVALID_FLEET_SPEC")
        _ = self.profile  # Validate all inventory parameters in the shared template builder.
        if (
            self.first_line + self.aircraft - 1 > 999999
            or self.aircraft * self.jobs_per_line > 2**31 - 1
        ):
            raise ValueError("SOURCE_KEY_OUT_OF_RANGE")

    @property
    def stations(self):
        return (700, 9901, 9902, 9903) if self.mode == "owner" else (740, 741, 742, 743)

    @property
    def profile(self):
        return WorkloadProfile(
            self.baseline_tasks,
            self.rework_tasks,
            4 if self.mode == "owner" else 7,
            station_hints=tuple(map(str, self.stations)),
            open_rework_percent=self.open_rework_percent,
            seed=self.seed,
            network="interwoven" if self.mode == "owner" else "stress",
        )

    @property
    def jobs_per_line(self):
        return self.baseline_tasks + self.rework_tasks

    @property
    def open_per_line(self):
        return self.baseline_tasks + (self.rework_tasks * self.open_rework_percent + 50) // 100

    @property
    def teams(self):
        # Resource sharing remains fleet-wide even in a one-aircraft scale trial.
        n = 30 if self.mode == "reference" else min(30, max(3, ceil(Fraction(3 * self.aircraft, 5))))
        return tuple(f"PROD-{i:02}" for i in range(1, (self.team_count or n) + 1))


def _population(spec, base):
    """Weight by open orders, price by exact operator/model, then D-36 if applicable."""
    table = load_rate_table(_PRICES / "airline_economic_proxy.csv")
    customers = load_customer_map(_PRICES / "customer_operator_map.csv")
    rates, operators = base["econ_rate_table"], base["econ_customer_operator"]
    codes = {r["customer_code"]: r["operator"] for r in customers.rows}
    if (
        not revision_matches(rates, operators)
        or rates[0]["FileSha"] != table.file_sha
        or {r["CustomerCode"]: r["OperatorName"] for r in operators} != codes
    ):
        raise ValueError("SYNTHETIC_PRICE_REVISION_MISMATCH")
    exact = {(r["operator"], MODELS[r["minor_model"]]): r["daily_rate"] for r in table.rows}
    means = ModelRates((operator, m, rate) for (operator, m), rate in exact.items())
    terms = {(r["CustomerCode"], r["MinorModel"]): r["DailyRate"] for r in base["econ_term"]}
    weighted = []
    for code, model in _customers():
        rate = exact.get((codes[code], model))
        if rate is None:
            if spec.mode == "reference":
                continue
            if means.estimate(model) is None or (code, model) in terms:
                raise ValueError("SYNTHETIC_ESTIMATE_UNAVAILABLE")
        elif (code, model) not in terms or Fraction(terms[code, model]) != Fraction(rate):
            raise ValueError("SYNTHETIC_TERM_MISMATCH")
        weighted.append((code, model))
    rng = Random(spec.seed)
    return {
        line: rng.choice(weighted) for line in range(spec.first_line, spec.first_line + spec.aircraft)
    }


def _geometry(spec, rows, base, aircraft):
    """Stagger starts by a working day within each group of five aircraft."""
    days = tuple(_FIRST_DAY + timedelta(days=i) for i in range(spec.horizon_days))
    working = tuple(day for day in days if day.weekday() < 5)
    starts = {}
    for i, line in enumerate(aircraft):
        offset = i % 5
        if spec.mode == "owner":
            if len(working) < offset + 16:
                raise ValueError("INSUFFICIENT_SYNTHETIC_HORIZON")
            windows = [working[offset + 4 * j : offset + 4 * (j + 1)] for j in range(4)]
            rollout = (windows[-1][-1],)
        else:
            if len(days) < offset + 35:
                raise ValueError("INSUFFICIENT_SYNTHETIC_HORIZON")
            windows = [days[offset + 7 * j : offset + 7 * (j + 1)] for j in range(4)]
            rollout = days[offset + 28 : offset + 35]
        starts[line] = tuple(w[0] for w in windows)
        positions = {}
        for index, (station, window) in enumerate(zip(spec.stations, windows, strict=True)):
            rows["cs_windows"].append(
                dict(
                    base["cs_windows"][0],
                    LINE_NUMBER=line,
                    CONTROL_STATION=station,
                    LOAD_REF_POS=str(index),
                    UNLOAD_REF_POS=str(index),
                    CS_OP_LOAD=window[0].isoformat(),
                    CS_OP_UNLOAD=window[-1].isoformat(),
                )
            )
            positions.update((day, str(index)) for day in window)
        rows["cs_windows"].append(
            dict(
                base["cs_windows"][0],
                LINE_NUMBER=line,
                CONTROL_STATION=744,
                CS_OP_LOAD=rollout[0].isoformat(),
                CS_OP_UNLOAD=rollout[-1].isoformat(),
            )
        )
        for day in days:
            rows["cday_op_plan"].append(
                dict(
                    base["cday_op_plan"][0],
                    LINE_NUMBER=line,
                    CALENDAR_DATE=day.isoformat(),
                    DAY_STATUS="WORKING" if day.weekday() < 5 else "WEEKEND",
                    POSITION=positions.get(day),
                )
            )
    return starts


@dataclass(frozen=True, slots=True)
class _Operation:
    team: str
    crew: int
    minutes: int
    codes: tuple[str, ...]
    ip: bool
    final: bool


def _mix(teams, ordinal, rework):
    """One common model recipe. A repair takes the admitting NC cohort (P75 = 52)."""
    group, member = divmod(ordinal - 1, len(teams))
    team = teams[member]
    ip = not rework and ordinal % 47 == 1
    crew = 2 if rework or ip else (3 if group % 20 == 19 else 2 if group % 5 == 1 else 1)
    minutes = 52 if rework else 100 if ip else 10 + 5 * ((ordinal * 7 + group) % 6)
    # §§4/8a catalog. 60% single skill, 25% pair, 15% triple per complete cycle.
    skill = (group * 7 + member * 3) % 20
    codes = ("A",) if skill < 12 else ("A", "B") if skill < 17 else ("A", "B", "C")
    return _Operation(team, crew, minutes, codes, ip, (group * 3 + member) % 10 == 0)


def _roster(spec, rows, base, workload, operations):
    """Size from person-minutes over four positions, honoring utilization and activation separately."""
    from focus.data.inspections import final_minutes, ip_minutes
    from focus.engine.ledger import activation_fraction

    planning = load_policy_set(load_settings({})).planning
    ip, final = ip_minutes(planning), final_minutes(planning)
    demand = Counter()
    for line in workload.models:
        for i, task in enumerate(workload.iter_jobs(line)):
            if task.open:
                op = operations[i]
                demand[op.team] += op.crew * op.minutes
                demand["QA"] += ip * op.ip + final * op.final
    days = 16 if spec.mode == "owner" else 20
    capacity = days * sum(ShiftPolicy.from_policy(planning).regular_minutes.values()) * spec.utilization
    numerator, denominator = activation_fraction(planning)
    if numerator == 0:
        raise ValueError("ZERO_ACTIVATION_CAPACITY")
    counts = {}
    for team in (*spec.teams, "QA"):
        active = ceil(demand[team] / capacity)
        required = ceil(Fraction(active * denominator, numerator))
        if team == "QA":
            count = max(4, required)
        else:
            count = 10 if spec.staffing == "control" else min(30, max(10, required))
        counts[team] = count
    for shift in (1, 2, 3):
        for team, count in counts.items():
            inspector = team == "QA"
            role = "INSPECTOR" if inspector else "MECHANIC"
            code = "QA" if inspector else team[-2:]
            for index in range(count):
                person = f"F{code}-{shift}-{index:04d}"
                rows["shift_roster"].append(
                    dict(
                        base["shift_roster"][0],
                        PERSON_KEY=person,
                        TEAM=team,
                        ROLE=role,
                        SHIFT_NUMBER=shift,
                        EVIDENCE_REF=person,
                    )
                )
                rows["person_team_map"].append(
                    dict(
                        base["person_team_map"][0],
                        BEMS_ID=person,
                        TEAM=team,
                        ROLE=role,
                    )
                )
                # An observation stamped at shift start is invisible at the pre-shift cut.
                rows["attendance_shift"].append(
                    dict(
                        base["attendance_shift"][0],
                        BEMS_ID=person,
                        SHIFT_NUMBER=shift,
                    )
                )
                codes = (
                    ("QA",)
                    if inspector
                    else ("A", "B", "C")[: 3 if index % 5 < 2 else 2 if index % 5 < 4 else 1]
                )
                for cert in codes:
                    rows["mechanic_certs"].append(
                        dict(base["mechanic_certs"][0], BEMS_ID=person, CERT_CODE=cert)
                    )
    certs = rows["mechanic_certs"]
    rng = Random(f"expiry:{spec.seed}")

    # Preserve one complete, triple-qualified three-person crew and one inspector
    # per shift through the final horizon day. Others expire at varying dates.
    def through_horizon(cert):
        index = int(cert["BEMS_ID"][-4:])
        return index == 0 if cert["CERT_CODE"] == "QA" else index in (0, 1, 5)

    expiring = [i for i, cert in enumerate(certs) if not through_horizon(cert)]
    early = set(rng.sample(expiring, (len(certs) + 10) // 20))
    for i, cert in enumerate(certs):
        if through_horizon(cert):
            days_left = spec.horizon_days - 1
        else:
            days_left = rng.randrange(14) if i in early else rng.randrange(14, spec.horizon_days)
        cert["CERT_EXP_DATE"] = (_FIRST_DAY + timedelta(days=days_left)).strftime("%Y/%m/%d")
    return counts


def _delay(draw: Random, band: int) -> int:
    if band < 14:
        return draw.randint(1, 3)
    if band < 19:
        return draw.randint(4, 7)
    return draw.randint(8, 14)


class _Documents(Mapping):
    """Explicit access to a document materializes only that source, once."""

    def __init__(self, headers, generators):
        self.headers = headers
        self.generators = generators

    def __iter__(self):
        return iter(self.headers)

    def __contains__(self, name):
        return name in self.headers

    def __len__(self):
        return len(self.headers)

    def __getitem__(self, name):
        doc = self.headers[name]
        if name in self.generators:
            doc["rows"] = list(self.generators[name]())
            del self.generators[name]
        return doc

    def iter_rows(self, name):
        if name in self.generators:
            return self.generators[name]()
        return iter(self.headers[name]["rows"])


class FleetSources(FixtureSources):
    """The normal stage-05 fixture contract, with replayable row streams."""

    def __init__(self, spec, base_documents):
        base = {k: v["rows"] for k, v in base_documents.items()}
        rows = {k: [] for k in base}
        self.spec = spec
        self.aircraft = MappingProxyType(_population(spec, base))
        self.workload = build_workload(
            {line: pair[1] for line, pair in self.aircraft.items()}, spec.profile
        )
        teams = spec.teams
        self.operations = tuple(
            _mix(teams, n, n > spec.baseline_tasks) for n in range(1, spec.jobs_per_line + 1)
        )
        self.base = base
        self.starts = _geometry(spec, rows, base, self.aircraft)
        self.members_per_shift = _roster(spec, rows, base, self.workload, self.operations)
        self.affected = self._affected()
        for key in (
            "econ_term",
            "econ_scenario",
            "econ_customer_operator",
            "econ_rate_table",
            "inspection_standards",
        ):
            rows[key] = base[key]
        _mapping(rows, base, self.aircraft)
        rows["scope_receipt"].append(
            dict(base["scope_receipt"][0], EVIDENCE_REF=f"synthetic production {spec.mode}")
        )
        rows["scope_receipt"].extend(
            dict(base["scope_receipt"][1], LINE_NUMBER=line, EVIDENCE_REF=f"FX-{line}")
            for line in self.aircraft
        )
        # One persisted NC cohort per team/model in this cut. No duration hints in tasks.
        episodes = base["duration_episodes"][:30]
        for team in spec.teams:
            for model in self.workload.templates:
                for index, ep in enumerate(episodes):
                    rows["duration_episodes"].append(
                        dict(
                            ep,
                            TEAM=team,
                            MODEL=str(model),
                            EPISODE_KEY=f"FX-{team}-{model}-NC-{index:02}",
                        )
                    )
        generators = {}
        for name, doc in base_documents.items():
            doc["rows"] = rows[name]
            if name in _GENERATED:
                generators[name] = lambda dataset=name: self._generate(dataset)
                empty = next(generators[name](), None) is None
            else:
                empty = not rows[name]
            doc["receipt"]["certified_empty"] = empty
        super().__init__(spec.aircraft, spec.seed, CUTOFF, _Documents(base_documents, generators))

    def iter_rows(self, dataset: str) -> Iterator[dict]:
        return self.datasets.iter_rows(dataset)

    def receipt(self, dataset: str) -> dict:
        return self.datasets.headers[dataset]["receipt"].copy()

    def columns(self, dataset: str) -> list[str]:
        return list(self.datasets.headers[dataset]["columns"])

    def write(self, directory: Path) -> None:
        directory.mkdir(parents=True, exist_ok=True)
        for name in self.datasets:
            document = dict(self.datasets.headers[name], rows=_Rows(self.iter_rows(name)))
            with (directory / f"{name}.json").open("wb") as stream:
                stream.writelines(canonical_chunks(document))

    def _affected(self):
        """A common kit disruption hits four of five lines. Keep unaffected comparators."""
        spec = self.spec
        target = (spec.aircraft * spec.open_per_line * spec.late_part_percent + 50) // 100
        lines = [line for index, line in enumerate(self.aircraft) if index % 5 != 4]
        if 1 < spec.aircraft < 5:
            lines.pop()
        if target > len(lines) * spec.open_per_line:
            lines = list(self.aircraft)
        per_line, extra = divmod(target, len(lines))
        return {line: per_line + (i < extra) for i, line in enumerate(lines) if per_line or i < extra}

    def _parts(self):
        """Group direct shortages by kit. A kit can block many users across lines.

        Most exposure is late in the build. A smaller, independent set at other
        positions also exercises propagation. Only actual admissions create edges.
        """
        spec = self.spec
        kits = {}
        for line, count in self.affected.items():
            batch = (line - spec.first_line) // 5
            candidates = [
                (i, task) for i, task in enumerate(self.workload.iter_jobs(line)) if task.open
            ]
            rng = Random(f"parts:{spec.seed}:{line}")
            rng.shuffle(candidates)
            independent = max(1, count // 10)
            # Concentrate shared shortages in positions 2 and 3. Keep the same
            # secondary sort by position if an experimental rate exceeds that supply.
            quota = (count - independent) // 5
            reserved, remaining = [], []
            for pair in candidates[independent:]:
                if pair[1].position == 2 and len(reserved) < quota:
                    reserved.append(pair)
                else:
                    remaining.append(pair)
            remaining.sort(key=lambda pair: -pair[1].position)
            selected = (
                candidates[:independent] + reserved + remaining[: count - independent - len(reserved)]
            )
            for index, (i, task) in enumerate(selected):
                # 20 kits per batch give an exact 70/25/5 distribution per full cycle.
                kit = (index - independent) % 20
                day = self.starts[line][task.position]
                if index < independent:
                    item = f"SINGLE-{line}-{i}"
                    band = rng.randrange(20)
                    delay = _delay(rng, band)
                else:
                    item = f"KIT-{batch}-{task.position}-{kit:02}"
                    if item not in kits:
                        kits[item] = _delay(Random(f"kit:{spec.seed}:{item}"), kit)
                    delay = kits[item]
                    # Same SKU, same delivery day for every affected carrier.
                    day = self.starts[spec.first_line + 5 * batch][task.position]
                # Leave one independent unresolved date per five-line batch.
                undated = spec.aircraft >= 5 and index == 0 and (line - spec.first_line) % 5 == 0
                yield dict(
                    self.base["etracs_active"][0],
                    LINE_NUMBER=line,
                    MINOR_MODEL_IDENT=str(task.model),
                    USED_ON=task.native_id,
                    TEAM=self.operations[i].team,
                    ITEM_NUMBER=item,
                    RECORD_ID=self._record(line, i),
                    ETRAC_ECD=None if undated else (day + timedelta(days=delay)).isoformat(),
                    REASON_CODE="LATE_KIT" if index >= independent else "LATE_PART",
                )

    def _record(self, line, index):
        return (line - self.spec.first_line) * self.spec.jobs_per_line + index + 1

    def _generate(self, name):
        if name == "pnet_dag":
            yield from self.workload.iter_pnet_rows()
        elif name == "neo_graph_rework":
            yield from self.workload.iter_rework_rows()
        elif name == "etracs_active":
            yield from self._parts()
        else:
            for line, (code, _) in self.aircraft.items():
                for i, task in enumerate(self.workload.iter_jobs(line)):
                    yield from self._job_rows(name, i, task, code)

    def _job_rows(self, name: str, i: int, task: Task, code: str):
        line, soi = task.line, task.native_id
        op = self.operations[i]
        source = self.base[name][0]
        status = "AVAILABLE" if task.open else "COMPLETE"
        if name == "master_task_list":
            yield dict(
                source,
                LINE_NUMBER=line,
                SHOP_ORDER_IDENTIFIER=soi,
                SHOP_ORDER_DESCRIPTION=f"Synthetic position {task.position} {'repair' if task.rework else 'baseline'}",
                CUSTOMER_CODE=code,
                MINOR_MODEL_IDENT=str(task.model),
                TEAM=op.team,
                CURRENT_CONTROL_STATION=str(self.spec.stations[task.position]),
                RECORD_KEY=self._record(line, i),
                SHOP_ORDER_STATUS=status,
                IS_REWORK=task.rework,
                PARENT_SOI=task.parent_soi,
                FIRST_AVAILABLE=None,
                ACT_START=None if task.open else "2026-10-23T06:15:00",
                ACT_COMP=None if task.open else "2026-10-23T07:07:00",
            )
        elif name == "flow_budget":
            yield dict(
                source,
                LINE_NUMBER=line,
                JOB_NUMBER=soi,
                TOTAL_MECHANICS=op.crew,
                CRITICAL_FLOW_MINUTES=op.minutes,
                TOTAL_LABOR_MINUTES=op.crew * op.minutes,
                DURATION_SOURCE="SYNTHETIC_FLEET",
            )
        elif name == "soi_cert_requirements":
            for cert in op.codes:
                yield dict(source, LINE_NUMBER=line, SOI_ID=soi, CERT_CODE=cert)
        elif name == "rework_classification":
            if task.rework:
                yield dict(
                    source,
                    LINE_NUMBER=line,
                    CHILD_SOI=soi,
                    ROOT_SOI=task.parent_soi,
                    REWORK_CLASS="NC",
                    DEFECT_ORIGIN_TEAM=self.operations[task.template.ordinal - 1].team,
                    EVIDENCE_REF=soi,
                )
        elif name == "buyoff_plan":
            yield dict(
                source,
                LINE_NUMBER=line,
                SHOP_ORDER_IDENTIFIER=soi,
                SHOP_ORDER_STATUS=status,
                IN_PROCESS_QUALITY_INSP=2 if op.ip else 0,
                FINAL_QUALITY_INSP=int(op.final),
            )
        elif name == "inspection_holds":
            if op.ip:
                for hold in self.base[name][:2]:
                    yield dict(
                        hold,
                        LINE_NUMBER=line,
                        SOI=soi,
                        EVIDENCE_REF=f"IP-{line}-{soi}-{hold['SEQUENCE']}",
                    )
        else:
            raise KeyError(name)


def build_fleet(spec: FleetSpec) -> FleetSources:
    """Use the existing template's stage-05 schemas, timestamps and economics receipts."""
    return FleetSources(spec, build_scale_fixture(5, spec.seed).datasets)


def build_production_fixture(n_aircraft: int, seed: int = SEED) -> FixtureSources:
    return build_fleet(FleetSpec(aircraft=n_aircraft, seed=seed))
