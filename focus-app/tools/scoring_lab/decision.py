"""Prospective owner review. Missing evidence is never counted as a pass."""

from pathlib import Path

import yaml

from tools.scoring_lab.archetypes import CAUSES
from tools.scoring_lab.report import LABEL, write

DEFAULTS = Path(__file__).with_name("preregistration.yaml")


def preregister(path=DEFAULTS):
    data = yaml.safe_load(Path(path).read_text())
    if data != yaml.safe_load(DEFAULTS.read_text()):
        raise ValueError("UNREGISTERED_DECISION_RULES")
    return data["thresholds"]


def gates(row, baseline, limits=None):
    t = limits or preregister()

    def compare(key, threshold, *, higher=False):
        value = row.get(key)
        return None if value is None else value >= threshold if higher else value <= threshold

    def both(*values):
        return False if False in values else None if None in values else True

    sg1 = row.get("axioms")
    safety = compare("M8", t["safety"])
    evidence = row.get("M8_interval")
    if not evidence or (
        evidence.get("count", 0) < t["minimum_team_weeks"]
        or evidence.get("mean") != row.get("M8")
        or not evidence.get("complete")
        or not evidence.get("exposed")
    ):
        safety = None
    if row["candidate"].startswith("SC2") and not row["environment"].startswith("TAX10-hold-"):
        safety = False
    causes = row.get("M5", {})
    fair = both(
        *(
            causes.get(c) is not None and causes[c] <= t["fairness"]
            if c in causes and causes[c] is not None
            else None
            for c in CAUSES
        )
    )
    alignment = baseline.get("M1")
    incentives = both(
        row.get("ic_skip"),
        compare("M2", t["exploit"]),
        compare("M1", min(t["alignment"], alignment)) if alignment is not None else None,
    )
    result = [
        sg1,
        safety,
        fair,
        incentives,
        both(compare("band", t["noise"]), compare("power", t["power"], higher=True)),
        both(compare("size", t["independence"]), compare("load", t["independence"])),
    ]
    if row.get("minimum_arm", 0) < t["minimum_team_weeks"]:
        # EX6 has independent evidence. Missing EX1/2/4/5 cannot erase a safety finding.
        result = [sg1, safety if evidence is not None else None, *([None] * 4)]
    if row.get("diagnostic"):
        result = [sg1, *([None] * 5)]
    return {f"SG{i}": status for i, status in enumerate(result, 1)}


def select(rows, limits=None):
    limits = limits or preregister()
    baseline = {r["environment"]: r for r in rows if r["candidate"] == "SC0"}
    decisions = []
    eligible = []
    for r in rows:
        ref = baseline.get(r["environment"], {})
        checks = gates(r, ref, limits)
        decisions.append(
            {"candidate": r["candidate"], "environment": r["environment"], "gates": checks}
        )
        if not all(v is True for v in checks.values()) or r["candidate"] == "SC0":
            continue
        if (
            r.get("better_fleets", 0) >= limits["minimum_fleets"]
            and r.get("holdout_confirmed")
            and r.get("no_gate_worse")
            and ref.get("pilot_agreement") is not None
            and r.get("pilot_agreement") is not None
            and r["pilot_agreement"] >= max(limits["pilot_within_one"], ref["pilot_agreement"])
        ):
            eligible.append(r)

    def rank(r):
        return (
            r["M2"],
            r["M1"],
            abs(r["PR"] - 1) if r.get("PR") is not None else float("inf"),
            r.get("parameters", 10),
            -(r.get("continuity") or 0),
        )

    if eligible:
        primary = min(eligible, key=rank)

        def overlaps(item):
            for metric in ("M2", "M1", "PR"):
                a, b = primary.get(metric), item.get(metric)
                if a is None or b is None:
                    if a != b:
                        return False
                    continue
                radius = min(
                    primary.get("half_width", {}).get(metric, 0),
                    item.get("half_width", {}).get(metric, 0),
                )
                if abs(a - b) > radius:
                    return False
            return True

        choice = min(
            (item for item in eligible if overlaps(item)),
            key=lambda item: (rank(item)[3:], rank(item)[:3]),
        )["candidate"]
    else:
        choice = "SC0"
    return {"recommendation": choice, "decisions": decisions, "policy_changed": False}


def report(path, rows, thresholds):
    result = select(rows, thresholds)
    lines = [
        "# Scoring decision review",
        "",
        LABEL,
        "",
        "This registered comparison uses grading-demo-v1 as its historical 80/20 control.",
        "",
        f"Retain {result['recommendation']} pending owner review. No policy changes have been made."
        if result["recommendation"] == "SC0"
        else f"Submit {result['recommendation']} for owner review.",
        "A dash indicates missing or underpowered evidence. A method requires six passes, confirmation on a reserved fleet and blinded pilot agreement.",
        "",
        "| Candidate | Environment | Axioms | Safety | Fairness | Incentives | Reliability | Independence |",
        "| --- | --- | --- | --- | --- | --- | --- | --- |",
    ]
    for entry in result["decisions"]:
        cells = ["—" if v is None else "Pass" if v else "Fail" for v in entry["gates"].values()]
        lines.append(f"| {entry['candidate']} | {entry['environment']} | {' | '.join(cells)} |")
    lines.extend(
        [
            "",
            "## Evidence still required",
            "",
            "OD-21a depends on EX6 and pilot safety-review latency. OD-21b and Q17 require EX3, the idle threshold and pilot claim volume.",
            "OD-21c needs EX1–EX3, tier concentration, pilot swap checks and supervisor agreement. DEC-20 concerns silent misses. SC3 axiom checks include relief at rates 0, 0.30 and 0.50. Its behavior under realistic disruption still needs paired trials.",
            "DEC-23 bands require pilot calibration. DEC-31 and DEC-33 compare criticality and tier proposals. DEC-24–26 require the optional EX8 study.",
            "No real behavior, validity or employment conclusions can be inferred from synthetic shifts.",
        ]
    )
    write(Path(path).with_suffix(".json"), result)
    write(path, "\n".join(lines) + "\n")
    return result
