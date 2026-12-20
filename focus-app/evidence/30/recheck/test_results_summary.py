"""Protect the distinction between exercised files and full acceptance behavior."""

import json
import re
from collections import Counter
from importlib import import_module

import pytest

audit = import_module("evidence.30.recheck.summarize")


def test_counts_join_and_omissions():
    source = (audit.HERE / "results.json").read_text()
    data = json.loads(source)
    assert audit.render(data) == source
    assert data["synthetic"] and data["commit"] == "258fffd3e485e495397f019cdb88a773d10525d7"
    assert len(data["files"]) == 426
    totals = Counter()
    functions = 0
    for path, item in data["files"].items():
        assert re.fullmatch(r"tests/\w+/test_\w+\.py", path)
        assert re.fullmatch(r"[0-9a-f]{64}", item["sha256"])
        for name, counts in item["functions"].items():
            assert re.fullmatch(r"test_\w+", name)
            assert counts.keys() <= set(audit.STATUSES)
            assert all(type(n) is int and n > 0 for n in counts.values())
            functions += 1
            totals.update(counts)
    assert functions == 2914
    assert totals == data["totals"] == {"passed": 5707, "skipped": 65}
    index = audit.INDEX.read_text()
    matrix = (audit.HERE / "CASES.md").read_text()
    assert audit.matrix(index, data) == matrix
    rows = list(audit.linked(index, data))
    assert len(rows) == len({r[0] for r in rows}) == 182
    assert sum(not missing and not t["skipped"] for _, _, t, missing in rows) == 130
    assert sum(not t["passed"] for _, _, t, _ in rows) == 11
    assert sum(bool(t["skipped"]) for _, _, t, _ in rows) == 34
    assert sum(bool(missing) for _, _, _, missing in rows) == 26


@pytest.mark.parametrize("error", ["ambiguous", "mismatch", "bad_name"])
def test_invalid_observations_are_rejected(tmp_path, monkeypatch, error):
    monkeypatch.setattr(audit.subprocess, "check_output", lambda *args, **kwargs: "")
    status = "<error/><skipped/>" if error == "ambiguous" else ""
    name = "test_bad/file" if error == "bad_name" else "test_thing"
    doc = tmp_path / "suite.xml"
    doc.write_text(
        '<testsuites><testsuite tests="5" errors="0" failures="0" skipped="0">'
        f'<testcase classname="tests.unit.test_x" name="{name}">{status}</testcase>'
        "</testsuite></testsuites>"
    )
    reason = {"ambiguous": "Ambiguous", "mismatch": "count mismatch", "bad_name": "Unexpected"}
    with pytest.raises(ValueError, match=reason[error]):
        audit.summary(tmp_path, doc)
