"""Verify saved stage 00 trials without SQL or third-party packages."""
from hashlib import sha256
import json
from pathlib import Path
from statistics import median

HERE = Path(__file__).resolve().parent


def records(name):
    return [json.loads(line) for line in (HERE / (name + ".jsonl")).read_text().splitlines()]


def summarize():
    digests = {100_000: set(), 1_258_325: set()}
    for mode, source in [("openjson", "sql_probe.py"), ("odbc", "odbc_probe.py")]:
        meta, *samples = records(mode)
        assert meta["synthetic"] and meta["recovery"] == "SIMPLE"
        assert meta["probe"] == sha256((HERE / source).read_bytes()).hexdigest()
        if mode == "openjson":
            a, b, preview, apply = samples.pop(0)["retention"]
            assert all(r["tables"] == r["eligible"] == r["deleted"] == 0 and
                       r["snapshots"] == 1 for r in (a, b))
            assert preview["tables"] == 35 and preview["eligible"] == 3
            assert apply["error"] == 547 and apply["constraint"] == "FK_SnapshotJob_Aircraft"
        assert len(samples) == 19
        for sample in samples:
            digests[sample["rows"]].add(sample["sha256"])
            phases = ("sort_s", "encode_s", "submit_s", "commit_s", "read_and_verify_s")
            assert abs(sum(sample.get(key, 0) for key in phases) - sample["total_s"]) < 1e-5
        small, large = samples[:-1], samples[-1]
        assert all(r["rows"] == 100_000 for r in small)
        print(mode, "100k median seconds by batch and input order")
        for batch in (1000, 5000, 10000):
            for ordered in (False, True):
                rows = [r for r in small if r["batch"] == batch and r["ordered"] == ordered]
                assert sorted(r["iteration"] for r in rows) == [1, 2, 3]
                totals = [r["total_s"] for r in rows]
                print(f"  {batch:5d}  ordered={str(ordered):5s}  {median(totals):.2f}"
                      f"  range {min(totals):.2f}–{max(totals):.2f}")
        assert large["rows"] == 1_258_325 and large["batch"] == 5000 and large["ordered"]
        total = large["total_s"]
        print(f"  Large trial {total:.2f}s, preparation {large['sort_s'] + large.get('encode_s', 0):.2f}s,"
              f" submit + commit {large['submit_s'] + large['commit_s']:.2f}s,"
              f" count + read + verify {large['read_and_verify_s']:.2f}s,"
              f" {100*total/240:.1f}% of 240s, remaining {240-total:.2f}s")
    for n, digests_for_size in digests.items():
        assert len(digests_for_size) == 1
        print(n, "rows, common SHA-256", next(iter(digests_for_size)))
    split, pinned = records("inference")
    for r in (split, pinned):
        assert r["captured"] == ["1", "PROD-A"] and r["after_commit"] == ["2", "PROD-B"]
    assert (split["session"], split["inferred"]) == ("split", "PROD-B")
    assert (pinned["session"], pinned["inferred"]) == ("pinned", "PROD-A")
    case, = records("collection")
    assert case["active_inspection_holds"] == [0, 1, 0]
    assert case["initial"] == 1 and case["final"] == 2
    assert case["new_by_max_timestamp"] == 0 and case["recovered_by_overlap"] == 1
    print("Saved outcomes checked for retention, team inference and intraday capture.")


if __name__ == "__main__":
    summarize()
