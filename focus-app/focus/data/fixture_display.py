"""Column-only reads from an atomically published fixture generation.

Writers emit content-addressed pages and a small index before moving the existing
fixture HEAD. A web read never opens a worker revision that contains compressed
planning inputs. Pages are independently checked before yielding any of their rows.
"""

from __future__ import annotations

import os
import stat
from collections import defaultdict
from collections.abc import Iterator
from itertools import batched
from pathlib import Path

from focus.codec import canonical_bytes, encode_plain, require_hashes, strict_loads
from focus.data.connection import SqlError
from focus.ids import require_id

_INDEX_LIMIT = 32 * 1024 * 1024
_PAGE_LIMIT = 8 * 1024 * 1024
_OBSERVATION_TABLES = ("claims", "decisions", "amendments", "empty_goals")


def _pick(row, names):
    return {k: row.get(k) for k in names.split()}


def _emit(path, raw):
    """Reusing a page already written by this slot must not cost another fsync."""
    from focus.data.fixture_store import _read_limited, _require, _write

    try:
        _require(_read_limited(path, len(raw)) == raw)
    except FileNotFoundError:
        _write(path, raw, immutable=True)


def _choices(folder, rows, fields):
    """Small, distinct lookup sets keep context reads independent of job volume."""
    values = {tuple(row.get(k) for k in fields) for row in rows if isinstance(row, dict)}
    return list(
        _pages(folder, [dict(zip(fields, value, strict=True)) for value in sorted(values, key=repr)])
    )


def _pages(folder, rows, *, dates=False, keys=False, recorded=False):
    from focus.data.fixture_store import _source_index

    def page(group):
        raw = encode_plain(group)
        if len(raw) > _PAGE_LIMIT:
            if len(group) == 1:
                raise SqlError("DISPLAY_ROW_TOO_LARGE")
            middle = len(group) // 2
            yield from page(group[:middle])
            yield from page(group[middle:])
            return
        index = _source_index(raw)
        _emit(folder / (index["sha"] + ".rows"), raw)
        if dates:
            days = [r["value"]["production_day"] for r in group]
            index.update(first=min(days), last=max(days))
        if recorded:
            times = [r["recorded_at_utc"] for r in group]
            index.update(first=min(times), last=max(times))
        if keys:
            index.update(low=group[0]["key"], high=group[-1]["key"])
        yield dict(index, count=len(group))

    for batch in batched(rows, 256):
        yield from page(list(batch))


def _observation_rows(state, area):
    from focus.data.payloads import decode_base64
    from focus.data.sql_observations import _TABLES, _decode

    for key, row in state.get(area, {}).items():
        if area == "empty_goals":
            yield row
            continue
        sha = row["content_sha"]
        raw = decode_base64(row["payload_b64"], sha, max_bytes=2**31 - 1)
        fact = _decode(_TABLES[area][2], key, raw, sha, row["ingested_at_utc"])
        if fact.goal_id != row["goal_id"]:
            raise SqlError("GOAL_HISTORY_MISMATCH")
        yield strict_loads(canonical_bytes(fact))


def _reported_blockers(state):
    # Project only application reports. Reading a support queue must never open
    # the lifecycle history, attendance records or other scheduling evidence.
    for row in state.get("events", {}).values():
        if (
            row.get("feed") == "reported_observations"
            and row.get("origin") == "REPORTED"
            and row.get("event_type") == "REPORTED_BLOCKER"
            and row.get("verified") is False
        ):
            yield _pick(
                row,
                "event_id line_number recorded_at_utc ingested_at_utc payload_b64 content_sha",
            )


def _receipt(row):
    header = _pick(
        row,
        "id candidate_id stage_id kind snapshot_sha policy_sha content_sha validator_version "
        "required_skips valid",
    )
    states = [v["status"] for v in row.get("coverage", {}).values()]
    return dict(
        header,
        violations=len(row.get("violations", [])),
        checks_run=states.count("CHECKED"),
        checks_vacuous=states.count("VACUOUS"),
    )


def _publication(folder, data):
    from focus.data.plan_store import _PROJECTION_KEYS

    goals = defaultdict(list)
    for key, goal in data.get("goals", {}).items():
        if isinstance(goal, dict) and goal.get("plan_id"):
            goals[goal["plan_id"]].append(dict(goal, id=key))
    receipts = defaultdict(list)
    for receipt in data.get("receipts", {}).values():
        if isinstance(receipt, dict) and receipt.get("kind") in ("FINAL", "DETACHED", "READBACK"):
            receipts[receipt.get("candidate_id")].append(_receipt(receipt))

    plans, manifests, groups = {}, {}, {}
    for pid, row in data.get("plans", {}).items():
        stage = data.get("stages", {}).get(row.get("stage_id"), {})
        header = _pick(
            row,
            "id purpose scope candidate_id stage_id readback_validation_id content_sha "
            "projection_manifest_sha key_id accepted_by accepted_at",
        )
        plans[pid] = dict(header, source_run_id=stage.get("source"))
        model = data.get("models", {}).get(pid, {})
        manifest = model.get("manifest") or {}
        manifests[pid] = {
            "sha": manifest.get("sha"),
            "key_id": manifest.get("key_id"),
            "counts": manifest.get("counts"),
            "purged_at": manifest.get("purged_at") or model.get("purged_at"),
        }
        tables = {k: v for k, v in model.get("rows", {}).items() if k in _PROJECTION_KEYS}
        tables["FrozenGoal"] = goals[pid]
        tables["ValidationReceipt"] = [
            r
            for r in receipts[row.get("candidate_id")]
            if r["kind"] != "READBACK" or r["id"] == row.get("readback_validation_id")
        ]
        groups[pid] = {k: list(_pages(folder, rows)) for k, rows in tables.items()}
        groups[pid]["AssignmentChoice"] = _choices(
            folder, tables.get("PlanAssignment", ()), ("Team", "ShiftDate", "ShiftNumber")
        )
        groups[pid]["GoalChoice"] = _choices(folder, goals[pid], ("team", "shift_id"))
        # Closed-shift membership must remain available without opening goal units.
        groups[pid]["GoalDeadline"] = list(
            _pages(
                folder,
                (
                    {
                        "team": g["team"],
                        "shift_id": g["shift_id"],
                        "deadline": (g.get("ot_window") or g["window"])["end"],
                    }
                    for g in goals[pid]
                    if g.get("units")
                ),
            )
        )
    return {
        "heads": data.get("heads", {}),
        "history": data.get("history", {}),
        "target_shifts": data.get("target_shifts", {}),
        "plans": plans,
        "manifests": manifests,
        "tables": groups,
        "goals": {g["id"]: pid for pid, rows in goals.items() for g in rows},
    }


def _project_receipts(data):
    """Keep only each plan's latest projection verification status (R10-17)."""
    out = {}
    for run in sorted(data.get("runs", {}).values(), key=lambda r: r.get("sequence", 0)):
        for purpose in ("executable", "forecast"):
            step = run.get("steps", {}).get("project_" + purpose, {})
            pid = run.get(purpose + "_plan_id")
            if pid and step.get("Status") in ("completed", "failed", "blocked"):
                record = step.get("ReceiptPayload")
                try:
                    proof = strict_loads(bytes.fromhex(record)) if record else {}
                    out[pid] = (
                        step["Status"] == "completed"
                        and proof.get("plan_id") == pid
                        and proof.get("verified") is True
                    )
                except (TypeError, ValueError, AttributeError):
                    out[pid] = False
    return out


def save_display(folder, slot, state, digest):
    """Return the small, HEAD-bound index reference. Each slot has an explicit allowlist."""
    from focus.data.fixture_store import _source_index

    kind, _, key = slot.partition(":")
    hint = {}
    if kind == "publication":
        index = _publication(folder, state)
        scope = key
    elif slot.startswith(("artifact:SNP-", "artifact:CND-")):
        from focus.data.fixture_pages import SnapshotTable
        from focus.data.plan_store import _CANDIDATE, _OPTIONAL, _SNAPSHOT

        scope = state.get("scope")
        snapshot = key.startswith("SNP-")
        group = "Snapshot" if snapshot else "CandidatePlan"
        fields = state.get("fields", {})
        allowed = (_SNAPSHOT if snapshot else _CANDIDATE) | set(_OPTIONAL[group])
        header = {k: v for k, v in fields.items() if k in allowed}
        header["SnapshotId" if snapshot else "CandidateId"] = key
        tables = {
            k.removeprefix("focus."): (
                rows.refs if isinstance(rows, SnapshotTable) else list(_pages(folder, rows))
            )
            for k, rows in state.get("rows", {}).items()
            if snapshot and k.startswith("focus.Snapshot") and k != "focus.Snapshot"
        }
        if snapshot:
            jobs = (
                r
                for r in state.get("rows", {}).get("focus.SnapshotJob", ())
                if isinstance(r, dict) and r.get("Disposition") not in ("VERIFIED_COMPLETE", "EXCLUDED")
            )
            tables["LineChoice"] = _choices(folder, jobs, ("Team", "LineNumber"))
        index = {"headers": {group: header}, "tables": {key: tables}}
    elif kind == "source":
        run = state.get("run", {})
        scope = run.get("scope")
        manifest = state.get("manifest") or {}
        entry = manifest.get("snapshot") if isinstance(manifest, dict) else None
        snapshot = entry.get("content_sha") if isinstance(entry, dict) else None
        header = _pick(run, "id scope mode status cutoff capture_start capture_end manifest_sha")
        header.update(_pick(state, "policy_id skew_minutes reject_code code_ref"))
        header["snapshot_id"] = "SNP-" + snapshot if isinstance(snapshot, str) and snapshot else None
        index = {
            "headers": {"SourceRun": header},
            "tables": {key: {"ReadinessGap": list(_pages(folder, state.get("gaps", [])))}},
        }
        hint = {"slot": slot, "scope": scope}
    elif kind == "history":
        from focus.data.history_reads import project

        scope, index = key, project(folder, state)
        versions = [row[0] for row in state.get("evaluation_heads", {}).values()]
        hint = {"evaluations": sum(versions) if versions else None}
    elif kind == "observations":
        version, head = state.get("head", [None, None])
        value = state.get("runs", {}).get(head, {}).get("value", {})
        scope = key
        index = {
            "tables": {
                area: list(_pages(folder, _observation_rows(state, area)))
                for area in _OBSERVATION_TABLES
            }
        }
        index["tables"]["ReportedBlocker"] = list(
            _pages(folder, _reported_blockers(state), recorded=True)
        )
        # An approved addition can create a zero-original-unit obligation.
        index["tables"]["AddedGoalDeadline"] = list(
            _pages(
                folder,
                (
                    {
                        **_pick(g, "plan_id shift_id team"),
                        "ingested_at": a["ingested_at_utc"],
                        "deadline": (g.get("ot_window") or g["window"])["end"],
                    }
                    for a in state.get("amendments", {}).values()
                    if (g := state.get("empty_goals", {}).get(a.get("goal_id")))
                ),
            )
        )
        hint = {
            "version": version,
            "observation_run_id": head,
            "as_of": value.get("as_of"),
            "feeds": [
                _pick(r, "feed status complete covered_through_utc") for r in value.get("receipts", [])
            ],
        }
    elif kind == "pipelines":
        scope, index = key, {"verified": _project_receipts(state)}
    elif kind == "dispatch" and state.get("check"):
        check = state["check"]
        return {
            "slot": slot,
            "scope": key.rsplit(":", 1)[0],
            "plan_id": check["plan_id"],
            "team": check["team"],
        }
    elif kind == "additions" and state:
        first = next(iter(state.values()))
        return dict(slot=slot, **_pick(first, "scope plan_id team"))
    else:
        return None

    raw = encode_plain(dict(index, scope=scope, slot=slot, revision=digest))
    ref = _source_index(raw)
    _emit(folder / (ref["sha"] + ".display"), raw)
    return {**hint, **ref}


def _checked(path, ref, limit, suffix):
    from focus.data.fixture_store import _read_limited, _require, _source_index

    require_hashes(ref["sha"])
    size = ref["bytes"]
    _require(type(size) is int and 0 < size <= limit)
    raw = _read_limited(path / (ref["sha"] + suffix), size)
    _require(_source_index(raw) == {"sha": ref["sha"], "bytes": size})
    return strict_loads(raw)


class FixtureDisplay:
    """Mixin bound to a FixtureStore root. All lookups use the exact scope."""

    path: Path

    def display_index(self, slot, scope):
        from focus.data.fixture_store import _require

        pointer = self._pointer_for(slot)
        if not pointer:
            return {}
        _, digest, summary = pointer
        ref = (summary or {}).get("projection")
        if not ref:
            return {}
        try:
            body = _checked(self._folder(slot), ref, _INDEX_LIMIT, ".display")
            _require(body["slot"] == slot and body["revision"] == digest)
            return body if body["scope"] == scope else {}
        except (KeyError, ValueError, TypeError, FileNotFoundError):
            raise SqlError("FIXTURE_CORRUPT") from None
        except OSError:
            raise SqlError("REPOSITORY_UNAVAILABLE") from None

    def display_publication(self, scope):
        return self.display_index("publication:" + scope, scope)

    def display_hint(self, slot):
        result = self._pointer_for(slot)
        return ((result[2] or {}).get("projection") or {}) if result else {}

    def display_history(self, scope, area, **options):
        from focus.data.history_reads import records

        return records(self, scope, area, **options)

    def display_observations(self, scope, area):
        if area not in _OBSERVATION_TABLES:
            raise SqlError("OBJECT_NOT_ALLOWLISTED")
        slot = "observations:" + scope
        index = self.display_index(slot, scope)
        for row in self._records(slot, index.get("tables", {}).get(area, ())):
            yield row["id"], row

    def display_blockers(self, scope, first, last):
        slot = "observations:" + scope
        index = self.display_index(slot, scope)
        # A pre-inbox fixture needs the next observation write to project its
        # reports. Distinguish it from a new site with no observations.
        if index and "ReportedBlocker" not in index["tables"]:
            return None
        refs = index.get("tables", {}).get("ReportedBlocker", ())
        return self._records(
            slot, (ref for ref in refs if ref["first"] < last and ref["last"] >= first)
        )

    def display_rows(self, scope: str, identity: str, table: str) -> Iterator[dict]:
        prefix = identity.partition("-")[0]
        require_id(identity, prefix)
        if prefix == "RUN":
            slot = "source:" + identity
        elif prefix in ("CND", "SNP"):
            slot = "artifact:" + identity
        elif prefix in ("PLN", "GOAL"):
            slot = "publication:" + scope
        else:
            raise SqlError("OBJECT_NOT_ALLOWLISTED")
        index = self.display_index(slot, scope)
        if not index:
            return
        if table in index.get("headers", {}):
            yield index["headers"][table]
            return
        if prefix == "GOAL" and table != "FrozenGoal":
            raise SqlError("OBJECT_NOT_ALLOWLISTED")
        key = index.get("goals", {}).get(identity) if prefix == "GOAL" else identity
        for row in self._records(slot, index["tables"].get(key, {}).get(table, ())):
            if prefix != "GOAL" or row["id"] == identity:
                yield row

    def _records(self, slot, refs, *, reverse=False):
        from focus.data.fixture_store import _require

        try:
            for ref in refs:
                rows = _checked(self._folder(slot), ref, _PAGE_LIMIT, ".rows")
                _require(type(rows) is list and len(rows) == ref["count"])
                for row in reversed(rows) if reverse else rows:
                    _require(isinstance(row, dict))
                    yield row
        except (KeyError, TypeError, ValueError, FileNotFoundError):
            raise SqlError("FIXTURE_CORRUPT") from None
        except OSError:
            raise SqlError("REPOSITORY_UNAVAILABLE") from None

    def _display_slots(self, kind, scope, plan_id=None, teams=None):
        from focus.data.fixture_store import _directory, _pointer, _read_limited, _require

        try:
            if not _directory(self.path):
                return
            with os.scandir(self.path) as entries:
                for entry in entries:
                    if len(entry.name) != 64 or not entry.is_dir(follow_symlinks=False):
                        continue
                    path = Path(entry.path)
                    if not (path / "HEAD").exists():
                        continue
                    raw = _read_limited(path / "HEAD", 4096)
                    head = strict_loads(raw)
                    summary = head.get("headers" if kind == "source" else "display") or {}
                    ref = summary.get("projection") or {}
                    slot = ref.get("slot", "")
                    if not slot.startswith(kind + ":") or ref.get("scope") != scope:
                        continue
                    if plan_id is not None and ref.get("plan_id") != plan_id:
                        continue
                    if teams is not None and ref.get("team") not in teams:
                        continue
                    _require(self._folder(slot) == path)
                    _require(_pointer(slot, head["version"], head["sha"], summary) == raw)
                    require_hashes(head["sha"])
                    _require(stat.S_ISREG((path / (head["sha"] + ".json")).lstat().st_mode))
                    yield slot
        except (KeyError, TypeError, ValueError, FileNotFoundError):
            raise SqlError("FIXTURE_CORRUPT") from None
        except OSError:
            raise SqlError("REPOSITORY_UNAVAILABLE") from None

    def display_source_ids(self, scope):
        for slot in self._display_slots("source", scope):
            yield require_id(slot.removeprefix("source:"), "RUN")

    def display_checks(self, scope, plan_id, teams=None):
        for slot in self._display_slots("dispatch", scope, plan_id, teams):
            record = self.get(slot)
            if record["check"]["plan_id"] != plan_id or (
                teams is not None and record["check"]["team"] not in teams
            ):
                raise SqlError("FIXTURE_CORRUPT")
            yield record

    def display_additions(self, scope, plan_id, teams=None):
        for slot in self._display_slots("additions", scope, plan_id, teams):
            for key, row in self.get(slot).items():
                if (
                    row["scope"] != scope
                    or row["plan_id"] != plan_id
                    or (teams is not None and row["team"] not in teams)
                ):
                    raise SqlError("FIXTURE_CORRUPT")
                yield key, row
