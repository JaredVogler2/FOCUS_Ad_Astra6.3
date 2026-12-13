"""D-31 owner airline rate import. No fallback pricing, impure IDs or partial exports."""

import csv
from decimal import Decimal
from hashlib import sha256
from pathlib import Path
from uuid import UUID

import pytest

from focus.cli import main
from focus.codec import strict_loads
from focus.economics import rate_file as rf
from tools import economics_seed as seed

ROOT = Path(__file__).resolve().parents[2]
FLEET = ROOT / "tests/data/aircraft_with_unpriced.csv"
HEADER = f"operator,minor_model,{rf.RATE_COLUMN}\n"


def _args(output, *, rates=seed.RATES, customers=seed.CUSTOMERS, aircraft=FLEET):
    return [
        "--rates",
        str(rates),
        "--customers",
        str(customers),
        "--aircraft",
        str(aircraft),
        "--out",
        str(output),
        "--scenario-key",
        seed.RATE_TABLE_KEY,
        "--effective-from",
        seed.EFFECTIVE_FROM + "Z",
        "--owner",
        "fixture-owner",
    ]


def _read_csv(path):
    with path.open(encoding="utf-8", newline="") as f:
        return list(csv.DictReader(f))


def _bundle(directory):
    return {p.name: p.read_bytes() for p in directory.iterdir()}


def test_rate_loader_fixture_rows(tmp_path, capsys):
    fleet = tmp_path / "fleet.csv"
    fleet.write_text("LineNumber,CustomerCode,MinorModel\n1301,BA,10\n1302,JL,8\n")
    out = tmp_path / "export"
    args = _args(out, aircraft=fleet)
    args[args.index("--customers")] = "--customer-codes"
    assert main(["rates", "build", *args]) == 0
    payload = strict_loads(capsys.readouterr().out)
    assert payload["outcome"] == payload["status"] == "ok"
    assert payload["terms"] == 26 and not payload["unpriced"]
    files = _bundle(out)
    receipt = strict_loads(files["build_receipt.json"])
    assert receipt["counts"] == {
        "rates": 94,
        "operators": 63,
        "customers": 12,
        "aircraft": 2,
        "terms": 26,
        "unpriced": 0,
    }
    assert receipt["input_sha256"] == {
        key: sha256(path.read_bytes()).hexdigest()
        for key, path in {"aircraft": fleet, "customers": seed.CUSTOMERS, "rates": seed.RATES}.items()
    }
    assert receipt["output_sha256"] == {
        name: sha256(raw).hexdigest() for name, raw in files.items() if name.endswith(".csv")
    }
    (scenario,) = _read_csv(out / "economics_scenario.csv")
    assert UUID(scenario["ScenarioRevisionId"]).version == 5
    assert scenario["Provenance"] == "ASSUMED" and scenario["Currency"] == "USD"
    assert scenario["IsActive"] == "1" and scenario["CapFraction"] == "0.0000"
    assert (
        scenario["PriorityWeight"] == "1.00000"
        and scenario["EffectiveFromUtc"] == seed.EFFECTIVE_FROM + "Z"
    )
    terms = _read_csv(out / "economics_term.csv")
    assert len(terms) == len({UUID(r["TermId"]) for r in terms}) == 26
    rates = {(r["CustomerCode"], r["MinorModel"]): r["DailyRate"] for r in terms}
    assert len(rates) == 26
    assert rates["BA", "10"] == "84372.07" and rates["JL", "8"] == "46167.96"
    assert min(map(Decimal, rates.values())) == Decimal("46167.96")
    assert max(map(Decimal, rates.values())) == Decimal("84372.07")
    for term in terms:
        assert UUID(term["TermId"]).version == 5
        assert term["ScenarioRevisionId"] == scenario["ScenarioRevisionId"]
        assert term["SelectorType"] == "CUSTOMER_MODEL" and int(term["SelectorLength"]) == len(
            term["CustomerCode"]
        )
        assert term["Currency"] == "USD" and term["OriginalSalePrice"] == "0.0000"
        assert term["LineNumber"] == term["ContractKey"] == term["ApprovedBy"] == ""
        assert term["Provenance"] == "ASSUMED" and term["TermVersion"] == "1"
        assert receipt["input_sha256"]["rates"] in term["SourceReference"]
        assert "CreatedAtUtc" not in term and "SelectorKey" not in term
    assert rf.build(args)["exit"] == 0
    assert _bundle(out) == files
    rebuilt = tmp_path / "rebuild"
    assert rf.build(_args(rebuilt, aircraft=fleet))["exit"] == 0
    assert _bundle(rebuilt) == files
    updated = tmp_path / "updated"
    assert rf.build([*_args(updated, aircraft=fleet), "--term-version", "2"])["exit"] == 0
    v2 = _read_csv(updated / "economics_term.csv")
    assert all(r["TermVersion"] == "2" for r in v2)
    assert {r["TermId"] for r in terms}.isdisjoint(r["TermId"] for r in v2)


def test_rate_loader_unpriced_listed_never_filled(tmp_path, capsys):
    out = tmp_path / "export"
    assert main(["rates", "build", *_args(out)]) == 2
    payload = strict_loads(capsys.readouterr().out)
    assert payload["status"] == "invalid" and payload["outcome"] == "unpriced"
    expected = [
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
    assert payload["unpriced"] == expected
    assert strict_loads((out / "build_receipt.json").read_bytes())["unpriced"] == expected
    assert _read_csv(out / "unpriced.csv") == [{k: str(v) for k, v in row.items()} for row in expected]
    assert not any(
        row["CustomerCode"] in {"QR", "TK"} and row["MinorModel"] == "10"
        for row in _read_csv(out / "economics_term.csv")
    )
    missing = rf.unpriced_pairs(
        [rf.AircraftKey(99, "XX", 9)],
        rf.load_rate_table(seed.RATES),
        rf.load_customer_map(seed.CUSTOMERS),
    )
    assert missing == [rf.UnpricedAircraft(99, "XX", 9, "CUSTOMER_CODE_NOT_MAPPED")]


def test_rate_loader_conflicts_whitespace_case(tmp_path, capsys):
    rates = tmp_path / "rates.csv"
    body = HEADER + "British Airways,787-10,84372.07\n"
    rates.write_text(body + " British Airways ,787-10,84372.0700\n")
    table = rf.load_rate_table(rates)
    customers = rf.parse_customers(
        b'CustomerCode,RateCustomer\nBA," British Airways "\nBA,British Airways\nba,british airways\n'
    )
    terms = rf.penalty_terms(table, customers)
    assert len(terms) == 1 and terms[0]["DailyRate"] == "84372.07" and terms[0]["CustomerCode"] == "BA"
    assert rf.unpriced_pairs([rf.AircraftKey(1, "ba", 10)], table, customers) == [
        rf.UnpricedAircraft(1, "ba", 10, "UNPRICED_OPERATOR_MODEL")
    ]
    rates.write_text(body + "British Airways,787-10,84000.00\n")
    out = tmp_path / "export"
    assert main(["rates", "build", *_args(out, rates=rates)]) == 1
    assert strict_loads(capsys.readouterr().out)["code"] == "RATE_CONFLICT"
    assert not out.exists()


def test_rate_loader_column_by_name(tmp_path):
    a = rf.parse_rates((HEADER + "Aeroméxico,787-8,57344.37\n").encode())
    b = rf.parse_rates(
        (f"\ufeffother,{rf.RATE_COLUMN},minor_model,operator\n0,57344.37,787-8,Aeroméxico\n").encode()
    )
    assert a.rows == b.rows and a.file_sha != b.file_sha
    customers = rf.parse_customers("CustomerCode,RateCustomer\nAM,Aeroméxico\nAX,Aeromexico\n".encode())
    (first,) = rf.penalty_terms(a, customers)
    (second,) = rf.penalty_terms(b, customers)
    assert first["CustomerCode"] == "AM"
    # The evidence binds the original file bytes. All business fields and IDs must agree.
    assert first | {"SourceReference": second["SourceReference"]} == second
    bad = tmp_path / "bad.csv"
    bad.write_text("operator,minor_model,revenue\nAirline,787-8,1.00\n")
    out = tmp_path / "export"
    result = rf.build(_args(out, rates=bad))
    assert result["exit"] == 1 and result["code"] == "RATE_FILE_COLUMN_MISSING"
    assert not out.exists()


def test_rate_loader_matches_sql_seed_without_ordinals():
    raw = seed.RATES.read_bytes()
    customers = seed.CUSTOMERS.read_bytes()
    expected = seed.canonical_sha(
        seed.SCOPE_KEY, seed.parse_rates(raw), seed.parse_customers(customers)
    )
    assert f"RTB-{expected}" in seed.OUT.read_text(encoding="ascii")
    table, mapping = rf.parse_rates(raw), rf.parse_customers(customers)
    assert rf.canonical_sha(seed.SCOPE_KEY, table, mapping) == expected
    header, *rows = raw.splitlines()
    reversed_table = rf.parse_rates(b"\n".join([header, *reversed(rows)]))
    assert (
        table.rows != reversed_table.rows
        and rf.canonical_sha(seed.SCOPE_KEY, reversed_table, mapping) == expected
    )
    assert rf.canonical_sha("other", table, mapping) != expected


@pytest.mark.parametrize(
    "rate", ["", "0", "-1", "1.12345", "1e3", "NaN", "Infinity", "1000000000000000.0000"]
)
def test_rate_decimal_rejected_without_rounding(rate):
    with pytest.raises(rf.RateFileError, match="RATE_VALUE_INVALID"):
        rf.parse_rates((HEADER + f"Operator,787-9,{rate}\n").encode())


def test_all_rate_input_problems_reported_and_previous_export_preserved(tmp_path):
    out = tmp_path / "export"
    assert rf.build(_args(out))["exit"] == 2
    prior = _bundle(out)
    rates, customers, aircraft = (
        tmp_path / name for name in ("rates.csv", "customers.csv", "aircraft.csv")
    )
    rates.write_text(HEADER + "Operator,9,-1\n")
    customers.write_text("CustomerCode,RateCustomer\nCC,One\nCC,Two\nToo_long,Other\n")
    aircraft.write_text("LineNumber,CustomerCode,MinorModel\n0,CC,8\n1,CC,9\n1,AA,10\n")
    result = rf.build(
        [*_args(out, rates=rates, customers=customers, aircraft=aircraft), "--term-version", "0"]
    )
    assert result["exit"] == 1 and result["status"] == "error"
    assert {problem.split()[0] for problem in result["problems"]} == {
        "RATE_MODEL_INVALID",
        "RATE_VALUE_INVALID",
        "CUSTOMER_MAP_CONFLICT",
        "CUSTOMER_CODE_INVALID",
        "AIRCRAFT_LINE_INVALID",
        "AIRCRAFT_MAPPING_CONFLICT",
        "TERM_VERSION_INVALID",
    }
    assert _bundle(out) == prior


def test_rate_output_failure_does_not_publish_partial_changes(tmp_path, monkeypatch):
    out = tmp_path / "export"
    assert rf.build(_args(out))["exit"] == 2
    prior = _bundle(out)

    def disk_full(fd):
        raise OSError("full")

    monkeypatch.setattr(rf.os, "fsync", disk_full)
    assert rf.build([*_args(out), "--term-version", "2"])["code"] == "RATE_OUTPUT_FAILED"
    assert _bundle(out) == prior
    assert list(tmp_path.iterdir()) == [out]


def test_only_owner_approved_proxy_is_priced():
    class AlternativePolicy:
        def __init__(self):
            self.values = {"economics.rate_source": "TICKET_SALES", "economics.rate_column": "revenue"}

        def str(self, key):
            return self.values[key]

    policy = AlternativePolicy()
    with pytest.raises(rf.RateFileError, match="RATE_SOURCE_UNAPPROVED"):
        rf.policy_rate_column(policy)
    policy.values["economics.rate_source"] = "AIRLINE_ECONOMIC_PROXY"
    with pytest.raises(rf.RateFileError, match="RATE_COLUMN_UNAPPROVED"):
        rf.policy_rate_column(policy)


def test_demo_aircraft_use_exact_approved_operator_and_model():
    rates = rf.load_rate_table(seed.RATES)
    operators = rf.load_customer_map(seed.CUSTOMERS)
    aircraft = rf.load_aircraft(FLEET)[:6]
    assert rf.unpriced_pairs(aircraft, rates, operators) == []
    terms = {
        (row["CustomerCode"], row["MinorModel"]): row["DailyRate"]
        for row in rf.penalty_terms(rates, operators)
    }
    assert {row.line: terms[row.customer_code, row.minor_model] for row in aircraft} == {
        1301: "84372.07",
        1302: "55264.43",
        1303: "75960.07",
        1304: "64281.13",
        1305: "55340.34",
        1306: "56508.63",
    }


@pytest.mark.parametrize(
    ("data", "code"),
    [
        (b"\xff", "RATE_FILE_INVALID"),
        ((HEADER + "Company,787-10,84,372.07\n").encode(), "RATE_FILE_INVALID"),
        ((HEADER + " ,787-10,84000\n").encode(), "RATE_OPERATOR_INVALID"),
        ((HEADER.strip() + ",operator\n").encode(), "RATE_FILE_COLUMN_DUPLICATE"),
        (HEADER.encode(), "RATE_TABLE_EMPTY"),
    ],
)
def test_rate_input_rejects_ambiguous_values(data, code):
    with pytest.raises(rf.RateFileError, match=code):
        rf.parse_rates(data)


def test_unrelated_directory_refused(tmp_path):
    existing = tmp_path / "keep"
    existing.write_bytes(b"unrelated")
    assert rf.build(_args(tmp_path))["code"] == "RATE_OUTPUT_FAILED"
    assert _bundle(tmp_path) == {"keep": b"unrelated"}
