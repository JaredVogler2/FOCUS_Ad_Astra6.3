"""Use the paired placement harness with only the ledger changed."""

import json
import os
import resource
import subprocess
import sys
from importlib.util import module_from_spec, spec_from_file_location
from pathlib import Path
from tempfile import TemporaryDirectory

base = "c81bb154b2cf80e926c3a3d5842c39cc840ef723"
harness = Path(__file__).resolve().parents[1] / "placement" / "compare.py"
spec = spec_from_file_location("paired_placement", harness)
paired = module_from_spec(spec)
spec.loader.exec_module(paired)
paired.BASE = base


def main():
    if os.environ.get("PYTHONHASHSEED") != "42":
        raise SystemExit("Set PYTHONHASHSEED=42")
    resource.setrlimit(resource.RLIMIT_AS, (900 << 20, 900 << 20))
    with TemporaryDirectory() as folder:
        root = Path(folder).resolve()
        paired.inputs(root)
        for file in paired.FILES:
            (root / "after" / file).write_bytes((root / file).read_bytes())
        subprocess.run(
            ["git", "apply", str(Path(__file__).with_name("trial.diff").resolve())],
            cwd=root / "after",
            check=True,
        )
        sys.path.insert(0, str(root))
        print(json.dumps(paired.run(root), indent=2, sort_keys=True))


if __name__ == "__main__":
    main()
