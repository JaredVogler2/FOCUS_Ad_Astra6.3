"""Forward arguments and exit status to the FOCUS rates build command."""

import sys
from pathlib import Path

if __name__ == "__main__":
    sys.path.insert(0, str(Path(__file__).resolve().parents[1]))
    from focus.cli import main

    raise SystemExit(main(["rates", "build", *sys.argv[1:]]))
