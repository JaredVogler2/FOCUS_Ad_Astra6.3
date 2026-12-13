"""Resolve trusted SQL names and bulk column types from the generated schema."""

from __future__ import annotations

import re
from collections.abc import Iterable, Mapping
from dataclasses import dataclass, field
from hashlib import sha256
from pathlib import Path
from types import MappingProxyType

from focus.codec import strict_loads
from focus.data.connection import SqlError

# SQL schema guide §2. Existing company objects retain their original names.
_PREFIXES = {"focus": "FOCUS_FN_", "focus_stage": "FOCUS_STG_", "gridiron": "FOCUS_GR_"}
_NAME = re.compile(r"[A-Za-z][A-Za-z0-9_]{0,127}")
_COLUMN = re.compile(
    r"(?P<name>\S+)\s+(?P<type>\S+)\s+(?P<null>NOT NULL|NULL)"
    r"(?P<identity> IDENTITY)?(?P<default> DEFAULT .+)?"
)


def _check(condition: bool) -> None:
    if not condition:
        raise SqlError("SCHEMA_DRIFT")


def _valid_type(sql_type: str, *, source: bool = False) -> bool:
    """The read-only catalog includes legacy timestamps excluded from bulk writes."""
    if source and (sql_type == "datetime" or re.fullmatch(r"datetimeoffset\([0-7]\)", sql_type)):
        return True
    if sql_type in {"bit", "tinyint", "smallint", "int", "bigint", "date", "uniqueidentifier"}:
        return True
    if re.fullmatch(r"datetime2\([0-7]\)", sql_type):
        return True
    if decimal := re.fullmatch(r"decimal\(([1-9][0-9]?),([0-9]{1,2})\)", sql_type):
        return int(decimal[2]) <= int(decimal[1]) <= 38
    if sized := re.fullmatch(r"(n?(?:var)?char|(?:var)?binary)\(([1-9][0-9]{0,3}|max)\)", sql_type):
        if sized[2] == "max":
            return "var" in sized[1]
        return int(sized[2]) <= (4000 if sized[1].startswith("n") else 8000)
    return False


@dataclass(frozen=True, slots=True)
class Column:
    name: str
    sql_type: str
    nullable: bool
    has_default: bool = False

    def __post_init__(self) -> None:
        _check(type(self.name) is str and bool(_NAME.fullmatch(self.name)))
        _check(
            type(self.sql_type) is str
            and _valid_type(self.sql_type, source=isinstance(self, SourceColumn))
        )
        _check(type(self.nullable) is bool and type(self.has_default) is bool)

    @property
    def quoted(self) -> str:
        return f"[{self.name}]"


class SourceColumn(Column):
    """Physical input metadata, including legacy datetime and offset types."""

    __slots__ = ()


def source_columns(raw_columns: list) -> tuple[Column, ...]:
    return tuple(_columns(raw_columns, source=True).values())


def _bulk_targets(raw_columns: list) -> Mapping[str, Column]:
    return _columns(raw_columns, source=False)


def _columns(raw_columns: list, *, source: bool) -> Mapping[str, Column]:
    column_type = SourceColumn if source else Column
    columns = {}
    seen = set()
    for raw in raw_columns:
        # As in schema_tool.py, YAML interprets a colon followed by a space
        # inside an unquoted description as a one-entry mapping.
        if isinstance(raw, dict) and len(raw) == 1:
            raw = next(iter(raw))
        _check(isinstance(raw, str) and "|" in raw)
        declaration = raw.partition("|")[0].strip()
        match = _COLUMN.fullmatch(declaration)
        if not match:
            raise SqlError("SCHEMA_DRIFT")
        column = column_type(
            match["name"], match["type"], match["null"] == "NULL", bool(match["default"])
        )
        _check(column.name.lower() not in seen)
        seen.add(column.name.lower())
        if source or not match["identity"]:
            columns[column.name] = column
    _check(bool(columns))
    return MappingProxyType(columns)


def _tables(schema: Path, checksum: str) -> dict[str, dict]:
    import yaml

    # Match tools/schema_tool.py:spec_bytes exactly and parse those same bytes.
    documents = [(schema / "focus_schema.yaml").read_bytes()]
    documents.extend(path.read_bytes() for path in sorted((schema / "tables").glob("*.yaml")))
    _check(sha256(b"\n".join(documents)).hexdigest() == checksum)
    loader = getattr(yaml, "CSafeLoader", yaml.SafeLoader)
    tables = {}
    try:
        for data in documents:
            doc = yaml.load(data, Loader=loader)
            _check(isinstance(doc, dict))
            for table in doc.get("tables", ()):
                name = table["name"]
                _check(isinstance(name, str) and name not in tables)
                tables[name] = table
    except yaml.YAMLError:
        raise SqlError("SCHEMA_DRIFT") from None
    return tables


def _resolve(name: str, placement: str) -> str:
    schema, _, local = name.partition(".")
    _check(schema in _PREFIXES or schema in ("IE787", "WEB_APP"))
    _check(bool(_NAME.fullmatch(local)))
    if placement == "webapp_prefix" and schema in _PREFIXES:
        local = _PREFIXES[schema] + local
        schema = "WEB_APP"
        _check(len(local) <= 128)
    return f"[{schema}].[{local}]"


def _names(allow: dict, category: str) -> frozenset[str]:
    entries = allow[category]
    _check(isinstance(entries, list) and all(type(name) is str for name in entries))
    names = frozenset(entries)
    _check(len(names) == len(entries))
    return names


@dataclass(frozen=True, slots=True)
class SqlCatalog:
    """A validated local catalog. The database enforces principal-specific grants."""

    app_root: Path
    placement: str = "schemas"
    spec_sha256: str = field(init=False)
    tables: frozenset[str] = field(init=False, repr=False)
    app_tables: frozenset[str] = field(init=False, repr=False)
    source_tables: frozenset[str] = field(init=False, repr=False)
    landing_tables: frozenset[str] = field(init=False, repr=False)
    programmability: Mapping[str, str] = field(init=False, repr=False)
    _objects: Mapping[str, str] = field(init=False, repr=False)
    _targets: Mapping[str, Mapping[str, Column]] = field(init=False, repr=False)

    def __post_init__(self) -> None:
        if self.placement not in ("schemas", "webapp_prefix"):
            raise SqlError("SQL_PLACEMENT_INVALID")
        try:
            self._load(Path(self.app_root) / "schema")
        except (OSError, ValueError, KeyError, TypeError, RecursionError):
            raise SqlError("SCHEMA_DRIFT") from None

    def _load(self, schema: Path) -> None:
        allow = strict_loads((schema / "object_allowlist.json").read_bytes())
        _check(isinstance(allow, dict) and allow["generated_from"] == "schema/focus_schema.yaml")
        tables = _tables(schema, allow["spec_sha256"])
        _check(_names(allow, "tables") == tables.keys())
        source = _names(allow, "source_tables")
        landing = _names(allow, "landing_tables")
        app = _names(allow, "app_tables")
        _check(source == {n for n, t in tables.items() if t["kind"] == "source_existing"})
        _check(landing == {n for n, t in tables.items() if t["kind"] == "landing"})
        _check(app == tables.keys() - source - landing)
        _check(all(name.startswith(("focus.", "gridiron.")) for name in app))
        _check(all(name.startswith("focus_stage.") for name in landing))
        _check(all(name.startswith(("WEB_APP.", "IE787.")) for name in source))

        programs = allow["programmability"]
        _check(isinstance(programs, dict) and not tables.keys() & programs.keys())
        for name, kind in programs.items():
            _check(name.startswith(("focus.", "gridiron.")))
            _check(kind in ("PROCEDURE", "FUNCTION", "VIEW", "TRIGGER"))
        objects = {name: _resolve(name, self.placement) for name in (*tables, *programs)}
        _check(len(set(map(str.lower, objects.values()))) == len(objects))
        targets = {name: _bulk_targets(tables[name]["columns"]) for name in app}

        object.__setattr__(self, "spec_sha256", allow["spec_sha256"])
        object.__setattr__(self, "tables", frozenset(tables))
        object.__setattr__(self, "source_tables", source)
        object.__setattr__(self, "landing_tables", landing)
        object.__setattr__(self, "app_tables", app)
        object.__setattr__(self, "programmability", MappingProxyType(programs))
        object.__setattr__(self, "_objects", MappingProxyType(objects))
        object.__setattr__(self, "_targets", MappingProxyType(targets))

    def resolve(self, object_name: str) -> str:
        """Return a bracketed identifier prepared exclusively from catalog metadata."""
        if type(object_name) is not str or object_name not in self._objects:
            raise SqlError("OBJECT_NOT_ALLOWLISTED")
        return self._objects[object_name]

    def bulk_columns(self, object_name: str, names: Iterable[str] | None = None) -> tuple[Column, ...]:
        """Resolve an ordered projection for INSERT. Database-generated identities are excluded."""
        if type(object_name) is not str or object_name not in self._targets:
            raise SqlError("OBJECT_NOT_ALLOWLISTED")
        columns = self._targets[object_name]
        if names is None:
            return tuple(columns.values())
        if isinstance(names, (str, bytes)) or not isinstance(names, Iterable):
            raise SqlError("COLUMN_NOT_ALLOWLISTED")
        selected = tuple(names)
        if (
            not selected
            or any(type(name) is not str or name not in columns for name in selected)
            or len(set(selected)) != len(selected)
        ):
            raise SqlError("COLUMN_NOT_ALLOWLISTED")
        return tuple(columns[name] for name in selected)
