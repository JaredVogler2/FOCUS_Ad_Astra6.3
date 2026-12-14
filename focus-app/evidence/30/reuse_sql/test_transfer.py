"""The transfer comparison cannot assume a matching job number means unchanged data."""

from hashlib import sha256
from importlib import import_module
from itertools import product

import pytest

from focus.codec import encode_plain
from focus.data import projections as p

m = import_module("evidence.30.reuse_sql.transfer")


def _rows(choices, sid):
    return [(sid, "phase", k, x) for k, x in enumerate(choices) if x is not None]


def _previous(rows):
    for row in rows:
        yield row[1:3], sha256(encode_plain(row[1:])).hexdigest()


def _diff(first, second):
    stats = {name: 0 for name in ("added", "changed", "copied", "removed")}
    exclude = []
    delta = list(m.changes(_previous(first), iter(second), 2, exclude, stats))
    return stats, exclude, delta


def test_all_edit_pairs():
    """Every combination of deletion, insertion and replacement across three slots."""
    states = list(product((None, 0, 1), repeat=3))
    for a, b in product(states, repeat=2):
        first, second = _rows(a, "old"), _rows(b, "new")
        stats, exclude, delta = _diff(first, second)
        copied = [("new", *row[1:]) for row in first if row[1:3] not in exclude]
        assert sorted(copied + delta) == second
        assert len(copied) == stats["copied"]
        assert len(exclude) == stats["changed"] + stats["removed"]
        assert len(delta) == stats["added"] + stats["changed"]


def test_same_key_different_value():
    stats, exclude, delta = _diff(_rows([10, True, 1], "old"), _rows([20, 1, 1], "new"))
    assert stats == {"added": 0, "changed": 2, "copied": 1, "removed": 0}
    assert exclude == [("phase", 0), ("phase", 1)]
    assert [r[-1] for r in delta] == [20, 1]


def test_exclusion_cap(monkeypatch):
    monkeypatch.setattr(m, "_LIMIT", 1)
    with pytest.raises(ValueError, match="TRIAL_LIMIT"):
        _diff(_rows([1, 2], "old"), [])


def test_index_fingerprint_and_count(tmp_path):
    path = tmp_path / "rows"
    raw = b"".join(encode_plain(pair) + b"\n" for pair in _previous(_rows([1, 2], "old")))
    path.write_bytes(raw)
    proof = {"rows": 2, "index_sha": sha256(raw).hexdigest()}
    assert list(m.prior(path, proof)) == list(_previous(_rows([1, 2], "old")))
    for broken in (raw[: raw.index(b"\n") + 1], raw.replace(b"phase", b"other"), raw * 2):
        path.write_bytes(broken)
        with pytest.raises(ValueError):
            list(m.prior(path, proof))
    path.write_bytes(raw)
    with pytest.raises(ValueError):
        list(m.prior(path, dict(proof, rows=1)))


def test_whitelist_and_key_layout():
    assert m.TABLES == {
        "focus.Snapshot" + k for k in ("RoleDemand", "ReworkLink", "Edge", "Phase", "JobRequirement")
    }
    for name in m.TABLES:
        fields, keys = m.layout(name)
        assert keys == p._key_fields(name)[1:] == fields[1 : 1 + len(keys)]
    with pytest.raises(ValueError):
        m.layout("focus.SnapshotJob")


def test_recorded_series_and_manifest():
    from json import loads
    from pathlib import Path

    folder = Path(__file__).parent
    saved = loads((folder / "receipt.json").read_bytes())
    for name, digest in saved["study_sha256"].items():
        assert sha256((folder / name).read_bytes()).hexdigest() == digest
    a, b = saved["cuts"]
    for i, (cut, jobs, opened, rows) in enumerate(((a, 4688, 4688, 78956), (b, 4876, 4875, 80260)), 1):
        assert cut["head_version"] == i and cut["replay_inserts"] == 0
        assert cut["fleet"]["all_jobs"] == jobs and cut["fleet"]["open_jobs"] == opened
        assert cut["audit"]["rows"] == rows and cut["audit"]["tables_checked"] == 35
        assert cut["intentional_stop"]["schedule_forecast"] == "failed"
        assert cut["intentional_stop"]["acquire_admit"] == "completed"
    assert a["snapshot"] != b["snapshot"]
    assert saved["retained_first"]["manifest"] == a["audit"]["manifest"] != b["audit"]["manifest"]
    assert a["study"].keys() == b["study"].keys() == m.TABLES
    for key, trials in b["study"].items():
        assert tuple(s["mode"] for s in trials) == m.MODES
        assert len({s["sha256"] for s in trials}) == 1
        first, second = trials[:2]
        assert first["sent"] == first["rows"] == second["rows"]
        assert first["delta"] is None and second["delta"] == trials[2]["delta"]
        d = second["delta"]
        assert second["sent"] == d["added"] + d["changed"]
        assert a["study"][key]["rows"] == d["copied"] + d["removed"] + d["changed"]
        assert first["rows"] == second["sent"] + d["copied"]
        assert all(t["wall_ns"] > 0 and t["verify_ns"] > 0 and t["rollback_ns"] > 0 for t in trials)
