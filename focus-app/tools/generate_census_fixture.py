"""Build the manufacturing_demo planning files (reference 14, X-FIX-07).

Run with --check for a byte comparison without creating files. These are raw
capture inputs; a certified empty optional file is no evidence of a missing
duration, contract, inspection or personnel authorization.
"""

from __future__ import annotations

import argparse
import sys
from collections import defaultdict
from datetime import UTC, date, datetime, timedelta
from decimal import Decimal
from hashlib import sha256
from pathlib import Path

ROOT = Path(__file__).resolve().parents[1]
if __name__ == "__main__":
    sys.path.insert(0, str(ROOT))

from focus.codec import canonical_bytes
from focus.data.registry import planning_datasets
from focus.data.source_values import canonical_row
from tools import economics_seed as seed
from tools.demo_economics import economics_rows

DEFAULT_DIR = ROOT / "fixtures" / "inputs" / "manufacturing_demo"
CUT = "2026-10-26T10:00:00Z"
ZONE = "America/New_York"
WALL = "2026-10-26T06:00:00"
DAY = "2026-10-26"
SEED = 2601027

# Line -> customer, minor model text, station 744 unload.
FLEET = {
    1301: ("BA", "10", "2026-10-28"),
    1302: ("AC", "8", "2026-10-28"),
    1303: ("UA", "9", "2026-10-29"),
    1304: ("JL", "9", "2026-10-29"),
    1305: ("SQ", "10", "2026-10-30"),
    1306: ("NH", "9", "2026-10-30"),
}

# Short code, team, flow minutes, simultaneous crew demand, certification codes.
# See evidence/09/FIXTURE.md for the synthetic standards specific to this dataset.
# NC/PU elapsed comes from comparable episodes, independent of flow minutes.
# DONE1 names the synthetic anchor. X-FIX2-01 identifies TST6B as the blocked
# support job. These are 19 source records, not an assumed admission outcome.
JOBS = {
    1301: (
        ("A1", "PROD-A", 120, 2, "A"),
        ("A2", "PROD-A", 90, 2, "AB"),
        ("DONE1", "PROD-A", None, None, ""),
        ("FGI", "PROD-A", 30, 1, ""),
    ),
    1302: (
        ("B1", "PROD-A", 120, 2, "A"),
        ("B2", "PROD-A", 90, 2, "AB"),
        ("FGI", "PROD-A", 40, 1, ""),
    ),
    1303: (
        ("NC3", "PROD-B", 100, 2, "B"),
        ("PU3", "PROD-B", 100, 2, "B"),
        ("ROOT3", "PROD-B", 100, 2, "B"),
    ),
    1304: (("PRE4", "PROD-A", 60, 2, ""), ("ROOT4", "PROD-A", 100, 2, "")),
    1305: (
        ("CHILD5", "PROD-A", 45, 1, ""),
        ("NEXT5", "PROD-A", 60, 2, ""),
        ("ROOT5", "PROD-A", 90, 3, "A"),
    ),
    1306: (
        ("MHE6", "MHE", 25, 1, ("MHE-OP",)),
        ("PSC6", "PSC", 30, 1, ""),
        ("TST6A", "TST", 35, 1, ("TST-1",)),
        ("TST6B", "TST", 30, 0, ""),
    ),
}


def _soi(line, code):
    return f"DEMO-{line}-{code}"


def _work(add):
    add(
        "scope_receipt",
        SITE="DEMO",
        PROGRAM="787",
        SCOPE_BASIS="ALL_WIP",
        EVIDENCE_REF="manufacturing_demo",
    )
    parents = {"NC3": "ROOT3", "PU3": "ROOT3", "CHILD5": "ROOT5"}
    for line, jobs in JOBS.items():
        customer, model, _ = FLEET[line]
        add("scope_receipt", LINE_NUMBER=line, ADMISSION="ADMIT", EVIDENCE_REF=f"demo-{line}")
        for i, (code, team, minutes, crew, certs) in enumerate(jobs, 1):
            soi = _soi(line, code)
            status = {"ROOT4": "IN WORK", "DONE1": "COMPLETE"}.get(code, "AVAILABLE")
            add(
                "master_task_list",
                SHOP_ORDER_IDENTIFIER=soi,
                SHOP_ORDER_DESCRIPTION=f"Demonstration {code}",
                LINE_NUMBER=line,
                SHOP_ORDER_STATUS=status,
                TEAM=team,
                CURRENT_CONTROL_STATION="0744",
                MINOR_MODEL_IDENT=model,
                CUSTOMER_CODE=customer,
                PARENT_SOI=_soi(line, parents[code]) if code in parents else None,
                FIRST_AVAILABLE="2026-10-28T00:00:00" if code == "PRE4" else None,
                ACT_START="2026-10-26T05:00:00" if code == "ROOT4" else None,
                ACT_COMP="2026-10-26T05:35:00" if code == "DONE1" else None,
                LOAD_TIMESTAMP=WALL,
                PLANNING_SYSTEM_NAME="DEMO",
                IS_REWORK=code in ("NC3", "PU3"),
                RECORD_KEY=SEED + line * 100 + i,
            )
            if minutes is not None or crew is not None:
                add(
                    "flow_budget",
                    JOB_NUMBER=soi,
                    LINE_NUMBER=line,
                    CRITICAL_FLOW_MINUTES=minutes,
                    TOTAL_MECHANICS=crew,
                    PRIMARY_MECHANIC_COUNT=2 if code == "ROOT5" else None,
                    ASSIST_COUNT=1 if code == "ROOT5" else None,
                    TOTAL_LABOR_MINUTES=minutes * crew if minutes and crew else None,
                    DURATION_SOURCE="SYNTHETIC_DEMO",
                    LOAD_TIMESTAMP="2026-10-26T05:35:00",
                )
            add(
                "buyoff_plan",
                SHOP_ORDER_IDENTIFIER=soi,
                LINE_NUMBER=line,
                SHOP_ORDER_STATUS=status,
                ODAUNITMEMBER_INSP=int(code == "ROOT3"),
                FINAL_QUALITY_INSP=int(code in ("ROOT3", "ROOT4")),
                IN_PROCESS_QUALITY_INSP=2 if code == "ROOT3" else 0,
                LOAD_TIMESTAMP=WALL,
            )
            for cert in certs:
                add(
                    "soi_cert_requirements",
                    SOI_ID=soi,
                    LINE_NUMBER=line,
                    CERT_CODE=cert,
                    REQ_CERT="Y",
                    SNAPSHOT_TS=WALL,
                )
            if not certs and code != "TST6B":
                add(
                    "requirement_census",
                    SOI_ID=soi,
                    LINE_NUMBER=line,
                    STATUS="AFFIRMATIVELY_NONE",
                    EVIDENCE_REF=soi,
                )
    for cert in ("B", "C"):
        add(
            "requirement_alternatives",
            LINE_NUMBER=1305,
            SOI_ID=_soi(1305, "ROOT5"),
            GROUP_ID="G1",
            CERT_CODE=cert,
            APPROVAL_REF="DEMO-ROOT5-G1",
        )
    for line, pred, succ in (
        (1301, "A1", "A2"),
        (1302, "B1", "B2"),
        (1304, "PRE4", "ROOT4"),
        (1305, "ROOT5", "NEXT5"),
    ):
        add(
            "pnet_dag",
            PREDECESSOR_SOI=_soi(line, pred),
            SUCCESSOR_SOI=_soi(line, succ),
            RELATIONSHIP_TYPE="FINISH <= START",
            IS_HARD="Y",
            OFFSET_MINUTES=0,
            LOAD_TIMESTAMP=WALL,
        )
    root = _soi(1303, "ROOT3")
    for kind in ("NC", "PU"):
        child = _soi(1303, kind + "3")
        add(
            "neo_graph_rework",
            LINE_NUMBER=1303,
            PARENT_SOI=root,
            CHILD_SOI=child,
            CHILD_STATUS="AVAILABLE",
            SNAPSHOT_TS=WALL,
        )
        add(
            "rework_classification",
            LINE_NUMBER=1303,
            CHILD_SOI=child,
            REWORK_CLASS=kind,
            ROOT_SOI=root,
            DEFECT_ORIGIN_TEAM="PROD-A" if kind == "NC" else "SUPPLIER-DEMO",
            EVIDENCE_REF=child,
        )
    for seq, work, inspection in ((1, 40, 20), (2, 80, 25)):
        add(
            "inspection_holds",
            LINE_NUMBER=1303,
            SOI=root,
            SEQUENCE=seq,
            AFTER_WORK_MINUTES=work,
            INSPECTOR_MINUTES=inspection,
            EVIDENCE_REF=f"FIXTURE-OP-{work:04d}",
        )
    add(
        "inspection_standards",
        INSPECTION_TYPE="ODAUNITMEMBER",
        DURATION_MINUTES=20,
        SCHEDULING_RELATIONSHIP="PARALLEL_BRANCH",
    )
    add(
        "work_progress",
        LINE_NUMBER=1304,
        SOI=_soi(1304, "ROOT4"),
        PERFORMED_ELAPSED_MINUTES=40,
        REMAINING_ELAPSED_MINUTES=60,
        AS_OF_UTC="2026-10-26T09:40:00Z",
        EVIDENCE_REF="DEMO-1304-ROOT4",
    )
    add(
        "etracs_active",
        RECORD_ID=50501,
        LINE_NUMBER=1305,
        MINOR_MODEL_IDENT="10",
        USED_ON=_soi(1305, "CHILD5"),
        ETRAC_ECD="2026-10-27",
        TEAM="PROD-A",
        LOAD_TIMESTAMP=WALL,
    )


def _duration_history(add):
    """Completed comparable episodes and the separate P09-10 clock union example."""

    def utc(when):
        return when.isoformat().replace("+00:00", "Z")

    for kind, hour in (("CI", 12), ("NC", 15), ("PU", 18)):
        for index, elapsed in enumerate(range(30, 60)):
            completed = datetime(2026, 9, 25, hour, tzinfo=UTC) + timedelta(days=index)
            add(
                "duration_episodes",
                EPISODE_KEY=f"DEMO-{kind}-{index + 1:02d}",
                REWORK_CLASS=kind,
                TEAM="PROD-B",
                MODEL="9",
                CREW=2,
                ELAPSED_MINUTES=f"{elapsed}.000000",
                PERSON_EFFORT_MINUTES=f"{2 * elapsed}.000000",
                CYCLE_MINUTES=f"{elapsed + 10}.000000",
                STATUS="verified_complete",
                COMPLETED_AT_UTC=utc(completed),
                SOURCE="SYNTHETIC_DEMO",
                SOURCE_REVISION="1",
                OBSERVED_AT_UTC=utc(completed + timedelta(minutes=1)),
            )

    origin = datetime(2026, 10, 26, 7, 40, tzinfo=UTC)
    for key, owner, start, end, voided in (
        ("CLK-1", "P1", 0, 60, False),
        ("CLK-2", "P2", 10, 20, False),
        ("CLK-3", "P1", 60, 90, False),
        ("CLK-4", "P2", 100, 110, False),
        ("CLK-5", "P1", 90, 100, True),
    ):
        add(
            "clock_observations",
            SOURCE_EVENT_KEY=key,
            LINE_NUMBER=1303,
            NATIVE_SOI="DEMO-1303-UNION",
            PERSON_KEY=owner,
            EPISODE_KEY="UNION-DEMO",
            TEAM="PROD-B",
            REWORK_CLASS="NC",
            START_UTC=utc(origin + timedelta(minutes=start)),
            END_UTC=utc(origin + timedelta(minutes=end)),
            SOURCE_REVISION="1",
            IS_VOIDED=voided,
            OBSERVED_AT_UTC="2026-10-26T09:35:00Z",
        )


def _calendar(add):
    start = date(2026, 10, 24)
    for line, (_, _, unload) in FLEET.items():
        generation = {
            "LINE_NUMBER": line,
            "LOAD_ID": 7001,
            "IS_ACTIVE": True,
            "LOAD_TS": WALL,
            "LAST_MODIFIED_DT": DAY,
        }
        add(
            "cs_windows",
            **generation,
            MBU="DEMO",
            CONTROL_STATION=744,
            LOAD_OFFSET=0,
            UNLOAD_OFFSET=0,
            CS_OP_LOAD=DAY,
            CS_OP_UNLOAD=unload,
        )
        for offset in range((date(2026, 11, 15) - start).days + 1):
            day = start + timedelta(days=offset)
            status = "WEEKEND" if day.weekday() >= 5 else "WORKING"
            if day == start:
                status = "WORKING"
            elif day in (date(2026, 10, 25), date(2026, 11, 2)):
                status = "NONWORKING"
            add("cday_op_plan", **generation, CALENDAR_DATE=day.isoformat(), DAY_STATUS=status)


def _workforce(add):
    # R11a-11, P07-01/02 and X-FIX2-04. Each shift has its own people.
    for prefix, team, holdings in (
        ("A", "PROD-A", ("A", "A", "A", "A", "AB", "AB", "ABC", "AC")),
        ("B", "PROD-B", ("B", "B", "B", "BC")),
        ("Q", "QA", ("QA", "QA", "OTHER", "OTHER")),
    ):
        role = "INSPECTOR" if team == "QA" else "MECHANIC"
        third = {"A": ("A", "A", "AB"), "B": holdings, "Q": ("QA", "QA")}[prefix]
        for shift, group in enumerate((holdings, holdings, third), 1):
            for number, bundle in enumerate(group, 1):
                person = f"DEMO-{prefix}{shift}-{number:02d}"
                add(
                    "person_team_map",
                    BEMS_ID=person,
                    ROLE=role,
                    TEAM=team,
                    IN_SCOPE=True,
                    BASIS="DEMO",
                    EFFECTIVE_FROM="2026-01-01T00:00:00",
                    EVIDENCE_COUNT=1,
                    LOOKBACK_DAYS=1,
                    LOAD_TIMESTAMP=WALL,
                )
                add(
                    "shift_roster",
                    PERSON_KEY=person,
                    TEAM=team,
                    ROLE=role,
                    SITE="DEMO",
                    SHIFT_NUMBER=shift,
                    EFFECTIVE_FROM="2026-01-01",
                    BASIS="DEMO",
                    EVIDENCE_REF=person,
                )
                add(
                    "attendance_shift",
                    PRODUCTION_DAY=DAY,
                    SHIFT_NUMBER=shift,
                    BEMS_ID=person,
                    PRESENT=person != "DEMO-A1-03",
                    SOURCE="DEMO",
                    LOAD_TIMESTAMP=WALL,
                )
                for cert in (bundle,) if prefix == "Q" else bundle:
                    add(
                        "mechanic_certs",
                        BEMS_ID=person,
                        CERT_CODE=cert,
                        STATUS="ACTIVE",
                        LAST_CERT_DATE="2026/01/01",
                        CERT_EXP_DATE="2027/12/31",
                        SNAPSHOT_TS=WALL,
                    )
    # P08-04. The active holding remains intact. The event supplies the exclusion.
    add(
        "holding_events",
        BEMS_ID="DEMO-A1-08",
        CERT_CODE="C",
        EVENT="REVOKED",
        EFFECTIVE_AT_UTC="2026-10-25T04:00:00Z",
        OBSERVED_AT_UTC="2026-10-25T04:00:00Z",
        EVIDENCE_REF="DEMO-A1-08-C-REVOKED",
        HOLDING_EVENT_KEY="DEMO-A1-08-C-REVOKED",
        SOURCE_REVISION="1",
        IS_VOIDED=False,
    )
    add(
        "availability_exceptions",
        PERSON_KEY="DEMO-A1-06",
        PRODUCTION_DAY="2026-10-28",
        SHIFT_NUMBER=1,
        KIND="LEAVE",
        OBSERVED_AT_UTC=CUT,
        EVIDENCE_REF="demo-leave",
        EXCEPTION_KEY="DEMO-A1-06-LEAVE",
        SOURCE_REVISION="1",
        LOCAL_TIME_ZONE=ZONE,
        IS_VOIDED=False,
    )


def _active_views(add):
    # Same two files, parser and immutable revision as the SQL installation seed.
    raw = seed.RATES.read_bytes()
    rates = seed.parse_rates(raw)
    customers = seed.parse_customers(seed.CUSTOMERS.read_bytes())
    table_id = "RTB-" + seed.canonical_sha(seed.SCOPE_KEY, rates, customers)
    file_sha = sha256(raw).hexdigest()
    for row in rates:
        add(
            "econ_rate_table",
            ScopeKey=seed.SCOPE_KEY,
            RateTableId=table_id,
            HeadVersion=1,
            RateTableKey=seed.RATE_TABLE_KEY,
            FileSha=file_sha,
            EffectiveFromUtc=seed.EFFECTIVE_FROM + "Z",
            OperatorName=row["operator"],
            MinorModel=seed.MODELS[row["minor_model"]],
            MinorModelText=row["minor_model"],
            DailyRateText=row["daily_rate"],
            DailyRate=format(Decimal(row["daily_rate"]), ".4f"),
            SourceRowOrdinal=row["ordinal"],
        )
    for row in customers:
        add(
            "econ_customer_operator",
            ScopeKey=seed.SCOPE_KEY,
            RateTableId=table_id,
            CustomerCode=row["customer_code"],
            OperatorName=row["operator"],
            SourceRowOrdinal=row["ordinal"],
        )


def documents():
    specs = {s.name: s for s in planning_datasets() if s.layer in ("SOURCE", "LANDING")}
    rows = defaultdict(list)

    def add(name, **values):
        spec = specs[name]
        unknown = values.keys() - set(spec.projection)
        missing = [k for k in spec.projection if values.get(k) is None and not spec.nullable[k]]
        if unknown or missing:
            raise ValueError(f"{name} unknown {sorted(unknown)}, required {missing}")
        row = {k: values.get(k) for k in spec.projection}
        _, issues = canonical_row(spec, row, len(rows[name]))
        if issues:
            raise ValueError(f"{name} {issues[0].column} {issues[0].code}")
        rows[name].append(row)

    _work(add)
    _duration_history(add)
    _calendar(add)
    _workforce(add)
    _active_views(add)
    for name, items in economics_rows(rows["master_task_list"]).items():
        for item in items:
            add(name, **item)
    for name, spec in specs.items():
        captured = rows[name]
        receipt = {
            "dataset": name,
            "source_timezone": ZONE,
            "certified_empty": not captured,
            "captured_at_utc": CUT,
            "row_clock_column": spec.row_clock_column,
        }
        if spec.feed_kind == "EVENT":
            receipt["covered_through_utc"] = CUT
        yield name, {"receipt": receipt, "columns": list(spec.projection), "rows": captured}


def generate(output: Path = DEFAULT_DIR, *, check: bool = False) -> tuple[str, ...]:
    """Write the scenario, or report missing, unexpected and stale files in check mode."""
    if not check:
        output.mkdir(parents=True, exist_ok=True)
    expected = set()
    mismatches = []
    for name, doc in documents():
        path = output / (name + ".json")
        expected.add(path)
        raw = canonical_bytes(doc) + b"\n"
        if check:
            if not path.is_file() or path.read_bytes() != raw:
                mismatches.append(path.name)
        else:
            path.write_bytes(raw)
    mismatches.extend(p.name for p in set(output.glob("*.json")) - expected)
    return tuple(sorted(mismatches))


def main() -> int:
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("--output", type=Path, default=DEFAULT_DIR)
    parser.add_argument("--check", action="store_true")
    args = parser.parse_args()
    differences = generate(args.output, check=args.check)
    if differences:
        print("Fixture differences", *differences, file=sys.stderr)
    return int(bool(differences))


if __name__ == "__main__":
    raise SystemExit(main())
