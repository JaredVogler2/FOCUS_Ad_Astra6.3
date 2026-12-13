"""Checks for the synthetic dashboard archive boundary, using only saved aggregates."""

import json
from copy import deepcopy

import pytest

if __package__:
    from . import performance_data as exports
else:
    import performance_data as exports


@pytest.fixture
def six():
    return deepcopy(exports.archives()[0]["cohorts"][0])


def test_archive_matches_page():
    exports.embed(check=True)


@pytest.mark.parametrize(
    "edit",
    [
        lambda c: c.update(person="unexpected"),
        lambda c: c["teams"][0].update(person="unexpected"),
        lambda c: c["teams"][0]["causes"].update(free_text=1),
        lambda c: c["teams"].pop(),
        lambda c: c["teams"].append(c["teams"][0]),
        lambda c: c["result"].update(pending=100),
        lambda c: c["result"].update(status="demonstration", score="0.0"),
        lambda c: c["teams"][1].update(o=0),
        lambda c: c["teams"][0].update(team="other"),
        lambda c: c["teams"][0].update(reasons=["raw note"]),
        lambda c: c["teams"][0].update(score="unexpected"),
    ],
)
def test_refuse_unexpected_content(six, edit):
    edit(six)
    with pytest.raises(ValueError):
        exports._validate(six)


def test_tampered_approval_is_rejected(tmp_path, monkeypatch):
    item = exports.archives()[0]
    item["policy"] = "OFFICIAL"
    (tmp_path / exports.FILES[6]).write_text(json.dumps(item))
    monkeypatch.setattr(exports, "ARCHIVES", tmp_path)
    with pytest.raises(ValueError, match="WRONG_ARCHIVE"):
        exports.archives()
