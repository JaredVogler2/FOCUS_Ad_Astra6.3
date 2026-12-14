"""Run the 50-aircraft dated SQL experiment, including the early team board."""

import argparse
import json
from pathlib import Path
from time import perf_counter_ns

from focus.config import load_settings
from focus.data.scale_fixture import SEED
from focus.policy import load_policy_set
from focus.simulation.benchmark import _measure
from focus.simulation.benchmark_failures import Progress, write_failure
from focus.simulation.benchmark_receipts import write_receipt


def main():
    parser = argparse.ArgumentParser(description=__doc__)
    profile = parser.add_mutually_exclusive_group(required=True)
    profile.add_argument("--dated-demo", choices=["true"])
    profile.add_argument("--cs722", choices=["reduced", "full"])
    parser.add_argument("--binary-source", action="store_true")
    parser.add_argument("--resident-app", action="store_true")
    parser.add_argument("--engine", choices=["native", "python"], default="native")
    parser.add_argument("--out", type=Path, required=True)
    parser.set_defaults(
        seed=SEED,
        workload="dated-demo",
        solver="off",
        max_moves=0,
        max_repairs=None,
        budget_seconds=None,
        runtime_limit=900,
        suite="pipeline",
        observe_board=True,
    )
    args = parser.parse_args()
    if args.cs722:
        args.workload = "dated-722-demo" if args.cs722 == "reduced" else "dated-722"
    args.out.mkdir(parents=True, exist_ok=True)
    args.progress = Progress(args.out / "progress.json")
    target = args.out / (args.engine + ".json")
    started = perf_counter_ns()
    try:
        doc = _measure(args, 50)
        if any("executable_board" not in s for s in doc["samples"]):
            raise ValueError("BOARD_NOT_OBSERVED")
        result = write_receipt(doc, target)
    except Exception as exc:  # noqa: BLE001 - retain bounded failure codes only
        write_failure(args, 50, exc, target, started, load_policy_set(load_settings({})))
        raise SystemExit("Incomplete trial. See " + str(target.with_suffix(".failure.json"))) from None
    print(json.dumps(result))


if __name__ == "__main__":
    main()
