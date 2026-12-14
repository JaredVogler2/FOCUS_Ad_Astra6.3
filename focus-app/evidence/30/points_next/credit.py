"""Explain recurring deliveries without giving a job any standing dispatch value."""

import json
from decimal import Decimal
from fractions import Fraction
from hashlib import sha256
from pathlib import Path

from tools.scoring_lab.joint import Share
from tools.scoring_lab.precedence_credit import explain, shared_credit

from .joint_study import dollars, tenths

ROOT = Path(__file__).parent


def report():
    raw = (ROOT / "recurring.json").read_bytes()
    archive = json.loads(raw)
    rows = archive["rows"]

    def jobs(row):
        return frozenset(row["first"] + row["second"])

    scores = {jobs(row): Fraction(row["period"]) for row in rows}
    if (
        len(scores) != len(rows)
        or archive["gate"]["predecessor"] != "G"
        or archive["gate"]["successor"] != "A"
        or archive["adopted"]
        or not archive["synthetic"]
    ):
        raise ValueError("UNSUPPORTED_FIXTURE")
    histories = []
    for row in rows:
        done = jobs(row)
        needs = {k: frozenset("G" if k == "A" else "") for k in done}
        comparisons = {}
        for name, fn in (("ordered", explain), ("shared", shared_credit)):
            result = fn(done, needs, scores)
            view = tenths(
                {k: Share(v, Fraction()) for k, v in result.shares.items()}, Decimal(row["display"])
            )
            comparisons[name] = {
                "exact": {k: str(v) for k, v in result.shares.items()},
                "display": view,
                "orders": result.orders,
                "states": result.states,
            }
        histories.append(
            {
                "first": row["first"],
                "second": row["second"],
                "next_plan": row["next_plan"],
                "period": row["display"],
                "loss": dollars(Fraction(row["terminal_delta"])),
                "first_loss": dollars(Fraction(row["first_delta"])),
                "second_loss": dollars(Fraction(row["second_delta"])),
                "wrong_sum": dollars(Fraction(row["summed_delta"])),
                "planned": int(row["planned"]),
                "expected": int(row["expected"]),
                "extra": int(row["extra"]),
                **comparisons,
            }
        )
    return {
        "synthetic": True,
        "adopted": False,
        "source_sha256": sha256(raw).hexdigest(),
        "histories": histories,
    }


if __name__ == "__main__":
    print(json.dumps(report(), indent=2, sort_keys=True))
