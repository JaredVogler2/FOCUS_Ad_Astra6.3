"""A73 and A211. Check the rate file and command boundary independently of SQL loading."""

import csv
import json
from io import StringIO
from pathlib import Path
from runpy import run_path

from focus.economics.rate_file import (
    load_customer_map,
    load_rate_table,
    parse_rates,
    penalty_terms,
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
    assert result == json.loads((EVIDENCE / "rate-inputs.json").read_bytes())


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
