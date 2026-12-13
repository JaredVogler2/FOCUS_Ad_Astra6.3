"""Independent, bounded projection verification of the file fixture's dense cuts."""

from concurrent.futures import ThreadPoolExecutor
from datetime import UTC, datetime, timedelta
from hashlib import sha256

import pytest

from focus.codec import canonical_bytes, strict_loads
from focus.data import fixture_display, fixture_pages, fixture_store, projections, retention_store
from focus.data.snapshot_store import Snapshots
from focus.data.sql import SqlError
from tests.unit.test_projection_manifest_speed import _records
from tests.unit.test_projections import NOTE, SNAPSHOT, note

SLOT = "artifact:" + SNAPSHOT
SCOPE = "DEMO"
EMPTY = "focus.SnapshotPerson"
TABLE = NOTE.removeprefix("focus.")


def _publish(store, count=520, expected=None):
    rows = {NOTE: [note(i) for i in reversed(range(count))], EMPTY: []}
    manifest = expected or projections.projection_manifest(rows)
    with store.transaction(SLOT, snapshot_pages=(rows, manifest)) as state:
        if state:
            projections.verify_projections(state["rows"], SNAPSHOT, manifest)
        else:
            state.update(
                scope=SCOPE,
                gzip="unchanged",
                fields={
                    "Namespace": "FIXTURE",
                    "SourceRunId": "old",
                    "ProjectionManifestSha": manifest.sha256,
                },
            )
    return manifest


def _read(store):
    folder = store._folder(SLOT)
    head = strict_loads((folder / "HEAD").read_bytes())
    revision = (folder / (head["sha"] + ".json")).read_bytes()
    assert sha256(revision).hexdigest() == head["sha"]
    return head, strict_loads(revision)["payload"]


def _purge(store, apply):
    now = datetime(2026, 12, 1, tzinfo=UTC)
    entry = {"source": "old", "created": (now - timedelta(days=90)).isoformat()}
    return retention_store._snapshots(
        store, SCOPE, {"snapshots": {SNAPSHOT: entry}}, now, now, apply, "first"
    )[0]


def test_detached_checked_page_reads_share_exact_display_bytes(tmp_path, monkeypatch):
    store = fixture_store.FixtureStore(tmp_path)
    manifest = _publish(store)
    head, data = _read(store)
    assert "rows" not in data["state"]
    tables = data["state"]["projection_pages"]["tables"]
    assert [r["count"] for r in tables[NOTE]] == [256, 256, 8]
    assert tables[EMPTY] == []
    index = store.display_index(SLOT, SCOPE)
    assert index["revision"] == head["sha"]
    assert index["tables"][SNAPSHOT][TABLE] == tables[NOTE]
    assert len(list(store._folder(SLOT).glob("*.rows"))) == 3
    opened = []
    read = fixture_store._read_limited

    def observed(path, limit):
        if path.suffix == ".rows":
            opened.append(path.name)
        return read(path, limit)

    monkeypatch.setattr(fixture_store, "_read_limited", observed)
    repo = Snapshots(store)
    with pytest.raises(SqlError, match="SNAPSHOT_NOT_FOUND"):
        repo.get_scoped(SCOPE.lower(), SNAPSHOT)
    assert not list(store.display_rows(SCOPE.lower(), SNAPSHOT, TABLE))
    assert opened == []
    rows = store.get(SLOT)["rows"]
    assert len(rows[NOTE]) == 520 and len(rows[EMPTY]) == 0 and opened == []
    next(iter(rows[NOTE]))["Detail"] = "detached"
    assert len(opened) == 1
    opened.clear()

    def no_sort_pages(records, *args, **kw):
        assert not isinstance(records, fixture_pages.SnapshotTable)
        return sorted(records, *args, **kw)

    monkeypatch.setattr(projections, "sorted", no_sort_pages, raising=False)
    repo.verify(SNAPSHOT, manifest)
    assert opened == [r["sha"] + ".rows" for r in tables[NOTE]]
    assert (
        list(rows[NOTE])
        == list(store.display_rows(SCOPE, SNAPSHOT, TABLE))
        == [note(i) | {"EntityKey": None} for i in range(520)]
    )
    assert projections.projection_manifest(rows) == manifest
    assert repo.projection_counts(SNAPSHOT) == {NOTE: 520}


def test_sql_type_normalization_and_manifest_order_match_all_layouts(tmp_path):
    rows = {
        name: [r | {"SnapshotId": SNAPSHOT} for r in _records(name)] for name in projections._keys()
    }
    # The existing typed fixture parity tests cover the episode/statistic relationship.
    for table in ("focus.SnapshotDurationEpisode", "focus.SnapshotDurationStatistic"):
        if table in rows:
            rows[table] = []
    manifest = projections.projection_manifest(rows)
    store = fixture_store.FixtureStore(tmp_path)
    with store.transaction(SLOT, snapshot_pages=(rows, manifest)) as state:
        state.update(
            scope=SCOPE,
            fields={"Namespace": "FIXTURE", "ProjectionManifestSha": manifest.sha256},
        )
    saved = store.get(SLOT)["rows"]
    assert projections.projection_manifest(saved) == manifest
    for table, values in projections.projection_fixture_rows(rows).items():
        assert list(saved[table]) == sorted(values, key=projections._manifest_layout(table)[1])


def test_failed_page_writes_and_bad_manifest_leave_no_partial_cut(tmp_path, monkeypatch):
    store = fixture_store.FixtureStore(tmp_path)
    emit = fixture_display._emit

    def crash(path, raw):
        emit(path, raw)
        raise OSError("after first page")

    with monkeypatch.context() as patch:
        patch.setattr(fixture_display, "_emit", crash)
        with pytest.raises(SqlError, match="REPOSITORY_UNAVAILABLE"):
            _publish(store)
    assert not store.get(SLOT) and not store._folder(SLOT).exists()
    wrong = projections.projection_manifest({NOTE: [note(i) for i in range(1, 521)], EMPTY: []})
    with pytest.raises(SqlError, match="PROJECTION_READBACK_MISMATCH"):
        _publish(store, expected=wrong)
    assert not store.get(SLOT) and not store._folder(SLOT).exists()
    with ThreadPoolExecutor(max_workers=2) as pool:
        manifests = list(pool.map(_publish, [store, store]))
    assert manifests[0] == manifests[1]
    assert _read(store)[0]["version"] == 1
    Snapshots(store).verify(SNAPSHOT, manifests[0])


@pytest.mark.parametrize("damage", ["truncate", "remove", "change", "symlink"])
def test_corrupt_pages_cannot_verify_display_or_purge(tmp_path, damage):
    store = fixture_store.FixtureStore(tmp_path)
    manifest = _publish(store)
    head, revision = _read(store)
    ref = revision["state"]["projection_pages"]["tables"][NOTE][-1]
    path = store._folder(SLOT) / (ref["sha"] + ".rows")
    raw = path.read_bytes()
    if damage == "truncate":
        path.write_bytes(raw[:-1])
    elif damage == "change":
        path.write_bytes(raw.replace(b"TEST", b"BAD!"))
    elif damage == "remove":
        path.unlink()
    else:
        target = tmp_path / "shadow"
        path.rename(target)
        path.symlink_to(target)
    with pytest.raises(SqlError, match="PROJECTION_READBACK_MISMATCH"):
        Snapshots(store).verify(SNAPSHOT, manifest)
    with pytest.raises(SqlError, match="FIXTURE_CORRUPT"):
        list(store.display_rows(SCOPE, SNAPSHOT, TABLE))
    with pytest.raises(SqlError, match="FIXTURE_CORRUPT"):
        _purge(store, True)
    assert _read(store)[0] == head


def test_page_order_counts_and_resealed_wrong_values_are_detected(tmp_path):
    store = fixture_store.FixtureStore(tmp_path)
    manifest = _publish(store)
    _, revision = _read(store)
    index = revision["state"]["projection_pages"]
    folder = store._folder(SLOT)
    refs = index["tables"][NOTE]

    def mismatch():
        pages = fixture_pages.SnapshotPages(folder, SLOT, index)
        with pytest.raises(SqlError, match="PROJECTION_READBACK_MISMATCH"):
            projections.verify_projections(pages, SNAPSHOT, manifest)

    refs.reverse()
    mismatch()
    refs.reverse()
    refs[-1]["count"] -= 1
    mismatch()
    refs[-1]["count"] += 1
    for update in ({"Occurrences": 9}, {"SnapshotId": "SNP-" + "0" * 64}, {"NoteSeq": 511}):
        raw = canonical_bytes([note(512) | update, *[note(i) for i in range(513, 520)]])
        refs[-1] = dict(fixture_store._source_index(raw), count=8)
        (folder / (refs[-1]["sha"] + ".rows")).write_bytes(raw)
        mismatch()


def test_retention_is_atomic_idempotent_and_does_not_republish_rows(tmp_path, monkeypatch):
    store = fixture_store.FixtureStore(tmp_path)
    manifest = _publish(store)
    old_reader = store.get(SLOT)["rows"]
    head, _ = _read(store)
    assert _purge(store, False) == 520
    assert _read(store)[0] == head
    write = fixture_store._write

    def interrupt(path, raw, *, immutable):
        if path.name == "HEAD":
            raise OSError("simulated interruption")
        write(path, raw, immutable=immutable)

    with monkeypatch.context() as patch:
        patch.setattr(fixture_store, "_write", interrupt)
        with pytest.raises(SqlError, match="REPOSITORY_UNAVAILABLE"):
            _purge(store, True)
    assert _read(store)[0] == head
    Snapshots(store).verify(SNAPSHOT, manifest)
    assert _purge(store, True) == _purge(store, True) == 520
    next_head, data = _read(store)
    assert next_head["version"] == 2 and data["previous"] == head["sha"]
    assert "projection_pages" not in data["state"] and data["state"]["rows"] == {}
    assert data["state"]["gzip"] == "unchanged"
    assert not list(store.display_rows(SCOPE, SNAPSHOT, TABLE))
    with pytest.raises(SqlError, match="PROJECTION_READBACK_MISMATCH"):
        Snapshots(store).verify(SNAPSHOT, manifest)
    projections.verify_projections(old_reader, SNAPSHOT, manifest)


def test_new_readback_never_holds_a_full_projection_copy(tmp_path, monkeypatch):
    """Count actual live decoded row dictionaries instead of a host-dependent RSS."""
    store = fixture_store.FixtureStore(tmp_path)
    peak = live = 0

    class Tracked(dict):
        def __init__(self, original):
            nonlocal live, peak
            super().__init__(original)
            live += 1
            peak = max(live, peak)

        def __del__(self):
            nonlocal live
            live -= 1

    typed = projections._typed

    def writing(*args):
        return Tracked(typed(*args))

    read = fixture_pages.SnapshotTable.__iter__
    decoded = []

    def reading(table):
        for row in read(table):
            yield Tracked(row)

    def decode(raw):
        rows = strict_loads(raw)
        decoded.append(len(rows))
        return rows

    monkeypatch.setattr(projections, "_typed", writing)
    monkeypatch.setattr(fixture_pages.SnapshotTable, "__iter__", reading)
    monkeypatch.setattr(fixture_pages, "strict_loads", decode)
    manifest = _publish(store, count=3073)
    assert 256 <= peak <= 512 and live == 0
    peak = 0
    Snapshots(store).verify(SNAPSHOT, manifest)
    assert 1 <= peak <= 2 and live == 0
    assert decoded == ([256] * 12 + [1]) * 2


@pytest.mark.parametrize("bad", [{"sha": "../../bad"}, {"bytes": True}, {"count": 257}])
def test_invalid_descriptor_fails_before_opening_any_page(tmp_path, monkeypatch, bad):
    store = fixture_store.FixtureStore(tmp_path)
    _publish(store)
    _, revision = _read(store)
    index = revision["state"]["projection_pages"]
    index["tables"][NOTE][0].update(bad)

    def forbidden(*args):
        pytest.fail("descriptor must validate before path construction")

    monkeypatch.setattr(fixture_store, "_read_limited", forbidden)
    with pytest.raises(SqlError, match="FIXTURE_CORRUPT"):
        fixture_pages.opened(store._folder(SLOT), SLOT, {"projection_pages": index})
