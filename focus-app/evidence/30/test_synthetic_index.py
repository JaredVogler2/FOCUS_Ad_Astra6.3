"""A catalog inventory test. It makes no behavioral or release claims."""

import re
from pathlib import Path

APP = Path(__file__).resolve().parents[2]
INDEX = APP / "docs/execution/SYNTHETIC_INDEX.md"
CATALOG = APP.parent / "docs/reference/13_ACCEPTANCE_CATALOG.md"


CORRECTIONS = (
    APP / "docs/execution/spec_conflicts/corrections/docs_reference_13_ACCEPTANCE_CATALOG_md.md"
)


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
    changes = CORRECTIONS.read_text().splitlines()
    additions = set(re.findall(r"\*\*(A\d+) · ", "\n".join(changes))) - cases.keys()
    assert additions == {"A148"}
    assert "A148 · 31" in changes[15] and "R13a-05" in changes[15]
    cases["A148"] = (16, "31")
    for key, (n, ruling, links) in {
        "C31": (13, "R13a-01", "A60, A62, A63"),
        "C39": (13, "R13a-01", "A56, A60"),
        "C52": (13, "R13a-01", "A57, A58, A59, A60, A84, A131"),
        "C56": (14, "P29-12", "A87, A167, A168"),
        "C57": (16, "R13a-05", "A87, A148"),
    }.items():
        assert ruling in changes[n - 1] and links in changes[n - 1]
        requirements[key] = (*requirements[key][:2], links.split(", "))
    for key, n, stages in (("A136", 44, "30"), ("A212", 52, "06, 14")):
        assert f"{key} · {stages}" in changes[n - 1]
        cases[key] = (cases[key][0], stages)
    seen = set()
    for row in INDEX.read_text().splitlines():
        match = re.search(
            r"\[([AC]\d+)\]\((?:../../../docs/reference/13_ACCEPTANCE_CATALOG.md"
            r"|spec_conflicts/corrections/docs_reference_13_ACCEPTANCE_CATALOG_md.md)#L(\d+)\)",
            row,
        )
        if not match:
            continue
        key, line = match.groups()
        assert key not in seen
        assert ("spec_conflicts/" in match[0]) == (key in additions)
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
                    filename, mark, anchor = path.partition("#")
                    assert path.startswith(prefixes) and (APP / filename).is_file(), (key, path)
                    if mark:
                        assert anchor == key.lower()
                        assert f'<a name="{anchor}"></a>' in (APP / filename).read_text()
    assert seen == requirements.keys() | cases.keys()
