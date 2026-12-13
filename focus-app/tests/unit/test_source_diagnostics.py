"""The diagnostic reader must not bypass the source guard or cap schedule acquisition."""

from datetime import date, datetime
from pathlib import Path
from unittest.mock import Mock

import pytest

from focus.data.source_diagnostics import diagnostic_page, diagnostic_query
from focus.data.sql import NotReadOnly, SqlCatalog, SqlError, assert_read_only

ROOT = Path(__file__).resolve().parents[2]
DAY = date(2026, 10, 26)


@pytest.fixture(scope="module", params=["schemas", "webapp_prefix"])
def catalog(request):
    return SqlCatalog(ROOT, request.param)


@pytest.mark.parametrize(
    ("name", "options", "expected"),
    [
        ("template_edge_profile", {}, ()),
        ("rework_linkage", {"line": 1303}, (1303,)),
        ("shortage_profile", {"line": 1305, "site_date": DAY}, (1305, "2026-10-26")),
        ("calendar_generations", {"line": 1301}, (1301,)),
        ("cs_window_grain", {"line": 1302}, (1302,)),
        ("inspection_profile", {"line": 1303}, (1303, 1303)),
    ],
)
def test_reviewed_statement_binds_line_date_and_page(catalog, name, options, expected):
    sql, params = diagnostic_query(catalog, name, skip=125, take=25, **options)
    assert_read_only(sql)
    assert params == (*expected, 125, 25)
    assert sql.count("%s") == len(params)
    assert "SELECT *" not in sql.upper()
    assert sql.endswith("OFFSET %s ROWS FETCH NEXT %s ROWS ONLY;\n")
    assert all(str(value) not in sql for value in expected)


@pytest.mark.parametrize(
    ("name", "options", "code"),
    [
        ("../graph/template_edge_profile", {}, "OBJECT_NOT_ALLOWLISTED"),
        ("template_edge_profile", {"line": 1301}, "INVALID_LINE"),
        ("cs_window_grain", {"line": "1301"}, "INVALID_LINE"),
        ("calendar_generations", {"line": True}, "INVALID_LINE"),
        ("inspection_profile", {}, "INVALID_LINE"),
        ("rework_linkage", {}, "INVALID_LINE"),
        ("rework_linkage", {"line": 2**31}, "INVALID_LINE"),
        ("shortage_profile", {"line": 1305}, "INVALID_SITE_DATE"),
        ("shortage_profile", {"line": 1305, "site_date": datetime(2026, 10, 26)}, "INVALID_SITE_DATE"),
        ("template_edge_profile", {"take": 1001}, "INVALID_PAGE"),
        ("template_edge_profile", {"take": 0}, "INVALID_PAGE"),
        ("template_edge_profile", {"skip": False}, "INVALID_PAGE"),
        ("template_edge_profile", {"skip": -1}, "INVALID_PAGE"),
    ],
)
def test_invalid_arguments_never_open_a_cursor(catalog, name, options, code):
    conn = Mock()
    with pytest.raises(SqlError, match=code):
        diagnostic_page(conn, catalog, name, **options)
    conn.cursor.assert_not_called()


def test_query_file_and_allowlist_checked_before_fetch(catalog, tmp_path):
    conn = Mock()
    fake = Mock(wraps=catalog, app_root=tmp_path, source_tables=catalog.source_tables)
    target = tmp_path / "queries" / "graph" / "template_edge_profile.sql"
    target.parent.mkdir(parents=True)
    with pytest.raises(SqlError, match="DIAGNOSTIC_QUERY_UNAVAILABLE"):
        diagnostic_page(conn, fake, target.stem)
    target.write_text("DELETE FROM invalid")
    with pytest.raises(NotReadOnly):
        diagnostic_page(conn, fake, target.stem)
    target.write_text("SELECT 123")
    with pytest.raises(SqlError, match="DIAGNOSTIC_QUERY_MISMATCH"):
        diagnostic_page(conn, fake, target.stem)
    target.write_bytes((ROOT / "queries" / "graph" / target.name).read_bytes())
    fake.source_tables = frozenset()
    with pytest.raises(SqlError, match="OBJECT_NOT_ALLOWLISTED"):
        diagnostic_page(conn, fake, target.stem)
    conn.cursor.assert_not_called()


def test_source_reader_maps_cursor_and_closes_it(catalog):
    conn = Mock()
    cur = conn.cursor.return_value
    cur.description = [("LINE_NUMBER",), ("PARENT_SOI",)]
    cur.fetchmany.side_effect = [[(1303, "A")], [(1303, "B")], []]
    assert diagnostic_page(conn, catalog, "rework_linkage", line=1303) == [
        {"LINE_NUMBER": 1303, "PARENT_SOI": "A"},
        {"LINE_NUMBER": 1303, "PARENT_SOI": "B"},
    ]
    cur.close.assert_called_once()
    cur.execute.assert_called_once()
    cur.execute.side_effect = RuntimeError("unredacted driver value")
    with pytest.raises(SqlError) as error:
        diagnostic_page(conn, catalog, "rework_linkage", line=1303)
    assert "unredacted driver value" not in str(error.value)
    assert cur.close.call_count == 2
