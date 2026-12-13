"""A73 and A211. Check the rate file and command boundary independently of SQL loading."""

import csv
import json
from datetime import timedelta
from fractions import Fraction
from io import StringIO
from pathlib import Path
from runpy import run_path
from uuid import UUID

import pytest

from focus.clock import FIXTURE_CLOCK
from focus.config import load_settings
from focus.data.datasets import FixtureDatasetReader
from focus.data.registry import REGISTRY
from focus.economics.rate_file import (
    build,
    load_customer_map,
    load_rate_table,
    parse_rates,
    penalty_terms,
)
from focus.economics.registry import EconomicsRegistry
from focus.policy import load_policy_set
from tests.unit.test_economics_resolution import (
    BASES,
    CHECKPOINTS,
    CUTOFF,
    MAPPINGS,
    SCENARIO,
    TERMS,
    _basis,
    _checkpoint,
    _resolve,
    _with,
)

ROOT = Path(__file__).resolve().parents[2]
EVIDENCE = ROOT / "evidence/14"
RATES = ROOT / "fixtures/economics/airline_economic_proxy.csv"
CUSTOMERS = ROOT / "fixtures/economics/customer_operator_map.csv"


def test_a73_unpriced_pair_listed_never_filled(tmp_path):
    verify = run_path(str(EVIDENCE / "rate_inputs.py"))["verify_export"]
    result = verify(tmp_path / "econ")
    assert result["exit"] == 2
    assert result["operators_without_model_10"] == ["Qatar Airways", "Turkish Airlines"]
    assert result["priced_aircraft"] == 6
    assert result["receipt"]["unpriced"] == [
        {
            "LineNumber": 1307,
            "CustomerCode": "QR",
            "MinorModel": 10,
            "Reason": "UNPRICED_OPERATOR_MODEL",
        },
        {
            "LineNumber": 1308,
            "CustomerCode": "TK",
            "MinorModel": 10,
            "Reason": "UNPRICED_OPERATOR_MODEL",
        },
    ]
    with (tmp_path / "econ" / "economics_term.csv").open(encoding="utf-8", newline="") as stream:
        terms = {(r["CustomerCode"], r["MinorModel"]): r["DailyRate"] for r in csv.DictReader(stream)}
    # Each missing aircraft has prices nearby in both dimensions. No nearest match is legitimate.
    assert terms["BA", "10"] == "84372.07"
    assert terms["QR", "9"] == "66907.91"
    assert terms["TK", "9"] == "65404.10"
    assert terms.get(("QR", "10")) is None and terms.get(("TK", "10")) is None
    historical = json.loads((EVIDENCE / "rate-inputs.json").read_bytes())
    historical["command"].append("--exact-only")
    assert result == historical


def test_rate_table_reads_by_column_name():
    original = load_rate_table(RATES)
    customers = load_customer_map(CUSTOMERS)
    with RATES.open(encoding="utf-8-sig", newline="") as stream:
        rows = list(csv.DictReader(stream))
    # Move all three authoritative fields and contaminate every unused field.
    names = ["daily_airline_economic_proxy_usd", "other_rate", "minor_model", "operator"]
    names.extend(k for k in rows[0] if k not in names)
    output = StringIO(newline="")
    writer = csv.DictWriter(output, fieldnames=names)
    writer.writeheader()
    for row in rows:
        writer.writerow(
            {
                name: row[name]
                if name in {"operator", "minor_model", "daily_airline_economic_proxy_usd"}
                else "999999999.9999"
                for name in names
            }
        )
    shuffled = parse_rates(output.getvalue().encode("utf-8"))
    assert original.file_sha != shuffled.file_sha
    assert original.rows == shuffled.rows
    assert len(original.rows) == 94 and original.operator_count == 63
    assert any(
        r["operator"] == "Aeroméxico" and r["minor_model"] == "787-8" and r["daily_rate"] == "57344.37"
        for r in original.rows
    )

    def prices(rates):
        return {
            (r["CustomerCode"], r["MinorModel"]): r["DailyRate"]
            for r in penalty_terms(rates, customers)
        }

    assert prices(original) == prices(shuffled)


@pytest.fixture
def imported_mean(tmp_path):
    """D-36. Re-read the transport fields of a model mean through the economics resolver."""
    demo = ROOT / "fixtures/inputs/manufacturing_demo"
    policy = load_policy_set(load_settings({})).planning
    reader = FixtureDatasetReader(clock=FIXTURE_CLOCK)
    captures = {
        name: reader.capture(spec, demo, CUTOFF)
        for name, spec in REGISTRY.items()
        if name.startswith("econ_") or name == "cs_windows"
    }
    scenario = captures["econ_scenario"].rows[0]
    out = tmp_path / "csv"
    result = build(
        [
            "--rates",
            str(RATES),
            "--customers",
            str(CUSTOMERS),
            "--aircraft",
            str(ROOT / "tests/data/aircraft_with_unpriced.csv"),
            "--out",
            str(out),
            "--scenario-key",
            scenario["ScenarioKey"],
            "--effective-from",
            scenario["EffectiveFromUtc"] + "Z",
            "--owner",
            "fixture",
        ]
    )
    assert result["exit"] == 0 and not result["unpriced"]
    with (out / "economics_term.csv").open(encoding="utf-8", newline="") as stream:
        (export,) = [
            r for r in csv.DictReader(stream) if r["CustomerCode"] == "QR" and r["MinorModel"] == "10"
        ]
    assert export["ScenarioRevisionId"] == scenario["ScenarioRevisionId"]
    # Decode the CSV as the target SQL types, including the database-generated timestamp.
    row = {k: v or None for k, v in export.items()}
    for field in ("SelectorLength", "MinorModel", "TermVersion"):
        row[field] = int(row[field])
    row["CreatedAtUtc"] = scenario["CreatedAtUtc"]
    mapping = json.loads((demo / f"{MAPPINGS}.json").read_bytes())
    mapping["rows"][0]["CustomerCode"] = "QR"
    (tmp_path / f"{MAPPINGS}.json").write_text(json.dumps(mapping), encoding="utf-8")
    captures[MAPPINGS] = reader.capture(REGISTRY[MAPPINGS], tmp_path, CUTOFF)
    basis = _basis(captures, row)

    def resolve(**changes):
        doc = json.loads((demo / f"{TERMS}.json").read_bytes())
        doc["rows"] = [row | changes]
        (tmp_path / f"{TERMS}.json").write_text(json.dumps(doc), encoding="utf-8")
        captures[TERMS] = reader.capture(REGISTRY[TERMS], tmp_path, CUTOFF)
        assert not captures[TERMS].errors
        return _resolve(captures, policy)

    return policy, captures, scenario, export, basis, resolve


def test_estimated_csv_round_trips_exact_fraction_and_rejects_tampering(imported_mean):
    policy, _, _, export, _, resolve = imported_mean
    term = resolve()
    assert term.term_id == export["TermId"] and term.reasons[0] == "MODEL_RATE_ESTIMATE"
    exact = Fraction(70874150, 11)
    assert term.daily_rate_cents == exact != Fraction(export["DailyRate"]) * 100
    registry = EconomicsRegistry({term.line: term}, policy)
    assert registry.penalty(term.line, term.due_minute + 1) == exact / 1440
    for damaged in (
        {"DailyRate": "1.0000"},
        {"SourceReference": "changed"},
        {"Methodology": "changed"},
    ):
        invalid = resolve(**damaged)
        assert invalid.status == "UNKNOWN" and invalid.daily_rate_cents is None
        assert invalid.reasons[0] == "RATE_TABLE_MISMATCH"


def test_imported_estimate_honors_booked_floor_and_currency(imported_mean):
    """The imported term remains ASSUMED even when it has a booked liability."""
    policy, captures, scenario, _, basis, resolve = imported_mean
    term = resolve()
    exact = Fraction(70874150, 11)
    data = _with(captures, BASES, basis)
    data = _with(data, SCENARIO, dict(scenario, CapFraction="0.2500"))
    history = [
        _checkpoint(2, "9999.0001"),
        _checkpoint(1, "10000"),
        _checkpoint(3, "30000", CreatedAtUtc=CUTOFF + timedelta(milliseconds=1)),
    ]
    booked = _resolve(_with(data, CHECKPOINTS, *history), policy)
    assert booked.reasons == ("MODEL_RATE_ESTIMATE", "ASSUMED_PLANNING_TERM", "CAP_FIELD_NOT_APPLIED")
    assert booked.status == "KNOWN" and booked.authority == "ASSUMED"
    assert booked.term_id == term.term_id and booked.selector is None
    assert booked.rate_table_rate_text is None and booked.daily_rate_cents == exact
    assert booked.original_sale_cents == Fraction(7539999, 100)
    assert booked.accrued_floor_cents == Fraction(99990001, 100) and booked.cap_cents is None
    registry = EconomicsRegistry({booked.line: booked}, policy)
    assert registry.penalty(booked.line, booked.due_minute) == booked.accrued_floor_cents
    assert registry.penalty(booked.line, booked.due_minute + 1440) == exact

    tie = _checkpoint(2, "11111", CheckpointId=str(UUID(int=60)))
    conflict = _resolve(_with(data, CHECKPOINTS, *history, tie), policy)
    assert "CHECKPOINT_SEQUENCE_CONFLICT" in conflict.reasons
    assert conflict.accrued_floor_cents is None and conflict.daily_rate_cents == exact
    foreign = _resolve(_with(data, BASES, dict(basis, Currency="EUR")), policy)
    assert foreign.status == "UNSUPPORTED" and foreign.reasons == ("UNSUPPORTED_CURRENCY",)
    assert foreign.accrued_floor_cents is foreign.daily_rate_cents is None
