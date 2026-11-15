#!/usr/bin/env python3
"""Generate SQL Server DDL, the Markdown data dictionary, ER diagrams and the object allowlist
from the single schema authority ``schema/focus_schema.yaml``.

Why this tool exists
--------------------
The first FOCUS build kept its table definitions in three places (migration files, a schema ledger
document and a Python allowlist). They drifted: the allowlist named tables no migration created, IDs were
``uniqueidentifier`` in SQL but digest strings in code, and several tables had no writer. In this rebuild
there is ONE authority (the YAML). Everything else is generated from it and checked by ``verify``.

Usage
-----
    python tools/schema_tool.py check                 # validate the YAML only (no output written)
    python tools/schema_tool.py generate              # write sql/ddl/*.sql, docs/sql/*.md, schema/object_allowlist.json
    python tools/schema_tool.py generate --check      # fail (exit 1) if generated files are out of date

Column grammar (one string per column in the YAML ``columns`` list)::

    <Name> <type> <NULL|NOT NULL> [IDENTITY] [DEFAULT <expr>] | <description>

Examples::

    RunId varchar(80) NOT NULL | Deterministic run id RUN-<sha256>.
    CreatedAtUtc datetime2(6) NOT NULL DEFAULT SYSUTCDATETIME() | Insert time (UTC).
    OutboxId bigint NOT NULL IDENTITY | Surrogate sequence for delivery order.

The tool depends only on PyYAML.
"""
from __future__ import annotations

import argparse
import hashlib
import json
import re
import sys
from dataclasses import dataclass, field
from pathlib import Path

try:
    import yaml  # type: ignore
except ImportError:  # pragma: no cover - environment guard
    sys.stderr.write("PyYAML is required: pip install pyyaml\n")
    raise SystemExit(2)

ROOT = Path(__file__).resolve().parents[1]
SPEC = ROOT / "schema" / "focus_schema.yaml"
TABLE_DIR = ROOT / "schema" / "tables"
DDL_DIR = ROOT / "sql" / "ddl"
DOC_DIR = ROOT / "docs" / "sql"
ALLOWLIST = ROOT / "schema" / "object_allowlist.json"
ROLES = ROOT / "schema" / "roles.yaml"
PROG_DIR = ROOT / "sql" / "programmability"
GRANTS_FILE = PROG_DIR / "90_roles_and_grants.sql"

# Allowed SQL Server types. Lengths/precision are validated by regex below.
TYPE_RE = re.compile(
    r"^(?:"
    r"bit|tinyint|smallint|int|bigint|date|uniqueidentifier|"
    r"datetime|datetime2\(\d\)|datetimeoffset\(\d\)|time\(\d\)|"
    r"decimal\(\d{1,2},\d{1,2}\)|"
    r"char\(\d{1,4}\)|nchar\(\d{1,4}\)|"
    r"varchar\((?:\d{1,4}|max)\)|nvarchar\((?:\d{1,4}|max)\)|"
    r"varbinary\((?:\d{1,4}|max)\)|binary\(\d{1,4}\)|"
    r"float|real"
    r")$"
)
NAME_RE = re.compile(r"^[A-Za-z][A-Za-z0-9_]{0,127}$")
# T-SQL reserved keywords (SQL Server 2022). A FOCUS-owned column or table may not use one: the first build declared
# `RowCount bigint NOT NULL CHECK(RowCount>=0)` unquoted in its migration 001, which fails on a real server.
TSQL_RESERVED = set("""
ADD ALL ALTER AND ANY AS ASC AUTHORIZATION BACKUP BEGIN BETWEEN BREAK BROWSE BULK BY CASCADE CASE CHECK CHECKPOINT
CLOSE CLUSTERED COALESCE COLLATE COLUMN COMMIT COMPUTE CONSTRAINT CONTAINS CONTAINSTABLE CONTINUE CONVERT CREATE
CROSS CURRENT CURRENT_DATE CURRENT_TIME CURRENT_TIMESTAMP CURRENT_USER CURSOR DATABASE DBCC DEALLOCATE DECLARE
DEFAULT DELETE DENY DESC DISK DISTINCT DISTRIBUTED DOUBLE DROP DUMP ELSE END ERRLVL ESCAPE EXCEPT EXEC EXECUTE
EXISTS EXIT EXTERNAL FETCH FILE FILLFACTOR FOR FOREIGN FREETEXT FREETEXTTABLE FROM FULL FUNCTION GOTO GRANT GROUP
HAVING HOLDLOCK IDENTITY IDENTITY_INSERT IDENTITYCOL IF IN INDEX INNER INSERT INTERSECT INTO IS JOIN KEY KILL LEFT
LIKE LINENO LOAD MERGE NATIONAL NOCHECK NONCLUSTERED NOT NULL NULLIF OF OFF OFFSETS ON OPEN OPENDATASOURCE OPENQUERY
OPENROWSET OPENXML OPTION OR ORDER OUTER OVER PERCENT PIVOT PLAN PRECISION PRIMARY PRINT PROC PROCEDURE PUBLIC
RAISERROR READ READTEXT RECONFIGURE REFERENCES REPLICATION RESTORE RESTRICT RETURN REVERT REVOKE RIGHT ROLLBACK
ROWCOUNT ROWGUIDCOL RULE SAVE SCHEMA SECURITYAUDIT SELECT SEMANTICKEYPHRASETABLE SEMANTICSIMILARITYDETAILSTABLE
SEMANTICSIMILARITYTABLE SESSION_USER SET SETUSER SHUTDOWN SOME STATISTICS SYSTEM_USER TABLE TABLESAMPLE TEXTSIZE
THEN TO TOP TRAN TRANSACTION TRIGGER TRUNCATE TRY_CONVERT TSEQUAL UNION UNIQUE UNPIVOT UPDATE UPDATETEXT USE USER
VALUES VARYING VIEW WAITFOR WHEN WHERE WHILE WITH WITHIN WRITETEXT
""".split())
PASCAL_RE = re.compile(r"^[A-Z][A-Za-z0-9]{0,127}$")
CONSTRAINT_PREFIX = {"pk": "PK_", "unique": "UX_", "fk": "FK_", "check": "CK_", "index": "IX_", "default": "DF_"}
KINDS = {
    "source_existing",  # company table that already exists; FOCUS never creates or alters it in production
    "landing",          # producer-owned supplemental feed FOCUS needs; producers write, FOCUS reads
    "control",          # FOCUS operational control (schema version, policy, runs, workers, outbox)
    "economics",        # owner economic reference data: the airline rate table revisions, rows, customer list, head
    "snapshot",         # immutable per-source-run normalized projection of admitted facts
    "plan",             # candidate/accepted plan artifacts and their normalized read model
    "publication",      # staging, validation, acceptance, heads, frozen goals
    "commitment",       # incumbent defense results and delivery commitments
    "observation",      # lifecycle actuals, claims, decisions, receipts (append-only)
    "performance",      # evaluations, rollups, job outcomes, recognition
    "analytics",        # twin cells, scenarios, explanations
    "gridiron",         # Gridiron league, ratings, games
}
LIFECYCLES = {
    "producer_refreshed",       # producer replaces/refreshes rows (source/landing)
    "append_only",              # insert only; triggers forbid UPDATE/DELETE
    "sealed_with_run",          # insertable while the owning source run is CAPTURING; immutable after
    "immutable",                # written once in one transaction; never updated
    "versioned_head",           # one row per key; updated only by optimistic Version + 1
    "mutable_projection",       # rebuilt from immutable records; may be updated or purged
    "lease_state",              # worker/pipeline state machine rows (status/lease updates)
}


@dataclass
class Column:
    name: str
    sql_type: str
    nullable: bool
    identity: bool
    default: str | None
    description: str


@dataclass
class Table:
    schema: str
    name: str
    domain: str
    kind: str
    purpose: str
    grain: str
    writer: str
    readers: list[str]
    lifecycle: str
    retention: str
    columns: list[Column]
    pk: list[str]
    unique: dict[str, list[str]] = field(default_factory=dict)
    fks: list[dict] = field(default_factory=list)
    checks: dict[str, str] = field(default_factory=dict)
    indexes: dict[str, dict] = field(default_factory=dict)
    notes: list[str] = field(default_factory=list)
    rules: list[str] = field(default_factory=list)
    pk_verified: bool = True  # False for source tables whose "pk" is only the documented natural grain
    trigger_error: int | None = None          # THROW number for the generated lifecycle trigger
    update_allowed: list[str] = field(default_factory=list)   # columns that may change once, from NULL to a value
    retention_delete: bool = False            # DELETE allowed when SESSION_CONTEXT('focus_retention') = 1
    sealed_by: dict | None = None             # {column, ref} for lifecycle sealed_with_run
    nulls_collide: list[str] = field(default_factory=list)   # UNIQUE constraints whose nullable columns may hold one NULL by design

    @property
    def fq(self) -> str:
        return f"{self.schema}.{self.name}"

    def col(self, name: str) -> Column | None:
        return next((c for c in self.columns if c.name == name), None)


class SpecError(Exception):
    pass


LINT_WARNINGS: list[str] = []   # non-blocking findings; `generate --strict` (CI) fails on them


def _flatten_yaml_scalar(c: object) -> str:
    """An unquoted YAML list item containing ': ' parses as a one-key mapping; rebuild the original text."""
    if isinstance(c, dict) and len(c) == 1:
        k, v = next(iter(c.items()))
        return f"{k}: {v}"
    return str(c)


def parse_column(raw: str, where: str) -> Column:
    if "|" not in raw:
        raise SpecError(f"{where}: column needs ' | description': {raw!r}")
    left, desc = raw.split("|", 1)
    desc = desc.strip()
    if not desc:
        raise SpecError(f"{where}: empty description for {raw!r}")
    tokens = left.split()
    if len(tokens) < 3:
        raise SpecError(f"{where}: column needs name, type and NULL|NOT NULL: {raw!r}")
    name, sql_type = tokens[0], tokens[1]
    rest = " ".join(tokens[2:])
    if not NAME_RE.match(name):
        raise SpecError(f"{where}: bad column name {name!r}")
    if not TYPE_RE.match(sql_type):
        raise SpecError(f"{where}: unsupported type {sql_type!r} for {name}")
    m = re.match(r"^(NOT NULL|NULL)(?:\s+(IDENTITY))?(?:\s+DEFAULT\s+(.+))?$", rest)
    if not m:
        raise SpecError(f"{where}: cannot parse nullability/identity/default {rest!r} for {name}")
    return Column(name, sql_type, m.group(1) == "NULL", bool(m.group(2)), m.group(3), desc)


def spec_bytes() -> bytes:
    """Concatenate the root spec and every table file in a stable order (the spec hash covers all of them)."""
    parts = [SPEC.read_bytes()] + [p.read_bytes() for p in sorted(TABLE_DIR.glob("*.yaml"))]
    return b"\n".join(parts)


def load_spec(path: Path = SPEC) -> tuple[dict, list[Table]]:
    data = yaml.safe_load(path.read_text(encoding="utf-8"))
    if not isinstance(data, dict):
        raise SpecError("spec root must be a mapping")
    raw_tables = list(data.get("tables") or [])
    for tf in sorted(TABLE_DIR.glob("*.yaml")):
        chunk = yaml.safe_load(tf.read_text(encoding="utf-8")) or {}
        for t in chunk.get("tables") or []:
            t.setdefault("_file", tf.name)
            raw_tables.append(t)
    tables: list[Table] = []
    for i, t in enumerate(raw_tables):
        where = f"tables[{i}]"
        try:
            fq = t["name"]
        except (KeyError, TypeError) as exc:
            raise SpecError(f"{where}: missing name") from exc
        if fq.count(".") != 1:
            raise SpecError(f"{where}: name must be schema.Table: {fq}")
        schema, name = fq.split(".")
        where = fq
        for key in ("domain", "kind", "purpose", "grain", "writer", "readers", "lifecycle", "retention", "columns", "pk"):
            if key not in t:
                raise SpecError(f"{where}: missing '{key}'")
        cols = [parse_column(_flatten_yaml_scalar(c), where) for c in t["columns"]]
        tables.append(
            Table(
                schema=schema,
                name=name,
                domain=str(t["domain"]),
                kind=t["kind"],
                purpose=" ".join(str(t["purpose"]).split()),
                grain=" ".join(str(t["grain"]).split()),
                writer=str(t["writer"]),
                readers=list(t["readers"]),
                lifecycle=t["lifecycle"],
                retention=" ".join(str(t["retention"]).split()),
                columns=cols,
                pk=list(t["pk"]),
                unique={k: list(v) for k, v in (t.get("unique") or {}).items()},
                fks=list(t.get("fks") or []),
                checks={k: " ".join(str(v).split()) for k, v in (t.get("checks") or {}).items()},
                indexes=dict(t.get("indexes") or {}),
                notes=[" ".join(_flatten_yaml_scalar(n).split()) for n in (t.get("notes") or [])],
                rules=[" ".join(_flatten_yaml_scalar(n).split()) for n in (t.get("rules") or [])],
                pk_verified=bool(t.get("pk_verified", t["kind"] != "source_existing")),
                trigger_error=t.get("trigger_error"),
                update_allowed=list(t.get("update_allowed") or []),
                retention_delete=bool(t.get("retention_delete", False)),
                sealed_by=t.get("sealed_by"),
                nulls_collide=list(t.get("nulls_collide") or []),
            )
        )
    return data, tables


def validate(data: dict, tables: list[Table]) -> list[str]:
    errors: list[str] = []
    schemas = set((data.get("schemas") or {}).keys())
    domains = {str(d["id"]): d for d in data.get("domains", [])}
    seen_tables: dict[str, Table] = {}
    seen_constraints: dict[str, str] = {}

    def claim(cname: str, owner: str, kind: str) -> None:
        if not cname.startswith(CONSTRAINT_PREFIX[kind]):
            errors.append(f"{owner}: {kind} name {cname} must start with {CONSTRAINT_PREFIX[kind]}")
        if cname in seen_constraints:
            errors.append(f"{owner}: constraint/index name {cname} already used by {seen_constraints[cname]}")
        seen_constraints[cname] = owner

    for t in tables:
        if t.fq in seen_tables:
            errors.append(f"duplicate table {t.fq}")
        seen_tables[t.fq] = t
        if t.schema not in schemas:
            errors.append(f"{t.fq}: schema {t.schema} not declared")
        if t.domain not in domains:
            errors.append(f"{t.fq}: domain {t.domain} not declared")
        if t.kind not in KINDS:
            errors.append(f"{t.fq}: kind {t.kind} not in {sorted(KINDS)}")
        if t.lifecycle not in LIFECYCLES:
            errors.append(f"{t.fq}: lifecycle {t.lifecycle} not in {sorted(LIFECYCLES)}")
        if t.kind != "source_existing":
            if not PASCAL_RE.match(t.name):
                errors.append(f"{t.fq}: FOCUS-owned table names are PascalCase")
            if t.name.upper() in TSQL_RESERVED:
                errors.append(f"{t.fq}: table name is a T-SQL reserved keyword")
            for c in t.columns:
                if c.name.upper() in TSQL_RESERVED:
                    errors.append(f"{t.fq}.{c.name}: column name is a T-SQL reserved keyword")
                if not PASCAL_RE.match(c.name):
                    errors.append(f"{t.fq}.{c.name}: FOCUS-owned column names are PascalCase")
                if c.sql_type in ("float", "real"):
                    errors.append(f"{t.fq}.{c.name}: binary floating point is never an authority in FOCUS-owned tables")
                if c.sql_type.startswith("datetime2") and not (c.name.endswith("Utc") or c.name.endswith("Local")):
                    errors.append(f"{t.fq}.{c.name}: datetime2 columns end with Utc (or Local when deliberately local)")
                if c.sql_type == "datetime":
                    errors.append(f"{t.fq}.{c.name}: use datetime2(n), not datetime, in FOCUS-owned tables")
        names = [c.name for c in t.columns]
        if len(set(names)) != len(names):
            errors.append(f"{t.fq}: duplicate column names")
        if not t.pk:
            errors.append(f"{t.fq}: every table declares a primary key (source tables without one list their natural grain)")
        for k in t.pk:
            col = t.col(k)
            if col is None:
                errors.append(f"{t.fq}: pk column {k} missing")
            elif col.nullable and t.kind != "source_existing":
                errors.append(f"{t.fq}: pk column {k} must be NOT NULL")
        if t.pk_verified:
            claim(f"PK_{t.schema}_{t.name}", t.fq, "pk")
        for uname, ucols in t.unique.items():
            claim(uname, t.fq, "unique")
            nullable = [k.split()[0] for k in ucols if t.col(k.split()[0]) is not None and t.col(k.split()[0]).nullable]
            if nullable and uname not in t.nulls_collide and t.kind != "source_existing":
                LINT_WARNINGS.append(f"{t.fq}: UNIQUE {uname} includes nullable column(s) {nullable}; SQL Server treats NULLs as equal "
                                     f"(only one NULL row passes). Declare `nulls_collide: [{uname}]` if that is intended, or use a filtered unique index.")
            for k in ucols:
                if t.col(k.split()[0]) is None:
                    errors.append(f"{t.fq}: unique {uname} column {k} missing")
        for cname in t.checks:
            claim(cname, t.fq, "check")
        for iname, idx in t.indexes.items():
            claim(iname, t.fq, "index")
            for k in idx.get("cols", []):
                if t.col(k.split()[0]) is None:
                    errors.append(f"{t.fq}: index {iname} column {k} missing")
            for k in idx.get("include", []):
                if t.col(k) is None:
                    errors.append(f"{t.fq}: index {iname} include column {k} missing")
        for c in t.columns:
            if c.default:
                claim(f"DF_{t.schema}_{t.name}_{c.name}", t.fq, "default")
    # Foreign keys after all tables are known.
    for t in tables:
        for fk in t.fks:
            fname = fk.get("name")
            if not fname:
                errors.append(f"{t.fq}: fk without name")
                continue
            claim(fname, t.fq, "fk")
            ref = fk.get("ref", "")
            m = re.match(r"^([A-Za-z_]+\.[A-Za-z0-9_]+)\(([^)]+)\)$", ref)
            if not m:
                errors.append(f"{t.fq}: fk {fname} ref must be schema.Table(Col,...): {ref}")
                continue
            target, tcols = m.group(1), [x.strip() for x in m.group(2).split(",")]
            cols = fk.get("cols", [])
            if target not in seen_tables:
                errors.append(f"{t.fq}: fk {fname} references unknown table {target}")
                continue
            tt = seen_tables[target]
            if len(cols) != len(tcols):
                errors.append(f"{t.fq}: fk {fname} column count mismatch")
                continue
            for a, b in zip(cols, tcols):
                ca, cb = t.col(a), tt.col(b)
                if ca is None or cb is None:
                    errors.append(f"{t.fq}: fk {fname} column {a}->{b} missing")
                elif ca.sql_type != cb.sql_type:
                    errors.append(f"{t.fq}: fk {fname} type mismatch {a} {ca.sql_type} vs {target}.{b} {cb.sql_type}")
            key_sets = [tt.pk] + list(tt.unique.values())
            if not any([k.split()[0] for k in ks] == tcols for ks in key_sets):
                errors.append(f"{t.fq}: fk {fname} target columns {tcols} are not a PK/unique key of {target}")
    trig_numbers: dict[int, str] = {}
    for t in tables:
        if t.lifecycle == "sealed_with_run":
            sb = t.sealed_by or {}
            if not sb.get("column") or t.col(sb.get("column", "")) is None or not sb.get("ref"):
                errors.append(f"{t.fq}: sealed_with_run needs sealed_by {{column, ref}} naming an existing column")
        for c in t.update_allowed:
            col = t.col(c)
            if col is None:
                errors.append(f"{t.fq}: update_allowed column {c} missing")
            elif not col.nullable:
                errors.append(f"{t.fq}: update_allowed column {c} must be nullable (it changes once from NULL)")
        if t.lifecycle in ("append_only", "immutable", "sealed_with_run") and t.kind not in ("source_existing", "landing"):
            n = trigger_number(t, tables, data)
            if n in trig_numbers:
                errors.append(f"{t.fq}: trigger error number {n} already used by {trig_numbers[n]}")
            trig_numbers[n] = t.fq
    for d in domains.values():
        for key in ("id", "file", "title", "description"):
            if key not in d:
                errors.append(f"domain {d}: missing {key}")
    return errors


# ----------------------------------------------------------------------------------------------- rendering

def q(identifier: str) -> str:
    return f"[{identifier}]"


def render_table_ddl(t: Table) -> str:
    lines = []
    for c in t.columns:
        parts = [f"    {q(c.name)} {c.sql_type}"]
        if c.identity:
            parts.append("IDENTITY(1,1)")
        parts.append("NULL" if c.nullable else "NOT NULL")
        if c.default:
            parts.append(f"CONSTRAINT {q('DF_' + t.schema + '_' + t.name + '_' + c.name)} DEFAULT ({c.default})")
        lines.append(" ".join(parts))
    if t.pk and t.pk_verified:
        lines.append(f"    CONSTRAINT {q('PK_' + t.schema + '_' + t.name)} PRIMARY KEY CLUSTERED ({', '.join(q(k) for k in t.pk)})")
    for uname, ucols in t.unique.items():
        lines.append(f"    CONSTRAINT {q(uname)} UNIQUE ({', '.join(_idx_col(k) for k in ucols)})")
    for cname, expr in t.checks.items():
        lines.append(f"    CONSTRAINT {q(cname)} CHECK ({expr})")
    body = ",\n".join(lines)
    out = [f"CREATE TABLE {q(t.schema)}.{q(t.name)} (\n{body}\n);"]
    for iname, idx in t.indexes.items():
        uniq = "UNIQUE " if idx.get("unique") else ""
        cols = ", ".join(_idx_col(k) for k in idx["cols"])
        inc = idx.get("include") or []
        inc_sql = f" INCLUDE ({', '.join(q(k) for k in inc)})" if inc else ""
        where = f" WHERE {idx['where']}" if idx.get("where") else ""
        out.append(f"CREATE {uniq}NONCLUSTERED INDEX {q(iname)} ON {q(t.schema)}.{q(t.name)} ({cols}){inc_sql}{where};")
    return "\n".join(out)


def _idx_col(k: str) -> str:
    parts = k.split()
    name = parts[0]
    order = f" {parts[1].upper()}" if len(parts) > 1 else ""
    return f"{q(name)}{order}"


def render_fk_ddl(t: Table) -> list[str]:
    out = []
    for fk in t.fks:
        m = re.match(r"^([A-Za-z_]+)\.([A-Za-z0-9_]+)\(([^)]+)\)$", fk["ref"])
        assert m
        tschema, ttable, tcols = m.group(1), m.group(2), [x.strip() for x in m.group(3).split(",")]
        out.append(
            f"ALTER TABLE {q(t.schema)}.{q(t.name)} WITH CHECK ADD CONSTRAINT {q(fk['name'])} FOREIGN KEY "
            f"({', '.join(q(c) for c in fk['cols'])}) REFERENCES {q(tschema)}.{q(ttable)} ({', '.join(q(c) for c in tcols)});"
        )
    return out


def sql_literal(s: str) -> str:
    return "N'" + s.replace("'", "''") + "'"


def render_descriptions(t: Table) -> list[str]:
    out = [
        f"EXEC sys.sp_addextendedproperty @name = N'MS_Description', @value = {sql_literal(t.purpose[:3500])}, "
        f"@level0type = N'SCHEMA', @level0name = {sql_literal(t.schema)}, @level1type = N'TABLE', @level1name = {sql_literal(t.name)};"
    ]
    for c in t.columns:
        out.append(
            f"EXEC sys.sp_addextendedproperty @name = N'MS_Description', @value = {sql_literal(c.description[:3500])}, "
            f"@level0type = N'SCHEMA', @level0name = {sql_literal(t.schema)}, @level1type = N'TABLE', @level1name = {sql_literal(t.name)}, "
            f"@level2type = N'COLUMN', @level2name = {sql_literal(c.name)};"
        )
    return out


def render_domain_ddl(data: dict, domain: dict, tables: list[Table], spec_sha: str) -> str:
    did = str(domain["id"])
    dt = [t for t in tables if t.domain == did]
    header = [
        f"-- {domain['file']}.sql — {domain['title']}",
        "-- GENERATED by tools/schema_tool.py from schema/focus_schema.yaml. DO NOT EDIT BY HAND.",
        f"-- Spec SHA-256: {spec_sha}",
        "-- Target: SQL Server 2022 (compatibility level 160). Run through the migration runner, never on app import.",
    ]
    if domain.get("reference_only"):
        header.append(
            "-- REFERENCE REPLICA ONLY: these objects already exist in production and are owned by company feeds."
        )
        header.append("-- Create them ONLY in a disposable test database to rehearse readers. Never run against production.")
    header.append("SET ANSI_NULLS ON;\nSET QUOTED_IDENTIFIER ON;\nSET XACT_ABORT ON;\nGO")
    parts = ["\n".join(header)]
    used_schemas = sorted({t.schema for t in dt})
    for s in used_schemas:
        parts.append(f"IF SCHEMA_ID(N'{s}') IS NULL EXEC(N'CREATE SCHEMA {q(s)} AUTHORIZATION [dbo]');\nGO")
    for t in dt:
        parts.append(f"-- {t.fq}: {t.purpose[:180]}{'…' if len(t.purpose) > 180 else ''}\n{render_table_ddl(t)}\nGO")
    order = {str(d["id"]): i for i, d in enumerate(data.get("domains", []))}
    by_name = {t.fq: t for t in tables}
    fk_lines = []
    for t in dt:
        for fk, line in zip(t.fks, render_fk_ddl(t)):
            target = fk["ref"].split("(")[0]
            if order.get(by_name[target].domain, 0) <= order[did]:
                fk_lines.append(line)
    if fk_lines:
        parts.append("-- Foreign keys (targets in this or an earlier domain file)\n" + "\n".join(fk_lines) + "\nGO")
    desc_lines = [line for t in dt for line in render_descriptions(t)]
    if desc_lines:
        parts.append("-- Catalog descriptions (MS_Description extended properties) mirror the data dictionary\n" + "\n".join(desc_lines) + "\nGO")
    return "\n\n".join(parts) + "\n"


def render_deferred_fks(data: dict, tables: list[Table], spec_sha: str) -> str:
    order = {str(d["id"]): i for i, d in enumerate(data.get("domains", []))}
    by_name = {t.fq: t for t in tables}
    lines = []
    for t in tables:
        for fk, line in zip(t.fks, render_fk_ddl(t)):
            target = fk["ref"].split("(")[0]
            if order.get(by_name[target].domain, 0) > order[t.domain]:
                lines.append(line)
    head = (
        "-- 99_deferred_foreign_keys.sql — foreign keys whose target table is created in a later domain file\n"
        "-- GENERATED by tools/schema_tool.py from schema/focus_schema.yaml. DO NOT EDIT BY HAND.\n"
        f"-- Spec SHA-256: {spec_sha}\nSET XACT_ABORT ON;\nGO\n"
    )
    return head + ("\n".join(lines) + "\nGO\n" if lines else "-- (none)\n")


DOMAIN_ERROR_BASE = {"S03": 51000, "S04": 51100, "S05": 51100, "S06": 51200, "S07": 51100, "S08": 51600,
                     "S09": 51600, "S10": 51400, "S11": 51500, "S12": 51800, "S13": 51700, "S14": 52000}


def trigger_number(t: Table, tables: list[Table], data: dict) -> int:
    """Explicit trigger_error wins; otherwise base + 50 + ordinal of the table among the triggered tables of the same
    error range (deterministic, unique, documented in the dictionary)."""
    if t.trigger_error:
        return int(t.trigger_error)
    base = DOMAIN_ERROR_BASE.get(t.domain, 51700)
    same = [x for x in tables
            if DOMAIN_ERROR_BASE.get(x.domain, 51700) == base and not x.trigger_error
            and x.lifecycle in ("append_only", "immutable", "sealed_with_run") and x.kind not in ("source_existing", "landing")]
    return base + 50 + [x.fq for x in same].index(t.fq)


def render_lifecycle_triggers(data: dict, tables: list[Table], spec_sha: str) -> str:
    out = [
        "-- 01_append_only_triggers.sql — lifecycle enforcement generated from each table's `lifecycle`",
        "-- GENERATED by tools/schema_tool.py from schema/focus_schema.yaml. DO NOT EDIT BY HAND.",
        f"-- Spec SHA-256: {spec_sha}",
        "-- append_only / immutable: UPDATE and DELETE are rejected, except (a) columns listed in update_allowed may change",
        "-- once from NULL to a value, and (b) DELETE is allowed for retention_delete tables only inside a purge procedure",
        "-- that sets SESSION_CONTEXT('focus_retention') = 1. sealed_with_run: no INSERT/UPDATE/DELETE once the owning",
        "-- source run is not CAPTURING (retention purge excepted).",
        "SET ANSI_NULLS ON;\nSET QUOTED_IDENTIFIER ON;\nGO",
    ]
    for t in tables:
        if t.kind in ("source_existing", "landing") or t.lifecycle not in ("append_only", "immutable", "sealed_with_run"):
            continue
        n = trigger_number(t, tables, data)
        name = f"TR_{t.name}_{'Sealed' if t.lifecycle == 'sealed_with_run' else 'Immutable'}"
        retention = (
            "    IF NOT EXISTS (SELECT 1 FROM inserted) AND CONVERT(int, SESSION_CONTEXT(N'focus_retention')) = 1 RETURN;\n"
            if t.retention_delete else ""
        )
        if t.lifecycle == "sealed_with_run":
            col = t.sealed_by["column"]
            m = re.match(r"^([A-Za-z_]+)\.([A-Za-z0-9_]+)\(([^)]+)\)$", t.sealed_by["ref"])
            rs, rt, rc = m.group(1), m.group(2), m.group(3).strip()
            body = (
                f"CREATE OR ALTER TRIGGER {q(t.schema)}.{q(name)} ON {q(t.schema)}.{q(t.name)} AFTER INSERT, UPDATE, DELETE AS\n"
                "BEGIN\n    SET NOCOUNT ON;\n" + retention +
                f"    IF EXISTS (SELECT 1 FROM (SELECT {q(col)} AS RunKey FROM inserted UNION SELECT {q(col)} FROM deleted) AS touched\n"
                f"               JOIN {q(rs)}.{q(rt)} AS r ON r.{q(rc)} = touched.RunKey WHERE r.[Status] <> 'CAPTURING')\n"
                f"        THROW {n}, N'{t.fq}: SOURCE_RUN_SEALED — rows of a COMPLETE or REJECTED run never change', 1;\n"
                "END;"
            )
        elif t.update_allowed:
            pk_join = " AND ".join(f"i.{q(k)} = d.{q(k)}" for k in t.pk)
            frozen = [c for c in t.columns if c.name not in t.update_allowed]
            changes = []
            for c in frozen:
                if c.sql_type.endswith("(max)") or c.sql_type.startswith(("varbinary", "binary")):
                    changes.append(f"ISNULL(CONVERT(varbinary(max), i.{q(c.name)}), 0x00) <> ISNULL(CONVERT(varbinary(max), d.{q(c.name)}), 0x00)"
                                   f" OR (i.{q(c.name)} IS NULL AND d.{q(c.name)} IS NOT NULL) OR (i.{q(c.name)} IS NOT NULL AND d.{q(c.name)} IS NULL)")
                else:
                    changes.append(f"i.{q(c.name)} <> d.{q(c.name)} OR (i.{q(c.name)} IS NULL AND d.{q(c.name)} IS NOT NULL)"
                                   f" OR (i.{q(c.name)} IS NOT NULL AND d.{q(c.name)} IS NULL)")
            for c in t.update_allowed:
                changes.append(f"(d.{q(c)} IS NOT NULL AND (i.{q(c)} IS NULL OR i.{q(c)} <> d.{q(c)}))")
            cond = "\n                  OR ".join(f"({x})" for x in changes)
            body = (
                f"CREATE OR ALTER TRIGGER {q(t.schema)}.{q(name)} ON {q(t.schema)}.{q(t.name)} AFTER UPDATE, DELETE AS\n"
                "BEGIN\n    SET NOCOUNT ON;\n" + retention +
                "    IF NOT EXISTS (SELECT 1 FROM inserted)\n"
                f"        THROW {n}, N'{t.fq}: rows are append-only (no DELETE)', 1;\n"
                f"    IF EXISTS (SELECT 1 FROM deleted AS d LEFT JOIN inserted AS i ON {pk_join}\n"
                f"               WHERE i.{q(t.pk[0])} IS NULL\n                  OR {cond})\n"
                f"        THROW {n}, N'{t.fq}: only {', '.join(t.update_allowed)} may be set, once, from NULL', 1;\n"
                "END;"
            )
        else:
            body = (
                f"CREATE OR ALTER TRIGGER {q(t.schema)}.{q(name)} ON {q(t.schema)}.{q(t.name)} AFTER UPDATE, DELETE AS\n"
                "BEGIN\n    SET NOCOUNT ON;\n" + retention +
                f"    THROW {n}, N'{t.fq}: rows are {'immutable' if t.lifecycle == 'immutable' else 'append-only'} — corrections append a superseding row', 1;\n"
                "END;"
            )
        out.append(f"-- {t.fq} ({t.lifecycle}) → error {n}\n{body}\nGO")
    return "\n\n".join(out) + "\n"


def md_escape(s: str) -> str:
    return s.replace("|", "\\|")


def render_domain_md(data: dict, domain: dict, tables: list[Table], all_tables: dict[str, Table], spec_sha: str) -> str:
    did = str(domain["id"])
    dt = [t for t in tables if t.domain == did]
    out = [
        f"# {domain['title']}",
        "",
        f"> Generated by `tools/schema_tool.py` from `schema/focus_schema.yaml` (spec SHA-256 `{spec_sha[:16]}…`). "
        "Edit the YAML, never this file. DDL: "
        f"[`sql/ddl/{domain['file']}.sql`](../../sql/ddl/{domain['file']}.sql).",
        "",
        " ".join(str(domain["description"]).split()),
        "",
    ]
    if domain.get("reference_only"):
        out += [
            "**These tables already exist in production and are owned by company data feeds.** FOCUS reads them through "
            "explicit, allowlisted projections and never creates, alters or writes them in production. The DDL file "
            "creates a replica for disposable test databases only.",
            "",
        ]
    out += ["## Tables in this domain", "", "| Table | Kind | Grain | Writer | Lifecycle |", "| --- | --- | --- | --- | --- |"]
    for t in dt:
        anchor = t.fq.lower().replace(".", "")
        out.append(f"| [`{t.fq}`](#{anchor}) | {t.kind} | {md_escape(t.grain)} | {md_escape(t.writer)} | {t.lifecycle} |")
    out.append("")
    # Mermaid ER diagram for the domain (columns abbreviated to keys)
    rel = []
    for t in dt:
        for fk in t.fks:
            m = re.match(r"^([A-Za-z_]+\.[A-Za-z0-9_]+)\(", fk["ref"])
            if m and m.group(1) in all_tables:
                rel.append((m.group(1), t.fq, fk["name"]))
    if rel:
        out += ["## Relationships", "", "```mermaid", "erDiagram"]
        for parent, child, name in rel:
            p = parent.replace(".", "_")
            c = child.replace(".", "_")
            out.append(f'    {p} ||--o{{ {c} : "{name}"')
        out += ["```", ""]
    for t in dt:
        out += [f"## `{t.fq}`", ""]
        out += [t.purpose, ""]
        out += [
            f"- **Grain:** {t.grain}",
            f"- **Kind / lifecycle:** `{t.kind}` / `{t.lifecycle}`",
            f"- **Written by:** {t.writer}",
            f"- **Read by:** {', '.join(t.readers)}",
            f"- **Retention:** {t.retention}",
            "",
        ]
        pkset = set(t.pk)
        fkcols = {c for fk in t.fks for c in fk.get("cols", [])}
        out += ["| # | Column | Type | Null | Key | Description |", "| ---: | --- | --- | --- | --- | --- |"]
        for i, c in enumerate(t.columns, 1):
            keys = []
            if c.name in pkset:
                keys.append("PK")
            if c.name in fkcols:
                keys.append("FK")
            for uname, ucols in t.unique.items():
                if c.name in [u.split()[0] for u in ucols]:
                    keys.append("UQ")
                    break
            typ = c.sql_type + (" IDENTITY" if c.identity else "") + (f" DEFAULT {c.default}" if c.default else "")
            out.append(
                f"| {i} | `{c.name}` | `{typ}` | {'yes' if c.nullable else 'no'} | {' '.join(keys)} | {md_escape(c.description)} |"
            )
        out.append("")
        cons = []
        if t.pk:
            label = "Primary key" if t.pk_verified else "Natural grain (the source has NO primary key; duplicates are possible and are preserved, never silently collapsed)"
            cons.append(f"- {label}: `({', '.join(t.pk)})`")
        for uname, ucols in t.unique.items():
            cons.append(f"- `{uname}` UNIQUE `({', '.join(ucols)})`")
        for fk in t.fks:
            cons.append(f"- `{fk['name']}` FOREIGN KEY `({', '.join(fk['cols'])})` → `{fk['ref']}`")
        for cname, expr in t.checks.items():
            cons.append(f"- `{cname}` CHECK `{md_escape(expr)}`")
        for iname, idx in t.indexes.items():
            inc = f" INCLUDE ({', '.join(idx.get('include', []))})" if idx.get("include") else ""
            where = f" WHERE {idx['where']}" if idx.get("where") else ""
            cons.append(f"- `{iname}` {'UNIQUE ' if idx.get('unique') else ''}INDEX `({', '.join(idx['cols'])}){md_escape(inc)}{md_escape(where)}`")
        if cons:
            out += ["**Keys, constraints and indexes**", ""] + cons + [""]
        if t.kind not in ("source_existing", "landing") and t.lifecycle in ("append_only", "immutable", "sealed_with_run"):
            n = trigger_number(t, tables, data)
            what = {"sealed_with_run": f"rejects INSERT/UPDATE/DELETE once the owning run ({t.sealed_by['column'] if t.sealed_by else '?'}) is not CAPTURING",
                    "immutable": "rejects UPDATE and DELETE", "append_only": "rejects UPDATE and DELETE"}[t.lifecycle]
            extra = []
            if t.update_allowed:
                extra.append(f"except setting {', '.join(t.update_allowed)} once from NULL")
            if t.retention_delete:
                extra.append("except DELETE inside a retention purge procedure")
            trig = f"TR_{t.name}_{'Sealed' if t.lifecycle == 'sealed_with_run' else 'Immutable'}"
            cons_line = f"- Lifecycle trigger `{trig}` {what}{(' ' + '; '.join(extra)) if extra else ''} (THROW {n})."
            out += ["**Enforcement**", "", cons_line, ""]
        if t.rules:
            out += ["**Rules**", ""] + [f"- {md_escape(r)}" for r in t.rules] + [""]
        if t.notes:
            out += ["**Notes**", ""] + [f"- {md_escape(n)}" for n in t.notes] + [""]
    return "\n".join(out).rstrip() + "\n"


def render_index_md(data: dict, tables: list[Table], spec_sha: str) -> str:
    out = [
        "# SQL Server data dictionary — index",
        "",
        f"> Generated by `tools/schema_tool.py` from `schema/focus_schema.yaml` (spec SHA-256 `{spec_sha}`). "
        "Hand-written programmability (views, procedures, triggers, grants) lives in `sql/programmability/` and is "
        "described in `docs/sql/00_SCHEMA_GUIDE.md`.",
        "",
        "## Schemas",
        "",
        "| Schema | Role | Description |",
        "| --- | --- | --- |",
    ]
    for s, d in (data.get("schemas") or {}).items():
        out.append(f"| `{s}` | {d.get('role', '')} | {md_escape(' '.join(str(d.get('description', '')).split()))} |")
    out += ["", "## Domains", "", "| Domain | Title | Tables | Dictionary | DDL |", "| --- | --- | ---: | --- | --- |"]
    for d in data.get("domains", []):
        n = sum(1 for t in tables if t.domain == str(d["id"]))
        out.append(
            f"| {d['id']} | {d['title']} | {n} | [`docs/sql/{d['file']}.md`]({d['file']}.md) | "
            f"[`sql/ddl/{d['file']}.sql`](../../sql/ddl/{d['file']}.sql) |"
        )
    total_cols = sum(len(t.columns) for t in tables)
    out += ["", f"**Totals:** {len(tables)} tables, {total_cols} columns.", "", "## Every table", "",
            "| Table | Domain | Kind | Columns | Purpose |", "| --- | --- | --- | ---: | --- |"]
    dfile = {str(d["id"]): d["file"] for d in data.get("domains", [])}
    for t in tables:
        anchor = t.fq.lower().replace(".", "")
        short = t.purpose if len(t.purpose) <= 140 else t.purpose[:137] + "…"
        out.append(f"| [`{t.fq}`]({dfile[t.domain]}.md#{anchor}) | {t.domain} | {t.kind} | {len(t.columns)} | {md_escape(short)} |")
    return "\n".join(out) + "\n"


PROG_RE = re.compile(r"CREATE\s+OR\s+ALTER\s+(PROCEDURE|VIEW|FUNCTION|TRIGGER)\s+\[?([A-Za-z_0-9]+)\]?\.\[?([A-Za-z_0-9]+)\]?", re.I)


def programmability_objects(rendered: dict[Path, str] | None = None) -> dict[str, str]:
    """name -> kind (PROCEDURE, VIEW, FUNCTION, TRIGGER) parsed from hand-written and generated programmability files.
    `rendered` supplies the content of generated files produced in this run, so one `generate` is always complete (the
    allowlist must list triggers generated for new tables without a second run)."""
    rendered = rendered or {}
    files = {f: None for f in PROG_DIR.glob("[0-9][0-9]_*.sql")}
    files.update({f: None for f in rendered if f.parent == PROG_DIR})
    objs: dict[str, str] = {}
    for f in sorted(files):
        if f.name == GRANTS_FILE.name:
            continue
        text = rendered[f] if f in rendered else f.read_text(encoding="utf-8")
        for kind, schema, name in PROG_RE.findall(text):
            objs[f"{schema}.{name}"] = kind.upper()
    return objs


def render_grants(tables: list[Table], spec_sha: str) -> tuple[str, list[str]]:
    """Expand schema/roles.yaml into GRANT statements; return (sql, warnings)."""
    import fnmatch
    warnings: list[str] = []
    if not ROLES.exists():
        return "-- no schema/roles.yaml\n", ["schema/roles.yaml missing"]
    spec = yaml.safe_load(ROLES.read_text(encoding="utf-8")) or {}
    roles = spec.get("roles") or {}
    proc_writes = spec.get("procedure_writes") or {}
    by_name = {t.fq: t for t in tables}
    prog = programmability_objects()
    selectable = sorted(list(by_name) + [n for n, k in prog.items() if k == "VIEW"])
    tables_only = sorted(by_name)
    executable = sorted(n for n, k in prog.items() if k in ("PROCEDURE", "FUNCTION"))

    def expand(patterns, universe, role, verb):
        out = []
        for pat in patterns or []:
            hits = [n for n in universe if fnmatch.fnmatchcase(n, pat)]
            if not hits:
                warnings.append(f"{role}: {verb} pattern {pat!r} matches nothing (yet)")
            out.extend(hits)
        return sorted(set(out))

    lines = [
        "-- 90_roles_and_grants.sql — database roles and grants",
        "-- GENERATED by tools/schema_tool.py from schema/roles.yaml. DO NOT EDIT BY HAND.",
        f"-- Spec SHA-256: {spec_sha}",
        "-- A DBA applies it after the DDL and programmability, then adds members, e.g.",
        "--   ALTER ROLE focus_app_reader ADD MEMBER [<app login user>];",
        "-- The app login is a member of focus_app_reader and focus_app_command only. No script grants DDL.",
        "SET XACT_ABORT ON;",
        "GO",
    ]
    writers: dict[str, list[str]] = {t: [] for t in tables_only}
    readers: dict[str, list[str]] = {t: [] for t in tables_only}
    for role in sorted(roles):
        r = roles[role] or {}
        lines.append(f"IF DATABASE_PRINCIPAL_ID(N'{role}') IS NULL CREATE ROLE {q(role)} AUTHORIZATION [dbo];")
    lines.append("GO")
    for role in sorted(roles):
        r = roles[role] or {}
        lines.append(f"-- {role}: {' '.join(str(r.get('purpose', '')).split())}")
        excl = set(expand(r.get("select_exclude"), selectable, role, "select_exclude"))   # SELECT only — never EXECUTE
        excl_cols: dict[str, set[str]] = {}
        for fqc in r.get("exclude_columns") or []:
            t, c = fqc.rsplit(".", 1)
            excl_cols.setdefault(t, set()).add(c)
        for obj in expand(r.get("select"), selectable, role, "select"):
            if obj in excl:
                continue
            sch, nm = obj.split(".")
            if obj in excl_cols and obj in by_name:
                cols = [c.name for c in by_name[obj].columns if c.name not in excl_cols[obj]]
                lines.append(f"GRANT SELECT ON {q(sch)}.{q(nm)} ({', '.join(q(c) for c in cols)}) TO {q(role)};")
            else:
                lines.append(f"GRANT SELECT ON {q(sch)}.{q(nm)} TO {q(role)};")
            if obj in readers:
                readers[obj].append(role)
        for verb in ("insert", "update", "delete"):
            for obj in expand(r.get(verb), tables_only, role, verb):
                sch, nm = obj.split(".")
                lines.append(f"GRANT {verb.upper()} ON {q(sch)}.{q(nm)} TO {q(role)};")
                if verb == "insert":
                    writers[obj].append(role)
        for obj, cols in (r.get("update_columns") or {}).items():
            if obj not in by_name:
                warnings.append(f"{role}: update_columns table {obj} unknown")
                continue
            for c in cols:
                if by_name[obj].col(c) is None:
                    warnings.append(f"{role}: update_columns column {obj}.{c} unknown")
            sch, nm = obj.split(".")
            lines.append(f"GRANT UPDATE ON {q(sch)}.{q(nm)} ({', '.join(q(c) for c in cols)}) TO {q(role)};")
        for obj in expand(r.get("execute"), executable, role, "execute"):
            sch, nm = obj.split(".")
            lines.append(f"GRANT EXECUTE ON {q(sch)}.{q(nm)} TO {q(role)};")
        lines.append("GO")
    for t in tables_only:
        tt = by_name[t]
        if tt.kind == "source_existing":
            if not readers[t]:
                warnings.append(f"coverage: source table {t} has no reader role")
            continue
        if not writers[t] and t not in proc_writes:
            warnings.append(f"coverage: {t} has no writer (no INSERT grant and no procedure_writes entry)")
        if not readers[t]:
            warnings.append(f"coverage: {t} has no reader role")
    for t, procs in proc_writes.items():
        if t not in by_name:
            warnings.append(f"procedure_writes names unknown table {t}")
        for pname in procs:
            if pname.startswith(("focus.", "gridiron.")) and pname not in prog:
                warnings.append(f"procedure_writes: {t} names missing procedure {pname}")
    return "\n".join(lines) + "\n", warnings


def generate(check_only: bool = False, strict: bool = False) -> int:
    spec_sha = hashlib.sha256(spec_bytes()).hexdigest()
    data, tables = load_spec()
    errors = validate(data, tables)
    if errors:
        for e in errors:
            sys.stderr.write(f"SPEC ERROR: {e}\n")
        return 1
    all_tables = {t.fq: t for t in tables}
    outputs: dict[Path, str] = {}
    for d in data.get("domains", []):
        outputs[DDL_DIR / f"{d['file']}.sql"] = render_domain_ddl(data, d, tables, spec_sha)
        outputs[DOC_DIR / f"{d['file']}.md"] = render_domain_md(data, d, tables, all_tables, spec_sha)
    outputs[DOC_DIR / "INDEX.md"] = render_index_md(data, tables, spec_sha)
    outputs[DDL_DIR / "99_deferred_foreign_keys.sql"] = render_deferred_fks(data, tables, spec_sha)
    outputs[ROOT / "sql" / "programmability" / "01_append_only_triggers.sql"] = render_lifecycle_triggers(data, tables, spec_sha)
    grants_sql, grant_warnings = render_grants(tables, spec_sha)
    grant_warnings = list(LINT_WARNINGS) + grant_warnings
    outputs[GRANTS_FILE] = grants_sql
    for w in grant_warnings:
        sys.stderr.write(f"WARNING: {w}\n")
    if strict and grant_warnings:
        sys.stderr.write(f"STRICT: {len(grant_warnings)} warning(s) — fix them before release\n")
        return 1
    allow = {
        "generated_from": "schema/focus_schema.yaml",
        "spec_sha256": spec_sha,
        "tables": sorted(t.fq for t in tables),
        "source_tables": sorted(t.fq for t in tables if t.kind == "source_existing"),
        "landing_tables": sorted(t.fq for t in tables if t.kind == "landing"),
        "app_tables": sorted(t.fq for t in tables if t.kind not in ("source_existing", "landing")),
        "programmability": {name: kind for name, kind in sorted(programmability_objects(outputs).items())},
    }
    outputs[ALLOWLIST] = json.dumps(allow, indent=2, sort_keys=True) + "\n"
    stale = []
    for path, content in outputs.items():
        if check_only:
            if not path.exists() or path.read_text(encoding="utf-8") != content:
                stale.append(str(path.relative_to(ROOT)))
        else:
            path.parent.mkdir(parents=True, exist_ok=True)
            path.write_text(content, encoding="utf-8")
    if check_only and stale:
        for s in stale:
            sys.stderr.write(f"STALE: {s} (run: python tools/schema_tool.py generate)\n")
        return 1
    if not check_only:
        print(f"generated {len(outputs)} files from {len(tables)} tables ({sum(len(t.columns) for t in tables)} columns)")
    return 0


def main(argv: list[str] | None = None) -> int:
    ap = argparse.ArgumentParser(description=__doc__.split("\n\n")[0])
    sub = ap.add_subparsers(dest="cmd", required=True)
    sub.add_parser("check", help="validate the YAML spec")
    g = sub.add_parser("generate", help="generate DDL, dictionary and allowlist")
    g.add_argument("--check", action="store_true", help="fail if generated files are stale")
    g.add_argument("--strict", action="store_true", help="fail on grant/coverage warnings (use in CI and before release)")
    args = ap.parse_args(argv)
    if args.cmd == "check":
        data, tables = load_spec()
        errors = validate(data, tables)
        for e in errors:
            sys.stderr.write(f"SPEC ERROR: {e}\n")
        if not errors:
            print(f"OK: {len(tables)} tables, {sum(len(t.columns) for t in tables)} columns")
        return 1 if errors else 0
    return generate(check_only=args.check, strict=args.strict)


if __name__ == "__main__":
    raise SystemExit(main())
