"""Recompute the review's budget arithmetic and SR-01 examples. No pipeline is run."""
from decimal import Decimal, ROUND_HALF_UP
import json
from pathlib import Path


def main():
    root = Path(__file__).resolve().parents[3]
    policy = json.loads((root / "fixtures/policies/rebuild-v1.json").read_text())["values"]
    steps = policy["pipeline.step_budget_seconds"]["value"]
    intake = steps["stage_sources"] + steps["acquire_admit"]
    scheduling = steps["schedule_executable"]
    validation = steps["validate_executable"]
    publication = steps["stage_readback_executable"] + steps["sign_accept_executable"]
    goal = 15 * 60
    limit = policy["pipeline.pre_shift_budget_minutes"]["value"] * 60
    checked = intake + scheduling + validation
    accepted = checked + publication
    assert accepted == sum(steps.values())
    assert (intake, checked, accepted, limit) == (420, 900, 1080, 1200)
    print("Policy targets, seconds (not measured)")
    print(f"Intake {intake}, schedule {scheduling}, validate {validation}, publish {publication}")
    print(f"Through validation {checked}, through acceptance {accepted}, D-28 margin {limit-accepted}")
    print(f"Intake plus waits for 15-minute acceptance at these targets: {goal - accepted + intake}")

    # Historical synthetic observations from reference 10. They were not paired.
    load, first_pass = 121, 143
    share = Decimal(policy["optimizer.first_pass_budget_share"]["value"])
    lower = max(Decimal(first_pass) / share, first_pass + 150)
    upper = scheduling - load
    assert (lower, upper) == (293, 299)
    print(f"Illustrative full solve: budget {lower} to {upper} s before overhead, slack {upper-lower} s")

    print("Elapsed s | displayed min | rounded warns | elapsed warns | rounded within | elapsed within")
    for millis in (900000, 900001, 901000, 1200000, 1200001, 1201000, 1203000):
        seconds = Decimal(millis) / 1000
        minutes = (seconds / 60).quantize(Decimal("0.1"), rounding=ROUND_HALF_UP)
        flags = minutes * 60 > goal, seconds > goal, minutes * 60 <= limit, seconds <= limit
        assert (flags[0] != flags[1]) == (goal < seconds < goal + 3)
        assert (flags[2] != flags[3]) == (limit < seconds < limit + 3)
        print(" | ".join(map(str, (seconds, minutes, *flags))))


if __name__ == "__main__":
    main()
