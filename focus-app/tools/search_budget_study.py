"""Measure full solves on sealed synthetic fleets and emit the open DEC-34 proposal."""

import argparse
import os
import sys
from itertools import product
from pathlib import Path
from tempfile import NamedTemporaryFile

if __name__ == "__main__":
    sys.path.insert(0, str(Path(__file__).resolve().parents[1]))

from focus.codec import canonical_bytes
from focus.simulation.budget_study import PURPOSES, SEED, Fleet, study


def _items(value):
    items = tuple(s.strip() for s in value.split(","))
    if not all(items) or len(set(items)) != len(items):
        raise argparse.ArgumentTypeError("Expected distinct comma-separated values")
    return items


def _integers(value):
    values = tuple(int(item) for item in _items(value))
    if any(v < 0 or v >= 2**31 for v in values):
        raise argparse.ArgumentTypeError("Expected nonnegative integers below 2^31")
    return values


def main(argv=None):
    parser = argparse.ArgumentParser(description=__doc__, allow_abbrev=False)
    parser.add_argument("--fleets", type=_items, default="demo,scale_51,scale_100")
    parser.add_argument("--purposes", type=_items, default=PURPOSES)
    parser.add_argument("--budgets", type=_integers, default="30,60,120", help="Whole seconds")
    parser.add_argument("--moves", type=_integers, default="0,3,10")
    parser.add_argument("--repairs", type=_integers, default="0")
    parser.add_argument("--shape", choices=("template", "production"), default="template")
    parser.add_argument("--aircraft", type=_integers, help="Sizes for --fleets rotating_fleets")
    parser.add_argument(
        "--seeds",
        type=_integers,
        help="Cross each size with these seeds (rotating default 2601027,2601028,2601029)",
    )
    parser.add_argument("--rates", choices=("owner", "flat"), default="owner")
    parser.add_argument("--workers", type=int, default=1, help="Independent fleet/purpose processes")
    parser.add_argument("--out", type=Path, required=True, help="New report file")
    parser.add_argument(
        "--checkpoint",
        type=Path,
        help="Private serial study journal. Reuse the same path after interruption.",
    )
    args = parser.parse_args(argv)
    if args.checkpoint and args.checkpoint.resolve() == args.out.resolve():
        parser.error("Checkpoint and report must use different paths")
    if args.workers < 1 or 0 in args.budgets or not set(args.purposes) <= set(PURPOSES):
        parser.error("Invalid workers, budgets or purposes")
    if args.out.exists():
        parser.error("Output file exists")
    names = args.fleets
    seeds = args.seeds
    if names == ("rotating_fleets",):
        prefix = "production" if args.shape == "production" else "scale"
        names = tuple(f"{prefix}_{n}" for n in (args.aircraft or (50,)))
        if not seeds:
            seeds = (SEED, SEED + 1, SEED + 2)
    elif args.aircraft:
        parser.error("Use --fleets rotating_fleets with --aircraft")
    if any(Fleet(name).shape != args.shape for name in names):
        parser.error(
            "FLEET_SHAPE_MISMATCH: use --fleets rotating_fleets or matching explicit fleet names"
        )
    if seeds:
        fleets = tuple(Fleet(*spec) for spec in product(names, seeds))
    else:
        # Distinct template seeds avoid testing a size sweep of one prefix.
        templates = (name for name in names if name != "demo")
        by_name = {name: SEED + i for i, name in enumerate(templates)}
        fleets = tuple(Fleet(name, by_name.get(name, SEED)) for name in names)
    try:
        report = study(
            fleets=fleets,
            purposes=args.purposes,
            budgets=args.budgets,
            moves=args.moves,
            repairs=args.repairs,
            rates=args.rates,
            workers=args.workers,
            checkpoint_path=args.checkpoint,
        )
    except ValueError as exc:
        parser.error(str(exc))
    args.out.parent.mkdir(parents=True, exist_ok=True)
    # Link a fully flushed report without replacing a competing writer's file.
    with NamedTemporaryFile(dir=args.out.parent, delete_on_close=False) as stream:
        stream.write(canonical_bytes(report))
        stream.flush()
        os.fsync(stream.fileno())
        stream.close()
        os.link(stream.name, args.out)
    print(
        canonical_bytes(
            {
                "synthetic": True,
                "out": str(args.out),
                "runs": len(report["runs"]),
                "elapsed_ms": report["elapsed_ms"],
                "decision": report["decision"],
            }
        ).decode()
    )
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
