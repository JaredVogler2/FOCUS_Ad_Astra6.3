"""A211. Exercise exactly the same revision store with files and the disposable server."""

from concurrent.futures import ThreadPoolExecutor
from dataclasses import replace
from datetime import UTC, datetime, timedelta
from fractions import Fraction
from hashlib import sha256
from pathlib import Path
from uuid import uuid4

import pytest

from focus.cli import main
from focus.codec import strict_loads
from focus.config import load_settings
from focus.data.sql import SqlError
from focus.data.sql_store import SqlStore
from focus.economics import rate_file, rates_cli
from focus.economics.rate_table_store import LoadResult, RateTableStore

pytestmark = pytest.mark.sqlserver

ROOT = Path(__file__).resolve().parents[2]
FILES = ROOT / "fixtures/economics"
RATES = FILES / "airline_economic_proxy.csv"
CUSTOMERS = FILES / "customer_operator_map.csv"
SCOPE = "SITE=DEMO;PROGRAM=787"
KEY = "AIRLINE-PROXY-2026-11"
WHEN = datetime(2026, 11, 11, tzinfo=UTC)


def _load(repo, scope, key=KEY, *, raw=None, customer_bytes=None, effective=WHEN):
    rb = raw or RATES.read_bytes()
    cb = customer_bytes or CUSTOMERS.read_bytes()
    rates = rate_file.parse_rates(rb)
    customers = rate_file.parse_customers(cb)
    digest = rate_file.canonical_sha(scope, rates, customers)
    return repo.load(
        rb,
        cb,
        rates,
        customers,
        scope,
        key,
        "D-31",
        effective,
        "fixture operator",
        digest,
        RATES.name,
        CUSTOMERS.name,
        rate_file.RATE_COLUMN,
    )


def test_rates_load_stores_exact_bytes_and_replays(store):
    repo = RateTableStore(store)
    scope = SCOPE + ":" + uuid4().hex
    assert repo.active(scope) is None and repo.active_rows(scope) == ([], [])
    result = _load(repo, scope)
    ident = result.rate_table_id
    assert not result.replayed and repo.active(scope) is None
    assert _load(RateTableStore(store), scope) == LoadResult(ident, True)
    original = repo.stored_bytes(ident)
    assert (
        original.rate_bytes == RATES.read_bytes() and original.customer_bytes == CUSTOMERS.read_bytes()
    )
    assert repo.verify(ident)
    assert repo.activate(scope, ident, 0, "D-31") == 1
    assert repo.activate(scope, ident, 0, "D-31") == 1
    assert repo.active(scope).effective_from == WHEN
    assert repo.active(scope + " ") is None and repo.coverage(scope.lower()) == ()
    rates, customers = repo.active_rows(scope)
    assert (len(rates), len({r["OperatorName"] for r in rates}), len(customers)) == (94, 63, 12)
    assert {r["RateTableId"] for r in rates + customers} == {ident}
    prices = repo.source_coverage(scope)
    assert len(prices) == 36 and sum(r["PriceStatus"] == "PRICED" for r in prices) == 26
    for code in ("QR", "TK"):
        (missing,) = [r for r in prices if r["CustomerCode"] == code and r["MinorModel"] == 10]
        assert missing["DailyRateText"] is None and missing["PriceStatus"] == "UNPRICED_OPERATOR_MODEL"
    planning = repo.coverage(scope)
    assert len(planning) == len(prices) == 36
    assert sum(p["PriceStatus"] == "MODEL_RATE_ESTIMATE" for p in planning) == 10
    for source, row in zip(prices, planning, strict=True):
        if source["PriceStatus"] == "PRICED":
            assert source == row
            continue
        assert source["DailyRate"] is source["DailyRateText"] is row["DailyRateText"] is None
        assert source["CustomerCode"] == row["CustomerCode"]
        assert source["OperatorName"] == row["OperatorName"]
        assert source["MinorModel"] == row["MinorModel"]
        assert row["RateTableId"] == ident and row["Provenance"] == "ASSUMED"
        samples = [
            Fraction(r["DailyRateText"]) * 100 for r in rates if r["MinorModel"] == row["MinorModel"]
        ]
        assert row["ObservationCount"] == len(samples)
        mean = sum(samples) / len(samples)
        assert row["DailyRateCentsNumerator"] == mean.numerator
        assert row["DailyRateCentsDenominator"] == mean.denominator
        assert abs(Fraction(row["DailyRate"]) * 100 - mean) <= Fraction(1, 200)
        assert row["FileSha"] == sha256(original.rate_bytes).hexdigest()
        assert row["FileSha"] in row["SourceReference"]
    assert repo.coverage(scope, include_estimates=False) == prices
    assert repo.active_rows(scope) == (rates, customers)
    with pytest.raises(SqlError, match="RATE_TABLE_CONFLICT"):
        _load(repo, scope, key="ANOTHER-KEY")
    with pytest.raises(SqlError, match="RATE_TABLE_CONFLICT"):
        _load(repo, scope, raw=b"\xef\xbb\xbf" + RATES.read_bytes())
    assert repo.verify(ident)


def test_activation_scope_version_and_forward_only(store):
    repo = RateTableStore(store)
    scope = SCOPE + ":" + uuid4().hex
    original = _load(repo, scope)
    other_bytes = RATES.read_bytes().replace(b"57344.37", b"57344.38", 1)
    with pytest.raises(SqlError, match="RATE_TABLE_CONFLICT"):
        _load(repo, scope, raw=other_bytes)
    newer = _load(repo, scope, "NEW", raw=other_bytes, effective=WHEN + timedelta(days=1))
    with pytest.raises(SqlError, match="RATE_TABLE_SCOPE_MISMATCH"):
        repo.activate(scope.lower(), original.rate_table_id, 0, "D-31")
    with pytest.raises(SqlError, match="RATE_TABLE_DECISION_REQUIRED"):
        repo.activate(scope, original.rate_table_id, 0, "")
    assert repo.activate(scope, original.rate_table_id, 0, "D-31") == 1
    with pytest.raises(SqlError, match="RATE_TABLE_HEAD_MOVED"):
        repo.activate(scope, newer.rate_table_id, 0, "D-31")
    assert repo.activate(scope, newer.rate_table_id, 1, "D-31") == 2
    with pytest.raises(SqlError, match="RATE_TABLE_HEAD_ONLY_MOVES_FORWARD_IN_EFFECTIVE_TIME"):
        repo.activate(scope, original.rate_table_id, 2, "D-31")
    assert repo.active(scope).rate_table_id == newer.rate_table_id
    assert repo.verify(original.rate_table_id) and repo.verify(newer.rate_table_id)


def test_rates_cli_parity_with_generated_seed(store, monkeypatch, capsys):
    if isinstance(store, SqlStore):
        config = replace(store.factory.settings, role="rates", scope_key=SCOPE)
    else:
        config = load_settings(
            {
                "FOCUS_ROLE": "rates",
                "FOCUS_RUNTIME_DIR": str(store.path.parent),
                "FOCUS_SCENARIO_ID": store.path.name,
            }
        )
    monkeypatch.setattr(rates_cli, "load_settings", lambda: config)
    seed = (ROOT / "sql/seed/01_airline_economic_proxy.sql").read_text()
    seed_id = next(line.split()[-1] for line in seed.splitlines() if line.startswith("-- RateTableId:"))
    command = [
        "rates",
        "load",
        "--rates",
        str(RATES),
        "--customers",
        str(CUSTOMERS),
        "--scope",
        SCOPE,
        "--key",
        KEY,
        "--decision",
        "D-31",
        "--activate",
        "--expected-version",
        "0",
    ]
    for attempt in range(2):
        assert main(command) == 0
        result = strict_loads(capsys.readouterr().out)
        assert result["outcome"] == ("replayed" if attempt or isinstance(store, SqlStore) else "stored")
        assert result["rate_table_id"] == seed_id and result["version"] == 1
        assert (result["rates"], result["operators"], result["customers"]) == (94, 63, 12)
    assert main(["rates", "verify", "--rate-table", seed_id]) == 0
    assert strict_loads(capsys.readouterr().out)["outcome"] == "match"
    show = ["rates", "show", "--customer", "QR", "--model", "787-10"]
    assert main(show) == 0
    (qr,) = strict_loads(capsys.readouterr().out)["rows"]
    assert qr["PriceStatus"] == "MODEL_RATE_ESTIMATE" and qr["DailyRate"]
    assert main([*show, "--exact-only"]) == 0
    (source,) = strict_loads(capsys.readouterr().out)["rows"]
    assert source["PriceStatus"] == "UNPRICED_OPERATOR_MODEL" and source["DailyRate"] is None
    show[3] = "NEW"
    assert main(show) == 0
    (unknown,) = strict_loads(capsys.readouterr().out)["rows"]
    assert unknown == qr | {"CustomerCode": "NEW", "OperatorName": None}
    assert main(show[:4]) == 0
    rates = strict_loads(capsys.readouterr().out)["rows"]
    assert [r["MinorModel"] for r in rates] == [8, 9, 10]
    assert [r["ObservationCount"] for r in rates] == [31, 52, 11]
    assert all(r["PriceStatus"] == "MODEL_RATE_ESTIMATE" and r["OperatorName"] is None for r in rates)
    assert main([*show, "--exact-only"]) == 0
    assert strict_loads(capsys.readouterr().out)["rows"] == []
    assert main(["rates", "verify", "--rate-table", "RTB-" + "0" * 64]) == 2
    assert strict_loads(capsys.readouterr().out)["outcome"] == "difference"


def test_concurrent_identical_rate_loads(store):
    scope = SCOPE + ":" + uuid4().hex
    with ThreadPoolExecutor(max_workers=2) as pool:
        loads = list(pool.map(lambda _: _load(RateTableStore(store), scope), range(2)))
    assert len({result.rate_table_id for result in loads}) == 1
    assert sorted(result.replayed for result in loads) == [False, True]


def test_customer_code_boundaries_and_exact_operator_matching(store):
    scope = SCOPE + ":" + uuid4().hex
    repo = RateTableStore(store)
    data = "CustomerCode,RateCustomer\nAB12345,Aeromexico\nA1éXYZ,Aeroméxico\n".encode()
    with pytest.raises(rate_file.RateFileError, match="CUSTOMER_CODE_INVALID"):
        _load(repo, scope, customer_bytes=data.replace(b"AB12345", b"AB123456"))
    result = _load(repo, scope, customer_bytes=data)
    assert repo.verify(result.rate_table_id)
    repo.activate(scope, result.rate_table_id, 0, "D-31")
    prices = {
        row["CustomerCode"]: row["DailyRateText"]
        for row in repo.source_coverage(scope)
        if row["MinorModel"] == 8
    }
    assert prices == {"AB12345": None, "A1éXYZ": "57344.37"}
    (estimated,) = repo.coverage(scope, customer="AB12345", model="787-8")
    assert estimated["PriceStatus"] == "MODEL_RATE_ESTIMATE"
    assert estimated["OperatorName"] == "Aeromexico"
    (exact,) = repo.coverage(scope, customer="A1éXYZ", model="787-8")
    assert exact["PriceStatus"] == "PRICED" and exact["DailyRateText"] == "57344.37"


def test_customer_code_exact_roundtrip_or_rollback(store):
    scope = SCOPE + ":" + uuid4().hex
    repo = RateTableStore(store)
    data = "CustomerCode,RateCustomer\n東京,Air Canada\n".encode()
    try:
        result = _load(repo, scope, customer_bytes=data)
    except SqlError as error:
        # A non-Unicode SQL code page can substitute '?'. Neither the
        # substituted row nor its revision key may be committed in that case.
        assert isinstance(store, SqlStore) and error.code == "RATE_TABLE_CONFLICT"
        assert not _load(repo, scope).replayed
    else:
        assert repo.verify(result.rate_table_id)
        assert repo.rows(result.rate_table_id).customers[0]["customer_code"] == "東京"


def test_coverage_uses_one_revision_and_does_not_mix_models(store, monkeypatch):
    scope = SCOPE + ":" + uuid4().hex
    repo = RateTableStore(store)
    data = (
        f"operator,minor_model,{rate_file.RATE_COLUMN}\n"
        "A,787-8,1\nB,787-8,2.0001\nA,787-8,1.0000\nC,787-10,7000\n"
    ).encode()
    mapping = b"CustomerCode,RateCustomer\nA1,A\nA2,A\nB1,B\n"
    original = _load(repo, scope, raw=data, customer_bytes=mapping)
    successor = _load(
        repo,
        scope,
        "NEXT",
        raw=data.replace(b"2.0001", b"4.0001"),
        customer_bytes=mapping.replace(b"A1,A", b"A1,Z"),
        effective=WHEN + timedelta(days=1),
    )
    repo.activate(scope, original.rate_table_id, 0, "D-31")
    active = repo.active
    calls = []

    def move_head(selected_scope):
        head = active(selected_scope)
        if not calls:
            repo.activate(scope, successor.rate_table_id, 1, "D-36")
        calls.append(head)
        return head

    monkeypatch.setattr(repo, "active", move_head)
    rows = repo.coverage(scope)
    assert len(calls) == 1 and len(rows) == 9
    assert {row["RateTableId"] for row in rows} == {original.rate_table_id}
    assert {row["OperatorName"] for row in rows if row["CustomerCode"] == "A1"} == {"A"}
    assert {row["DailyRate"] for row in rows if row["MinorModel"] == 9} == {None}
    assert {row["PriceStatus"] for row in rows if row["MinorModel"] == 9} == {"UNPRICED_OPERATOR_MODEL"}
    (estimate,) = repo.coverage(scope, customer="A1", model="787-8")
    assert estimate["RateTableId"] == successor.rate_table_id
    assert estimate["ObservationCount"] == 2 and estimate["DailyRate"] == "2.5001"
    assert (estimate["DailyRateCentsNumerator"], estimate["DailyRateCentsDenominator"]) == (50001, 200)
    (missing,) = repo.coverage(scope, customer="NEW", model="787-9")
    assert missing["DailyRate"] is None and missing["PriceStatus"] == "CUSTOMER_CODE_NOT_MAPPED"
    new = {r["MinorModel"]: r for r in repo.coverage(scope, customer="NEW")}
    assert set(new) == {8, 9, 10} and new[9] == missing
    assert new[8]["DailyRate"] == "2.5001" and new[10]["DailyRate"] == "7000.0000"
    assert all(r["OperatorName"] is None for r in new.values())
    assert repo.coverage(scope, customer="NEW", include_estimates=False) == ()
    assert repo.verify(original.rate_table_id) and repo.verify(successor.rate_table_id)
