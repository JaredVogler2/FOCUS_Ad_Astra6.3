"""The domain must import on CPython without access to site packages."""

import subprocess
import sys
from pathlib import Path

ROOT = Path(__file__).resolve().parents[2]


def test_domain_import_is_pure():
    # SJ-07 keeps this gate separate from the app's web-aware import probe.
    # Remember attempted imports even if a module handles ImportError.
    probe = """
import importlib
import sys
import sysconfig

# ZoneInfo reads platform paths through a generated stdlib module.
sysconfig.get_paths()

class PureModules:
    def find_spec(self, fullname, path, target=None):
        root = fullname.partition(".")[0]
        if root in {"sqlite3", "_sqlite3"} or (root not in sys.stdlib_module_names and root != "focus"):
            attempted.add(fullname)
        if fullname.startswith(("focus.engine", "focus.web", "focus.data", "focus.validation")):
            attempted.add(fullname)

attempted = set()
sys.meta_path.insert(0, PureModules())
for name in (
    "domain", "codec", "ids", "timebase", "money", "reasons",
    "contracts.runs", "contracts.services", "contracts.planning", "contracts.events", "contracts.evaluation",
):
    importlib.import_module("focus." + name)
if attempted:
    raise RuntimeError(sorted(attempted))
"""
    subprocess.run(
        [sys.executable, "-B", "-E", "-s", "-S", "-c", probe],
        cwd=ROOT,
        check=True,
        timeout=10,
    )
