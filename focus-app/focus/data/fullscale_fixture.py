"""Synthetic whole-fleet source documents for the scheduling window and floor studies.

Owner mode (D-36–38) uses interwoven FS templates, 700 plus three experiment-only
position codes by default, four working dates each, and a separate CS744 delivery
reference. Set cs722_profile=True to label position 2 as CS722. Independently,
rework_weights controls the lifetime repair distribution in position order.
Reference mode preserves the §8a stress network, exact-price-only order population,
and seven calendar days per station at 740–744. Neither mode supplies a schedule.

Opt in with release_lead_days to stagger CS700 from 12 prior working dates
through 30 calendar days ahead. Baseline is visible by lead, rework by write
day. The steady-state open fraction still sizes the roster. Without execution
evidence, this experiment keeps each released job open.

Set etrac_dates="complete" to retain every generated eTRAC delivery date
in the owner experiment. This changes only synthetic shortage evidence.
It never creates receipts or supplies missing dates during admission.

Use iter_rows(name) or write(path) for full fleets. Looking up datasets[name] is
the explicit, list-backed compatibility interface for small, mutable experiments.
"""

from __future__ import annotations

from collections import Counter
from collections.abc import Iterator, Mapping
from dataclasses import dataclass, field
from datetime import date, datetime, timedelta
from fractions import Fraction
from itertools import accumulate
from math import ceil
from pathlib import Path
from random import Random
from types import MappingProxyType
from typing import Literal
from zoneinfo import ZoneInfo

from focus.calendar import ShiftPolicy, site_timezone
from focus.codec import _Rows, canonical_chunks
from focus.config import load_settings
from focus.data.registry import REGISTRY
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
from focus.timebase import as_utc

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
    # Historical floor experiments serialize only the original fields by default.
    release_lead_days: int | None = field(default=None, metadata={"omit_if_none": True})
    etrac_dates: Literal["complete"] | None = field(default=None, metadata={"omit_if_none": True})
    rework_weights: tuple[int, ...] | None = field(default=None, metadata={"omit_if_none": True})
    cs722_profile: bool | None = field(default=None, metadata={"omit_if_none": True})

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
            or (
                self.release_lead_days is not None
                and (
                    type(self.release_lead_days) is not int
                    or self.release_lead_days < 0
                    or self.mode != "owner"
                )
            )
            or (
                self.etrac_dates is not None
                and (self.etrac_dates != "complete" or self.mode != "owner")
            )
            or (
                self.cs722_profile is not None
                and (self.cs722_profile is not True or self.mode != "owner")
            )
            or (self.rework_weights is not None and self.mode != "owner")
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
        if self.cs722_profile:
            # Geometry follows position order, independent of numeric station labels.
            return 700, 9901, 722, 9903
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
            rework_weights=self.rework_weights,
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
    """Keep timing independent of release lead, inventory and observation date."""
    staggered = spec.release_lead_days is not None
    # Include the 12 prior working dates through Friday Oct 23 (Oct 8 onward).
    # The stress fixture and the last date of the horizon do not move.
    first = -18 if staggered else 0
    days = tuple(_FIRST_DAY + timedelta(days=i) for i in range(first, spec.horizon_days))
    working = tuple(day for day in days if day.weekday() < 5)
    starts = {}
    for i, line in enumerate(aircraft):
        if staggered:
            # From -12 through +22 working dates (Nov 25, +30 calendar days).
            # The first line loads at position 3 today. A solo line loads at 700 today.
            offset = 34 * i // (spec.aircraft - 1) if spec.aircraft > 1 else 12
        else:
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


def _roster(spec, rows, base, workload, operations, planning):
    """Size from person-minutes over four positions, honoring utilization and activation separately."""
    from focus.data.inspections import final_minutes, ip_minutes
    from focus.engine.ledger import activation_fraction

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

    def __init__(self, spec, base_documents, *, cutoff=CUTOFF):
        cutoff = as_utc(cutoff)
        planning = load_policy_set(load_settings({})).planning
        local = cutoff.astimezone(ZoneInfo(site_timezone(planning)))
        self.cut_date = local.date()
        if cutoff != CUTOFF and spec.release_lead_days is None:
            raise ValueError("CUTOFF_REQUIRES_STAGGERED_FLEET")
        if spec.release_lead_days is not None and self.cut_date >= _FIRST_DAY + timedelta(
            days=spec.horizon_days
        ):
            raise ValueError("INSUFFICIENT_SYNTHETIC_HORIZON")
        self._refresh = None
        if cutoff != CUTOFF:
            # A fresh synthetic pull updates receipt and source clocks only.
            # Keep the station calendar, crew population and evidence dates fixed.
            self._refresh = local.replace(tzinfo=None, microsecond=0).isoformat()
            stamp = cutoff.isoformat().replace("+00:00", "Z")
            for name, document in base_documents.items():
                receipt = document["receipt"]
                receipt["captured_at_utc"] = stamp
                if "covered_through_utc" in receipt:
                    receipt["covered_through_utc"] = stamp
                dataset = REGISTRY[name]
                if dataset.layer == "SOURCE" and dataset.row_clock_column and not dataset.cutoff_column:
                    for row in document["rows"]:
                        row[dataset.row_clock_column] = self._refresh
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
        self._release = {}
        if spec.release_lead_days is not None:
            self._repair_offsets = tuple(
                accumulate(self.workload.profile.rework_split(), initial=spec.baseline_tasks)
            )
            self._release = self._release_windows(self.cut_date)
        self.members_per_shift = _roster(spec, rows, base, self.workload, self.operations, planning)
        if self._refresh:
            # Attendance is unknown at a pre-shift cut. Do not carry the old
            # fixture's shift-start attendance row into a later observation.
            rows["attendance_shift"].clear()
        self._shortages = self._affected()
        self.affected = (
            Counter(row["LINE_NUMBER"] for row in self._parts()) if self._release else self._shortages
        )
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
        super().__init__(spec.aircraft, spec.seed, cutoff, _Documents(base_documents, generators))

    def _release_windows(self, day):
        """Release baseline by local date and repairs in four daily cohorts."""
        lead = self.spec.release_lead_days
        result = {}
        for line, loads in self.starts.items():
            stations = []
            for load in loads:
                # Every load is a weekday and the four production days fit in one week.
                elapsed = sum(
                    (load.weekday() + offset) % 7 < 5 for offset in range(min(7, (day - load).days + 1))
                )
                stations.append(((load - day).days <= lead, min(4, elapsed)))
            result[line] = tuple(stations)
        return result

    def _visible(self, i, task, windows):
        baseline, days = windows[task.line][task.position]
        if not task.rework:
            return baseline
        return (i - self._repair_offsets[task.position]) % 4 < days

    def iter_arrivals(self, after: date, through: date) -> Iterator[tuple[str, dict]]:
        """Stream new orders and linked rows for a local date interval (after, through].

        The floor replica stamps its own pull clocks. It must never replay an older
        kit or job when another order on that aircraft becomes visible.
        """
        if not self._release or after < self.cut_date or through < after:
            raise ValueError("INVALID_RELEASE_WINDOW")
        if through >= _FIRST_DAY + timedelta(days=self.spec.horizon_days):
            raise ValueError("INSUFFICIENT_SYNTHETIC_HORIZON")
        if through == after:
            return
        prior = self._release_windows(after)
        current = self._release_windows(through)
        changed = {line for line in self.aircraft if prior[line] != current[line]}
        if not changed:
            return

        def arrived(index, task):
            return self._visible(index, task, current) and not self._visible(index, task, prior)

        linked = sorted(_GENERATED - {"pnet_dag", "etracs_active"})
        for line, (code, _) in self.aircraft.items():
            if line in changed:
                for i, task in enumerate(self.workload.iter_jobs(line)):
                    if arrived(i, task):
                        for name in linked:
                            for row in self._job_rows(name, i, task, code):
                                yield name, row
        for row in self._parts(changed, arrived):
            yield "etracs_active", row

    def inventory_summary(self) -> dict:
        """Count actual source rows at the cut, retaining empty stations and lines."""
        counts = ("all_jobs", "open_jobs", "baseline_jobs", "rework_jobs")
        lines, index = {}, {}
        total = dict.fromkeys(counts, 0)
        for line, starts in self.starts.items():
            stations = []
            lines[line] = {"line": line, "stations": stations, **total}
            for station, day in zip(self.spec.stations, starts, strict=True):
                group = {"station": station, "load_date": day.isoformat(), **total}
                stations.append(group)
                index[line, str(station)] = group
        for row in self.iter_rows("master_task_list"):
            line = row["LINE_NUMBER"]
            group = index[line, row["CURRENT_CONTROL_STATION"]]
            group["all_jobs"] += 1
            group["open_jobs"] += row["SHOP_ORDER_STATUS"] != "COMPLETE"
            group["rework_jobs" if row["IS_REWORK"] else "baseline_jobs"] += 1
        for item in lines.values():
            for key in counts:
                item[key] = sum(group[key] for group in item["stations"])
                total[key] += item[key]
        return {
            **total,
            "visible_aircraft": sum(item["open_jobs"] > 0 for item in lines.values()),
            "lines": list(lines.values()),
        }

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
        # Assign kit membership once across potential jobs, then mask it by
        # visibility. Changing the cut cannot reshuffle previously visible kits.
        seats = spec.jobs_per_line if self._release else spec.open_per_line
        target = (spec.aircraft * seats * spec.late_part_percent + 50) // 100
        lines = [line for index, line in enumerate(self.aircraft) if index % 5 != 4]
        if 1 < spec.aircraft < 5:
            lines.pop()
        if target > len(lines) * seats:
            lines = list(self.aircraft)
        per_line, extra = divmod(target, len(lines))
        return {line: per_line + (i < extra) for i, line in enumerate(lines) if per_line or i < extra}

    def _parts(self, lines=None, arrived=None):
        """Group direct shortages by kit. A kit can block many users across lines.

        Most exposure is late in the build. A smaller, independent set at other
        positions also exercises propagation. Only actual admissions create edges.
        """
        spec = self.spec
        kits = {}
        for line, count in self._shortages.items():
            if lines is not None and line not in lines:
                continue
            batch = (line - spec.first_line) // 5
            candidates = [
                (i, task)
                for i, task in enumerate(self.workload.iter_jobs(line))
                if task.open or self._release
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
                # Consume the original draws even when a job is still hidden.
                if arrived is not None:
                    if not arrived(i, task):
                        continue
                elif self._release and not self._visible(i, task, self._release):
                    continue
                # Historical stress cases deliberately hide one independent date
                # per five-line batch. Keep the same random draws in both cases.
                undated = (
                    spec.etrac_dates is None
                    and spec.aircraft >= 5
                    and index == 0
                    and (line - spec.first_line) % 5 == 0
                )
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
            if self._refresh:
                yield from self.workload.iter_pnet_rows(load_timestamp=self._refresh)
            else:
                yield from self.workload.iter_pnet_rows()
        elif name == "neo_graph_rework" and not self._release:
            yield from self.workload.iter_rework_rows()
        elif name == "etracs_active":
            yield from self._parts()
        else:
            for line, (code, _) in self.aircraft.items():
                if self._release:
                    jobs = self.workload.iter_released_jobs(
                        line,
                        self._release[line],
                        repairs_only=name in ("neo_graph_rework", "rework_classification"),
                    )
                else:
                    jobs = enumerate(self.workload.iter_jobs(line))
                for i, task in jobs:
                    yield from self._job_rows(name, i, task, code)

    def _job_rows(self, name: str, i: int, task: Task, code: str):
        line, soi = task.line, task.native_id
        op = self.operations[i]
        source = self.base[name][0]
        # The stress inventory has historical completions. Released jobs
        # remain open until execution evidence arrives in this scenario.
        opened = task.open or bool(self._release)
        status = "AVAILABLE" if opened else "COMPLETE"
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
                ACT_START=None if opened else "2026-10-23T06:15:00",
                ACT_COMP=None if opened else "2026-10-23T07:07:00",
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
        elif name == "neo_graph_rework":
            if task.rework:
                yield dict(
                    source,
                    LINE_NUMBER=line,
                    CHILD_SOI=soi,
                    PARENT_SOI=task.parent_soi,
                    CHILD_STATUS=status,
                )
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


def build_fleet(spec: FleetSpec, *, cutoff: datetime = CUTOFF) -> FleetSources:
    """Use the existing template's stage-05 schemas, timestamps and economics receipts."""
    return FleetSources(spec, build_scale_fixture(5, spec.seed).datasets, cutoff=cutoff)


def build_production_fixture(
    n_aircraft: int, seed: int = SEED, *, etrac_dates: Literal["complete"] | None = None
) -> FixtureSources:
    return build_fleet(FleetSpec(aircraft=n_aircraft, seed=seed, etrac_dates=etrac_dates))


def build_staggered_fixture(
    n_aircraft: int,
    seed: int = SEED,
    *,
    lead_days: int = 30,
    cutoff: datetime = CUTOFF,
    etrac_dates: Literal["complete"] | None = None,
) -> FleetSources:
    """An as-of synthetic feed with staggered CS loads and no future work orders."""
    if lead_days is None:
        raise ValueError("INVALID_RELEASE_LEAD")
    return build_fleet(
        FleetSpec(aircraft=n_aircraft, seed=seed, release_lead_days=lead_days, etrac_dates=etrac_dates),
        cutoff=cutoff,
    )
