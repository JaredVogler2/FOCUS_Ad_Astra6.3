"""Replay the pre-D-36 exact-only export against the eight-line synthetic aircraft list."""

from __future__ import annotations

import csv
import json
import subprocess
import sys
from hashlib import sha256
from pathlib import Path
from tempfile import TemporaryDirectory

ROOT = Path(__file__).resolve().parents[2]
INPUTS = {
    "rates": "fixtures/economics/airline_economic_proxy.csv",
    "customers": "fixtures/economics/customer_operator_map.csv",
    "aircraft": "tests/data/aircraft_with_unpriced.csv",
}
SCENARIO = "AIRLINE-PROXY-2026-11"
EFFECTIVE = "2026-11-11T00:00:00Z"


def _read(path):
    with path.open(encoding="utf-8-sig", newline="") as stream:
        return list(csv.DictReader(stream))


def _digest(path):
    return sha256(path.read_bytes()).hexdigest()


def _verify(condition, label):
    if not condition:
        raise ValueError("Rate evidence mismatch for " + label)


def verify_export(out: Path) -> dict:
    args = [
        "tools/build_economics_rows.py",
        "--rates",
        INPUTS["rates"],
        "--customers",
        INPUTS["customers"],
        "--aircraft",
        INPUTS["aircraft"],
        "--out",
        str(out.resolve()),
        "--scenario-key",
        SCENARIO,
        "--effective-from",
        EFFECTIVE,
        "--owner",
        "synthetic",
        "--exact-only",
    ]
    run = subprocess.run([sys.executable, *args], cwd=ROOT, capture_output=True, text=True, check=False)
    _verify(run.returncode == 2, "partial export exit")
    report = json.loads(run.stdout)
    _verify(report["exit"] == 2 and report["outcome"] == "unpriced", "CLI status")
    receipt_path = out / "build_receipt.json"
    receipt = json.loads(receipt_path.read_bytes())
    counts = receipt["counts"]
    _verify(
        counts
        == {"operators": 63, "rates": 94, "customers": 12, "terms": 26, "aircraft": 8, "unpriced": 2}
        and report["terms"] == 26,
        "counts",
    )
    _verify(
        receipt["input_sha256"] == {k: _digest(ROOT / p) for k, p in INPUTS.items()}, "source hashes"
    )
    outputs = ("economics_scenario.csv", "economics_term.csv", "unpriced.csv")
    _verify(receipt["output_sha256"] == {p: _digest(out / p) for p in outputs}, "export hashes")
    (scenario,) = _read(out / "economics_scenario.csv")
    _verify(
        scenario["ScenarioKey"] == SCENARIO
        and scenario["EffectiveFromUtc"] == EFFECTIVE
        and scenario["ScenarioRevisionId"] == receipt["scenario_revision_id"]
        and scenario["OwnerSubject"] == "synthetic"
        and scenario["Provenance"] == "ASSUMED",
        "scenario",
    )

    operator = {r["CustomerCode"]: r["RateCustomer"] for r in _read(ROOT / INPUTS["customers"])}
    rates = {
        (r["operator"], r["minor_model"]): r["daily_airline_economic_proxy_usd"]
        for r in _read(ROOT / INPUTS["rates"])
    }
    _verify(
        len(operator) == 12 and len(rates) == 94 and len({key[0] for key in rates}) == 63,
        "source identities",
    )
    expected = {
        (code, model): rates[name, "787-" + model]
        for code, name in operator.items()
        for model in ("8", "9", "10")
        if (name, "787-" + model) in rates
    }
    rows = _read(out / "economics_term.csv")
    published = {(r["CustomerCode"], r["MinorModel"]): r["DailyRate"] for r in rows}
    _verify(
        len(rows) == len(published) == 26 and published == expected, "exact operator and model terms"
    )
    _verify(
        all(
            r["SelectorType"] == "CUSTOMER_MODEL"
            and not r["LineNumber"]
            and not r["ContractKey"]
            and r["ScenarioRevisionId"] == receipt["scenario_revision_id"]
            and r["Provenance"] == "ASSUMED"
            and r["Currency"] == "USD"
            for r in rows
        ),
        "term selectors",
    )

    missing = []
    for aircraft in _read(ROOT / INPUTS["aircraft"]):
        key = aircraft["CustomerCode"], aircraft["MinorModel"]
        if key not in published:
            missing.append(
                {
                    "LineNumber": int(aircraft["LineNumber"]),
                    "CustomerCode": key[0],
                    "MinorModel": int(key[1]),
                    "Reason": "UNPRICED_OPERATOR_MODEL",
                }
            )
    _verify(
        [(r["LineNumber"], r["CustomerCode"], r["MinorModel"]) for r in missing]
        == [(1307, "QR", 10), (1308, "TK", 10)],
        "missing customer/model pairs",
    )
    _verify(report["unpriced"] == receipt["unpriced"] == missing, "unpriced CLI and receipt")
    _verify(
        _read(out / "unpriced.csv") == [{k: str(v) for k, v in row.items()} for row in missing],
        "unpriced rows",
    )

    args[args.index("--out") + 1] = "<temporary-directory>/econ"
    return {
        "command": ["python", *args],
        "exit": run.returncode,
        "outcome": report["outcome"],
        "receipt": receipt,
        "receipt_sha256": _digest(receipt_path),
        "operators_without_model_10": [operator[row["CustomerCode"]] for row in missing],
        "priced_aircraft": counts["aircraft"] - len(missing),
        "verified_term_count": len(published),
    }


if __name__ == "__main__":
    with TemporaryDirectory() as temp:
        evidence = verify_export(Path(temp) / "econ")
    # Preserve the original record of the command as run at stage 14.
    historical = json.loads(Path(__file__).with_name("rate-inputs.json").read_bytes())
    historical["command"].append("--exact-only")
    _verify(evidence == historical, "historical receipt and outputs")
    print(
        f"Verified {evidence['verified_term_count']} terms and exit {evidence['exit']} for two unpriced aircraft"
    )
