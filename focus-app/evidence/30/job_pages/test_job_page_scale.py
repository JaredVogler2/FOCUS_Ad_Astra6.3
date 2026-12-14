"""Check the archived page digests against complete expected rows, without regenerating 1.9M jobs."""

from fractions import Fraction
from hashlib import sha256
from importlib import import_module
from pathlib import Path

from focus.codec import content_sha256, strict_loads

trial = import_module("evidence.30.job_pages.compare")
HERE = Path(__file__).resolve().parent


def test_archived_job_page_positions_totals_and_retention():
    doc = strict_loads((HERE / "receipt.json").read_bytes())
    assert (
        doc["synthetic"] is True
        and doc["driver_sha"] == sha256((HERE / "compare.py").read_bytes()).hexdigest()
    )
    assert doc["hardware"]["python"].startswith("3.12.")
    assert doc["rollup_sha"] and doc["source_sha"] and doc["commit"]
    assert [(o["outcome"], o["page"]) for o in doc["observations"]] == list(trial.CASES)
    for row, index in zip(doc["observations"], [0, 7499, 0, 7480, None], strict=True):
        assert row["rows"] == 375000 and row["returned"] == (50 if index is not None else 0)
        assert row["peak_kib"] >= row["before_kib"] > 0 and row["wall_ns"] > 0 and row["cpu_ns"] > 0
        filtered = row["outcome"] == trial.MATCH
        assert row["groups"] == (18750 if filtered else 375000)

        def metrics(missed, done, sequence):
            return {
                k: Fraction(v)
                for k, v in {
                    "done": done,
                    "missed": missed,
                    "planned_minutes": missed + done,
                    "out_of_sequence": sequence,
                    "open": 0,
                    "excused": 0,
                    "unplanned": 0,
                    "no_plan": 0,
                }.items()
            }

        totals = metrics(1125000, 0, 18000) if filtered else metrics(2250000, 20250000, 318000)
        totals["groups"] = row["groups"]
        assert row["totals"] == content_sha256(totals)
        jobs = []
        if index is not None:
            missed = index != 7499
            for line in range(1301, 1351):
                jobs.append(
                    {
                        "line": line,
                        "soi": f"WORK-{index:04d}",
                        "description": None,
                        **metrics(60 if missed else 0, 0 if missed else 60, 60 if index == 0 else 0),
                        "causes": {"NO_REASON_ON_RECORD": 1} if missed else {},
                        "adherence": Fraction(0 if missed else 1),
                    }
                )
        assert row["sha"] == content_sha256({"totals": totals, "jobs": jobs})
