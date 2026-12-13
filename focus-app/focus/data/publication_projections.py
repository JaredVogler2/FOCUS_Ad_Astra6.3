"""Bounded readback and insert-only restoration of the six accepted display tables.

A purge timestamp is immutable history. Only detail rows may be rebuilt. Never
replace an existing row, sign a different manifest or move the plan head here.
"""

from __future__ import annotations

from base64 import b64decode
from dataclasses import dataclass
from datetime import UTC, datetime
from hashlib import sha256
from itertools import batched
from operator import itemgetter

from focus.codec import canonical_bytes, strict_loads
from focus.data.fixture_store import FixtureStore
from focus.data.plan_store import _PROJECTION_KEYS, Plans, Projection, _plain, _rows
from focus.data.sql import SqlError, bulk_insert
from focus.ids import require_id

_DETAIL = ("PlanAssignment", "PlanCrewMember", "PlanDuty", "PlanJobDisposition")
_MISMATCH = "READ_MODEL_MISMATCH"
_DOMAIN = "FOCUS_DISPLAY_V1"


def _digest(rows):
    """Stream the canonical object of sorted row arrays, omitting only SQL nulls.

    An ordered SQL cursor can supply each group without transferring the whole
    display to Python at once. Batching changes neither delimiters nor row bytes.
    """
    digest = sha256(b"{")
    counts = {}
    for name in sorted(rows):
        if counts:
            digest.update(b",")
        digest.update(canonical_bytes(name) + b":[")
        size = 0
        for group in batched(rows[name], 256):
            if size:
                digest.update(b",")
            clean = [{k: v for k, v in row.items() if v is not None} for row in group]
            digest.update(canonical_bytes(clean)[1:-1])
            size += len(group)
        counts[name] = size
        digest.update(b"]")
    digest.update(b"}")
    return counts, digest.hexdigest()


def hash_rows(rows: Projection) -> str:
    """Identical to content_sha256(_without_nulls(rows)) on prepared store rows."""
    return _digest(rows)[1]


@dataclass(frozen=True, slots=True)
class _Header:
    expected: str
    key_id: str
    manifest_sha: str
    counts: dict[str, int]
    display_key: str
    signature: bytes
    domain: str
    version: int

    def check(self, counts, actual):
        return (
            self.expected == self.manifest_sha == actual
            and self.domain == _DOMAIN
            and self.key_id == self.display_key
            and self.version == 1
            and len(self.signature) == 32
            and counts.keys() == _PROJECTION_KEYS.keys()
            and canonical_bytes(counts) == canonical_bytes(self.counts)
        )


def _fixture_header(state, scope, plan_id):
    plan = state.get("plans", {}).get(plan_id)
    if not plan or (plan.get("scope"), plan.get("id")) != (scope, plan_id):
        raise SqlError("PLAN_NOT_ACCEPTED")
    model = state.get("models", {}).get(plan_id)
    if model is None:
        return None
    try:
        manifest = model["manifest"]
        return _Header(
            plan["projection_manifest_sha"],
            plan["key_id"],
            manifest["sha"],
            manifest["counts"],
            manifest["key_id"],
            b64decode(manifest["signature"], validate=True),
            _DOMAIN,
            1,
        )
    except (KeyError, TypeError, ValueError):
        raise SqlError(_MISMATCH) from None


def _sql_header(cur, store, scope, plan_id, *, writer=False):
    plan = store.resolve("focus.PublishedPlan")
    cur.execute(
        f"SELECT ScopeKey, ProjectionManifestSha, KeyId FROM {plan} WHERE ScopeKey=%s AND PlanId=%s",
        (scope, plan_id),
    )
    accepted = cur.fetchone()
    if accepted is None or accepted[0] != scope:
        raise SqlError("PLAN_NOT_ACCEPTED")
    table = store.resolve("focus.PlanProjectionManifest")
    hint = "WITH (UPDLOCK,HOLDLOCK)" if writer else "WITH (HOLDLOCK)"
    cur.execute(
        f"SELECT ManifestSha, RowCountsJson, KeyId, Signature, SignatureDomain, ProjectionVersion "
        f"FROM {table} {hint} WHERE PlanId=%s",
        (plan_id,),
    )
    manifest = cur.fetchone()
    if manifest is None:
        return None
    try:
        return _Header(*accepted[1:], manifest[0], strict_loads(manifest[1]), *manifest[2:])
    except (TypeError, ValueError):
        raise SqlError(_MISMATCH) from None


def _sql_group(cur, store, plan_id, name):
    """Every string sort key is a fixed-prefix lower-case hex transport ID."""
    target = "focus." + name
    columns = store.catalog.bulk_columns(target)
    fields = ",".join(c.quoted for c in columns)
    keys = ",".join(f"[{k}]" for k in _PROJECTION_KEYS[name])
    cur.execute(
        f"SELECT {fields} FROM {store.resolve(target)} WHERE PlanId=%s ORDER BY {keys}", (plan_id,)
    )
    for row in cur:
        yield {
            c.name: v.replace(tzinfo=UTC) if isinstance(v, datetime) else v
            for c, v in zip(columns, row, strict=True)
        }


def _sql_digest(cur, store, plan_id):
    return _digest({name: _sql_group(cur, store, plan_id, name) for name in _PROJECTION_KEYS})


def check_rows(plans: Plans, scope: str, plan_id: str) -> tuple[str, str, bool]:
    """Compare stored rows, counts and manifest binding without fetching staged bytes.

    The app role has no HMAC secret. This check does not authenticate the signer.
    """
    require_id(plan_id, "PLN")
    store = plans.store
    if isinstance(store, FixtureStore):
        state = store.get("publication:" + scope)
        header = _fixture_header(state, scope, plan_id)
        if header is None:
            raise SqlError("PROJECTION_MANIFEST_MISSING_OR_MISMATCHED")
        counts, actual = _digest(state["models"][plan_id]["rows"])
    else:
        with store.transaction() as cur:
            header = _sql_header(cur, store, scope, plan_id)
            if header is None:
                raise SqlError("PROJECTION_MANIFEST_MISSING_OR_MISMATCHED")
            counts, actual = _sql_digest(cur, store, plan_id)
    return header.expected, actual, header.check(counts, actual)


def _authorized_rows(header, plan_id, model, key_id, signature):
    rows = _rows(plan_id, model)
    if (
        key_id != header.display_key
        or signature != header.signature
        or not header.check(*_digest(rows))
    ):
        raise SqlError(_MISMATCH)
    return rows


def _missing(name, expected, existing):
    """Compare ordered rows, reject any altered or extra row, return missing details."""
    key = itemgetter(*_PROJECTION_KEYS[name])
    missing = []
    current = next(existing, None)
    for row in expected:
        if current is None or key(row) < key(current):
            if name not in _DETAIL:
                raise SqlError(_MISMATCH)
            missing.append(row)
            continue
        if canonical_bytes(current) != canonical_bytes(row):
            raise SqlError(_MISMATCH)
        current = next(existing, None)
    if current is not None:
        raise SqlError(_MISMATCH)
    return missing


def restore_purged(
    plans: Plans, scope: str, plan_id: str, model: Projection, key_id: str, signature: bytes
) -> bool:
    """Reconcile a signer's authenticated display with its original signed manifest.

    Returns False only when no manifest was committed yet. The caller then uses
    the ordinary atomic write. The two non-purgeable tables must match in full.
    """
    require_id(plan_id, "PLN")
    store = plans.store
    if isinstance(store, FixtureStore):
        with store.transaction("publication:" + scope) as state:
            header = _fixture_header(state, scope, plan_id)
            if header is None:
                return False
            rows = _authorized_rows(header, plan_id, model, key_id, signature)
            saved = state["models"][plan_id]["rows"]
            for name, group in rows.items():
                missing = _missing(name, group, iter(saved.get(name, ())))
                if missing:
                    saved.setdefault(name, []).extend(_plain(missing))
                    saved[name].sort(key=itemgetter(*_PROJECTION_KEYS[name]))
            if not header.check(*_digest(saved)):
                raise SqlError(_MISMATCH)
    else:
        with store.transaction() as cur:
            header = _sql_header(cur, store, scope, plan_id, writer=True)
            if header is None:
                return False
            rows = _authorized_rows(header, plan_id, model, key_id, signature)
            for name, group in rows.items():
                missing = _missing(name, group, _sql_group(cur, store, plan_id, name))
                if missing:
                    bulk_insert(
                        cur,
                        store.catalog,
                        "focus." + name,
                        missing,
                        columns=missing[0].keys(),
                        common_id=plan_id,
                        compressed=len(missing) >= 500,
                    )
            if not header.check(*_sql_digest(cur, store, plan_id)):
                raise SqlError(_MISMATCH)
    return True


def current_ids(plans: Plans, scope: str) -> tuple[str, ...]:
    """Enumerate *all* head IDs, even when the display linkage itself is broken."""
    store = plans.store
    if isinstance(store, FixtureStore):
        heads = store.get("publication:" + scope).get("heads", {})
        return tuple(require_id(heads[p]["plan_id"], "PLN") for p in sorted(heads))
    with store.transaction() as cur:
        cur.execute(
            f"SELECT ScopeKey,PlanId FROM {store.resolve('focus.PlanHead')} "
            "WHERE ScopeKey=%s ORDER BY Purpose",
            (scope,),
        )
        return tuple(require_id(plan_id, "PLN") for key, plan_id in cur if key == scope)
