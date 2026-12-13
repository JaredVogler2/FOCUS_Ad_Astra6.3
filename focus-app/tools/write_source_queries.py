"""Generate the SQL application input projections. --check never writes."""

import argparse
import sys
from pathlib import Path

ROOT = Path(__file__).resolve().parents[1]
if __name__ == "__main__":
    sys.path.insert(0, str(ROOT))


def generate(directory: Path, *, check: bool) -> int:
    from focus.data.registry import REGISTRY
    from focus.data.sql import reference_query

    expected = {}
    for spec in REGISTRY.values():
        if spec.layer == "DERIVED":
            continue
        family = "source_inputs" if spec.layer == "SOURCE" else "landing"
        path = directory / family / f"{spec.name}.sql"
        expected[path] = reference_query(spec).encode("utf-8")
    changed = []
    for path, sql in sorted(expected.items()):
        if path.is_file() and path.read_bytes() == sql:
            continue
        if check:
            changed.append(path)
        else:
            path.parent.mkdir(parents=True, exist_ok=True)
            path.write_bytes(sql)
    for family in ("source_inputs", "landing"):
        changed.extend(sorted(set((directory / family).glob("*.sql")) - expected.keys()))
    for path in changed:
        print(f"Stale or unexpected source query {path.relative_to(directory)}", file=sys.stderr)
    return int(bool(changed))


def main() -> int:
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("--check", action="store_true")
    return generate(ROOT / "queries", check=parser.parse_args().check)


if __name__ == "__main__":
    raise SystemExit(main())
