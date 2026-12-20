"""The public handoff records requirements and proposed roles without claiming a live mapping."""

import json
from collections import Counter

import pytest

from focus.codec import content_sha256
from focus.data.registry import REGISTRY
from tools import govcloud_mapping as m


def test_blank_worksheet_maps_each_current_contract_once(tmp_path):
    path = tmp_path / "discovery.json"
    m.main([str(path)])
    first = path.read_bytes()
    doc = json.loads(first)
    assert doc == m.worksheet() and doc["template_only"] is True
    feeds = doc["feeds"]
    assert feeds.keys() == REGISTRY.keys()
    assert Counter(d["contract"]["layer"] for d in feeds.values()) == {
        "SOURCE": 30,
        "LANDING": 15,
        "DERIVED": 1,
        "FEED": 8,
    }
    assert doc["contract_sha256"] == content_sha256({k: d["contract"] for k, d in feeds.items()})
    assert sum(len(d["fields"]) for d in feeds.values()) == 521
    for key, d in feeds.items():
        spec = REGISTRY[key]
        assert d["status"] == "untested" and d["owner"] is None and d["evidence_ref"] is None
        assert d["origin"] == ("derived" if key == "team_inference" else None)
        assert d["suggested_reviewer"] in m.OWNER_GROUPS
        assert d["contract"]["key"] == list(spec.key_columns)
        assert d["contract"]["required"] is spec.required
        assert d["contract"]["required_for_evaluation"] is spec.required_for_evaluation
        assert list(d["fields"]) == list(spec.projection)
        for field in d["fields"].values():
            assert field["status"] == "untested" and field["source_ref"] is field["test_ref"] is None
    with pytest.raises(FileExistsError):
        m.main([str(path)])
    assert first == path.read_bytes()


@pytest.mark.parametrize("duplicate", [False, True])
def test_owner_review_tracks_future_registry_edits(monkeypatch, duplicate):
    if duplicate:
        monkeypatch.setitem(m.OWNER_GROUPS, "other", "pnet_dag")
    else:
        monkeypatch.delitem(m.OWNER_GROUPS, "quality")
    with pytest.raises(ValueError):
        m.worksheet()
