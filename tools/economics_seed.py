#!/usr/bin/env python3
"""Generate sql/seed/01_airline_economic_proxy.sql: the owner's airline economic proxy rate table stored in SQL Server.

The seed calls focus.usp_LoadEconomicRateTable with the exact bytes of fixtures/economics/airline_economic_proxy.csv and
fixtures/economics/customer_operator_map.csv (base64), their SHA-256, the parsed rows and the canonical SHA-256, then
activates the revision for the fixture scope with focus.usp_ActivateEconomicRateTable. tools/verify_sql_server.sh applies
it to every disposable verification database, so the full table (94 rates, 63 operators) is loaded, re-hashed and
checked by the engine on every run. Production loads use `python -m focus.cli rates load` with the same parse rules.

    python tools/economics_seed.py           # write the seed
    python tools/economics_seed.py --check   # exit 1 when the committed seed is stale (CI)

Parse rules (docs/reference/09_DATA_SOURCES.md §6.2 — identical to focus/economics/rate_file.py):
  * UTF-8, a leading BOM removed, a header row, columns found by name; the rate file needs `operator`, `minor_model` and
    the policy column `daily_airline_economic_proxy_usd` (no other column is read); the customer list needs
    `CustomerCode`, `RateCustomer`.
  * Names compared after removing leading and trailing whitespace only (case and accents count).
  * minor_model exactly 787-8, 787-9 or 787-10; the rate is decimal text > 0 with at most 4 decimals, parsed exactly.
  * Identical duplicate rate rows collapse (first ordinal kept); different rates for one (operator, model) → error.
  * Customer codes are 1..7 characters; two operators for one code → error.
The output is pure ASCII (JSON escapes for non-ASCII names, base64 for bytes), so no client code page can alter it.
"""
from __future__ import annotations

import argparse
import base64
import csv
import hashlib
import io
import json
import sys
from decimal import Decimal, InvalidOperation
from pathlib import Path

ROOT = Path(__file__).resolve().parents[1]
RATES = ROOT / "fixtures" / "economics" / "airline_economic_proxy.csv"
CUSTOMERS = ROOT / "fixtures" / "economics" / "customer_operator_map.csv"
OUT = ROOT / "sql" / "seed" / "01_airline_economic_proxy.sql"
RATE_COLUMN = "daily_airline_economic_proxy_usd"
MODELS = {"787-8": 8, "787-9": 9, "787-10": 10}
SCOPE_KEY = "SITE=DEMO;PROGRAM=787"
RATE_TABLE_KEY = "AIRLINE-PROXY-2026-11"
EFFECTIVE_FROM = "2026-11-11T00:00:00"
DECISION_REF = "D-31"
OWNER_SUBJECT = "program owner (D-31, 2026-11-11)"


class RateFileError(Exception):
    pass


def read_csv(data: bytes, required: tuple[str, ...], label: str) -> list[dict[str, str]]:
    text = data.decode("utf-8")
    if text.startswith("\ufeff"):
        text = text[1:]
    reader = csv.DictReader(io.StringIO(text, newline=""))
    missing = [c for c in required if c not in (reader.fieldnames or [])]
    if missing:
        raise RateFileError(f"RATE_FILE_COLUMN_MISSING: {label} lacks {missing}")
    return list(reader)


def parse_rates(data: bytes) -> list[dict]:
    rows = read_csv(data, ("operator", "minor_model", RATE_COLUMN), "rate file")
    seen: dict[tuple[bytes, int], dict] = {}
    problems = []
    for ordinal, row in enumerate(rows, start=1):
        operator = (row["operator"] or "").strip()
        model_text = (row["minor_model"] or "").strip()
        rate_text = (row[RATE_COLUMN] or "").strip()
        if not operator:
            problems.append(f"row {ordinal}: RATE_OPERATOR_INVALID (blank operator)")
            continue
        if model_text not in MODELS:
            problems.append(f"row {ordinal}: RATE_MODEL_INVALID {model_text!r}")
            continue
        try:
            rate = Decimal(rate_text)
        except InvalidOperation:
            problems.append(f"row {ordinal}: RATE_VALUE_INVALID {rate_text!r}")
            continue
        exponent = rate.as_tuple().exponent
        if not rate.is_finite() or rate <= 0 or (isinstance(exponent, int) and exponent < -4) or not all(
                ch.isdigit() or ch == "." for ch in rate_text):
            problems.append(f"row {ordinal}: RATE_VALUE_INVALID {rate_text!r}")
            continue
        key = (operator.encode("utf-8"), MODELS[model_text])
        entry = {"operator": operator, "minor_model": model_text, "daily_rate": rate_text, "ordinal": ordinal}
        if key in seen:
            if Decimal(seen[key]["daily_rate"]) != rate:
                problems.append(f"row {ordinal}: RATE_CONFLICT {operator} {model_text}: "
                                f"{seen[key]['daily_rate']} (row {seen[key]['ordinal']}) vs {rate_text}")
            continue                                             # identical duplicate collapses (first ordinal kept)
        seen[key] = entry
    if problems:
        raise RateFileError("; ".join(problems))
    return [seen[k] for k in sorted(seen)]


def parse_customers(data: bytes) -> list[dict]:
    rows = read_csv(data, ("CustomerCode", "RateCustomer"), "customer list")
    seen: dict[bytes, dict] = {}
    problems = []
    for ordinal, row in enumerate(rows, start=1):
        code = (row["CustomerCode"] or "").strip()
        operator = (row["RateCustomer"] or "").strip()
        if not code or len(code) > 7 or not operator:
            problems.append(f"row {ordinal}: CUSTOMER_CODE_INVALID {code!r}")
            continue
        key = code.encode("utf-8")
        if key in seen and seen[key]["operator"] != operator:
            problems.append(f"row {ordinal}: CUSTOMER_MAP_CONFLICT {code}")
            continue
        seen.setdefault(key, {"customer_code": code, "operator": operator, "ordinal": ordinal})
    if problems:
        raise RateFileError("; ".join(problems))
    return [seen[k] for k in sorted(seen)]


def canonical_sha(scope_key: str, rates: list[dict], customers: list[dict]) -> str:
    """SHA-256 of the canonical JSON of the parsed content (ordinals excluded: the same rates give the same id)."""
    doc = {"scope_key": scope_key,
           "rates": [{"operator": r["operator"], "minor_model": r["minor_model"], "daily_rate": r["daily_rate"]} for r in rates],
           "customers": [{"customer_code": c["customer_code"], "operator": c["operator"]} for c in customers]}
    raw = json.dumps(doc, sort_keys=True, separators=(",", ":"), ensure_ascii=False).encode("utf-8")
    return hashlib.sha256(raw).hexdigest()


def sql_literal(text: str) -> str:
    assert text.isascii(), text
    return text.replace("'", "''")


def chunked_varchar(name: str, b64: str, width: int = 120) -> list[str]:
    lines = [f"DECLARE {name} varchar(max) = CAST('' AS varchar(max));"]
    for i in range(0, len(b64), width):
        lines.append(f"SET {name} += '{b64[i:i + width]}';")
    return lines


def json_rows_sql(name: str, rows: list[dict]) -> list[str]:
    lines = [f"DECLARE {name} nvarchar(max) = CAST(N'' AS nvarchar(max));", f"SET {name} += N'[';"]
    for i, row in enumerate(rows):
        item = json.dumps(row, sort_keys=True, separators=(",", ":"), ensure_ascii=True)
        lines.append(f"SET {name} += N'{',' if i else ''}{sql_literal(item)}';")
    lines.append(f"SET {name} += N']';")
    return lines


def render() -> str:
    rate_bytes, customer_bytes = RATES.read_bytes(), CUSTOMERS.read_bytes()
    rates, customers = parse_rates(rate_bytes), parse_customers(customer_bytes)
    file_sha = hashlib.sha256(rate_bytes).hexdigest()
    customer_sha = hashlib.sha256(customer_bytes).hexdigest()
    csha = canonical_sha(SCOPE_KEY, rates, customers)
    rate_table_id = "RTB-" + csha
    operators = len({r["operator"] for r in rates})
    rate_rows = [{"ordinal": r["ordinal"], "operator": r["operator"], "minor_model": r["minor_model"],
                  "daily_rate": r["daily_rate"]} for r in sorted(rates, key=lambda r: r["ordinal"])]
    customer_rows = [{"ordinal": c["ordinal"], "customer_code": c["customer_code"], "operator": c["operator"]}
                     for c in sorted(customers, key=lambda c: c["ordinal"])]
    out = [
        "-- 01_airline_economic_proxy.sql - the owner's airline economic proxy rate table stored in SQL Server (D-31).",
        "-- GENERATED by tools/economics_seed.py from fixtures/economics/airline_economic_proxy.csv and",
        "-- fixtures/economics/customer_operator_map.csv. DO NOT EDIT BY HAND (CI runs `python tools/economics_seed.py --check`).",
        f"-- Rates: {len(rates)} (operator, minor model) rows, {operators} operators; customer codes: {len(customers)}.",
        f"-- Rate file SHA-256:      {file_sha}",
        f"-- Customer list SHA-256:  {customer_sha}",
        f"-- RateTableId:            {rate_table_id}",
        f"-- Loads the revision with focus.usp_LoadEconomicRateTable (exact file bytes, hashed by the engine) and activates it",
        f"-- for scope {SCOPE_KEY} with focus.usp_ActivateEconomicRateTable. Re-running it is an idempotent replay.",
        "SET NOCOUNT ON;",
        "SET XACT_ABORT ON;",
    ]
    out += chunked_varchar("@file", base64.b64encode(rate_bytes).decode("ascii"))
    out += chunked_varchar("@customerFile", base64.b64encode(customer_bytes).decode("ascii"))
    out += json_rows_sql("@rates", rate_rows)
    out += json_rows_sql("@customers", customer_rows)
    out += [
        "DECLARE @replayed bit, @current bigint, @expected bigint, @version bigint;",
        "EXEC focus.usp_LoadEconomicRateTable",
        f"    @RateTableId = '{rate_table_id}', @ScopeKey = N'{sql_literal(SCOPE_KEY)}', @RateTableKey = '{RATE_TABLE_KEY}',",
        f"    @SourceFileName = N'{RATES.name}', @CustomerFileName = N'{CUSTOMERS.name}', @RateColumn = '{RATE_COLUMN}',",
        f"    @DecisionRef = '{DECISION_REF}', @OwnerSubject = N'{sql_literal(OWNER_SUBJECT)}', @EffectiveFromUtc = '{EFFECTIVE_FROM}',",
        f"    @FileSha = '{file_sha}', @CustomerFileSha = '{customer_sha}', @CanonicalSha = '{csha}',",
        "    @FileB64 = @file, @CustomerFileB64 = @customerFile, @RatesJson = @rates, @CustomersJson = @customers,",
        "    @Replayed = @replayed OUTPUT;",
        f"SELECT @current = Version FROM focus.EconomicRateTableHead WHERE ScopeKey = N'{sql_literal(SCOPE_KEY)}';",
        "SET @expected = ISNULL(@current, 0);",
        f"EXEC focus.usp_ActivateEconomicRateTable @ScopeKey = N'{sql_literal(SCOPE_KEY)}', @RateTableId = '{rate_table_id}',",
        f"    @ExpectedVersion = @expected, @DecisionRef = '{DECISION_REF}', @ActivatedBy = N'tools/economics_seed.py',",
        "    @NewVersion = @version OUTPUT;",
        f"IF (SELECT COUNT(*) FROM focus.vActiveEconomicRate WHERE ScopeKey = N'{sql_literal(SCOPE_KEY)}') <> {len(rates)}",
        "    THROW 59990, 'SEED FAILED: the active rate table does not hold every rate row', 1;",
        f"PRINT 'SEEDED airline economic proxy rate table {rate_table_id[:16]}... ({len(rates)} rates, {operators} operators)';",
        "",
    ]
    text = "\n".join(out)
    assert text.isascii()
    return text


def main() -> int:
    ap = argparse.ArgumentParser(description=__doc__.splitlines()[0])
    ap.add_argument("--check", action="store_true", help="fail when the committed seed differs from a fresh render")
    args = ap.parse_args()
    try:
        text = render()
    except RateFileError as exc:
        print(f"economics_seed: {exc}", file=sys.stderr)
        return 1
    if args.check:
        current = OUT.read_text(encoding="ascii") if OUT.exists() else ""
        if current != text:
            print(f"economics_seed: {OUT.relative_to(ROOT)} is stale - run python tools/economics_seed.py", file=sys.stderr)
            return 1
        print(f"economics_seed: {OUT.relative_to(ROOT)} is current")
        return 0
    OUT.parent.mkdir(parents=True, exist_ok=True)
    OUT.write_text(text, encoding="ascii", newline="\n")
    print(f"economics_seed: wrote {OUT.relative_to(ROOT)}")
    return 0


if __name__ == "__main__":
    sys.exit(main())
