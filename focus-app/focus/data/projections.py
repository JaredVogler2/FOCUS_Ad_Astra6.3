"""S05–S07 projection composition, write ordering and independent stored-row digests.

The signed-off schema determines table membership, key order and all SQL types.
A table with no complete set of column owners stays visibly deferred. A declared
owner losing a row or required value is an error, never a reason to hide a row.
"""

from __future__ import annotations

from collections.abc import Callable, Mapping, Sequence
from contextlib import closing, contextmanager, nullcontext
from contextvars import ContextVar
from dataclasses import dataclass, field
from datetime import UTC, date, datetime
from decimal import Decimal
from functools import cache, partial
from hashlib import sha256
from itertools import islice, zip_longest
from operator import itemgetter
from pathlib import Path
from uuid import UUID

from focus import frame_kernel
from focus.codec import _plain, canonical_bytes, content_sha256, encode_plain, require_hashes
from focus.data import snapshot_progress
from focus.data.fixture_pages import SnapshotPages
from focus.data.sql import (
    Column,
    SqlCatalog,
    SqlError,
    _converter,
    _JobBindings,
    _ScalarRows,
    bulk_insert,
)
from focus.data.work_projection import (
    S05_INSERT_ORDER,
    census_aircraft,
    census_jobs,
    register_work_projections,
)
from focus.ids import require_id

_ROOT = Path(__file__).resolve().parents[2]
_MISMATCH = "PROJECTION_READBACK_MISMATCH"


@dataclass(frozen=True, slots=True)
class _StreamTrial:
    scalars: bool
    jobs: bool
    readback: bool


_OFF = _StreamTrial(False, False, False)
_stream_trial = ContextVar("stream_projection_trial", default=_OFF)
_STREAM_TABLES = frozenset(
    {
        "focus.SnapshotEdge",
        "focus.SnapshotPhase",
        "focus.SnapshotReworkLink",
        "focus.SnapshotJobRequirement",
        "focus.SnapshotRoleDemand",
    }
)


@contextmanager
def stream_projection_trial(*, scalars=True, jobs=False, readback=False):
    """Opt in to checking dense SQL rows during the caller's atomic write."""
    if any(type(flag) is not bool for flag in (scalars, jobs, readback)):
        raise ValueError("INVALID_PROJECTION_TRIAL")
    token = _stream_trial.set(_StreamTrial(scalars, jobs, readback))
    try:
        yield
    finally:
        _stream_trial.reset(token)


@dataclass(frozen=True, slots=True)
class TableDigest:
    table: str
    rows: int
    sha256: str

    def __post_init__(self):
        require_hashes(self.sha256)
        if type(self.rows) is not int or self.rows < 0:
            raise SqlError(_MISMATCH)


@dataclass(frozen=True, slots=True)
class ProjectionManifest:
    tables: tuple[TableDigest, ...]
    deferred_tables: tuple[str, ...]

    @property
    def sha256(self):
        return content_sha256(self)


@dataclass(slots=True)
class ProjectionWriter:
    table: str
    key_columns: tuple[str, ...]
    column_providers: list[Callable] = field(default_factory=list)


@cache
def _catalog():
    return SqlCatalog(_ROOT)


@cache
def _keys():
    import yaml

    # Validate schema bytes against the generated allowlist before parsing keys.
    catalog = _catalog()
    keys = {}
    for path in sorted((_ROOT / "schema/tables").glob("0[567]_*.yaml")):
        for table in yaml.load(path.read_bytes(), Loader=getattr(yaml, "CSafeLoader", yaml.SafeLoader))[
            "tables"
        ]:
            if table["kind"] == "snapshot" and table["pk"][0] == "SnapshotId":
                name = table["name"]
                catalog.bulk_columns(name, table["pk"])
                keys[name] = tuple(table["pk"])
    if set(keys) != {
        t for t in catalog.app_tables if t.startswith("focus.Snapshot") and t != "focus.Snapshot"
    }:
        raise SqlError("SCHEMA_DRIFT")
    # S05 has an explicit ownership order. S06 requires its bundle before its
    # referencing job requirements. S07 is independent of both.
    order = list(S05_INSERT_ORDER) + [name for name in keys if name not in S05_INSERT_ORDER]
    bundle = "focus.SnapshotRequirementBundle"
    order.remove(bundle)
    order.insert(order.index("focus.SnapshotJobRequirement"), bundle)
    return {name: keys[name] for name in order}


_active_writers = ContextVar("projection_writers", default=None)


def _writers():
    current = _active_writers.get()
    return current if current is not None else _base_writers()


@contextmanager
def _scoped_writers():
    # Install the providers for this snapshot only. Concurrent legacy or
    # scenario payloads must see their own set of complete tables.
    registry = {
        name: ProjectionWriter(w.table, w.key_columns, list(w.column_providers))
        for name, w in _writers().items()
    }
    token = _active_writers.set(registry)
    try:
        yield registry
    finally:
        _active_writers.reset(token)


@contextmanager
def workforce_writers():
    from focus.data.workforce_projection import register_workforce_projections

    with _scoped_writers() as registry:
        register_workforce_projections()
        yield registry


@cache
def _base_writers():
    keys = _keys()
    return {
        table: ProjectionWriter(table, keys[table], [provider])
        for table, provider in (
            ("focus.SnapshotAircraft", census_aircraft),
            ("focus.SnapshotJob", census_jobs),
        )
    }


def register_projection(table, key_columns):
    keys = _keys().get(table)
    if not keys or tuple(key_columns) != keys:
        raise SqlError("INVALID_PROJECTION_KEY")
    if table in _writers():
        raise SqlError("DUPLICATE_PROJECTION")
    writer = ProjectionWriter(table, keys)
    _writers()[table] = writer
    return writer


def register_columns(table, provider):
    writer = _writers().get(table)
    if writer is None or not callable(provider):
        raise SqlError("INVALID_PROJECTION_PROVIDER")
    if provider in writer.column_providers:
        raise SqlError("DUPLICATE_PROJECTION_PROVIDER")
    writer.column_providers.append(provider)


def provider_registered(table, snapshot=None):
    writer = _writers().get(table)
    if not writer or not writer.column_providers:
        return False
    return snapshot is None or _ready(writer, getattr(snapshot, "sections", {}))


def _ready(writer, sections):
    return all(name in sections for p in writer.column_providers for name in getattr(p, "requires", ()))


@dataclass(frozen=True, slots=True)
class _CompleteProvider:
    records: Callable
    columns: tuple[str, ...]
    requires: tuple[str, ...]

    def items(self, snapshot, *, ordered=False):
        seen = set()
        previous = None
        sid = snapshot.id
        records = self.records(snapshot, ordered=True) if ordered else self.records(snapshot)
        for suffix, values in records:
            key = (sid, *suffix)
            if ordered:
                # The V3 providers traverse references in SQL key order.
                if previous is not None and key <= previous:
                    raise SqlError("DUPLICATE_PROJECTION_KEY")
                previous = key
            else:
                # SnapshotId is constant, single-column IDs need no tuple.
                identity = key[1] if len(key) == 2 else key
                if identity in seen:
                    raise SqlError("DUPLICATE_PROJECTION_KEY")
                seen.add(identity)
            yield key, values

    def __call__(self, snapshot):
        return dict(self.items(snapshot))


def register_complete_projection(table, records, requires):
    """Bind a single full-row provider, safe to reinstall in a copied registry."""
    # Declaring ownership even for an empty result distinguishes it from deferral.
    keys = _keys()[table]
    columns = tuple(c.name for c in _fields(table) if c.name not in keys)
    provider = _CompleteProvider(records, columns, tuple(requires))
    writer = _writers().get(table)
    if writer is None:
        writer = register_projection(table, _keys()[table])
    if writer.column_providers == [provider]:
        return
    if writer.column_providers:
        raise SqlError("DUPLICATE_PROJECTION_PROVIDER")
    register_columns(table, provider)


_projection_cache = ContextVar("projection_cache", default=None)


def shared(snapshot, build):
    """Share derived inputs across tables only within this projection of this snapshot."""
    state = _projection_cache.get()
    if state is None or state[0] is not snapshot:
        return build(snapshot)
    cached = state[1]
    if build not in cached:
        cached[build] = build(snapshot)
    return cached[build]


@cache
def _fields(table):
    if table not in _keys():
        raise SqlError("OBJECT_NOT_ALLOWLISTED")
    return _catalog().bulk_columns(table)


@dataclass(frozen=True, slots=True)
class _DenseRows(Sequence):
    """Replay a sealed table without retaining its SQL row dictionaries.

    SQL reads in provider order. The manifest and fixture pages request
    primary-key order directly from the source. Both replay the same checks.
    Only the admitted objects, key indexes and active rows need be live.
    """

    sid: str
    size: int
    read: Callable = field(repr=False)
    scalar_table: str | None = None

    def __len__(self):
        return self.size

    def __iter__(self):
        return self.iter_rows(ordered=False)

    def iter_rows(self, *, ordered, sql_scope=None):
        count = 0
        stream = (
            self.read(ordered=ordered)
            if sql_scope is None
            else self.read(ordered=ordered, sql_scope=sql_scope)
        )
        for count, row in enumerate(stream, 1):
            yield row
        if count != self.size:
            raise SqlError("PROJECTION_KEY_MISMATCH")

    def __getitem__(self, key):
        if isinstance(key, slice):
            start, stop, step = key.indices(self.size)
            if step < 0:
                indices = range(start, stop, step)
                if not indices:
                    return []
                return list(islice(self, indices[-1], start + 1, -step))[::-1]
            return list(islice(self, start, stop, step))
        index = range(self.size)[key]
        return next(islice(self, index, None))


def _dense_count(table, sections):
    # These tables have a single source collection each, ASCII identifier
    # keys (plus a numeric slot ordinal) and an ordered provider. Never opt
    # a new table into streaming without checking its SQL key conversions.
    match table:
        case "focus.SnapshotEdge":
            return len(sections["graph"].edges)
        case "focus.SnapshotPhase":
            return len(sections["phases"])
        case "focus.SnapshotReworkLink":
            return len(sections["graph"].rework_links)
        case "focus.SnapshotJobRequirement":
            return len(sections["qualifications"].requirements)
        case "focus.SnapshotRoleDemand":
            return sum(len(phase.role_demands) for phase in sections["phases"])
    return None


def _complete_rows(snapshot, keys, provider, provided, *, ordered=False, sql_scope=None):
    sid = snapshot.id
    if sql_scope is not None and sid != sql_scope:
        raise SqlError(_MISMATCH)
    read = itemgetter(*provider.columns) if sql_scope is not None else None
    for key, record in provider.items(snapshot, ordered=ordered):
        if len(key) != len(keys) or key[0] != sid:
            raise SqlError("INVALID_PROJECTION_KEY")
        if read is not None:
            # In a full-width dict, reading every distinct expected field also
            # checks the column set, including nullable fields. Other mappings
            # may supply defaults, so keep their explicit key comparison.
            if len(record) != len(provided) or (type(record) is not dict and record.keys() != provided):
                raise SqlError("PROJECTION_COLUMN_MISMATCH")
            try:
                values = read(record)
            except KeyError:
                raise SqlError("PROJECTION_COLUMN_MISMATCH") from None
            yield key + values
            continue
        if record.keys() != provided:
            raise SqlError("PROJECTION_COLUMN_MISMATCH")
        row = dict(zip(keys, key, strict=True))
        row.update({name: record[name] for name in provider.columns})
        yield row


def _job_rows(snapshot, keys, providers, order, *, ordered):
    census = snapshot.census
    if len(census.by_id) != len(census.jobs):
        raise SqlError("PROJECTION_KEY_MISMATCH")
    ids = []
    for key, job in census.jobs.items():
        by_id = census.by_id.get(job.job_id)
        if job.key != key or (by_id is not job and by_id != job):
            raise SqlError("PROJECTION_KEY_MISMATCH")
        ids.append(job.job_id)
    if ordered:
        ids.sort()
    # Each provider validates its own source coverage before its first row.
    # Supplying the exact same ID sequence permits a lockstep checked join.
    sid = snapshot.id
    streams = [provider.iter_rows(snapshot, ids) for provider in providers]
    expected = [set(provider.columns) for provider in providers]
    for ident, *parts in zip_longest(ids, *streams):
        if ident is None or None in parts:
            raise SqlError("PROJECTION_KEY_MISMATCH")
        key = (sid, ident)
        row = dict(zip(keys, key, strict=True))
        for (actual, record), provided in zip(parts, expected, strict=True):
            if actual != key:
                raise SqlError("PROJECTION_KEY_MISMATCH")
            if record.keys() != provided:
                raise SqlError("PROJECTION_COLUMN_MISMATCH")
            row.update(record)
        yield {name: row.get(name) for name in order}


def _compose(writer, snapshot, *, dense=False):
    columns = _fields(writer.table)
    names = {c.name for c in columns}
    required = {c.name for c in columns if not c.nullable}
    owned = set(writer.key_columns)
    providers = writer.column_providers
    if not providers:
        return None
    sections = getattr(snapshot, "sections", {})
    if not _ready(writer, sections):
        # No section means the owning step has not run. An existing section
        # with zero rows is a completed projection with an empty-table digest.
        return None
    declarations = [getattr(p, "columns", None) for p in providers]
    if all(d is not None for d in declarations) and not required <= owned.union(*declarations):
        return None
    sid = snapshot.id
    if len(providers) == 1 and isinstance(provider := providers[0], _CompleteProvider):
        provided = set(provider.columns)
        if provided != names - owned:
            raise SqlError("PROJECTION_COLUMN_CONFLICT")
        read = partial(_complete_rows, snapshot, writer.key_columns, provider, provided)
        if dense and (count := _dense_count(writer.table, sections)) is not None:
            # The provider must own all non-key columns in exact SQL order.
            # Keep schema drift or non-identity conversions on the mapping path.
            scalar = (
                len(provider.columns) > 1
                and writer.key_columns + provider.columns == tuple(c.name for c in columns)
                and not _binding_columns(writer.table)
            )
            return _DenseRows(sid, count, read, writer.table if scalar else None)
        return list(read())
    if (
        dense
        and writer.table == "focus.SnapshotJob"
        and all(hasattr(p, "iter_rows") for p in providers)
    ):
        for declaration in declarations:
            provided = set(declaration)
            if provided - names or provided & owned:
                raise SqlError("PROJECTION_COLUMN_CONFLICT")
            owned.update(provided)
        order = tuple(c.name for c in columns)
        read = partial(_job_rows, snapshot, writer.key_columns, tuple(providers), order)
        return _DenseRows(sid, len(snapshot.census.jobs), read)
    rows = None
    for provider, declaration in zip(providers, declarations, strict=True):
        values = provider(snapshot)
        if declaration is None:
            declaration = next(iter(values.values()), {}).keys()
        provided = set(declaration)
        if provided - names or provided & owned:
            raise SqlError("PROJECTION_COLUMN_CONFLICT")
        owned.update(provided)
        if rows is None:
            rows = {}
            for key in values:
                if not isinstance(key, tuple) or len(key) != len(writer.key_columns) or key[0] != sid:
                    raise SqlError("INVALID_PROJECTION_KEY")
                rows[key] = dict(zip(writer.key_columns, key, strict=True))
        if rows.keys() != values.keys():
            raise SqlError("PROJECTION_KEY_MISMATCH")
        for key, record in values.items():
            if record.keys() != provided:
                raise SqlError("PROJECTION_COLUMN_MISMATCH")
            rows[key].update(record)
        # Release each provider's temporary mappings before building the next.
        del values
    if not required <= owned:
        return None
    # Preserve schema order and explicitly fill unowned optional columns.
    # Replace each row in place so wide job rows never have two full copies.
    order = tuple(c.name for c in columns)
    for key, row in rows.items():
        rows[key] = {name: row.get(name) for name in order}
    return list(rows.values())


def projection_rows(snapshot, *, work_only=False):
    from focus.data.dense_snapshot import SHARED_START

    if snapshot.namespace == "SCENARIO":
        return {}
    result = {}
    sections = getattr(snapshot, "sections", {})
    dense = getattr(getattr(snapshot, "payload", None), "raw", b"").startswith(SHARED_START)
    with _scoped_writers():
        complete_work = register_work_projections(sections)
        if not work_only and "workforce" in sections:
            from focus.data.workforce_projection import register_workforce_projections

            register_workforce_projections()
        if not work_only and "qualifications" in sections:
            from focus.data.eligibility_projection import register_eligibility_projections

            if "workforce" not in sections:
                raise SqlError("PROJECTION_KEY_MISMATCH")
            register_eligibility_projections(
                shift_section="calendars" if "cs_facts" in sections else "shifts"
            )
        if not work_only and "economics" in sections:
            from focus.economics.projection import register_economics_projections

            register_economics_projections()
        token = _projection_cache.set((snapshot, {}))
        try:
            for table in S05_INSERT_ORDER if work_only else _keys():
                # Historical cuts before inspection admission lack the FK parent.
                if table == "focus.SnapshotReworkLink" and "focus.SnapshotJob" not in result:
                    continue
                writer = _writers().get(table)
                if (
                    writer is not None
                    and (records := _compose(writer, snapshot, dense=dense)) is not None
                ):
                    result[table] = records
            if complete_work and not set(S05_INSERT_ORDER) <= result.keys():
                raise SqlError("PROJECTION_COLUMN_MISMATCH")
        finally:
            _projection_cache.reset(token)
    return result


def _normalize(column):
    """Convert typed input and fixture JSON to one lossless SQL value."""
    validate = _converter(column)
    kind = column.sql_type.partition("(")[0]
    if kind in {"char", "varchar", "nchar", "nvarchar", "bit", "tinyint", "smallint", "int", "bigint"}:
        # These SQL validators check type, length or range and return the
        # original scalar. No temporal, decimal or identifier conversion.
        nullable = column.nullable

        def scalar(value, from_sql=False):
            if value is None:
                if not nullable:
                    raise SqlError("REQUIRED_VALUE_MISSING")
                return None
            return validate(value)

        return scalar
    scale = int(column.sql_type.split(",")[1][:-1]) if kind == "decimal" else None
    wall = kind == "datetime2" and column.name.endswith("Local")

    def convert(value, from_sql=False):
        if value is None:
            if not column.nullable:
                raise SqlError("REQUIRED_VALUE_MISSING")
            return None
        if kind == "date" and type(value) is str:
            value = date.fromisoformat(value)
        if kind == "datetime2":
            if type(value) is str:
                value = datetime.fromisoformat(value)
            if wall:
                if type(value) is not datetime or value.tzinfo is not None:
                    raise SqlError("INVALID_WALL_TIME")
                # The bulk datetime2 codec strips the UTC offset. Use the same
                # precision check without moving or interpreting this local clock.
                return validate(value.replace(tzinfo=UTC))
            if from_sql and isinstance(value, datetime) and value.tzinfo is None:
                value = value.replace(tzinfo=UTC)
        if kind == "uniqueidentifier" and type(value) is str:
            value = UUID(value)
        wire = validate(value)
        if kind == "decimal":
            return format(Decimal(wire), f".{scale}f")
        return value

    return convert


@cache
def _layout(table):
    fields = _fields(table)
    return tuple(c.name for c in fields), tuple(_normalize(c) for c in fields)


@cache
def _column_names(table):
    return frozenset(_layout(table)[0])


def _typed(table, row, snapshot_id=None):
    columns = _manifest_layout(table)[0]
    if not row.keys() <= _column_names(table):
        raise SqlError("COLUMN_NOT_ALLOWLISTED")
    if snapshot_id is not None and row.get("SnapshotId") != snapshot_id:
        raise SqlError(_MISMATCH)
    return {name: cast(row.get(name)) for name, cast in columns}


@cache
def _binding_columns(table):
    # Text, integers and booleans have identical manifest and bulk input
    # types. bulk_insert checks all field lengths, ranges and nullability.
    # The other values require the same coercions as the manifest first.
    extra = set(_wire_columns(table))
    return tuple(
        (c.name, _normalize(c), c.name.endswith("Local") and c.sql_type.startswith("datetime2("))
        for c in _fields(table)
        if c.name in extra or c.sql_type.startswith("decimal(")
    )


def _bound_rows(table, records, snapshot_id):
    """Prepare bulk input after the pre-insert check of the entire manifest."""
    names, _ = _layout(table)
    allowed = _column_names(table)
    extra = _binding_columns(table)
    for row in records:
        if row.get("SnapshotId") != snapshot_id:
            raise SqlError(_MISMATCH)
        if not extra and type(row) is dict and tuple(row) == names:
            # Complete DDL-ordered rows require no copy or field conversion.
            yield row
            continue
        if not row.keys() <= allowed:
            raise SqlError("COLUMN_NOT_ALLOWLISTED")
        bound = {name: row.get(name) for name in names}
        for name, convert, wall in extra:
            value = convert(bound[name])
            if wall and value is not None:
                value = datetime.fromisoformat(value).replace(tzinfo=UTC)
            bound[name] = value
        yield bound


@cache
def _wire_columns(table):
    # _normalize has already validated all scalars and formatted decimals.
    # Convert only the remaining non-JSON SQL values. Unknown types must
    # still pass the canonical codec instead of silently extending the format.
    plain = {
        "char",
        "varchar",
        "nchar",
        "nvarchar",
        "decimal",
        "bit",
        "bigint",
        "int",
        "smallint",
        "tinyint",
    }
    return tuple(c.name for c in _fields(table) if c.sql_type.partition("(")[0] not in plain)


def _plain_row(typed, columns):
    """Take ownership of a fresh _typed result, never the caller's source row."""
    for name in columns:
        value = typed[name]
        typed[name] = str(value) if isinstance(value, UUID) else _plain(value)
    return typed


def projection_fixture_rows(rows):
    """Project directly to the JSON values of the SQL wire, with fresh detached rows."""
    if rows.keys() - _keys().keys():
        raise SqlError("OBJECT_NOT_ALLOWLISTED")
    stored = {}
    for table, records in rows.items():
        columns = _wire_columns(table)
        stored[table] = [_plain_row(_typed(table, row), columns) for row in records]
    return stored


def _wire(row):
    # A JSON Lines frame per SQL row in DDL column order. The array carries
    # the column order even though canonical JSON sorts object keys.
    return canonical_bytes([str(x) if isinstance(x, UUID) else x for x in row]) + b"\n"


def _key(table, row):
    # Text ordered by raw SQL bytes, including trailing spaces. Numeric and
    # temporal keys are compared as typed values on both sides.
    result = []
    for c in _key_fields(table):
        value = row[c.name]
        if c.sql_type.startswith("n"):
            value = value.encode("utf-16-le")
        elif c.sql_type.startswith(("varchar", "char")):
            value = value.encode("ascii")
        result.append(value)
    return tuple(result)


@cache
def _key_fields(table):
    return _catalog().bulk_columns(table, _keys()[table])


def _manifest_key(columns, indexes):
    """Compile a key reader for a source mapping or a DDL-ordered value list."""
    wide = tuple(c.sql_type.startswith(("nvarchar", "nchar")) for c in columns)
    if not any(wide):
        # The SQL converters require ASCII for char and varchar. On valid rows
        # Python string order is identical to binary ASCII order, spaces included.
        return itemgetter(*indexes)

    parts = tuple(zip(indexes, wide, strict=True))

    def binary_key(row):
        return tuple(row[k].encode("utf-16-le") if utf16 else row[k] for k, utf16 in parts)

    return binary_key


@cache
def _manifest_layout(table):
    names, conversions = _layout(table)
    # SnapshotId is checked on every row. Avoid sorting by that constant prefix.
    keys = _key_fields(table)
    if len(keys) > 1:
        keys = keys[1:]
    source = _manifest_key(keys, tuple(c.name for c in keys))
    typed = _manifest_key(keys, tuple(names.index(c.name) for c in keys))
    wire = tuple(names.index(name) for name in _wire_columns(table))
    return tuple(zip(names, conversions, strict=True)), source, typed, wire


def _ordered_records(table, records):
    if isinstance(records, _DenseRows):
        return records.iter_rows(ordered=True)
    return sorted(records, key=_manifest_layout(table)[1])


def _scalar_digest(table, records, snapshot_id, digest):
    """Reuse a single validated row for SQL values whose conversion is the identity.

    No values cross table, manifest or readback boundaries. Only exact, immutable
    strings, integers, booleans and allowed nulls can pass these column validators.
    Equal values of different types must still be checked (notably False and 0).
    """
    names, casts = _layout(table)
    allowed = _column_names(table)
    width = len(names)
    read = itemgetter(*names)
    typed_key = _manifest_layout(table)[2]
    encode = frame_kernel.writer()
    prior = previous_key = None
    for row in records:
        if type(row) is dict and len(row) == width:
            # Looking up every distinct field in a full-width dict also checks
            # the allowlist. Replacing even a nullable field is illegal here.
            try:
                values = read(row)
            except KeyError:
                raise SqlError("COLUMN_NOT_ALLOWLISTED") from None
        else:
            if not row.keys() <= allowed:
                raise SqlError("COLUMN_NOT_ALLOWLISTED")
            values = tuple(map(row.get, names))
        if values[0] != snapshot_id:
            raise SqlError(_MISMATCH)
        if prior is None:
            for convert, value in zip(casts, values, strict=True):
                convert(value)
        else:
            for convert, value, old in zip(casts, values, prior, strict=True):
                if value is not old and (type(value) is not type(old) or value != old):
                    convert(value)
        prior = values
        key = typed_key(values)
        if previous_key is not None and key <= previous_key:
            raise SqlError("DUPLICATE_PROJECTION_KEY")
        previous_key = key
        digest.update(encode(values))
        digest.update(b"\n")


def projection_manifest(rows):
    if rows.keys() - _keys().keys():
        raise SqlError("OBJECT_NOT_ALLOWLISTED")
    paged = isinstance(rows, SnapshotPages)
    snapshot_id = rows.sid if paged else None
    digests = []
    for table in sorted(rows):
        records = rows[table]
        digest = sha256()
        if records and snapshot_id is None:
            sid = records.sid if isinstance(records, _DenseRows) else records[0]["SnapshotId"]
            snapshot_id = require_id(sid, "SNP")
        columns, _, typed_key, wire = _manifest_layout(table)
        allowed = _column_names(table)
        previous = None
        # Page order is itself part of the stored proof. Check it instead of
        # sorting and retaining the entire decoded table to calculate its hash.
        ordered = records if paged else _ordered_records(table, records)
        # _binding_columns includes decimals even when the JSON wire has
        # no date, instant or identifier fields. Keep all conversions there.
        if not _binding_columns(table) and len(columns) > 1 and columns[0][0] == "SnapshotId":
            _scalar_digest(table, ordered, snapshot_id, digest)
            digests.append(TableDigest(table, len(records), digest.hexdigest()))
            continue
        for row in ordered:
            if not row.keys() <= allowed:
                raise SqlError("COLUMN_NOT_ALLOWLISTED")
            if row.get("SnapshotId") != snapshot_id:
                raise SqlError(_MISMATCH)
            values = [convert(row.get(name)) for name, convert in columns]
            # Distinct ISO strings may represent the same instant. Check the
            # SQL-typed keys before formatting the final JSON Lines values.
            key = typed_key(values)
            if previous is not None and key <= previous:
                raise SqlError("DUPLICATE_PROJECTION_KEY")
            previous = key
            for i in wire:
                value = values[i]
                values[i] = str(value) if isinstance(value, UUID) else _plain(value)
            digest.update(encode_plain(values))
            digest.update(b"\n")
        digests.append(TableDigest(table, len(records), digest.hexdigest()))
    return ProjectionManifest(tuple(digests), tuple(sorted(_keys().keys() - rows.keys())))


def _insert_rows(table, records, snapshot_id, catalog=None):
    """Bind scalar rows directly only with the same full ordered catalog."""
    if (
        type(records) is _DenseRows
        and records.scalar_table == table
        and (catalog or _catalog()).bulk_columns(table) == _fields(table)
    ):
        return _ScalarRows(
            table, _fields(table), records.iter_rows(ordered=False, sql_scope=snapshot_id)
        )
    return _bound_rows(table, records, snapshot_id)


@dataclass(frozen=True, slots=True)
class _StreamLayout:
    fields: tuple[Column, ...]
    names: tuple[str, ...]
    casts: tuple[Callable, ...]
    key: Callable
    wire: tuple[int, ...]
    walls: tuple[str, ...]


@cache
def _stream_layout(revision, table):
    """Cache schema only. Each checked stream owns its cut, manifest and digest."""
    if revision != _catalog().spec_sha256:
        raise SqlError("SCHEMA_DRIFT")
    names, casts = _layout(table)
    _, _, key, wire = _manifest_layout(table)
    walls = tuple(name for name, _, wall in _binding_columns(table) if wall)
    return _StreamLayout(_fields(table), names, casts, key, wire, walls)


@dataclass(slots=True)
class _CheckedStream:
    """One independent check over the exact immutable tuples supplied to SQL."""

    source: _DenseRows
    expected: TableDigest
    layout: _StreamLayout = field(init=False)
    verified: bool = field(default=False, init=False)

    def __post_init__(self):
        # A stream's manifest selects its layout. Historical two-argument
        # consumers must use the same checked catalog as the SQL writer.
        self.layout = _stream_layout(_catalog().spec_sha256, self.expected.table)

    def bindings(self):
        return _ScalarRows(self.expected.table, self.layout.fields, self.rows())

    def rows(self):
        sid = self.source.sid
        names, casts, key = self.layout.names, self.layout.casts, self.layout.key
        digest = sha256()
        previous = None
        count = 0
        for row in self.source.iter_rows(ordered=True, sql_scope=sid):
            if type(row) is not tuple or len(row) != len(names):
                raise SqlError("ROW_SHAPE_MISMATCH")
            if type(row[0]) is not str or row[0] != sid:
                raise SqlError("BATCH_SCOPE_MISMATCH")
            for convert, value in zip(casts, row, strict=True):
                convert(value)
            current = key(row)
            if previous is not None and current <= previous:
                raise SqlError("DUPLICATE_PROJECTION_KEY")
            previous = current
            # This is the independent Python check, even during native acquisition.
            # Include SnapshotId and the LF, regardless of the SQL transport encoding.
            digest.update(encode_plain(row))
            digest.update(b"\n")
            count += 1
            yield row
        self.finish(count, digest)

    def finish(self, count, digest):
        if count != self.expected.rows or digest.hexdigest() != self.expected.sha256:
            raise SqlError(_MISMATCH)
        # Reached only when the consumer requests EOF, including for an empty table.
        self.verified = True


class _CheckedJobs(_CheckedStream):
    """Check joined dense job mappings while preparing the driver's input."""

    __slots__ = ()

    def bindings(self):
        return _JobBindings(self.layout.fields, self.rows())

    def rows(self):
        sid = self.source.sid
        layout = self.layout
        digest = sha256()
        previous = None
        count = 0
        for row in self.source.iter_rows(ordered=True):
            # _job_rows emits all columns, including explicit nullable values.
            if type(row) is not dict or tuple(row) != layout.names:
                raise SqlError("ROW_SHAPE_MISMATCH")
            if type(row["SnapshotId"]) is not str or row["SnapshotId"] != sid:
                raise SqlError("BATCH_SCOPE_MISMATCH")
            values = [cast(v) for cast, v in zip(layout.casts, row.values(), strict=True)]
            current = layout.key(values)
            if previous is not None and current <= previous:
                raise SqlError("DUPLICATE_PROJECTION_KEY")
            previous = current
            # SQL binds typed instants and dates. The hash uses canonical JSON.
            bound = dict(zip(layout.names, values, strict=True))
            for name in layout.walls:
                if bound[name] is not None:
                    bound[name] = datetime.fromisoformat(bound[name]).replace(tzinfo=UTC)
            for i in layout.wire:
                value = values[i]
                values[i] = str(value) if isinstance(value, UUID) else _plain(value)
            digest.update(encode_plain(values))
            digest.update(b"\n")
            count += 1
            yield bound
        self.finish(count, digest)


def _stream_checks(rows, manifest, sid, catalog):
    """Prove the entire table inventory and all non-streamed digests before any batch."""
    if rows.keys() - _keys().keys():
        raise SqlError("OBJECT_NOT_ALLOWLISTED")
    if (
        type(manifest) is not ProjectionManifest
        or type(manifest.tables) is not tuple
        or any(type(entry) is not TableDigest for entry in manifest.tables)
        or tuple(entry.table for entry in manifest.tables) != tuple(sorted(rows))
        or manifest.deferred_tables != tuple(sorted(_keys().keys() - rows.keys()))
    ):
        raise SqlError(_MISMATCH)
    trial = _stream_trial.get()
    checks = {}
    upfront = {}
    expected = []
    for entry in manifest.tables:
        table = entry.table
        records = rows[table]
        dense = type(records) is _DenseRows
        scalar = (
            trial.scalars
            and dense
            and table in _STREAM_TABLES
            and records.scalar_table == table
            and not _binding_columns(table)
        )
        jobs = (
            trial.jobs
            and dense
            and table == "focus.SnapshotJob"
            and records.scalar_table is None
            and _keys()[table] == ("SnapshotId", "JobId")
        )
        if (
            (scalar or jobs)
            and catalog.spec_sha256 == _catalog().spec_sha256
            and catalog.bulk_columns(table) == _fields(table)
        ):
            if (
                type(records.sid) is not str
                or records.sid != sid
                or type(records.size) is not int
                or records.size != entry.rows
            ):
                raise SqlError(_MISMATCH)
            checks[table] = (_CheckedJobs if jobs else _CheckedStream)(records, entry)
        else:
            upfront[table] = records
            expected.append(entry)
    if projection_manifest(upfront).tables != tuple(expected):
        raise SqlError(_MISMATCH)
    return checks


def write_projections(cursor, snapshot_id, rows, manifest, catalog=None):
    """Only the repository controls commit. Never resume partway through an insert."""
    catalog = catalog or _catalog()
    require_id(snapshot_id, "SNP")
    checks = {}
    trial = _stream_trial.get()
    if (trial.scalars or trial.jobs) and type(rows) is dict:
        rows = rows.copy()
        checks = _stream_checks(rows, manifest, snapshot_id, catalog)
    elif projection_manifest(rows) != manifest:
        raise SqlError(_MISMATCH)
    snapshot_progress.phase("projections")
    for table in _keys():
        if table in rows:
            check = checks.get(table)
            values = (
                check.bindings()
                if check is not None
                else _insert_rows(table, rows[table], snapshot_id, catalog)
            )
            block = bulk_insert(
                cursor,
                catalog,
                table,
                values,
                batch_rows=10000,
                common_id=snapshot_id,
            )
            if block.rows != len(rows[table]) or (
                check is not None and (type(block.rows) is not int or not check.verified)
            ):
                raise SqlError(_MISMATCH)


def sql_projection_counts(cursor, catalog, snapshot_id) -> dict[str, int]:
    return _sql_counts(cursor, catalog, snapshot_id, tuple(_keys()))


def _sql_counts(cursor, catalog, snapshot_id, names):
    require_id(snapshot_id, "SNP")
    if not names:
        return {}
    # Count deferred tables too. A stale or injected row must not be invisible.
    queries = [
        f"(SELECT COUNT_BIG(*) FROM {catalog.resolve(name)} WHERE SnapshotId=%s)" for name in names
    ]
    cursor.execute("SELECT " + ",".join(queries), (snapshot_id,) * len(queries))
    counts = cursor.fetchone()
    if not counts or len(counts) != len(names):
        raise SqlError(_MISMATCH)
    return dict(zip(names, counts, strict=True))


def _check_durations(conn, snapshot_id, tables, catalog=None):
    from focus.data.duration_projection import EPISODES, STATISTICS, verify_duration_parity

    if (EPISODES in tables) != (STATISTICS in tables):
        raise SqlError(_MISMATCH)
    if EPISODES in tables:
        verify_duration_parity(conn, snapshot_id, catalog)


def _unpack_wide_text(convert, value, from_sql):
    if value is None:
        return convert(None, from_sql)
    if type(value) is not bytes:
        raise SqlError(_MISMATCH)
    return convert(value.decode("utf-16-le", errors="strict"), from_sql)


@cache
def _stored_layout(table):
    """Read MAX text as complete UTF-16LE bytes, never a narrowed character value.

    FreeTDS can fail while converting a split surrogate pair in a large
    nvarchar(max) result stream. Keep the original SQL validators after decoding.
    """
    fields = _fields(table)
    _, typed = _layout(table)
    expressions, readers = [], []
    for column, convert in zip(fields, typed, strict=True):
        if column.sql_type == "nvarchar(max)":
            expressions.append(f"CONVERT(varbinary(max),{column.quoted})")
            readers.append(partial(_unpack_wide_text, convert))
        else:
            expressions.append(column.quoted)
            readers.append(convert)
    return ",".join(expressions), tuple(readers)


_INDEX_IDS = {
    "focus.SnapshotEdge": ("EdgeId", "EDG"),
    "focus.SnapshotPhase": ("PhaseId", "PHS"),
    "focus.SnapshotJob": ("JobId", "JOB"),
}


@dataclass(slots=True)
class _IndexOrder:
    """Check the actual stored order independently of SQL Server's collation."""

    snapshot_id: str
    prefix: str
    previous: str | None = None
    ordered: bool = True

    def observe(self, values):
        # Each key is a fixed ASCII prefix and 64 lowercase hex digits. Python
        # string ordering on that alphabet is exactly the manifest byte ordering.
        key = require_id(values[1], self.prefix)
        if values[0] != self.snapshot_id or key == self.previous:
            raise SqlError(_MISMATCH)
        if self.previous is not None and key < self.previous:
            self.ordered = False
        self.previous = key


def _digest_sql_rows(records, table, *, stored=False, index_order=None):
    """Reconstruct canonical JSON Lines independently from all stored fields."""
    names, conversions = _layout(table)
    if stored:
        conversions = _stored_layout(table)[1]
    wire = tuple(names.index(name) for name in _wire_columns(table))
    digest = sha256()
    seen = 0
    for record in records:
        try:
            values = [convert(v, True) for convert, v in zip(conversions, record, strict=True)]
            if index_order is not None:
                index_order.observe(values)
            for i in wire:
                v = values[i]
                values[i] = str(v) if isinstance(v, UUID) else _plain(v)
            digest.update(encode_plain(values))
            digest.update(b"\n")
        except (TypeError, ValueError, SqlError):
            raise SqlError(_MISMATCH) from None
        seen += 1
    return seen, digest.hexdigest()


def _verify_projection_table(cursor, catalog, snapshot_id, item, *, indexed=True) -> bool:
    """Verify every stored field. Return True only when the index order sufficed."""
    table = item.table
    target = catalog.resolve(table)
    names, _ = _stored_layout(table)
    query = f"SELECT {names} FROM {target} WHERE SnapshotId=%s"
    keys = _key_fields(table)
    spec = _INDEX_IDS.get(table)
    if (
        indexed
        and spec is not None
        and tuple(k.name for k in keys) == ("SnapshotId", spec[0])
        and keys == _fields(table)[:2]
        and all(k.sql_type == "varchar(80)" and not k.nullable for k in keys)
    ):
        # The clustered key starts with the scoped SnapshotId. Avoid sorting
        # wide rows on a computed varbinary(max) expression when possible.
        cursor.execute(f"{query} ORDER BY {keys[1].quoted}", (snapshot_id,))
        order = _IndexOrder(snapshot_id, spec[1])
        count, digest = _digest_sql_rows(cursor, table, stored=True, index_order=order)
        if count != item.rows:
            raise SqlError(_MISMATCH)
        if order.ordered:
            if digest != item.sha256:
                raise SqlError(_MISMATCH)
            return True
        # The cursor is exhausted, including validation of rows after the first
        # inversion. Only incompatible ordering warrants a fresh binary sort.
    binary = ",".join(
        f"CONVERT(varbinary(max),{c.quoted})" if "char" in c.sql_type else c.quoted for c in keys[1:]
    )
    suffix = f" ORDER BY {binary}" if binary else ""
    cursor.execute(query + suffix, (snapshot_id,))
    if _digest_sql_rows(cursor, table, stored=True) != (item.rows, item.sha256):
        raise SqlError(_MISMATCH)
    return False


def _verify_sql(cursor, catalog, snapshot_id, manifest):
    header = catalog.resolve("focus.Snapshot")
    cursor.execute(
        f"SELECT ProjectionManifestSha, Namespace FROM {header} WHERE SnapshotId=%s", (snapshot_id,)
    )
    header_row = cursor.fetchone()
    if not header_row or header_row[0] != manifest.sha256 or header_row[1] == "SCENARIO":
        raise SqlError(_MISMATCH)
    counts = {item.table: item.rows for item in manifest.tables}
    if _stream_trial.get().readback:
        # Nonempty tables are always counted below, including binary fallback.
        absent = tuple(name for name in _keys() if not counts.get(name))
        actual = _sql_counts(cursor, catalog, snapshot_id, absent)
    else:
        actual = sql_projection_counts(cursor, catalog, snapshot_id)
    if any(count != counts.get(name, 0) for name, count in actual.items()):
        raise SqlError(_MISMATCH)
    _check_durations(cursor, snapshot_id, counts, catalog)
    for item in manifest.tables:
        if not item.rows:
            if item.sha256 != sha256().hexdigest():
                raise SqlError(_MISMATCH)
            continue
        _verify_projection_table(cursor, catalog, snapshot_id, item)


def verify_projections(conn, snapshot_id, manifest, catalog=None):
    """Re-hash stored values independently. A fixture supplies its stored table mapping."""
    require_id(snapshot_id, "SNP")
    expected = [item.table for item in manifest.tables]
    if (
        sorted(set(expected)) != expected
        or not set(expected) <= _keys().keys()
        or (manifest.deferred_tables != tuple(sorted(_keys().keys() - set(expected))))
    ):
        raise SqlError(_MISMATCH)
    if isinstance(conn, Mapping):
        if set(conn) != set(expected) or any(
            len(conn[item.table]) != item.rows for item in manifest.tables
        ):
            raise SqlError(_MISMATCH)
        _check_durations(conn, snapshot_id, expected)
        try:
            if isinstance(conn, SnapshotPages):
                if conn.sid != snapshot_id:
                    raise SqlError(_MISMATCH)
            elif any(row["SnapshotId"] != snapshot_id for table in conn.values() for row in table):
                raise SqlError(_MISMATCH)
            if projection_manifest(conn) != manifest:
                raise SqlError(_MISMATCH)
        except (ValueError, TypeError, KeyError, AttributeError, SqlError):
            raise SqlError(_MISMATCH) from None
        return
    with closing(conn.cursor()) if hasattr(conn, "cursor") else nullcontext(conn) as cursor:
        _verify_sql(cursor, catalog or _catalog(), snapshot_id, manifest)


def write_snapshot_and_projections(store, snapshot, rows, manifest):
    from focus.data.snapshot_store import Snapshots

    return Snapshots(store).insert_with_projections(snapshot, rows, manifest)
