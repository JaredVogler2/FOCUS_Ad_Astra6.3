"""Measure full solves on sealed synthetic fleets and emit the open DEC-34 proposal."""

import argparse
import sys
from itertools import product
from pathlib import Path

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
    parser.add_argument("--seeds", type=_integers, help="Cross every fleet with these seeds")
    parser.add_argument("--rates", choices=("owner", "flat"), default="owner")
    parser.add_argument("--workers", type=int, default=1, help="Independent fleet/purpose processes")
    parser.add_argument("--out", type=Path, required=True, help="New report file")
    args = parser.parse_args(argv)
    if args.shape == "production":
        parser.error("SHAPE_NOT_AVAILABLE")
    if args.workers < 1 or 0 in args.budgets or not set(args.purposes) <= set(PURPOSES):
        parser.error("Invalid workers, budgets or purposes")
    if args.out.exists():
        parser.error("Output file exists")
    names = args.fleets
    if names == ("rotating_fleets",):
        names = tuple(f"scale_{n}" for n in (args.aircraft or (10, 25, 50)))
    elif args.aircraft:
        parser.error("Use --fleets rotating_fleets with --aircraft")
    if args.seeds:
        fleets = tuple(Fleet(*spec) for spec in product(names, args.seeds))
    else:
        # Distinct template seeds avoid testing a size sweep of one prefix.
        templates = (name for name in names if name != "demo")
        seeds = {name: SEED + i for i, name in enumerate(templates)}
        fleets = tuple(Fleet(name, seeds.get(name, SEED)) for name in names)
    try:
        report = study(
            fleets=fleets,
            purposes=args.purposes,
            budgets=args.budgets,
            moves=args.moves,
            repairs=args.repairs,
            rates=args.rates,
            workers=args.workers,
        )
    except ValueError as exc:
        parser.error(str(exc))
    args.out.parent.mkdir(parents=True, exist_ok=True)
    with args.out.open("xb") as stream:
        stream.write(canonical_bytes(report))
    print(
        canonical_bytes(
            {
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
