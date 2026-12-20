"""A catalog inventory test. It makes no behavioral or release claims."""

import re
from pathlib import Path

APP = Path(__file__).resolve().parents[2]
INDEX = APP / "docs/execution/SYNTHETIC_INDEX.md"
CATALOG = APP.parent / "docs/reference/13_ACCEPTANCE_CATALOG.md"


def test_all_requirements_and_cases_resolve():
    source = CATALOG.read_text().splitlines()
    requirements = {}
    cases = {}
    for line, text in enumerate(source, 1):
        if text.startswith("| C"):
            key, name, _, references = (x.strip() for x in text.strip("|").split("|"))
            assert key not in requirements
            requirements[key] = (line, name, references.split(", "))
        elif text.startswith("- **A"):
            key, stages = text.split("**")[1].split(" · ")
            assert key not in cases
            cases[key] = (line, stages.split(" (")[0])
    assert set(requirements) == {f"C{i:02}" for i in range(1, 71)}
    assert len(cases) >= 182
    seen = set()
    for row in INDEX.read_text().splitlines():
        match = re.search(
            r"\[([AC]\d+)\]\(../../../docs/reference/13_ACCEPTANCE_CATALOG.md#L(\d+)\)", row
        )
        if not match:
            continue
        key, line = match.groups()
        assert key not in seen
        seen.add(key)
        cells = [x.strip() for x in row.strip("|").split("|")]
        if key.startswith("C"):
            refs = re.findall(r"\[(A\d+)\]\(#a\d+\)", cells[2])
            assert (int(line), cells[1], refs) == requirements[key]
            assert set(refs) <= cases.keys()
            assert cells[2] == ", ".join(f"[{k}](#{k.lower()})" for k in refs)
        else:
            assert f'<a name="{key.lower()}"></a>' in cells[0]
            assert (int(line), cells[1]) == cases[key]
            assert len(cells) == 6 and cells[-1]
            for cell, prefixes in zip(
                cells[2:5],
                [
                    ("focus/", "tools/", "native/", "sql/programmability/"),
                    ("tests/", "sql/tests/"),
                    ("evidence/",),
                ],
                strict=True,
            ):
                paths = re.findall(r"\]\(\.\./\.\./([^)]+)\)", cell)
                assert paths, key
                for path in paths:
                    assert path.startswith(prefixes) and (APP / path).is_file(), (key, path)
    assert seen == requirements.keys() | cases.keys()
