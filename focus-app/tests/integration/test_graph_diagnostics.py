"""Exercise bounded readiness queries against the disposable SQL Server 2022 replica."""

import os
from contextlib import closing
from datetime import date, datetime

import pytest

from focus.data.source_diagnostics import diagnostic_page
from focus.data.sql import landing_snapshot_transaction

pytestmark = [
    pytest.mark.sqlserver,
    pytest.mark.skipif(
        os.environ.get("FOCUS_CONTRACT_SQL") != "1", reason="disposable replica required"
    ),
]
DAY = date(2026, 10, 26)
STAMP = datetime(2026, 10, 26, 6)


def test_graph_and_calendar_source_profiles(_disposable):
    catalog = _disposable.catalog
    with closing(_disposable.factory.connect_reader()) as conn, landing_snapshot_transaction(conn):
        edges = diagnostic_page(conn, catalog, "template_edge_profile")
        assert edges == [
            {
                "RELATIONSHIP_TYPE": "FINISH <= START",
                "IS_HARD": "Y",
                "EDGE_ROWS": 4,
                "NEGATIVE_LAGS": 0,
                "NULL_LAGS": 0,
                "SELF_EDGES": 0,
                "MISSING_MODEL_EFFECTIVITY": 4,
                "LATEST_LOAD": STAMP,
            }
        ]
        links = diagnostic_page(conn, catalog, "rework_linkage", line=1303)
        assert [r["CHILD_SOI"] for r in links] == ["DEMO-1303-NC3", "DEMO-1303-PU3"]
        assert links[1:] == diagnostic_page(conn, catalog, "rework_linkage", line=1303, skip=1, take=1)
        assert diagnostic_page(conn, catalog, "rework_linkage", line=1302) == []
        for row in links:
            assert row["LINE_NUMBER"] == 1303 and row["SNAPSHOT_TS"] == STAMP
            assert (
                row["PARENT_NOT_IN_MASTER"]
                == row["PARENT_IS_ITSELF_REWORK"]
                == row["REVERSED_PAIR"]
                == 0
            )
        (part,) = diagnostic_page(conn, catalog, "shortage_profile", line=1305, site_date=DAY)
        assert part == {
            "LINE_NUMBER": 1305,
            "ACTIVE_SHORTAGES": 1,
            "NULL_ECD": 0,
            "BLANK_USED_ON": 0,
            "USED_ON_MISSING_EXACT": 0,
            "USED_ON_MISSING_TRIMMED": 0,
            "PAST_ECD": 0,
            "LATEST_LOAD": STAMP,
        }
        (late,) = diagnostic_page(
            conn, catalog, "shortage_profile", line=1305, site_date=date(2026, 10, 28)
        )
        assert late["PAST_ECD"] == 1
        (cal,) = diagnostic_page(conn, catalog, "calendar_generations", line=1301)
        assert str(cal.pop("MIN_DATE")) == "2026-10-24" and str(cal.pop("MAX_DATE")) == "2026-11-15"
        assert cal == {
            "LINE_NUMBER": 1301,
            "LOAD_ID": 7001,
            "DISTINCT_DATES": 23,
            "HOLES": 0,
            "WORKING_ROWS": 15,
            "NONWORKING_ROWS": 8,
            "UNKNOWN_ROWS": 0,
            "CONFLICT_DATES": 0,
            "ACTIVE_GENERATIONS": 1,
        }
        (station,) = diagnostic_page(conn, catalog, "cs_window_grain", line=1301)
        assert station == {
            "LINE_NUMBER": 1301,
            "CONTROL_STATION": 744,
            "ACTIVE_LOADS": 1,
            "ACTIVE_ROWS": 1,
            "DISTINCT_SIGNATURES": 1,
            "MIN_LOAD_OFFSET": 0,
            "MAX_LOAD_OFFSET": 0,
            "MIN_UNLOAD_OFFSET": 0,
            "MAX_UNLOAD_OFFSET": 0,
            "NULL_LOAD_DATES": 0,
            "NULL_UNLOAD_DATES": 0,
            "LATEST_LOAD": STAMP,
        }


def test_diagnostics_reveal_exact_key_and_generation_defects(_disposable):
    """Mutate test-only data inside a rolled-back transaction. Readers remain strictly read-only."""
    catalog = _disposable.catalog
    with closing(_disposable.factory.connect()) as conn:
        try:
            with closing(conn.cursor()) as cur:
                active = catalog.resolve("WEB_APP.FOCUS_ETRACS_ACTIVE")
                for record_id, used_on in enumerate(
                    ("DEMO-1305-CHILD5 ", "demo-1305-child5", "  ", "\t", None, "DEMO-1301-A1"), 99001
                ):
                    cur.execute(
                        f"INSERT {active} (LINE_NUMBER,RECORD_ID,USED_ON,LOAD_TIMESTAMP) VALUES (1305,%s,%s,%s)",
                        (record_id, used_on, STAMP),
                    )
                neo = catalog.resolve("WEB_APP.NEO_GRAPH_REWORK")
                cur.execute(
                    f"INSERT {neo} (LINE_NUMBER,PARENT_SOI,CHILD_SOI) VALUES (1303,'DEMO-1303-NC3','DEMO-1303-ROOT3'),(1303,'DEMO-1303-ROOT3 ','MISSING')"
                )
                pnet = catalog.resolve("WEB_APP.FOCUS_PNET_DAG")
                cur.execute(
                    f"INSERT {pnet} (PREDECESSOR_SOI,SUCCESSOR_SOI,RELATIONSHIP_TYPE,IS_HARD,OFFSET_MINUTES,LOAD_TIMESTAMP) VALUES ('A','A','TEST','Y',-4,%s),('A','A ','TEST','Y',NULL,%s),('A','B','test','Y',1,%s)",
                    (STAMP, STAMP, STAMP),
                )
                cal = catalog.resolve("WEB_APP.FOCUS_CDAY_OP_PLAN")
                cur.execute(
                    f"INSERT {cal}(LINE_NUMBER,CALENDAR_DATE,DAY_STATUS,LAST_MODIFIED_DT,LOAD_ID,LOAD_TS,IS_ACTIVE) VALUES (1301,'20261026','working','20261026',7001,%s,1),(1301,'20261026','WORKING','20261026',7002,%s,1),(1301,'20261028','WORKING','20261026',7002,%s,1),(1301,'20261027','WORKING','20261026',7002,%s,0)",
                    (STAMP, STAMP, STAMP, STAMP),
                )
                cs = catalog.resolve("WEB_APP.FOCUS_CS_WINDOWS")
                cur.execute(
                    f"INSERT {cs}(LINE_NUMBER,CONTROL_STATION,MBU,LOAD_OFFSET,LAST_MODIFIED_DT,LOAD_ID,LOAD_TS,IS_ACTIVE) VALUES (1301,744,N'CASE',-7,'20261026',7001,%s,1),(1301,744,N'CASE ',-7,'20261026',7002,%s,1)",
                    (STAMP, STAMP),
                )
            (part,) = diagnostic_page(conn, catalog, "shortage_profile", line=1305, site_date=DAY)
            assert (part["ACTIVE_SHORTAGES"], part["NULL_ECD"], part["BLANK_USED_ON"]) == (7, 6, 3)
            assert (part["USED_ON_MISSING_EXACT"], part["USED_ON_MISSING_TRIMMED"]) == (3, 2)
            links = {
                r["CHILD_SOI"]: r for r in diagnostic_page(conn, catalog, "rework_linkage", line=1303)
            }
            assert (
                links["MISSING"]["PARENT_NOT_IN_MASTER"]
                and links["MISSING"]["PARENT_IS_ITSELF_REWORK"] is None
            )
            assert (
                links["DEMO-1303-ROOT3"]["PARENT_IS_ITSELF_REWORK"]
                and links["DEMO-1303-NC3"]["REVERSED_PAIR"]
            )
            edges = {
                r["RELATIONSHIP_TYPE"]: r
                for r in diagnostic_page(conn, catalog, "template_edge_profile")
            }
            assert edges["test"]["EDGE_ROWS"] == 1 and edges["TEST"]["EDGE_ROWS"] == 2
            assert (
                edges["TEST"]["SELF_EDGES"]
                == edges["TEST"]["NEGATIVE_LAGS"]
                == edges["TEST"]["NULL_LAGS"]
                == 1
            )
            before, after = diagnostic_page(conn, catalog, "calendar_generations", line=1301)
            assert before["ACTIVE_GENERATIONS"] == after["ACTIVE_GENERATIONS"] == 2
            assert before["UNKNOWN_ROWS"] == before["CONFLICT_DATES"] == after["HOLES"] == 1
            (station,) = diagnostic_page(conn, catalog, "cs_window_grain", line=1301)
            assert station["DISTINCT_SIGNATURES"] == station["ACTIVE_ROWS"] == 3
            assert (
                station["ACTIVE_LOADS"] == station["NULL_UNLOAD_DATES"] == 2
                and station["MIN_LOAD_OFFSET"] == -7
            )
        finally:
            conn.rollback()


def test_inspection_profile_compares_counts_without_creating_holds(_disposable):
    catalog = _disposable.catalog
    profile = "inspection_profile"
    with closing(_disposable.factory.connect_reader()) as conn, landing_snapshot_transaction(conn):
        base = diagnostic_page(conn, catalog, profile, line=1303)
        assert [r["SHOP_ORDER_IDENTIFIER"] for r in base] == [
            "DEMO-1303-NC3",
            "DEMO-1303-PU3",
            "DEMO-1303-ROOT3",
        ]
        assert all(r["COUNT_CHECK"] == "NO_COUNTS" and r["COUNT_ROWS"] == 0 for r in base)
        assert base[-1:] == diagnostic_page(conn, catalog, profile, line=1303, skip=2, take=1)
        assert base[-1]["IP_HOLD_REQUIREMENT"] == "HOLD_LOCATIONS_REQUIRED"
        assert base[-1]["IN_PROCESS_QUALITY_INSP"] == 2 and base[-1]["FINAL_QUALITY_INSP"] == 1

    with closing(_disposable.factory.connect()) as conn:
        try:
            with closing(conn.cursor()) as cur:
                counts = catalog.resolve("WEB_APP.FOCUS_INSPECTION_COUNTS")
                plan = catalog.resolve("WEB_APP.FOCUS_BUYOFF_PLAN")
                cur.execute(
                    f"INSERT {plan} (SHOP_ORDER_IDENTIFIER, LINE_NUMBER, LOAD_TIMESTAMP) "
                    "VALUES ('NULL-COUNTS', 1303, %s), ('OTHER-CONFLICT', 1303, %s)",
                    (STAMP, STAMP),
                )
                for soi, line, final, ip, cc in (
                    ("DEMO-1303-ROOT3", 1303, 1, 2, 0),
                    ("DEMO-1303-ROOT3", 1303, 1, 2, 0),
                    ("DEMO-1303-ROOT3 ", 1303, 1, 9, 0),
                    ("demo-1303-root3", 1303, 1, 9, 0),
                    ("DEMO-1303-ROOT3", 1304, 1, 9, 0),
                    ("DEMO-1303-NC3", 1303, 0, 1, 0),
                    ("DEMO-1303-PU3", 1303, 1, 0, 0),
                    ("DEMO-1303-PU3", 1303, 2, 0, 0),
                    ("NULL-COUNTS", 1303, 0, 0, 3),
                    ("OTHER-CONFLICT", 1303, 0, 0, 0),
                    ("OTHER-CONFLICT", 1303, 0, 0, 2),
                ):
                    cur.execute(
                        f"INSERT {counts} (SHOP_ORDER_IDENTIFIER, LINE_NUMBER, "
                        "MANUFACTURING_INSPECTIONS, QUALITY_INSPECTIONS, FINAL_QUALITY_INSPECTIONS, "
                        "IN_PROCESS_QUALITY_INSPECTIONS, CC_INSPECTIONS, ODAUNITMEMBER_INSPECTIONS, "
                        "PARTNER_QT_INSPECTIONS, LOAD_TIMESTAMP) VALUES (%s,%s,0,0,%s,%s,%s,0,0,%s)",
                        (soi, line, final, ip, cc, STAMP),
                    )
            rows = diagnostic_page(conn, catalog, profile, line=1303)
            assert len(rows) == 5
            by_key = {r["SHOP_ORDER_IDENTIFIER"]: r for r in rows}
            assert {key: r["COUNT_CHECK"] for key, r in by_key.items()} == {
                "DEMO-1303-NC3": "COUNTS_DISAGREE",
                "DEMO-1303-PU3": "COUNT_ROWS_CONFLICT",
                "DEMO-1303-ROOT3": "CONSISTENT",
                "NULL-COUNTS": "CONSISTENT",
                "OTHER-CONFLICT": "COUNT_ROWS_CONFLICT",
            }
            assert by_key["DEMO-1303-NC3"]["IP_HOLD_REQUIREMENT"] == "NONE"
            assert by_key["DEMO-1303-ROOT3"]["COUNT_ROWS"] == 2
            assert by_key["DEMO-1303-ROOT3"]["MIN_IP"] == by_key["DEMO-1303-ROOT3"]["MAX_IP"] == 2
            assert by_key["DEMO-1303-PU3"]["MIN_FINAL"] == 1
            assert by_key["DEMO-1303-PU3"]["MAX_FINAL"] == 2
        finally:
            conn.rollback()
