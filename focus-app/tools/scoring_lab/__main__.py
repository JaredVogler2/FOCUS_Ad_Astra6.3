"""Synthetic scoring studies and owner review, outside the production application."""

import argparse
import json
import sqlite3
from datetime import date
from pathlib import Path

import yaml

from tools.scoring_lab.axioms import evaluate
from tools.scoring_lab.best_response import equilibrium_specs
from tools.scoring_lab.candidates import candidates
from tools.scoring_lab.decision import preregister, report
from tools.scoring_lab.environment import environments
from tools.scoring_lab.experiments import load_spec, simulate
from tools.scoring_lab.metrics import calculate
from tools.scoring_lab.report import LABEL, axiom_report, encode, private_path, write


class Parser(argparse.ArgumentParser):
    def error(self, message):
        raise ValueError("INVALID_ARGUMENTS")


def _parse(argv):
    parser = Parser(description=__doc__, allow_abbrev=False)
    commands = parser.add_subparsers(dest="operation", required=True)
    for key in (
        "axioms",
        "simulate",
        "twins",
        "rescore",
        "metrics",
        "best-response",
        "decide",
        "retro",
        "pilot-week",
    ):
        cmd = commands.add_parser(key, allow_abbrev=False)
        if key in {"simulate", "twins"}:
            cmd.add_argument("--spec", required=True, type=Path)
            cmd.add_argument("--workers", type=int, default=1)
            cmd.add_argument("--rerun", action="store_true")
            cmd.add_argument(
                "--work-guard-seconds",
                type=int,
                help="Offline trial only. Retain configured moves and repairs with a longer monotonic safety stop.",
            )
            cmd.add_argument("--reduced-diagnostic", action="store_true")
            cmd.add_argument("--out", type=Path, default=Path("runtime/scoring_lab"))
            continue
        cmd.add_argument("--out", type=Path, required=key != "rescore")
        if key in {"axioms", "rescore", "metrics", "best-response"}:
            cmd.add_argument("--candidates", default="all")
            if key != "axioms":
                cmd.add_argument(
                    "--twins" if key == "best-response" else "--facts",
                    dest="facts",
                    required=True,
                    type=Path,
                )
                cmd.add_argument("--env", default="all")
        elif key == "decide":
            cmd.add_argument("--prereg", required=True, type=Path)
            cmd.add_argument("--metrics", required=True, type=Path)
        elif key == "retro":
            cmd.add_argument("--from", dest="start", type=date.fromisoformat, required=True)
            cmd.add_argument("--to", dest="end", type=date.fromisoformat, required=True)
        else:
            cmd.add_argument("--week", required=True)
            cmd.add_argument("--ratings", required=True, type=Path)
    return parser.parse_args(argv)


def _command(args):
    op = args.operation
    if op in ("retro", "pilot-week"):
        private_path(args.out)
        # Phase 4 onward requires the private, company-only evaluation reader.
        raise FileNotFoundError("PRIVATE_STUDY_UNAVAILABLE")
    if op in ("simulate", "twins"):
        rows = simulate(
            load_spec(args.spec),
            args.out,
            args.workers,
            reduced=args.reduced_diagnostic,
            rerun=args.rerun,
            work_guard_seconds=args.work_guard_seconds,
        )
        return {
            "runs": len(rows),
            "rerun_requested": args.rerun,
            "replays_verified": sum(r["rerun_verified"] for r in rows),
            "validated_plans": sum(r["audit"]["plans"] for r in rows),
            "facts_sha": [r["facts_sha"] for r in rows],
            "reduced_diagnostic": args.reduced_diagnostic,
            "work_guard_seconds": args.work_guard_seconds,
        }
    if op == "decide":
        raw = json.loads((args.metrics / "metrics.json").read_bytes())
        if raw.get("synthetic") is not True or not raw.get("metrics"):
            raise ValueError("NO_METRICS")
        result = report(args.out, raw["metrics"], preregister(args.prereg))
        return {"recommendation": result["recommendation"], "policy_changed": False}
    if args.candidates != "all" and not set(args.candidates.split(",")) <= {
        name for c in candidates() for name in (c.family, c.id)
    }:
        raise ValueError("UNKNOWN_CANDIDATE")
    selected = tuple(
        c
        for c in candidates()
        if args.candidates == "all"
        or c.family in args.candidates.split(",")
        or c.id in args.candidates.split(",")
    )
    if not selected:
        raise ValueError("UNKNOWN_CANDIDATE")
    if op == "axioms":
        result = evaluate(selected)
        axiom_report(args.out, result)
        if result["status"] != "ok":
            raise ValueError("AXIOM_MISMATCH")
        return {"variants": len(selected), "control_matched": True}
    options = tuple(e for e in environments() if args.env in ("all", e.name))
    if not options:
        raise ValueError("INVALID_ENVIRONMENT")
    data = calculate(args.facts, selected, options)
    if not data["metrics"]:
        raise ValueError("NO_MEASURABLE_TEAM_SHIFTS")
    out = args.out or args.facts / "rescore"
    if op != "best-response":
        write(out / "metrics.json", {"metrics": data["metrics"], "inputs": data["inputs"]})
    specs = []
    for spec in equilibrium_specs(data["responses"]):
        name = "ex3b_" + "_".join(spec["archetypes"]) + ".yaml"
        specs.append(name)
        write(out / name, yaml.safe_dump(spec, sort_keys=False))
    write(
        out / "best_response.json",
        {"rows": data["responses"], "inputs": data["inputs"], "ex3b_specs": specs},
    )
    return {
        "metric_rows": len(data["metrics"]),
        "response_rows": len(data["responses"]),
        "runs": len(data["inputs"]),
    }


def main(argv=None):
    result = {"synthetic": True, "label": LABEL}
    try:
        args = _parse(argv)
        result.update(_command(args))
    except (OSError, sqlite3.Error, ImportError):
        result.update(status="unavailable", code="DATA_UNAVAILABLE")
        code = 3
    except (ValueError, KeyError, TypeError, ArithmeticError, yaml.YAMLError) as exc:
        reason = str(exc)
        if not reason.isupper() or not reason.replace("_", "").isalnum() or len(reason) > 60:
            reason = "INVALID_INPUT"
        code = (
            2
            if reason
            in {
                "RETRO_PARITY_FAILED",
                "AXIOM_MISMATCH",
                "LAB_CACHE_MISMATCH",
                "FACTS_SHA_MISMATCH",
                "UNVALIDATED_SIMULATION",
            }
            else 1
        )
        result.update(status="failed" if code == 2 else "invalid", code=reason)
    else:
        result["status"] = "ok"
        code = 0
    print(encode(result).decode())
    return code


if __name__ == "__main__":
    raise SystemExit(main())
