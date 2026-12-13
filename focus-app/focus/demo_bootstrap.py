"""Validate the packaged demo inputs and rotate only a marked synthetic journal."""

import re
from pathlib import Path
from tempfile import mkdtemp

from focus.clock import FIXTURE_CLOCK
from focus.commands import _guard, _Parser
from focus.config import load_settings
from focus.data.datasets import FixtureDatasetReader
from focus.data.registry import planning_datasets

_DEMO = "manufacturing_demo"
_MARKER = ".focus-demo-v1"
_TAG = b"FOCUS synthetic journal v1\nmanufacturing_demo\nSITE=DEMO;PROGRAM=787\n"


def _local(path: Path) -> bool:
    return not (path.is_symlink() or path.is_junction())


def _owned(folder: Path) -> bool:
    marker = folder / _MARKER
    if not _local(marker) or not marker.is_file() or marker.stat().st_size != len(_TAG):
        return False
    if marker.read_bytes() != _TAG:
        return False
    for entry in folder.iterdir():
        if entry == marker:
            continue
        if (
            not _local(entry)
            or not entry.is_dir()
            or not re.fullmatch(r"[0-9a-f]{64}(?:\.lock)?", entry.name)
        ):
            return False
        pattern = (
            "writer" if entry.suffix == ".lock" else r"HEAD|[0-9a-f]{64}\.(?:json|headers|display|rows)"
        )
        if any(
            not _local(p) or not p.is_file() or not re.fullmatch(pattern, p.name)
            for p in entry.iterdir()
        ):
            return False
    return True


@_guard
def cli_bootstrap(argv):
    parser = _Parser("demo-bootstrap")
    parser.add_argument("--scenario", default=_DEMO, choices=(_DEMO,))
    parser.add_argument("--reset", action="store_true")
    args = parser.parse_args(argv)
    cfg = load_settings()
    if (
        cfg.mode != "fixture"
        or cfg.sql_host
        or cfg.scenario_id != _DEMO
        or cfg.scope_key != "SITE=DEMO;PROGRAM=787"
    ):
        return {"status": "invalid", "code": "LOCAL_DEMO_REQUIRED"}
    # The derived data is produced by acquisition. Observation feeds are separate.
    reader = FixtureDatasetReader(clock=FIXTURE_CLOCK, scope_key=cfg.scope_key)
    inputs = cfg.app_root / "fixtures" / "inputs" / _DEMO
    verified = 0
    for spec in planning_datasets():
        if spec.layer == "DERIVED":
            continue
        if not reader.capture(spec, inputs, FIXTURE_CLOCK.now()).captured:
            return {"status": "invalid", "code": "DEMO_INPUT_INVALID", "dataset": spec.name}
        verified += 1
    folder = cfg.runtime_dir / _DEMO
    backup = None
    try:
        # Offline maintenance only. Do not move signing keys, neighboring
        # scenarios, config, or an existing journal we did not initialize.
        if not _local(cfg.runtime_dir) or not _local(folder):
            return {"status": "invalid", "code": "UNOWNED_DEMO_RUNTIME"}
        folder.mkdir(mode=0o700, parents=True, exist_ok=True)
        if any(folder.iterdir()):
            if not _owned(folder):
                return {"status": "invalid", "code": "UNOWNED_DEMO_RUNTIME"}
            if args.reset:
                backup = Path(mkdtemp(dir=cfg.runtime_dir, prefix=".demo-backup-"))
                folder.rename(backup / _DEMO)
                folder.mkdir(mode=0o700)
        marker = folder / _MARKER
        if not marker.exists():
            with marker.open("xb") as handle:
                handle.write(_TAG)
    except OSError:
        return {
            "status": "unavailable",
            "code": "DEMO_RUNTIME_UNAVAILABLE",
            "backup": backup.name if backup else None,
        }
    return {
        "status": "ok",
        "scenario": _DEMO,
        "verified_datasets": verified,
        "backup": backup.name if backup else None,
        # No signed incumbent artifacts are bundled. Acquisition resolves
        # prior plans from the journal's accepted heads, never from raw files.
        "imported_incumbents": 0,
    }


@_guard
def cli_run(argv):
    """Prepare and publish a local synthetic shift without rotating prior evidence."""
    from focus.pipeline_cli import command

    _Parser("demo-run").parse_args(argv)
    prepared = cli_bootstrap([])
    if prepared["status"] != "ok":
        return prepared
    return command(
        [
            "--key",
            "manufacturing-demo-plan",
            "--role",
            "all",
            "--max-moves",
            "0",
            "--solver",
            "off",
            "--budget-seconds",
            "60",
        ]
    )
