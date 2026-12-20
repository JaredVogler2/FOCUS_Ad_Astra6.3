"""Append-only recovery for a single synthetic DEC-34 study. No operational store."""

from __future__ import annotations

import os
import sqlite3
import sys
from contextlib import closing, contextmanager
from time import perf_counter_ns

from focus.codec import canonical_bytes, content_sha256, decode_canonical, require_hashes, strict_loads
from focus.config import benchmark_hash_seed
from focus.contracts.planning import ValidationReceipt
from focus.ids import digest_id
from focus.simulation.benchmark_failures import error_code
from focus.validation.plan import REQUIRED_CHECKS, VALIDATOR_VERSION


def _require(ok):
    if not ok:
        raise ValueError("STUDY_CHECKPOINT_MISMATCH")


def check_row(row, meta, key):
    """Check a persisted result independently of its file checksum."""
    counts = row["check_counts"]
    proof = decode_canonical(canonical_bytes(row["validation"]), ValidationReceipt)
    require_hashes(row["decision_digest"])
    _require(
        proof.valid
        and proof.kind == "FINAL"
        and proof.stage_id is None
        and not proof.required_skips
        and not proof.violations
        and proof.validator_version == VALIDATOR_VERSION
        and proof.id
        == row["validation_id"]
        == digest_id("VAL", (proof.candidate_id, proof.kind, proof.content_sha, VALIDATOR_VERSION))
        and proof.candidate_id == row["candidate_id"] == "CND-" + proof.plan_sha
        and proof.policy_sha == meta["policy_hash"]
        and proof.snapshot_sha == meta["snapshot_sha"]
        and proof.check_counts == counts
        and all(
            v.required and (v.status == "CHECKED" if v.items else v.status == "VACUOUS" and v.reason)
            for v in proof.coverage.values()
        )
    )
    _require(
        (
            row["fleet"],
            row["seed"],
            row["purpose"],
            row["budget_seconds"],
            row["max_moves"],
            row["max_repairs"],
        )
        == key
        and (meta["fleet"], meta["seed"]) == key[:2]
        and row["snapshot_id"] == meta["snapshot_id"]
        and row["inventory_complete"] is True
        and row["valid"] is True
        and row["violations"] == row["required_skips"] == 0
        and row["global_optimality_proven"] is False
        and row["jobs"] == meta["counts"]["all_jobs"] == counts["E_INVENTORY"] > 0
        and row["aircraft"] == meta["aircraft"] == counts["E_ECONOMICS"] > 0
        and row["engine"]["used"] == row["engine"]["requested"] == "python"
        and row["stop_reason"] in {"MOVE_LIMIT", "DEADLINE", "NO_IMPROVING_MOVE"}
        and row["repeatable"] is (row["stop_reason"] != "DEADLINE")
        and 0 <= row["moves"] <= row["max_moves"]
        and (row["stop_reason"] != "MOVE_LIMIT" or row["moves"] == row["max_moves"])
        and 0 <= row["repair_attempts"] <= row["max_repairs"]
        and row["validated_candidates"] >= 2
        and 0 <= row["rejected_candidates"] < row["validated_candidates"]
        and row["validated_candidates"] == 2 + row["moves"] + row["repair_attempts"]
        and set(counts) == set(REQUIRED_CHECKS)
        and all(type(n) is int and n >= 0 for n in counts.values())
        and row["load_ms"] == row["snapshot_load_ms"] + row["context_ms"]
        and row["step_ms"] == row["load_ms"] + row["first_pass_ms"] + row["search_ms"]
        and row["budget_ceiling_ms"]
        == max(
            0,
            meta["window"]["schedule_executable_ms" if key[2] == "EXECUTABLE" else "forecast_window_ms"]
            - row["load_ms"],
        )
    )


class Journal:
    """One exclusive writer. Each event and its head advance in the same transaction."""

    def __init__(self, db, identity, keys, *, new):
        self.db = db
        self.keys = keys
        self.rows = {}
        self.cuts = {}
        self.loads = {}
        self.sessions = []
        self.sequence = 0
        self.previous = content_sha256(identity)
        self.started = perf_counter_ns()
        db.execute("PRAGMA locking_mode=EXCLUSIVE")
        db.execute("PRAGMA synchronous=FULL")
        with db:
            db.execute("BEGIN EXCLUSIVE")
            if new:
                db.execute("CREATE TABLE binding (identity BLOB, head TEXT)")
                db.execute("CREATE TABLE events (seq INTEGER PRIMARY KEY, data BLOB, sha TEXT)")
                db.execute(
                    "INSERT INTO binding VALUES (?,?)", (canonical_bytes(identity), self.previous)
                )
            ((stored, head),) = db.execute("SELECT identity,head FROM binding")
            _require(stored == canonical_bytes(identity))
            for seq, raw, sha in db.execute("SELECT seq,data,sha FROM events ORDER BY seq"):
                body = strict_loads(raw)
                _require(
                    raw == canonical_bytes(body)
                    and seq == self.sequence + 1
                    and sha == content_sha256((self.previous, seq, body))
                )
                self.accept(body)
                self.sequence, self.previous = seq, sha
            _require(head == self.previous)
        self.append("start")

    def accept(self, event):
        kind = event["kind"]
        position = len(self.rows)
        _require(position == event["index"] and type(event["ms"]) is int and event["ms"] >= 0)
        if kind == "start":
            # A preceding start with no terminal event records a killed process.
            self.sessions.append({"from": position, "state": "INTERRUPTED"})
        session = self.sessions[-1]
        _require(session["state"] == "INTERRUPTED" and event["ms"] >= session.get("observed_ms", 0))
        session.update(through=position, observed_ms=event["ms"])
        if kind == "cut":
            key = self.keys[position][:2]
            meta = event["meta"]
            _require(key == (meta["fleet"], meta["seed"]))
            _require(self.cuts.setdefault(key, meta) == meta)
            self.loads.setdefault(key, []).append(event["load_ms"])
        elif kind == "result":
            key = self.keys[position]
            check_row(event["row"], self.cuts[key[:2]], key)
            _require(key not in self.rows)
            self.rows[key] = event["row"]
            session["through"] += 1
        elif kind == "failure":
            session.update(state="FAILED", code=event["code"])
        elif kind == "finish":
            _require(position == len(self.keys))
            session["state"] = "COMPLETE"
        else:
            _require(kind == "start")

    def append(self, kind, **payload):
        event = dict(
            kind=kind,
            index=len(self.rows),
            ms=(perf_counter_ns() - self.started) // 1_000_000,
            **payload,
        )
        raw = canonical_bytes(event)
        event = strict_loads(raw)
        seq = self.sequence + 1
        sha = content_sha256((self.previous, seq, event))
        self.accept(event)
        with self.db:
            self.db.execute("INSERT INTO events VALUES (?,?,?)", (seq, raw, sha))
            self.db.execute("UPDATE binding SET head=?", (sha,))
        self.sequence, self.previous = seq, sha
        print(f"DEC-34 {kind} {len(self.rows)}/{len(self.keys)}", file=sys.stderr, flush=True)

    def finish(self):
        self.append("finish")
        return {
            "head": self.previous,
            "sessions": self.sessions,
            "completed_cells": len(self.rows),
            "required_cells": len(self.keys),
            "elapsed_basis": "Sum of observed session intervals, excluding unobserved interruption tails and time offline",
        }


@contextmanager
def checkpoint(path, source, config, keys):
    if source["dirty"] is not False or not source["commit"]:
        raise ValueError("STUDY_CLEAN_REFERENCE_REQUIRED")
    identity = {
        "version": 1,
        "synthetic": True,
        "source": source,
        "config": config,
        "keys": keys,
        "pythonhashseed": benchmark_hash_seed(),
    }
    path.parent.mkdir(parents=True, exist_ok=True)
    try:
        descriptor = os.open(path, os.O_WRONLY | os.O_CREAT | os.O_EXCL, 0o600)
    except FileExistsError:
        new = False
    else:
        os.close(descriptor)
        new = True
    try:
        with closing(sqlite3.connect(path, timeout=0)) as db:
            try:
                journal = Journal(db, identity, keys, new=new)
            except (IndexError, KeyError, TypeError) as exc:
                raise ValueError("STUDY_CHECKPOINT_MISMATCH") from exc
            try:
                yield journal
            except BaseException as exc:
                if not isinstance(exc, sqlite3.Error):
                    journal.append("failure", code=error_code(exc))
                raise
    except sqlite3.Error as exc:
        raise ValueError("STUDY_CHECKPOINT_UNAVAILABLE") from exc
