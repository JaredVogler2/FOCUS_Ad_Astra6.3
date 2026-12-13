"""End-to-end checks on a fresh schema from the fixed loopback disposable harness.

bash evidence/24/seed.sh --empty -- python -m pytest -q -s tests/integration/test_gridiron_evidence_sql.py
"""

import json
import os
from importlib import import_module
from pathlib import Path

import pytest

pytestmark = [
    pytest.mark.sqlserver,
    pytest.mark.skipif(
        os.environ.get("FOCUS_GRIDIRON_SEED_STAGE") != "empty"
        or os.environ.get("FOCUS_CONTRACT_SQL") != "1",
        reason="Requires --empty disposable SQL history with isolated plan heads",
    ),
]


def test_sql_and_fixture_repositories_agree(capsys, tmp_path):
    parity = import_module("evidence.24.parity")
    store = import_module("evidence.24.store")
    folder = Path(__file__).resolve().parents[2] / "evidence" / "24"
    parity.main()
    line = next(s for s in capsys.readouterr().out.splitlines() if s.startswith("S24PARITY "))
    observed = json.loads(line.split(" ", 1)[1])
    reference = json.loads((folder / "parity.json").read_text(encoding="utf-8"))
    assert observed["runs"] == reference["runs"] and observed["sql_authority_captures"] == 12
    assert len(observed["runs"]) == 9
    print(line)
    store.main()
    line = next(s for s in capsys.readouterr().out.splitlines() if s.startswith("S24STORE "))
    observed = json.loads(line.split(" ", 1)[1])
    assert observed == json.loads((folder / "store.json").read_text(encoding="utf-8"))["result"]
    assert observed["outputs_sha"] == reference["runs"][0]["sql_sha"]
    print(line)
    roster = import_module("tests.integration.test_gridiron_setup_sql")
    admin = store.SqlStore(store.SqlConnectionFactory(store.disposable_settings()))
    with store._roles(admin) as (worker, _):
        roster.test_roster_rules_sql({"gridiron": worker}, tmp_path)
