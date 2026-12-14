"""Offline replay of three six-shift simulations using the same work for every split."""

import json
import sys
from collections import Counter
from fractions import Fraction
from hashlib import sha256
from pathlib import Path

from focus.performance.score import formula
from tools.scoring_lab.components import extended
from tools.scoring_lab.facts import read_sim

from ..points_next import backfill
from ..points_next.compare import compare
from .comparison import POLICIES

HERE = Path(__file__).resolve().parent
FIELDS = ("B", "E", "Cp", "Uc", "O")
KEYS = (*FIELDS, "must_missed", "must_skipped", "other_skipped", "stored")


def extract(path):
    """Reconcile every stored shift to the original units, relief and skip evidence."""
    rows = {}
    for record in read_sim(path / "floor.db"):
        c = extended(record)
        assert not c.reasons and not c.tier_unknown_spm
        assert record.stored_status in ("neutral", "demonstration")
        skipped = Counter()
        for unit in record.units:
            if unit.skipped_by_choice:
                skipped[unit.tier] += unit.spm
        values = [getattr(c, k) for k in FIELDS]
        actual = formula(*values, POLICIES["80/20"])
        assert record.stored_score == actual.score
        assert (record.stored_status == "neutral") == (actual.score is None)
        key = f"{record.shift_id}/{record.team}"
        assert key not in rows
        rows[key] = [
            *map(str, (*values, c.S_M, skipped["MUST"], skipped["PLAN"] + skipped["FILL"])),
            None if actual.score is None else str(actual.score),
        ]
    return rows


def summarize(rows):
    """One weight change at a time. Never pool the independent simulation arms."""
    results = {}
    production = Counter()
    samples = {}
    keys = [key.split("/") for key in rows]
    assert len(keys) == 186 and len({s for s, _ in keys}) == 6 and len({t for _, t in keys}) == 31
    for name, policy in POLICIES.items():
        bands = Counter()
        changed = moved = 0
        pools = {"production": Counter(), "QA": Counter()}
        for key, raw in rows.items():
            stored = raw[-1]
            c = dict(zip(KEYS[:-1], map(Fraction, raw[:-1]), strict=True))
            group = "QA" if key.endswith("/QA") else "production"
            pools[group].update(c)
            if group == "production" and name == "80/20":
                # Simulator intent is observed here. Never infer it from a MUST shortfall.
                production["must_skip_shifts"] += c["must_skipped"] > 0
                production["other_skip_shifts"] += c["other_skipped"] > 0
                production["extras_with_must_skip"] += c["Uc"] > 0 and c["must_skipped"] > 0
                production["extras_without_must_skip"] += c["Uc"] > 0 and c["must_skipped"] == 0
            inputs = [c[k] for k in FIELDS]
            control = formula(*inputs, POLICIES["80/20"])
            assert stored == (str(control.score) if control.score is not None else None)
            result = formula(*inputs, policy)
            bands[result.grade or "neutral"] += 1
            changed += control.score != result.score
            moved += control.grade != result.grade
            if c["Uc"]:
                samples.setdefault(key, {})[name] = str(result.score)
        results[name] = {
            "bands": bands,
            "changed_scores": changed,
            "changed_letters": moved,
            "pooled": {
                group: str(formula(*(total[k] for k in FIELDS), policy).score)
                for group, total in pools.items()
            },
        }
    return {"weights": results, "extras": samples, "production": production}


def run(baseline, none, pull):
    if not __debug__:
        raise RuntimeError("Source audit requires assertions")
    studies = {
        "paired.json": compare(baseline / "floor.db", baseline / "run.json"),
        "backfill.json": backfill.compare(none, pull),
    }
    references = {}
    for name, measured in studies.items():
        raw = (HERE.parent / "points_next" / name).read_bytes()
        assert measured == json.loads(raw)
        references[name] = sha256(raw).hexdigest()
    simulations = {}
    for case, folder in (("baseline", baseline), ("no_pull", none), ("pull", pull)):
        rows = extract(folder)
        simulations[case] = {"rows": rows, **summarize(rows)}
    return {
        "synthetic": True,
        "sources": references,
        "fields": KEYS,
        "simulations": simulations,
    }


if __name__ == "__main__":
    print(json.dumps(run(*map(Path, sys.argv[1:])), sort_keys=True, indent=2))
