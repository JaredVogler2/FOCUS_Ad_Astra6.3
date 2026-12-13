"""Deterministic, synthetic 14-operation template fleets for the complete-scope benchmark.

Each fixture consists solely of source rows and receipts. Nothing here populates the engine's
calendar, roster, topology, job dispositions, economics or decoded plan directly.
"""

from __future__ import annotations

import csv
from dataclasses import dataclass
from datetime import datetime, timedelta
from pathlib import Path
from random import Random
from uuid import NAMESPACE_URL, uuid5

from focus.clock import FIXTURE_CLOCK
from focus.codec import canonical_bytes, content_sha256, strict_loads
from focus.data.registry import REGISTRY

SEED = 2601027
CUTOFF = FIXTURE_CLOCK.now() - timedelta(minutes=20)
_FIXTURES = Path(__file__).resolve().parents[2] / "fixtures"
_LOAD = "2026-10-26T05:35:00"  # Site local. The pull is at 05:40 Eastern.
_TEAMS = ("PROD-A", "PROD-B", "PROD-C", "PROD-D")
# Two incoming chains converge at J07, then split and rejoin at J13.
_EDGES = (
    (1, 2),
    (2, 3),
    (3, 7),
    (1, 4),
    (4, 5),
    (5, 6),
    (6, 7),
    (2, 5),
    (7, 8),
    (8, 9),
    (9, 13),
    (7, 10),
    (10, 11),
    (11, 12),
    (12, 13),
    (13, 14),
)
type Rows = dict[str, list[dict]]


@dataclass(slots=True)
class FixtureSources:
    """Fixture input documents, directly consumable by FixtureDatasetReader."""

    size: int
    seed: int
    cutoff: datetime
    datasets: dict[str, dict]
    synthetic: bool = True

    def write(self, directory: Path) -> None:
        directory.mkdir(parents=True, exist_ok=True)
        for name, document in self.datasets.items():
            (directory / f"{name}.json").write_bytes(canonical_bytes(document))


def _customers() -> list[tuple[str, int]]:
    """Use firm orders solely as sampling weights. D-36 now includes QR10 and TK10.

    Prices come from admitted economics, never this file's revenue columns.
    """
    result = []
    with (_FIXTURES / "economics/ticket_revenue_proxy.csv").open(
        encoding="utf-8-sig", newline=""
    ) as stream:
        for row in csv.DictReader(stream):
            pair = row["customer_code"], int(row["minor_model"])
            result.extend([pair] * int(row["open_orders"]))
    return result


def _mapping(rows: Rows, base: Rows, aircraft: dict[int, tuple[str, int]]) -> None:
    keys = [(line, customer, model) for line, (customer, model) in aircraft.items()]
    revision = str(uuid5(NAMESPACE_URL, "focus:synthetic-template:" + content_sha256(keys)))
    mapped = rows["econ_aircraft_mapping"]
    for line, customer, model in keys:
        mapped.append(
            dict(
                base["econ_aircraft_mapping"][0],
                MappingRevisionId=revision,
                LineNumber=line,
                CustomerCode=customer,
                MinorModel=model,
                SourceContentSha256=content_sha256((line, customer, model)),
            )
        )
    predicate = "Complete synthetic scale fleet with customer and model sampled from firm open orders"
    rows["econ_mapping_revision"].append(
        dict(
            base["econ_mapping_revision"][0],
            MappingRevisionId=revision,
            SourceName="Synthetic template aircraft register",
            SourcePredicate=predicate,
            QuerySha256=content_sha256(predicate),
            RowCount=len(mapped),
            ContentSha256=content_sha256(mapped),
            CoverageJson=canonical_bytes({"lines": list(aircraft)}).decode(),
        )
    )


def _workforce(rows: Rows, base: Rows, n: int) -> None:
    """One roster per shift and team regardless of aircraft. Scarce triples need named holders."""
    people = max(8, (n + 7) // 8)
    for shift in (1, 2, 3):
        for team in (*_TEAMS, "QA"):
            qa = team == "QA"
            count = max(4, (people + 1) // 2) if qa else people
            role = "INSPECTOR" if qa else "MECHANIC"
            letter = "Q" if qa else team[-1]
            for i in range(count):
                person = f"FX-{letter}{shift}-{i + 1:03}"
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
                    dict(base["person_team_map"][0], BEMS_ID=person, TEAM=team, ROLE=role)
                )
                # Source attendance arrives *after* the pre-shift pull. Its absence must not
                # empty the roster. The ordinary reader filters on the LOAD_TIMESTAMP.
                rows["attendance_shift"].append(
                    dict(base["attendance_shift"][0], BEMS_ID=person, SHIFT_NUMBER=shift)
                )
                if qa:
                    certs = ("QA",)
                else:
                    width = 3 if i < max(2, (count + 3) // 4) else (2 if i < (count + 1) // 2 else 1)
                    certs = ("BASE", "SKILL", "RARE")[:width]
                for code in certs:
                    rows["mechanic_certs"].append(
                        dict(base["mechanic_certs"][0], BEMS_ID=person, CERT_CODE=code)
                    )


def _shortage(rows: Rows, base: Rows, line: int, model: int, soi: str, variant: int) -> None:
    # Definite receipt, dated ETA, and missing date exercise both V9 purposes.
    record = 500000 + line
    rows["etracs_active"].append(
        dict(
            base["etracs_active"][0],
            LINE_NUMBER=line,
            MINOR_MODEL_IDENT=str(model),
            USED_ON=soi,
            RECORD_ID=record,
            ETRAC_ECD="2026-10-27" if variant == 1 else None,
        )
    )
    if variant == 0:
        rows["part_events"].append(
            {
                "RECORD_ID": record,
                "EVENT": "RECEIVED",
                "EFFECTIVE_AT_UTC": "2026-10-26T09:30:00Z",
                "OBSERVED_AT_UTC": "2026-10-26T09:35:00Z",
                "EVIDENCE_REF": f"receipt-{record}",
                "PART_EVENT_KEY": f"event-{record}",
                "SOURCE_REVISION": "1",
                "IS_VOIDED": False,
            }
        )


def _operation(
    rows: Rows,
    base: Rows,
    rng: Random,
    line: int,
    operation: int,
    code: str,
    model: int,
    *,
    hold: bool,
    missing: bool,
    inspection: bool,
    repair: bool,
    width: int,
    dst_release: bool,
) -> None:
    soi = f"FX-{line}-J{operation:02}"
    parent = f"FX-{line}-J07" if repair else None
    status = "ON HOLD" if hold else "AVAILABLE"
    tst = inspection and operation == 11
    team = "TST" if tst else ("PROD-B" if repair else _TEAMS[(operation - 1) % 4])
    crew = 1 if tst else (2 if repair or operation in (1, 4, 9, 14) else 1)
    elapsed = 100 if operation in (4, 9) or dst_release else rng.randrange(30, 111, 5)
    rows["master_task_list"].append(
        dict(
            base["master_task_list"][0],
            LINE_NUMBER=line,
            SHOP_ORDER_IDENTIFIER=soi,
            SHOP_ORDER_DESCRIPTION=f"Synthetic operation {operation}",
            CUSTOMER_CODE=code,
            MINOR_MODEL_IDENT=str(model),
            TEAM=team,
            RECORD_KEY=line * 100 + operation,
            SHOP_ORDER_STATUS=status,
            IS_REWORK=repair,
            PARENT_SOI=parent,
            FIRST_AVAILABLE="2026-11-01T00:30:00" if dst_release else None,
        )
    )
    if not missing:
        rows["flow_budget"].append(
            dict(
                base["flow_budget"][0],
                LINE_NUMBER=line,
                JOB_NUMBER=soi,
                TOTAL_MECHANICS=crew,
                CRITICAL_FLOW_MINUTES=elapsed,
                TOTAL_LABOR_MINUTES=elapsed * crew,
                DURATION_SOURCE="SYNTHETIC_TEMPLATE",
            )
        )
    certs = ("TST-1", "TST-2", "TST-3") if tst else ("BASE", "SKILL", "RARE")
    for cert in certs[:width]:
        rows["soi_cert_requirements"].append(
            dict(base["soi_cert_requirements"][0], LINE_NUMBER=line, SOI_ID=soi, CERT_CODE=cert)
        )
    ip = inspection and operation in (4, 9)
    rows["buyoff_plan"].append(
        dict(
            base["buyoff_plan"][0],
            LINE_NUMBER=line,
            SHOP_ORDER_IDENTIFIER=soi,
            SHOP_ORDER_STATUS=status,
            IN_PROCESS_QUALITY_INSP=2 if ip else 0,
            FINAL_QUALITY_INSP=int(operation in (4, 9, 14)),
        )
    )
    if ip:
        for source in base["inspection_holds"]:
            rows["inspection_holds"].append(
                dict(source, LINE_NUMBER=line, SOI=soi, EVIDENCE_REF=f"{soi}-H{source['SEQUENCE']}")
            )
    if repair:
        rows["neo_graph_rework"].append(
            dict(base["neo_graph_rework"][0], LINE_NUMBER=line, PARENT_SOI=parent, CHILD_SOI=soi)
        )
        rows["rework_classification"].append(
            dict(
                base["rework_classification"][0],
                LINE_NUMBER=line,
                ROOT_SOI=parent,
                CHILD_SOI=soi,
                REWORK_CLASS="NC",
                EVIDENCE_REF=soi,
            )
        )


def build_scale_fixture(n: int, seed: int = SEED) -> FixtureSources:
    """Produce a template cut without wall time, attendance guesses or private aircraft pools."""
    if type(n) is not int or n < 5 or type(seed) is not int:
        raise ValueError("INVALID_TEMPLATE_SIZE_OR_SEED")
    rng = Random(seed)
    docs = {
        p.stem: strict_loads(p.read_bytes())
        for p in sorted((_FIXTURES / "inputs/manufacturing_demo").glob("*.json"))
    }
    base = {name: doc["rows"] for name, doc in docs.items()}
    rows: Rows = {name: [] for name in base}
    # Use the same owner-approved proxy, synthetic October scenario, and calendar sources as the
    # demo. Duplicate the NC reference episodes with new identities for each minor model.
    for name in (
        "econ_term",
        "econ_scenario",
        "econ_customer_operator",
        "econ_rate_table",
        "inspection_standards",
    ):
        rows[name] = base[name]
    customers = _customers()
    aircraft = {line: rng.choice(customers) for line in range(1301, 1301 + n)}
    _mapping(rows, base, aircraft)
    _workforce(rows, base, n)
    for model in sorted({m for _, m in aircraft.values()}):
        for source in base["duration_episodes"]:
            if source["REWORK_CLASS"] == "NC":
                rows["duration_episodes"].append(
                    dict(source, MODEL=str(model), EPISODE_KEY=f"FX-{model}-{source['EPISODE_KEY']}")
                )
    lines = list(aircraft)
    candidates = lines[:-2]
    # One in ten carries BOTH sourced IP holds and a TST role (P30-09). Keep one
    # small canary for each variant on the smallest fixtures.
    fraction = (12 * n + 50) // 100
    sampled = rng.sample(candidates, max(3, fraction))
    shortages = {line: i % 3 for i, line in enumerate(sampled)}
    # One aircraft has a confirmed part and a real FIRST_AVAILABLE floor on J14.
    # Its CS744 unload is Oct 26. The final operation can run across the repeated
    # hour on the Oct 31 S3 and incurs late cost even with ample capacity.
    late = sampled[0]
    repairs = set(rng.sample([i for i in candidates if shortages.get(i) != 2], max(1, fraction)))
    inspect = set(
        rng.sample([i for i in candidates if i != late and shortages.get(i) != 2], max(1, n // 10))
    )
    widths = [1] * ((14 * n * 60 + 50) // 100) + [2] * ((14 * n * 25 + 50) // 100)
    widths += [3] * (14 * n - len(widths))
    rng.shuffle(widths)
    rows["scope_receipt"].append(dict(base["scope_receipt"][0], EVIDENCE_REF="synthetic scale fleet"))
    for line, (code, model) in aircraft.items():
        rows["scope_receipt"].append(
            dict(base["scope_receipt"][1], LINE_NUMBER=line, EVIDENCE_REF=f"FX-{line}")
        )
        for day in base["cday_op_plan"]:
            if day["LINE_NUMBER"] == 1301:
                # Include a real open shift over the November 1 fall-back.
                status = (
                    "WORKING"
                    if day["CALENDAR_DATE"] in ("2026-10-31", "2026-11-01")
                    else day["DAY_STATUS"]
                )
                rows["cday_op_plan"].append(dict(day, LINE_NUMBER=line, DAY_STATUS=status))
        rows["cs_windows"].append(
            dict(
                base["cs_windows"][0],
                LINE_NUMBER=line,
                CS_OP_UNLOAD="2026-10-26" if line == late else f"2026-10-{rng.randint(26, 30)}",
            )
        )
        for op in range(1, 15):
            _operation(
                rows,
                base,
                rng,
                line,
                op,
                code,
                model,
                hold=line == lines[-2],
                missing=line == lines[-1],
                inspection=line in inspect,
                repair=line in repairs and op == 5,
                width=widths.pop(),
                dst_release=line == late and op == 14,
            )
        for a, b in _EDGES:
            rows["pnet_dag"].append(
                dict(
                    base["pnet_dag"][0],
                    PREDECESSOR_SOI=f"FX-{line}-J{a:02}",
                    SUCCESSOR_SOI=f"FX-{line}-J{b:02}",
                )
            )
        if line in shortages:
            _shortage(rows, base, line, model, f"FX-{line}-J01", shortages[line])

    stamp = CUTOFF.isoformat().replace("+00:00", "Z")
    for name, doc in docs.items():
        spec = REGISTRY[name]
        doc["rows"] = rows[name]
        receipt = doc["receipt"]
        receipt.update(captured_at_utc=stamp, certified_empty=not rows[name])
        if spec.feed_kind in ("EVENT", "SNAPSHOT"):
            receipt["covered_through_utc"] = stamp
        if spec.row_clock_column and spec.layer == "SOURCE" and not spec.cutoff_column:
            for row in rows[name]:
                row[spec.row_clock_column] = _LOAD
    return FixtureSources(n, seed, CUTOFF, docs)
