"""Check parallel.json offline and compare fresh output from the measured revision."""

import re
import sys
from pathlib import Path

import pytest

from focus.codec import canonical_bytes, content_sha256, strict_loads
from focus.validation.plan import REQUIRED_CHECKS

HERE = Path(__file__).resolve().parent
ARCHIVE = HERE / "parallel.json"
ARCHIVE_SHA = "96b8a8c40eef0359fab3ad8ff406d04febe9d459030e0f238766b3ce46a155c4"
CONTROL = HERE.parent / "dated/reduced.json"
PURPOSES = ("EXECUTABLE", "FORECAST")


def _read(path):
    return strict_loads(path.read_bytes())


def _stable(doc):
    """Only clocks, memory measurements and host details can differ on replay."""
    fixed = {k: v for k, v in doc.items() if k not in {"hardware", "setup_ns", "parent_peak_mib"}}
    fixed["packages_sha"] = doc["hardware"]["packages_sha"]
    fixed["trials"] = []
    for trial in doc["trials"]:
        rows = trial["results"]
        fixed["trials"].append(
            {
                "parallel": trial["parallel"],
                "results": {
                    key: {
                        k: v
                        for k, v in row.items()
                        if k not in {"cpu_ns", "solve_ns", "assembly_ms", "final_ms", "peak_mib"}
                    }
                    for key, row in rows.items()
                },
            }
        )
    return canonical_bytes(fixed)


def _measurements(doc):
    def positive(values):
        if not all(type(v) is int and v > 0 for v in values):
            raise ValueError("Invalid timing or memory measurement")

    positive((doc["setup_ns"], doc["parent_peak_mib"]))
    for trial in doc["trials"]:
        elapsed = trial["elapsed_ns"]
        positive((elapsed, trial["samples"], trial["sampled_pss_kib"]))
        children = trial["results"].values()
        for row in children:
            positive(row[k] for k in ("cpu_ns", "solve_ns", "assembly_ms", "final_ms", "peak_mib"))
            if (row["assembly_ms"] + row["final_ms"]) * 1_000_000 > row["solve_ns"]:
                raise ValueError("Child intervals exceed solve time")
        minimum = max if trial["parallel"] else sum
        if elapsed < minimum(row["solve_ns"] for row in children):
            raise ValueError("Pair shorter than its workers")


def check_replay(path):
    archived, replay = _read(ARCHIVE), _read(path)
    if content_sha256(archived) != ARCHIVE_SHA:
        raise ValueError("Archived parallel receipt changed")
    if _stable(archived) != _stable(replay):
        raise ValueError("Replay differs in inputs, order, engine counters, decisions or checks")
    _measurements(replay)


def test_archive_identity():
    doc, control = _read(ARCHIVE), _read(CONTROL)
    assert content_sha256(doc) == ARCHIVE_SHA
    assert doc["commit"] == "d8db0e36f9ba77e7999bdf542cb938c413dafe57"
    assert doc["source_sha"] == "3fcea4566dd784820330ccfa0133090b0902be4dbd93487d9fba2a6c752baba1"
    assert doc["synthetic"] is True and doc["dirty"] is doc["published"] is doc["solver"] is False
    assert doc["max_moves"] == doc["max_repairs"] == 0
    assert doc["snapshot"] == control["snapshot_id"] and doc["policy"] == control["policy_id"]
    for k in ("cut", "fleet", "spec"):
        assert doc[k] == control[k]
    assert [t["parallel"] for t in doc["trials"]] == [False, True, True, False]
    assert (doc["hardware"]["vcpu"], doc["hardware"]["ram_gb"]) == (4, 16)


@pytest.mark.parametrize("purpose", PURPOSES)
def test_proofs_against_full_horizon_controls(purpose):
    doc, control = _read(ARCHIVE), _read(CONTROL)
    study = control[purpose.lower()]
    full = _read(HERE / "paired.json")["purpose"][purpose][0]
    assert full["days"] is None
    expected = doc["trials"][0]["results"][purpose]
    engine = expected["engine"]
    assert engine["requested"] == engine["used"] == "native"
    assert engine["protocol"] == 3 and engine["available"] is True and engine["fallbacks"] == 0
    assert engine["calls"] == study["start_searches"] == full["calls"]
    assert engine["calls"]["rust"] > 0
    facts = expected["facts"]
    checks = facts["checks"]
    assert facts["decision_digest"] == study["decision_digest"] == full["decision_digest"]
    assert facts["assignments"] == study["assignments"] == checks["V1"] == checks["E_CAPABILITY"]
    assert facts["dispositions"] == sum(study["dispositions"].values()) == checks["E_INVENTORY"] == 3040
    assert facts["duties"] == checks["V6"]
    assert checks == study["final_validation"]["check_counts"] == full["checks"]
    assert set(checks) == set(REQUIRED_CHECKS) and checks["E_COMMITMENT"] == 0
    assert all(n > 0 for k, n in checks.items() if k != "E_COMMITMENT")
    assert checks["V2"] == 10895 and checks["E_ECONOMICS"] == 50
    assert facts["violations"] == facts["required_skips"] == 0
    assert facts["unpriced"] == len(full["unpriced_finishes"]) == study["objective"]["finish_unknown"]
    assert facts["known_cents"] == full["priced_subtotal_cents"]
    if purpose == "FORECAST":
        assert study["dispositions"] == {"CONDITIONAL": 3040} and facts["unpriced"] == 0
        assert facts["known_cents"] == control["total_conditional_penalty_cents"]
    else:
        assert study["dispositions"] == {"SCHEDULED": 2299, "BLOCKED": 741} and facts["unpriced"] == 34
    hashes = [facts["candidate_sha"], facts["proof_sha"]]
    assert len(facts["retained"]) == 2
    for candidate, proof in facts["retained"]:
        hashes.extend((candidate, proof))
    assert len(set(hashes)) == len(hashes) and all(re.fullmatch("[a-f0-9]{64}", h) for h in hashes)
    for trial in doc["trials"]:
        assert set(trial["results"]) == set(PURPOSES)
        actual = trial["results"][purpose]
        assert actual["facts"] == facts and actual["engine"] == engine


def test_archived_clocks_and_sampled_memory():
    doc = _read(ARCHIVE)
    _measurements(doc)
    assert round(doc["setup_ns"] / 1e6) == 71641 and doc["parent_peak_mib"] == 779
    # Preserve run order, including the contended final sequential sample.
    for trial, row in zip(
        doc["trials"],
        [
            (23637, 10076, 12752, 22757, 593445, 202),
            (17678, 15210, 17211, 32373, 779957, 145),
            (18753, 14904, 18241, 33063, 780063, 142),
            (36361, 12586, 22551, 35015, 591448, 302),
        ],
        strict=True,
    ):
        children = [trial["results"][k] for k in PURPOSES]
        times = [
            trial["elapsed_ns"],
            *(c["solve_ns"] for c in children),
            sum(c["cpu_ns"] for c in children),
        ]
        assert (*(round(ns / 1e6) for ns in times), trial["sampled_pss_kib"], trial["samples"]) == row
        assert [c["peak_mib"] for c in children] == [378, 399]
        if trial["parallel"]:
            assert trial["elapsed_ns"] < sum(c["solve_ns"] for c in children)


@pytest.mark.parametrize("change", ["proof", "order", "timing", "engine"])
def test_replay_ignores_new_measurements_but_rejects_broken_evidence(tmp_path, change):
    doc = _read(ARCHIVE)
    trial = doc["trials"][1]
    trial["elapsed_ns"] += 2000
    path = tmp_path / "repeat.json"
    path.write_bytes(canonical_bytes(doc))
    check_replay(path)
    row = trial["results"]["FORECAST"]
    if change == "proof":
        row["facts"]["retained"][0][1] = "0" * 64
    elif change == "order":
        trial["parallel"] = False
    elif change == "timing":
        trial["elapsed_ns"] = 1
    else:
        row["engine"]["calls"]["rust"] = 0
    path.write_bytes(canonical_bytes(doc))
    with pytest.raises(ValueError, match="Replay differs|Pair shorter"):
        check_replay(path)


if __name__ == "__main__":
    check_replay(Path(sys.argv[1]))
    print("Parallel replay matches archived decisions, validation hashes and engine counters.")
