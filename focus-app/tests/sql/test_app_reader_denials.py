"""P26-02. Prove the physical payload boundary under the actual web reader grants."""

import os

import pytest

from focus.data.sql import SqlError
from tests.sql.test_pipeline_grants import principals  # noqa: F401

pytestmark = [
    pytest.mark.sqlserver,
    pytest.mark.skipif(os.environ.get("FOCUS_CONTRACT_SQL") != "1", reason="disposable SQL only"),
]


def test_app_reader_cannot_select_payload_columns(principals):  # noqa: F811
    reader = principals["reader"]
    for table in ("Snapshot", "CandidatePlan", "PlanStage", "SourceDataset"):
        with pytest.raises(SqlError) as caught, reader.transaction() as cur:
            cur.execute(f"SELECT TOP (1) PayloadGzip FROM {reader.resolve('focus.' + table)}")
            cur.fetchone()
        number = 229 if table == "PlanStage" else 230
        assert caught.value.number == number, (table, caught.value)
        print("WEB_READER_DENIED", table, number)
