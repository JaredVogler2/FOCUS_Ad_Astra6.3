"""Isolated trial for the census-owned columns of the durable SnapshotJob projection."""

import hmac
import os
from contextlib import contextmanager
from dataclasses import replace
from datetime import date, datetime
from hashlib import sha256
from pathlib import Path
from time import perf_counter_ns
from unittest.mock import patch

from focus.codec import canonical_bytes, content_sha256, strict_loads
from focus.data import work_projection
from focus.data.work_projection import _census_jobs_rows as recompute
from tools.benchmark_cycle import _require
from tools.order_refresh import SCHEMA

from .scenario import CUTOFF, NEXT

COLUMNS = frozenset(work_projection.census_jobs.columns) - {"SourceEvidenceRef"}
DATES = ("EffectiveFromDate", "EffectiveToDate")
TIMES = ("FirstAvailableUtc", "ActualStartUtc", "ActualCompleteUtc")
DOMAIN = b"FOCUS_SYNTHETIC_JOB_COLUMNS_V1\x00"


def _identity(job, facts):
    # Source ordinals are rebound below, even when the payload otherwise matches.
    return content_sha256((replace(job, ordinal=None), replace(facts, ordinals=())))


def _typed(row):
    _require(row.keys() == COLUMNS, "INVALID_CACHE_ROW")
    for col in DATES + TIMES:
        if row[col] is not None:
            kind = date if col in DATES else datetime
            row[col] = kind.fromisoformat(row[col])
    return row


def _load(path, key, binding):
    _require(path.is_file() and not path.is_symlink(), "UNTRUSTED_DERIVATION")
    digest = hmac.new(key, DOMAIN, "sha256")
    entries = {}
    with path.open("rb") as src:
        header = src.readline()
        _require(header == canonical_bytes(binding) + b"\n", "WRONG_DERIVATION_BASE")
        digest.update(header)
        for _ in range(binding["rows"]):
            raw = src.readline()
            digest.update(raw)
            ident, fingerprint, payload = strict_loads(raw)
            _require(ident not in entries, "DUPLICATE_CACHE_ROW")
            entries[ident] = (fingerprint, payload)
        _require(hmac.compare_digest(digest.hexdigest().encode(), src.read()), "UNTRUSTED_DERIVATION")
    return entries


def _save(path, key, binding, entries):
    _require(len(entries) == binding["rows"])
    digest = hmac.new(key, DOMAIN, "sha256")
    with path.open("xb") as dst:
        os.fchmod(dst.fileno(), 0o600)

        def emit(record):
            raw = canonical_bytes(record) + b"\n"
            dst.write(raw)
            digest.update(raw)

        emit(binding)
        for ident in sorted(entries):
            emit((ident, *entries[ident]))
        dst.write(digest.hexdigest().encode())
        dst.flush()
        os.fsync(dst.fileno())


def binding(scope, policy_sha, size, snapshot_id, cutoff, order_sha):
    return {
        "scope": scope,
        "policy": policy_sha,
        "rows": size,
        "snapshot": snapshot_id,
        "cutoff": cutoff,
        "orders": order_sha,
        "schema": SCHEMA,
        "columns": sorted(COLUMNS),
        "code": [
            sha256(Path(p).read_bytes()).hexdigest() for p in (work_projection.__file__, __file__)
        ],
    }


class Trial:
    """All other providers, the projection manifest and the SQL readback stay unchanged."""

    def __init__(self, root, arm, previous):
        self.root = root
        self.arm = arm
        self.previous = previous
        self.entries = None
        self.passes = []
        self.summary = None
        self.order_sha = None

    @contextmanager
    def observe(self):
        """Small snapshots call the mapping provider. Shared frames use the ordered iterator."""
        with (
            patch.object(work_projection, "_census_jobs_rows", self.rows),
            patch.object(work_projection.census_jobs, "iter_rows", self.rows),
        ):
            yield

    def rows(self, snapshot, ids=None):
        started = perf_counter_ns()
        scope, policy = snapshot.scope, snapshot.policy.semantic_sha
        n = len(snapshot.census.jobs)
        if ids is None:
            ids = [job.job_id for job in snapshot.census.jobs.values()]
        _require(
            self.order_sha
            and snapshot.namespace == "FIXTURE"
            and snapshot.cutoff == (CUTOFF if self.arm == "prior" else NEXT)
            and len(ids) == n
            and len(set(ids)) == n,
            "INVALID_DERIVATION_CONTEXT",
        )
        materialize = self.arm in ("prior", "reuse") and not self.passes
        reuse = self.arm == "reuse"
        key = (self.root / "exchange.key").read_bytes() if materialize else None
        info = binding(scope, policy, n, snapshot.id, snapshot.cutoff, self.order_sha)
        if reuse and self.entries is None:
            prior = binding(
                scope, policy, n, self.previous["snapshot_id"], CUTOFF, self.previous["order_sha"]
            )
            self.entries = _load(self.root / "prior.rows", key, prior)
        # Build misses only. Keep current job, workload and mapping checks for every row.
        changed, hits, fingerprints, batch, digests = [], set(), {}, {}, {}
        for ident in ids:
            job = snapshot.census.by_id[ident]
            facts = snapshot.job_facts[ident]
            _require(job.job_id == ident and len(facts.ordinals) == job.row_count)
            if reuse or materialize:
                fingerprints[ident] = _identity(job, facts)
            if reuse and ident in self.entries and self.entries[ident][0] == fingerprints[ident]:
                hits.add(ident)
            else:
                changed.append(ident)
        fresh = recompute(snapshot, changed)
        for ident in ids:
            if ident in hits:
                row = _typed(self.entries[ident][1].copy())
            else:
                actual, row = next(fresh)
                _require(actual == (snapshot.id, ident))
                evidence = row.pop("SourceEvidenceRef")
            facts = snapshot.job_facts[ident]
            current = snapshot.master_dataset_id + "#" + ",".join(map(str, facts.ordinals))
            _require(ident in hits or current == evidence)
            if materialize:
                batch[ident] = fingerprints[ident], row.copy()
            digests[ident] = content_sha256((row, facts.ordinals))
            row["SourceEvidenceRef"] = current
            yield (snapshot.id, ident), row
        _require(next(fresh, None) is None and len(digests) == n)
        if materialize:
            _save(self.root / (self.arm + ".rows"), key, info, batch)
        summary = {
            "snapshot_id": snapshot.id,
            "order_sha": self.order_sha,
            "derived_sha": content_sha256(digests),
            "reused": len(hits),
            "recomputed": len(changed),
        }
        _require(self.summary is None or self.summary == summary, "DERIVATION_MISMATCH")
        self.summary = summary
        self.passes.append((perf_counter_ns() - started) // 1000)
