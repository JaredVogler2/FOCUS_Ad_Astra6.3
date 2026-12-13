"""Keep display decisions in API responses, including unknown money."""

import re
from pathlib import Path

ROOT = Path("focus/web")


def test_no_hardcoded_truths():
    sources = [*ROOT.glob("templates/*.html"), *ROOT.glob("static/js/**/*.js")]
    assert len(sources) > 30
    for path in sources:
        source = path.read_text()
        assert not re.search(r"""(["'])(Ready|100|optimal)\1""", source), path
        if "views" in path.parts:
            assert ".innerHTML" not in source
            assert "localStorage" not in source
    common = (ROOT / "static/js/views/common.js").read_text()
    for formatter in ("fmtMoneyOrUnknown", "fmtRational", "fmtMinutes", "fmtStatus", "fmtUtcAsSite"):
        assert formatter in common


def test_unknown_money_never_zero():
    scripts = list(ROOT.glob("static/js/views/*.js"))
    callers = [p for p in scripts if "fmtMoneyOrUnknown" in p.read_text()]
    assert len(callers) >= 3
    for path in callers:
        assert not re.search(r"fmtMoneyOrUnknown\([^)]*(?:\?\?|\|\|)\s*0", path.read_text())
        assert '"$0"' not in path.read_text()
