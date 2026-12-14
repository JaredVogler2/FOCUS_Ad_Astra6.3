"""Replay scoring options against the verified six-cut CS722 study without changing a grade."""

import json
import sqlite3
import sys
from collections import Counter
from contextlib import closing
from decimal import Decimal
from fractions import Fraction
from hashlib import sha256
from pathlib import Path

from tools.scoring_lab.candidates import SC0, Environment, candidate, score
from tools.scoring_lab.components import extended, pool
from tools.scoring_lab.facts import grading, read_sim

from ..horizon.shifts import study

HERE = Path(__file__).parent
REFERENCE = HERE.parent / "horizon/shifts.json"


def compare(path, receipt):
    if not __debug__:
        raise RuntimeError("Assertions required for the source audit")
    with closing(sqlite3.connect(path.resolve().as_uri() + "?mode=ro", uri=True)) as db:
        db.row_factory = sqlite3.Row
        db.execute("PRAGMA trusted_schema=OFF")
        audit = study(db, json.loads(receipt.read_bytes()))
        assert audit == json.loads(REFERENCE.read_bytes())
        waits = {
            cause: n
            for cause, n in db.execute(
                "SELECT root_cause,SUM(person_minutes) FROM exec_wait "
                "WHERE blocking_team<>team GROUP BY root_cause"
            )
        }
        hours = {
            key: n
            for key, n in db.execute(
                "SELECT CASE offplan WHEN 1 THEN 'extra' ELSE 'planned' END, "
                "SUM(worked_minutes) FROM exec_work GROUP BY 1"
            )
        }
    records = list(read_sim(path))
    policy = grading()
    assert len({(r.team, r.shift_id) for r in records}) == len(records) == 186
    assert len({r.shift_id for r in records}) == 6
    assert sum(r.harm.blocked_minutes_imposed for r in records) == waits["TEAM"]
    assert sum(r.harm.worked_minutes for r in records) == sum(hours.values())
    values = [extended(r) for r in records]  # Includes exact reconciliation to stored results
    assert not any(c.reasons or c.tier_unknown_spm for c in values)
    assert all(r.stored_status in {"neutral", "demonstration"} for r in records)
    total = pool(values)
    must = sum(u.spm for r in records for u in r.units if u.origin == "planned" and u.tier == "MUST")
    substituted = sum(min(c.S_M, c.Uc) for c in values)
    cases = {}
    for variant in (SC0, candidate("SC2", Fraction(3, 10)), candidate("SC5", Fraction(1, 2))):
        changes = []
        missing = 0
        for fact, c in zip(records, values, strict=True):
            if fact.stored_status == "neutral":
                continue
            if variant.family == "SC5" and c.by_line.keys() - fact.criticality.keys():
                missing += 1
                continue  # Missing exposure is not a zero weight.
            result = score(c, variant, Environment(policy, fact.criticality))
            assert result.rounded is not None and not result.unknown_criticality_lines
            changes.append(abs(result.rounded - fact.stored_score))
        cases[variant.family] = {
            "compared": len(changes),
            "missing_exposure": missing,
            "changed": sum(x != 0 for x in changes),
            "sum_abs_displayed_change": str(sum(changes, Decimal(0))),
            "max_abs_displayed_change": str(max(changes)),
        }
    return {
        "synthetic": True,
        "reference_sha256": sha256(REFERENCE.read_bytes()).hexdigest(),
        "policy": policy.semantic_sha,
        "status": Counter(r.stored_status for r in records),
        "units": Counter(u.status for r in records for u in r.units),
        "standard_person_minutes": {
            k: str(getattr(total, k))
            for k in ("B0", "B", "D", "Cp", "U", "Uc", "E", "E_relief", "O", "S_M")
        },
        "frozen_must": str(must),
        "frozen_share": str(must / total.B0),
        "within_pilot_limit": must * 100 <= total.B0 * 35,
        "substitution_minutes": str(substituted),
        "pooled_demo": str(score(total, SC0, policy).rounded),
        "scenarios": cases,
        "observed_person_minutes": {"planned": hours["planned"], "extra": hours.get("extra", 0)},
        "cross_team_wait_person_minutes": waits,
        "offplan_records": sum(len(r.offplan) for r in records),
    }


if __name__ == "__main__":
    print(json.dumps(compare(*map(Path, sys.argv[1:])), indent=2, sort_keys=True))
