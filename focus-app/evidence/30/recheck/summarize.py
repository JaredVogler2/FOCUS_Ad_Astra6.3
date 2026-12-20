"""Reduce one local, synthetic pytest JUnit file without exposing property values or parameters."""

import argparse
import json
import re
import subprocess
from collections import Counter, defaultdict
from hashlib import sha256
from pathlib import Path
from xml.etree import ElementTree

HERE = Path(__file__).resolve().parent
INDEX = HERE.parents[2] / "docs/execution/SYNTHETIC_INDEX.md"
CASES = re.compile(r'<a name="a\d+"></a>\[(A\d+)\]')
STATUSES = ("passed", "failure", "error", "skipped")


def summary(root, path):
    def git(*args):
        return subprocess.check_output(["git", *args], cwd=root, text=True).strip()

    if git("status", "--porcelain"):
        raise ValueError("Clean test checkout required")
    (suite,) = ElementTree.fromstring(path.read_bytes()).findall("testsuite")
    results = defaultdict(lambda: defaultdict(Counter))
    totals = Counter()
    for test in suite.findall("testcase"):
        module = test.attrib["classname"]
        name = test.attrib["name"].partition("[")[0]
        if not re.fullmatch(r"tests(?:\.\w+)+", module) or not re.fullmatch(r"test_\w+", name):
            raise ValueError("Unexpected test identifier")
        states = [k for k in STATUSES[1:] if test.find(k) is not None]
        if len(states) > 1:
            raise ValueError("Ambiguous test result")
        status = states[0] if states else "passed"
        results[module.replace(".", "/") + ".py"][name][status] += 1
        totals[status] += 1
    keys = {
        "tests": totals.total(),
        "failures": totals["failure"],
        "errors": totals["error"],
        "skipped": totals["skipped"],
    }
    if not totals or any(int(suite.attrib[key]) != n for key, n in keys.items()):
        raise ValueError("JUnit count mismatch")
    files = {
        filename: {"sha256": sha256((root / filename).read_bytes()).hexdigest(), "functions": functions}
        for filename, functions in results.items()
    }
    return {
        "version": 1,
        "synthetic": True,
        "commit": git("rev-parse", "HEAD"),
        "junit_sha256": sha256(path.read_bytes()).hexdigest(),
        "seconds": suite.attrib["time"],
        "totals": totals,
        "files": files,
    }


def linked(index, report):
    """File coverage only. Projecting a passing file count to a case verdict would be unsafe."""
    for line in index.splitlines():
        if not (found := CASES.search(line)):
            continue
        paths = sorted(set(re.findall(r"\]\(\.\./\.\./((?:tests|sql/tests)/[^)]+)\)", line)))
        if not paths:
            raise ValueError("Missing references")
        totals = Counter()
        missing = []
        for path in paths:
            entry = report["files"].get(path)
            if entry is None:
                missing.append(path)
                continue
            for counts in entry["functions"].values():
                totals.update(counts)
        yield found[1], paths, totals, missing


def matrix(index, report):
    header = [
        "# Catalog test observations",
        "",
        f"Partial synthetic recheck on [clean {report['commit'][:7]}](results.json). Every row counts all invocations in the case’s linked test files. Shared files recur. Do not sum rows or infer that every assertion of a case passed. See the [scope and limitations](README.md).",
        "",
        "| Case | Files seen / linked | Passed | Failed or errored | Skipped | Linked files outside run |",
        "| --- | ---: | ---: | ---: | ---: | --- |",
    ]
    for case, paths, totals, missing in linked(index, report):
        link = f"[{case}](../../../docs/execution/SYNTHETIC_INDEX.md#{case.lower()})"
        absent = ", ".join(f"[{Path(p).name}](../../../{p})" for p in missing) or "—"
        header.append(
            f'| <a name="{case.lower()}"></a>{link} | {len(paths) - len(missing)} / {len(paths)} | {totals["passed"]} | {totals["failure"] + totals["error"]} | {totals["skipped"]} | {absent} |'
        )
    return "\n".join(header) + "\n"


def render(report):
    """Keep one compact row per test module for easier evidence diffs."""
    items = dict(report)
    files = items.pop("files")
    header = json.dumps(items, sort_keys=True, indent=2)[:-2]
    rows = [f"    {json.dumps(k)}: {json.dumps(v, sort_keys=True)}" for k, v in sorted(files.items())]
    return header + ',\n  "files": {\n' + ",\n".join(rows) + "\n  }\n}\n"


if __name__ == "__main__":
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("checkout", type=Path, help="Clean focus-app/ used to run pytest")
    parser.add_argument("junit", type=Path)
    parser.add_argument("out", type=Path, help="New report directory")
    args = parser.parse_args()
    report = summary(args.checkout, args.junit)
    args.out.mkdir()
    (args.out / "results.json").write_text(render(report))
    (args.out / "CASES.md").write_text(matrix(INDEX.read_text(), report))
