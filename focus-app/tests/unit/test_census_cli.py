"""The census is a read-only fixture command. Replica writes require separate test settings."""

from dataclasses import replace

import pytest

from focus.config import load_settings
from focus.data import source_cli
from tools.load_source_replica import load


def test_dry_run_does_not_create_runtime(monkeypatch, tmp_path):
    cfg = replace(load_settings({}), runtime_dir=tmp_path)
    monkeypatch.setattr(source_cli, "load_settings", lambda: cfg)
    args = ["--scenario", "manufacturing_demo", "--mode", "fixture"]
    cmd = source_cli.census
    assert cmd(args)["status"] == "invalid"
    args.append("--dry-run")
    result = cmd(args)
    assert result["reconciled"] and result["aircraft"] == 6 and result["jobs"] == 19
    assert sum(sum(line["statuses"].values()) for line in result["lines"]) == 19
    assert cmd([*args, "--cutoff", "2026-10-26T10:00"])["status"] == "invalid"
    assert cmd(["--dry-run", "--mode", "live"])["status"] == "invalid"
    assert cmd(["--dry-run", "--scenario", ".."])["status"] == "invalid"
    assert cmd(["--dry-run", "--scenario", "absent"])["code"] == "CENSUS_UNAVAILABLE"
    assert not any(tmp_path.iterdir())


def test_replica_loader_rejects_before_connect():
    base = load_settings({})
    good = replace(
        base,
        env="ci",
        mode="fixture",
        sql_driver="pymssql",
        sql_host="127.0.0.1",
        sql_database="FOCUS_VERIFY",
        sql_port=16393,
        sql_user="sa",
        sql_placement="schemas",
    )
    for cfg in [
        base,
        replace(good, env=None),
        replace(good, mode="live"),
        replace(good, sql_database="other"),
        replace(good, sql_host="db.invalid"),
        replace(good, sql_port=1433),
        replace(good, sql_user="other"),
    ]:
        with pytest.raises(ValueError, match="DISPOSABLE_REPLICA_REQUIRED"):
            load(cfg, "manufacturing_demo")
    with pytest.raises(ValueError, match="INVALID_SCENARIO"):
        load(good, "../untrusted")
