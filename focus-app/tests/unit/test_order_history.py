"""Opt-in exchange history. The expected census comes from a separate producer view."""

import sqlite3
from concurrent.futures import ThreadPoolExecutor
from contextlib import closing
from hashlib import sha256

import pytest

from focus.codec import canonical_bytes, strict_loads
from tests.unit.test_order_delta import CUT, DONE, OTHER, SCOPE, A, B, C, change, ndjson, order
from tools.order_history import apply, export, initialize, main, reconcile

BASE = "2026-10-26T09:40:00Z"
BETWEEN = "2026-10-27T09:39:59.999999Z"
LATER = "2026-10-27T09:40:00.000001Z"
END = "2026-10-28T09:40:00Z"
OLD = [A, C, OTHER]
EDIT = [change(A, DONE), change(None, B), change(C, None)]
NEW = [DONE, B, OTHER]
ZERO = "0" * 64


def _manifest(at, rows):
    return {
        "dataset": "master_task_list",
        "scope": SCOPE,
        "cutoff_utc": at,
        "rows": len(rows),
        "content_sha": sha256(ndjson(rows)).hexdigest(),
    }


def _delta(previous, at, edits, rows):
    return dict(
        _manifest(at, rows),
        base_cutoff_utc=previous["cutoff_utc"],
        base_sha=previous["content_sha"],
        changes_sha=sha256(ndjson(edits)).hexdigest(),
    )


def _create(folder, rows=OLD, /, **override):
    prior = folder / "prior"
    prior.write_bytes(ndjson(rows))
    db = folder / "orders.sqlite"
    c = {**_manifest(BASE, rows), **override}
    result = initialize(db, prior, scope=SCOPE, cutoff_utc=BASE, confirmation=c)
    assert result["inserted"] == len(rows) and result["approved_stage_receipt"] is False
    return db, c


def _apply(db, before, at, edits, rows, /, **override):
    path = db.with_name("changes")
    path.write_bytes(ndjson(edits))
    c = {**_delta(before, at, edits, rows), **override}
    result = apply(db, path, scope=SCOPE, cutoff_utc=at, confirmation=c)
    assert not result["approved_stage_receipt"] and result["rows"] == len(rows)
    return result


def _read(db, at, rows):
    out = db.with_name(at.replace(":", "-"))
    result = export(db, out, scope=SCOPE, cutoff_utc=at)
    assert out.read_bytes() == ndjson(rows)
    assert result["content_sha"] == sha256(ndjson(rows)).hexdigest()
    assert result["rows"] == len(rows) and result["approved_stage_receipt"] is False
    assert result == reconcile(db, scope=SCOPE, cutoff_utc=at)
    return result


def _query(db, sql):
    with closing(sqlite3.connect(db)) as conn:
        return conn.execute(sql).fetchall()


def test_mixed_versions_late_load_readd_and_half_open_boundaries(tmp_path):
    db, initial = _create(tmp_path)
    updated = _apply(db, initial, CUT, EDIT, NEW)
    assert updated["inserted"] == updated["updated"] == updated["deleted"] == 1
    # The row arriving in the next publication still reports the earlier source load.
    assert C["LOAD_TIMESTAMP"] == A["LOAD_TIMESTAMP"]
    replacement = [DONE, B, C, OTHER]
    restored = _apply(db, updated, LATER, [change(None, C)], replacement)
    heartbeat = _apply(db, restored, END, [], replacement)
    assert not any(heartbeat[key] for key in ("inserted", "updated", "deleted"))
    assert _read(db, BASE, OLD)["cutoff_utc"] == BASE
    assert _read(db, BETWEEN, OLD)["cutoff_utc"] == "2026-10-26T09:40:00.000000Z"
    _read(db, CUT, NEW)
    _read(db, LATER, replacement)
    _read(db, END, replacement)
    assert _query(db, "SELECT COUNT(*),SUM(valid_to_utc IS NULL) FROM versions") == [(6, 4)]
    assert _query(db, "SELECT COUNT(*) FROM cuts") == [(4,)]
    assert _query(
        db, "SELECT valid_from_utc,valid_to_utc FROM versions WHERE soi=X'4300' ORDER BY valid_from_utc"
    ) == [
        ("2026-10-26T09:40:00.000000Z", "2026-10-27T09:40:00.000000Z"),
        (LATER, None),
    ]


def test_empty_baseline_utf16_order_noop_update_then_last_removals(tmp_path):
    wide = order(1201, "Ā")
    rows = [wide, A, OTHER]
    db, initial = _create(tmp_path, [])
    first = _apply(db, initial, CUT, [change(None, row) for row in rows], rows)
    second = _apply(db, first, LATER, [change(wide, wide)], rows)
    assert second["updated"] == 0
    _apply(db, second, END, [change(row, None) for row in rows], [])
    assert _query(db, "SELECT COUNT(*),SUM(valid_to_utc IS NULL) FROM versions") == [(3, 0)]
    _read(db, BASE, [])
    _read(db, CUT, rows)
    _read(db, END, [])


@pytest.mark.parametrize(
    "rows,override",
    [
        ([A, A], {}),
        ([B, A], {}),
        ([A], {"content_sha": ZERO}),
        ([A], {"rows": True}),
        ([A], {"rows": 0}),
        ([A], {"scope": "wrong"}),
        ([A], {"dataset": "wrong"}),
        ([A], {"cutoff_utc": CUT}),
    ],
)
def test_untrusted_or_bad_baseline_leaves_no_history(tmp_path, rows, override):
    with pytest.raises(ValueError):
        _create(tmp_path, rows, **override)
    assert not (tmp_path / "orders.sqlite").exists()


@pytest.mark.parametrize(
    "edits,override",
    [
        (EDIT, {"base_cutoff_utc": BETWEEN}),
        (EDIT, {"base_sha": ZERO}),
        (EDIT, {"changes_sha": ZERO}),
        (EDIT, {"content_sha": ZERO}),
        (EDIT, {"rows": 0}),
        (EDIT, {"scope": "other"}),
        (EDIT, {"unknown": 1}),
        (EDIT[1:], {}),  # Missing correction despite unchanged row count
        (EDIT[:-1], {}),  # Missed deletion
        ([], {}),  # False heartbeat
        (EDIT + [EDIT[-1]], {}),
        (list(reversed(EDIT)), {}),
        ([EDIT[0], change(None, C)], {}),
        ([EDIT[0], change(B, None)], {}),
        ([EDIT[0], dict(EDIT[2], before_sha=ZERO)], {}),
        ([EDIT[0], dict(EDIT[1], row=OTHER)], {}),
        ([EDIT[0], dict(EDIT[2], row=C)], {}),
    ],
)
def test_bad_delta_rolls_back_even_after_first_change_and_allows_retry(tmp_path, edits, override):
    db, base = _create(tmp_path)
    with pytest.raises(ValueError):
        _apply(db, base, CUT, edits, NEW, **override)
    assert _query(db, "SELECT COUNT(*) FROM cuts") == [(1,)]
    assert _query(db, "SELECT COUNT(*),SUM(valid_to_utc IS NULL) FROM versions") == [(3, 3)]
    _read(db, BASE, OLD)
    _apply(db, base, CUT, EDIT, NEW)
    _read(db, CUT, NEW)


def test_replay_scope_cut_bounds_and_no_overwrite(tmp_path):
    db, base = _create(tmp_path)
    _apply(db, base, CUT, EDIT, NEW)
    with pytest.raises(ValueError, match="BASE_MISMATCH"):
        _apply(db, base, CUT, EDIT, NEW)
    with pytest.raises(FileExistsError):
        _create(tmp_path)
    _read(db, CUT, NEW)
    with pytest.raises(FileExistsError):
        export(db, tmp_path / "prior", scope=SCOPE, cutoff_utc=CUT)
    assert (tmp_path / "prior").read_bytes() == ndjson(OLD)
    for at, scope in (("2025-01-01T00:00:00Z", SCOPE), (END, SCOPE), (BASE, "wrong")):
        with pytest.raises(ValueError):
            reconcile(db, scope=scope, cutoff_utc=at)
    with pytest.raises(ValueError, match="CENSUS_MISMATCH"):
        reconcile(db, scope=SCOPE, cutoff_utc=CUT, confirmation=_manifest(CUT, OLD))


def test_concurrent_refreshes_cannot_fork_one_base(tmp_path):
    db, base = _create(tmp_path)
    edits = tmp_path / "changes"
    edits.write_bytes(ndjson(EDIT))
    confirmation = _delta(base, CUT, EDIT, NEW)

    def refresh():
        try:
            apply(db, edits, scope=SCOPE, cutoff_utc=CUT, confirmation=confirmation)
        except ValueError as exc:
            return str(exc)
        return "OK"

    with ThreadPoolExecutor(max_workers=2) as pool:
        futures = [pool.submit(refresh) for _ in range(2)]
        assert sorted(future.result() for future in futures) == ["BASE_MISMATCH", "OK"]
    assert _query(db, "SELECT COUNT(*) FROM cuts") == [(2,)]
    _read(db, BASE, OLD)
    _read(db, CUT, NEW)


@pytest.mark.parametrize(
    "damage",
    [
        "UPDATE versions SET payload=X'00' WHERE line=1202",
        "DELETE FROM versions WHERE line=1202",
        "UPDATE cuts SET content_sha='broken'",
        "UPDATE cuts SET rows=rows+1",
    ],
)
def test_local_corruption_cannot_publish_or_advance(tmp_path, damage):
    db, base = _create(tmp_path)
    with closing(sqlite3.connect(db)) as conn, conn:
        conn.execute(damage)
    out = tmp_path / "out"
    with pytest.raises(ValueError):
        export(db, out, scope=SCOPE, cutoff_utc=BASE)
    assert not out.exists()
    with pytest.raises(ValueError):
        _apply(db, base, CUT, EDIT, NEW)
    assert _query(db, "SELECT COUNT(*) FROM cuts") == [(1,)]


def test_cli_binds_trusted_confirmation_and_independent_reconciliation(tmp_path, capsys):
    args = ["--scope", SCOPE, "--db", str(tmp_path / "orders.sqlite")]
    prior, changes = tmp_path / "prior", tmp_path / "changes"
    prior.write_bytes(ndjson(OLD))
    changes.write_bytes(ndjson(EDIT))
    base = _manifest(BASE, OLD)
    proof = tmp_path / "manifest"

    def run(name, confirmation, *extra, trusted=True):
        raw = canonical_bytes(confirmation)
        proof.write_bytes(raw)
        return main(
            [
                name,
                *args,
                "--cutoff-utc",
                confirmation["cutoff_utc"],
                "--confirmation",
                str(proof),
                "--confirmation-sha",
                sha256(raw).hexdigest() if trusted else ZERO,
                *extra,
            ]
        )

    assert run("initialize", base, "--prior", str(prior), trusted=False) == 2
    assert capsys.readouterr().err == "ORDER_HISTORY_REJECTED\n"
    assert run("initialize", base, "--prior", str(prior)) == 0
    item = _delta(base, CUT, EDIT, NEW)
    assert run("apply", item, "--changes", str(changes), trusted=False) == 2
    assert run("apply", item, "--changes", str(changes)) == 0
    assert run("reconcile", _manifest(CUT, OLD)) == 2
    assert run("reconcile", _manifest(CUT, NEW)) == 0
    capsys.readouterr()
    out = tmp_path / "out"
    assert main(["export", *args, "--cutoff-utc", CUT, "--output", str(out)]) == 0
    assert not strict_loads(capsys.readouterr().out)["approved_stage_receipt"]
    assert out.read_bytes() == ndjson(NEW)
