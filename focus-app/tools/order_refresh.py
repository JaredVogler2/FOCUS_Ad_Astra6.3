"""Authenticated synthetic master-order exchange. Never a stage or scheduling authority."""

from __future__ import annotations

import hmac
import os
import sqlite3
from dataclasses import dataclass
from hashlib import sha256
from pathlib import Path
from tempfile import TemporaryDirectory

from focus.codec import canonical_bytes, content_sha256, strict_loads
from focus.data.pnet_generation import digest, identity
from focus.data.registry import planning_datasets
from tools import order_history as history
from tools.order_delta import _SPEC, _cut, _require

FEEDS = frozenset(s.name for s in planning_datasets() if s.layer != "DERIVED")
SCHEMA = content_sha256([(c, _SPEC.types[c], _SPEC.nullable[c]) for c in _SPEC.projection])
_DOMAIN = b"FOCUS_SYNTHETIC_ORDERS_V1\0"


@dataclass(frozen=True, slots=True)
class Base:
    """Keep this reference outside the local cache with the producer's signed cut."""

    history_id: str
    proof_sha: str


def _sign(key, body):
    _require(type(key) is bytes and len(key) >= 32, "FIXTURE_KEY_REQUIRED")
    return hmac.digest(key, _DOMAIN + canonical_bytes(body), "sha256").hex()


def confirm(
    key,
    *,
    scope,
    generation,
    first_pull_utc,
    captured_at_utc,
    cutoff_utc,
    revisions,
    census,
    lower_revision=None,
    prior=None,
    changes_sha=None,
):
    """Called by the fixture producer with its independent, complete census."""
    body = {
        "scope": scope,
        "generation": generation,
        "schema": SCHEMA,
        "first_pull_utc": first_pull_utc,
        "captured_at_utc": captured_at_utc,
        "cutoff_utc": cutoff_utc,
        "revisions": revisions,
        "census": census,
        "lower_revision": lower_revision,
        "prior": prior,
        "changes_sha": changes_sha,
    }
    _check(body)
    return canonical_bytes({"body": body, "tag": _sign(key, body)})


def _check(b):
    _require(
        type(b) is dict
        and b.keys()
        == {
            "scope",
            "generation",
            "schema",
            "first_pull_utc",
            "captured_at_utc",
            "cutoff_utc",
            "revisions",
            "census",
            "lower_revision",
            "prior",
            "changes_sha",
        }
        and identity(b["scope"])
        and identity(b["generation"])
        and b["schema"] == SCHEMA,
        "INVALID_ORDER_CUT",
    )
    frozen = b["revisions"]
    _require(
        type(frozen) is dict
        and frozen.keys() == FEEDS
        and all(type(v) is int and 0 <= v < 2**63 for v in frozen.values()),
        "INCOMPLETE_REVISION_VECTOR",
    )
    _require(
        _cut(b["first_pull_utc"]) <= _cut(b["captured_at_utc"])
        and _cut(b["cutoff_utc"]) <= _cut(b["captured_at_utc"]),
        "INVALID_PULL_CLOCK",
    )
    history._check(b["census"], b["scope"], b["cutoff_utc"], delta=False)
    lower = b["lower_revision"]
    if lower is None:
        _require(b["prior"] is None and b["changes_sha"] is None, "INVALID_BASE")
    else:
        _require(
            type(lower) is int
            and 0 <= lower < frozen[_SPEC.name]
            and digest(b["prior"])
            and digest(b["changes_sha"]),
            "INVALID_REVISION_INTERVAL",
        )


def _authenticate(key, raw):
    _require(type(raw) is bytes and len(raw) <= 65536, "UNTRUSTED_ORDER_CUT")
    envelope = strict_loads(raw)
    _require(
        type(envelope) is dict
        and envelope.keys() == {"tag", "body"}
        and digest(envelope["tag"])
        and canonical_bytes(envelope) == raw
        and hmac.compare_digest(envelope["tag"], _sign(key, envelope["body"])),
        "UNTRUSTED_ORDER_CUT",
    )
    _check(envelope["body"])
    return envelope["body"]


def _remember(root, name, proof):
    """Append only. A crash before the link is recoverable by authenticated replay."""
    path = root / name
    with TemporaryDirectory(dir=root) as tmp:
        candidate = Path(tmp) / "cut"
        with candidate.open("xb") as dest:
            os.fchmod(dest.fileno(), 0o600)
            dest.write(proof)
            dest.flush()
            os.fsync(dest.fileno())
        try:
            os.link(candidate, path)
        except FileExistsError:
            _require(
                not path.is_symlink() and path.is_file() and path.read_bytes() == proof,
                "CORRUPT_ORDER_PROOF",
            )


class _StaleCut(ValueError):
    """An authenticated regression is different from an unavailable cache."""


def _prior(root, key, base, target):
    _require(
        type(base) is Base
        and digest(base.history_id)
        and digest(base.proof_sha)
        and base.proof_sha == target["prior"],
        "BASE_MISMATCH",
    )
    path = root / (base.proof_sha + ".cut")
    _require(path.is_file() and not path.is_symlink() and path.stat().st_size <= 65536, "INVALID_BASE")
    raw = path.read_bytes()
    _require(sha256(raw).hexdigest() == base.proof_sha, "INVALID_BASE")
    before = _authenticate(key, raw)
    if (
        before["scope"] == target["scope"]
        and before["generation"] == target["generation"]
        and (
            any(before["revisions"][k] > target["revisions"][k] for k in FEEDS)
            or _cut(before["cutoff_utc"]) >= _cut(target["cutoff_utc"])
            or _cut(before["captured_at_utc"]) > _cut(target["captured_at_utc"])
        )
    ):
        raise _StaleCut("STALE_ORDER_CUT")
    _require(
        before["scope"] == target["scope"]
        and before["generation"] == target["generation"]
        and before["revisions"][_SPEC.name] == target["lower_revision"],
        "BASE_MISMATCH",
    )
    db = root / (base.history_id + ".sqlite")
    history.reconcile(
        db, scope=before["scope"], cutoff_utc=before["cutoff_utc"], confirmation=before["census"]
    )
    return db, before["census"]


def refresh(
    root: Path,
    key: bytes,
    proof: bytes,
    *,
    scope,
    generation,
    cutoff_utc,
    revisions,
    base: Base | None = None,
    changes: Path | None = None,
    full: Path | None = None,
):
    """Verify the frozen target first. A bad base requires an authenticated full reload.

    'revisions' is the loader's independent frozen vector, never inferred from the cache.
    Every feed except orders still requires full capture and ordinary admission.
    """
    b = _authenticate(key, proof)
    _require(
        b["scope"] == scope
        and b["generation"] == generation
        and b["cutoff_utc"] == cutoff_utc
        and type(revisions) is dict
        and revisions.keys() == FEEDS
        and all(type(v) is int for v in revisions.values())
        and revisions == b["revisions"],
        "WRONG_FROZEN_CUT",
    )
    _require(root.is_dir() and not root.is_symlink(), "INVALID_HISTORY")
    root = root / content_sha256((scope, generation, SCHEMA))
    root.mkdir(mode=0o700, exist_ok=True)
    _require(root.is_dir() and not root.is_symlink(), "INVALID_HISTORY")
    target_id = sha256(proof).hexdigest()
    census = b["census"]
    args = {"scope": scope, "cutoff_utc": cutoff_utc}
    mode = "full"
    history_id = target_id
    if b["prior"] is not None:
        try:
            db, prior = _prior(root, key, base, b)
            # A crash between commit and proof registration must not duplicate the edit.
            with history._open(db) as conn:
                at, _, _ = history._head(conn, scope)
            if at == history._stamp(cutoff_utc):
                history.reconcile(db, **args, confirmation=census)
                mode = "replay"
            else:
                _require(changes is not None, "COMPLETE_EXPORT_REQUIRED")
                delta = dict(
                    census,
                    base_cutoff_utc=prior["cutoff_utc"],
                    base_sha=prior["content_sha"],
                    changes_sha=b["changes_sha"],
                )
                history.apply(db, changes, **args, confirmation=delta)
                mode = "changes"
            history_id = base.history_id
        except _StaleCut:
            raise
        except (ValueError, OSError, sqlite3.Error):
            if full is None:
                raise
            mode = "full_recovery"
    if mode.startswith("full"):
        _require(full is not None, "COMPLETE_EXPORT_REQUIRED")
        db = root / (history_id + ".sqlite")
        if not db.exists():
            history.initialize(db, full, **args, confirmation=census)
    current = history.reconcile(db, **args, confirmation=census)
    _remember(root, target_id + ".cut", proof)
    return Base(history_id, target_id), {
        **current,
        "mode": mode,
        "first_pull_utc": b["first_pull_utc"],
        "captured_at_utc": b["captured_at_utc"],
        "start_utc": min(b["first_pull_utc"], cutoff_utc, key=_cut),
        "generation": generation,
        "revision": revisions[_SPEC.name],
        "other_full_reads": len(FEEDS) - 1,
    }
