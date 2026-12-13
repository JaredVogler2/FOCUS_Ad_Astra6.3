"""Rate revision content, identity, role and evidence invariants."""

from dataclasses import replace
from datetime import UTC, datetime
from pathlib import Path

import pytest

from focus.cli import main
from focus.codec import strict_loads
from focus.config import load_settings
from focus.data.fixture_store import FixtureStore
from focus.data.sql import SqlError
from focus.economics import rate_file, rates_cli
from focus.economics.rate_table_store import RateTableStore

ROOT = Path(__file__).resolve().parents[2]
RATES = ROOT / "fixtures/economics/airline_economic_proxy.csv"
CUSTOMERS = ROOT / "fixtures/economics/customer_operator_map.csv"
SCOPE = "SITE=DEMO;PROGRAM=787"
KEY = "AIRLINE-PROXY-2026-11"


def _params():
    rb, cb = RATES.read_bytes(), CUSTOMERS.read_bytes()
    rt, cm = rate_file.parse_rates(rb), rate_file.parse_customers(cb)
    return {
        "rate_bytes": rb,
        "customer_bytes": cb,
        "rate_table": rt,
        "customer_map": cm,
        "scope": SCOPE,
        "key": KEY,
        "decision": "D-31",
        "effective_from": datetime(2026, 11, 11, tzinfo=UTC),
        "owner": "operator",
        "canonical_sha": rate_file.canonical_sha(SCOPE, rt, cm),
        "source_file_name": RATES.name,
        "customer_file_name": CUSTOMERS.name,
        "rate_column": rate_file.RATE_COLUMN,
    }


@pytest.mark.parametrize(
    ("field", "value", "code"),
    [
        ("canonical_sha", "1" * 64, "RATE_TABLE_ID_MISMATCH"),
        ("rate_bytes", b"different", "RATE_TABLE_FILE_SHA_MISMATCH"),
        ("customer_bytes", b"different", "RATE_TABLE_CUSTOMER_FILE_SHA_MISMATCH"),
        ("rate_column", "revenue", "RATE_FILE_COLUMN_MISSING"),
        ("key", "x" * 65, "INVALID_RATE_METADATA"),
    ],
)
def test_invalid_input_cannot_create_or_activate_revision(tmp_path, field, value, code):
    cfg = _params()
    repo = RateTableStore(FixtureStore(tmp_path))
    with pytest.raises(SqlError, match=code):
        repo.load(**(cfg | {field: value}))
    assert repo.active(SCOPE) is None
    assert list(tmp_path.iterdir()) == []


def test_forged_projection_or_metadata_is_refused(tmp_path):
    cfg = _params()
    repo = RateTableStore(FixtureStore(tmp_path))
    rt = cfg["rate_table"]
    rt.rows[0]["ordinal"] = 123
    with pytest.raises(SqlError, match="RATE_TABLE_CONFLICT"):
        repo.load(**cfg)
    assert not list(tmp_path.iterdir())


def test_verified_revision_rechecks_stored_file_bytes_and_ordinal(tmp_path, monkeypatch):
    repo = RateTableStore(FixtureStore(tmp_path))
    ident = repo.load(**_params()).rate_table_id
    original = repo.stored_bytes(ident)
    rows = repo.rows(ident)
    with monkeypatch.context() as patch:
        patch.setattr(
            repo,
            "stored_bytes",
            lambda _: replace(original, customer_bytes=original.customer_bytes + b"\n"),
        )
        assert not repo.verify(ident)
    rows.rates[0]["ordinal"] += 1
    with monkeypatch.context() as patch:
        patch.setattr(repo, "rows", lambda _: rows)
        assert not repo.verify(ident)
    assert repo.verify(ident)


def test_active_rows_match_reference_scenario_without_cross_scope_data(tmp_path):
    repo = RateTableStore(FixtureStore(tmp_path))
    ident = repo.load(**_params()).rate_table_id
    repo.activate(SCOPE, ident, 0, "D-31")
    assert repo.active_rows(SCOPE + " ") == ([], [])
    fixture = ROOT / "fixtures/inputs/manufacturing_demo"
    for name, actual in zip(
        ("econ_rate_table", "econ_customer_operator"), repo.active_rows(SCOPE), strict=True
    ):
        expected = strict_loads((fixture / f"{name}.json").read_bytes())["rows"]
        assert {r["SourceRowOrdinal"]: r for r in actual} == {
            r["SourceRowOrdinal"]: r for r in expected
        }


def test_rates_require_role_and_disposable_database(tmp_path, monkeypatch, capsys):
    cfg = load_settings({"FOCUS_RUNTIME_DIR": str(tmp_path)})
    monkeypatch.setattr(rates_cli, "load_settings", lambda: cfg)
    assert main(["rates", "show"]) == 3
    assert strict_loads(capsys.readouterr().out)["code"] == "FIXTURE_RATES_ROLE_REQUIRED"
    cfg = replace(cfg, role="rates", sql_host="127.0.0.1", sql_database="SHARED")
    assert main(["rates", "show"]) == 3
    assert strict_loads(capsys.readouterr().out)["code"] == "DISPOSABLE_REPLICA_REQUIRED"
    assert not list(tmp_path.iterdir())


def test_rates_reports_both_invalid_inputs_and_writes_nothing(tmp_path, monkeypatch, capsys):
    cfg = load_settings({"FOCUS_ROLE": "rates", "FOCUS_RUNTIME_DIR": str(tmp_path)})
    monkeypatch.setattr(rates_cli, "load_settings", lambda: cfg)
    args = [
        "rates",
        "load",
        "--rates",
        str(CUSTOMERS),
        "--customers",
        str(RATES),
        "--scope",
        SCOPE,
        "--key",
        KEY,
        "--decision",
        "D-31",
    ]
    assert main([*args, "--activate"]) == 2
    assert strict_loads(capsys.readouterr().out)["code"] == "INVALID_ARGUMENTS"
    assert main(args) == 1
    error = strict_loads(capsys.readouterr().out)
    assert error["outcome"] == "invalid_input" and len(error["problems"]) >= 2
    assert not list(tmp_path.iterdir())
