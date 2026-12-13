"""Test-only S05 foreign-key parents before stage 12 owns the inspection columns."""

from pathlib import Path

import pytest

from focus.codec import strict_loads
from focus.data import projections


@pytest.fixture
def insert_s05_parents():
    """Supply the two mandatory inspection bits from the explicit demo parent data."""
    path = Path(__file__).resolve().parents[2] / "fixtures/inputs/manufacturing_demo/buyoff_plan.json"
    rows = strict_loads(path.read_bytes())["rows"]
    inspections = {(r["LINE_NUMBER"], r["SHOP_ORDER_IDENTIFIER"]): r for r in rows}
    assert len(inspections) == len(rows)

    def demo_inspection_flags(snapshot):
        assert snapshot.namespace == "FIXTURE"
        flags = {}
        for ident, job in snapshot.census.by_id.items():
            row = inspections[job.key.line, job.key.native_id]
            flags[snapshot.id, ident] = {
                "FinalQaRequired": row["FINAL_QUALITY_INSP"] > 0,
                "InProcessQaRequired": row["IN_PROCESS_QUALITY_INSP"] > 0,
            }
        return flags

    demo_inspection_flags.columns = ("FinalQaRequired", "InProcessQaRequired")
    with projections._scoped_writers():
        projections.register_columns("focus.SnapshotJob", demo_inspection_flags)
        yield
