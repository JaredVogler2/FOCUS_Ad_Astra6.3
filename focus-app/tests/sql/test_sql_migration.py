"""A production setting or a forged catalog must fail before opening a connection."""

from dataclasses import replace
from pathlib import Path
from unittest.mock import Mock

import pytest

from focus import migrations
from focus.config import load_settings
from focus.data.connection import SqlError

ROOT = Path(__file__).resolve().parents[2]


def _test_settings():
    return load_settings(
        {
            "FOCUS_ROLE": "installer",
            "FOCUS_SQL_HOST": "127.0.0.1",
            "FOCUS_SQL_DATABASE": "FOCUS_MIGRATION_TEST",
            "FOCUS_SQL_PORT": "16393",
            "FOCUS_SQL_USER": "sa",
            "FOCUS_SQL_PASSWORD": "fixture-only",
            "FOCUS_SQL_TRUST_SERVER_CERTIFICATE": "true",
        }
    )


@pytest.mark.parametrize(
    "change",
    [
        {"role": "web"},
        {"role": "source"},
        {"mode": "live"},
        {"sql_port": 1433},
        {"sql_database": "FOCUS_VERIFY"},
        {"sql_user": "other"},
        {"sql_host": "localhost"},
        {"sql_placement": "webapp_prefix"},
        {"sql_password": None},
    ],
)
def test_install_target_guard(change, monkeypatch):
    connection = Mock(side_effect=AssertionError("unexpected SQL"))
    monkeypatch.setattr(migrations.SqlConnectionFactory, "connect", connection)
    migration = migrations.build_baseline(ROOT)
    with pytest.raises(SqlError, match="MIGRATION_TEST_INSTALLER_REQUIRED"):
        migrations.apply(replace(_test_settings(), **change), migration, "ci", migration.manifest_sha)
    connection.assert_not_called()


def test_counterfeit_reference(tmp_path):
    baseline = migrations.build_baseline(ROOT)
    assert len(migrations._reference(ROOT, baseline)["tables"]) == 155
    folder = tmp_path / "schema"
    folder.mkdir()
    (folder / "sql2022_catalog.json.gz").write_bytes(b"unapproved")
    with pytest.raises(SqlError, match="MIGRATION_CHECKSUM_MISMATCH"):
        migrations._reference(tmp_path, baseline)


def test_reject_unconfirmed_rollback(monkeypatch):
    connection = Mock(side_effect=AssertionError("unexpected SQL"))
    monkeypatch.setattr(migrations.SqlConnectionFactory, "connect", connection)
    baseline = migrations.build_baseline(ROOT)
    with pytest.raises(SqlError, match="MANIFEST_NOT_CONFIRMED"):
        migrations.rollback_latest(_test_settings(), baseline, "ci", "0" * 64)
    connection.assert_not_called()


def test_migration_lock_refused():
    cursor = Mock()
    cursor.fetchone.side_effect = [
        ("FOCUS_MIGRATION_TEST", "dbo", "sa", 1, 16, 1, 1, 160, 1, 1),
        (-1,),
    ]
    with pytest.raises(SqlError, match="MIGRATION_LOCK_UNAVAILABLE"):
        migrations._lock(cursor, writing=True)
    assert cursor.execute.call_args.args[1] == ("Exclusive",)


def test_ledger_checks_every_digest_and_metadata(monkeypatch):
    baseline = migrations.build_baseline(ROOT)
    approved = migrations._reference(ROOT, baseline)
    store = migrations._installer(_test_settings())
    cursor = Mock()
    cursor.fetchone.return_value = (1,)
    monkeypatch.setattr(migrations, "capture", lambda _: approved)
    row = [
        1,
        "0001_baseline.sql",
        baseline.sha,
        baseline.manifest_sha,
        len(approved["tables"]) + len(approved["modules"]),
    ]
    cursor.fetchall.return_value = [tuple(row)]
    assert migrations._ledger(cursor, store, baseline, approved)
    for index, value in enumerate([2, "unexpected", "0" * 64, "0" * 64, 0]):
        bad = row.copy()
        bad[index] = value
        cursor.fetchall.return_value = [tuple(bad)]
        with pytest.raises(SqlError, match="MIGRATION_CHECKSUM_MISMATCH"):
            migrations._ledger(cursor, store, baseline, approved)
