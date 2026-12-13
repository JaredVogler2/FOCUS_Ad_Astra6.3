"""Bounded read-only source diagnostics, independent of full unsampled schedule acquisition.

The caller supplies an authorized source connection and keeps all pages in the same
landing snapshot. Query limits bound diagnostic output only. The site calendar date
is required for the ECD comparison, so the SQL host's date never enters planning.
"""

from __future__ import annotations

import re
from contextlib import closing
from datetime import date
from hashlib import sha256
from types import MappingProxyType

from focus.data.registry import REGISTRY
from focus.data.sql import SqlCatalog, SqlError, assert_read_only, fetch_batches, sql_error

# Physical statements are deliberately limited to these reviewed artifacts. A
# digest change needs review, including any additional source or column references.
_PROFILES = MappingProxyType(
    {
        "template_edge_profile": (
            "graph",
            ("pnet_dag",),
            "9c628c6d6ed1a35794764e55ab6fb2a2339d63e14efeeb063cad19fba9e17fde",
        ),
        "rework_linkage": (
            "graph",
            ("neo_graph_rework", "master_task_list"),
            "38ff7720befd600e58c6d47b74da8555ec097a6810cd98b8a1a45442f909d16d",
        ),
        "shortage_profile": (
            "parts",
            ("etracs_active", "master_task_list"),
            "406fc427a298a639c2d7e9c6770c8f5b5cd370824a5953384cc5361fdceaefe9",
        ),
        "calendar_generations": (
            "calendars",
            ("cday_op_plan",),
            "6878f4fbb5e50b5bb5e46ab10fe5742b67d981d6361a869aeeb655a933b3dd15",
        ),
        "cs_window_grain": (
            "calendars",
            ("cs_windows",),
            "0b6660574ee4cac762469e0f92b397893f32bea5d27f41cc22861336f86c6a9f",
        ),
        "inspection_profile": (
            "quality",
            ("buyoff_plan", "inspection_counts"),
            "bddcbff8b9d2a6d47fc99df2475b1beec95b7b9eb735db91f55c50268a26ce0c",
        ),
    }
)
_PARAM = re.compile(r"@(Skip|Take|Line|SiteDate)\b")


def diagnostic_query(
    catalog: SqlCatalog,
    name: str,
    *,
    line: int | None = None,
    site_date: date | None = None,
    skip: int = 0,
    take: int = 200,
) -> tuple[str, tuple]:
    """Return an allowlisted read with positional pymssql parameters."""
    if type(name) is not str or name not in _PROFILES:
        raise SqlError("OBJECT_NOT_ALLOWLISTED")
    if type(skip) is not int or not 0 <= skip < 2**31 or type(take) is not int or not 1 <= take <= 1000:
        raise SqlError("INVALID_PAGE")
    if name == "template_edge_profile":
        if line is not None:
            raise SqlError("INVALID_LINE")
    elif type(line) is not int or not -(2**31) <= line < 2**31:
        raise SqlError("INVALID_LINE")
    if (
        name == "shortage_profile"
        and type(site_date) is not date
        or name != "shortage_profile"
        and site_date is not None
    ):
        raise SqlError("INVALID_SITE_DATE")

    folder, datasets, digest = _PROFILES[name]
    path = catalog.app_root / "queries" / folder / f"{name}.sql"
    try:
        sql = path.read_text(encoding="utf-8")
    except (OSError, UnicodeError):
        raise SqlError("DIAGNOSTIC_QUERY_UNAVAILABLE") from None
    assert_read_only(sql)
    if sha256(sql.encode()).hexdigest() != digest:
        raise SqlError("DIAGNOSTIC_QUERY_MISMATCH")
    for key in datasets:
        table = REGISTRY[key].source_object
        if table not in catalog.source_tables or catalog.resolve(table) not in sql:
            raise SqlError("OBJECT_NOT_ALLOWLISTED")
    values = {
        "Skip": skip,
        "Take": take,
        "Line": line,
        "SiteDate": site_date.isoformat() if site_date else None,
    }
    return _PARAM.sub("%s", sql), tuple(values[token] for token in _PARAM.findall(sql))


def diagnostic_page(conn, catalog: SqlCatalog, name: str, **options) -> list[dict]:
    """Return one page of source evidence. No results modify the admitted snapshot."""
    sql, params = diagnostic_query(catalog, name, **options)
    try:
        with closing(conn.cursor()) as cur:
            cur.execute(sql, params)
            names = tuple(col[0] for col in cur.description)
            return [dict(zip(names, row, strict=True)) for batch in fetch_batches(cur) for row in batch]
    except Exception as exc:  # noqa: BLE001 - sanitize database errors at the reader boundary
        raise sql_error(exc) from None
