"""Run the scoped FINAL checks, with exit codes identical to focus.cli validate."""

import sys
from pathlib import Path

if __name__ == "__main__":
    sys.path.insert(0, str(Path(__file__).resolve().parents[1]))
    from focus.cli import main

    raise SystemExit(main(["validate", *sys.argv[1:]]))
