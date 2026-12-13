"""Pair the exact ledger revision with its Git parent in a synthetic crew workload."""

import cProfile
import importlib.util
import io
import json
import platform
import pstats
import subprocess
import sys
import tarfile
from hashlib import sha256
from pathlib import Path
from statistics import median
from tempfile import TemporaryDirectory
from time import monotonic_ns, process_time_ns

BASE = "59d0a9587201f4c22031ee17c4a0efd5423d2157"
AFTER = "c4c8b753462663aa942ef6c8c4c3d7532f33892a"
ROOT = Path(__file__).resolve().parents[3]
TARGET = Path("focus/engine/ledger.py")
SEATS = (1, 1, 2, 1, 3)
N = 900


def before(tmp):
    path = tmp / "ledger.py"
    path.write_bytes(subprocess.check_output(["git", "show", f"{BASE}:focus-app/{TARGET}"], cwd=ROOT))
    spec = importlib.util.spec_from_file_location("before_ledger", path)
    mod = importlib.util.module_from_spec(spec)
    spec.loader.exec_module(mod)
    return mod.DutyLedger, sha256(path.read_bytes()).hexdigest()


def prepare(cls, policy, length):
    from tests.unit.test_crew_selection import _cut
    from tests.unit.test_eligibility import holding

    people = tuple("P" + str(i) for i in range(10))
    holds = tuple(
        holding(p, c, end=200)
        for i, p in enumerate(people)
        for c in "ABC"[: 3 if i % 5 < 2 else 2 if i % 5 < 4 else 1]
    )
    ctx, blank = _cut(policy, people, cap=8, holdings=holds)
    ledger = cls(blank.windows, blank.travel, blank.pool_caps, blank.counted_kinds)
    for k in range(length):
        ledger.book(f"prior{k}", people[:8], 1, "S1", "T1-S1", ((k * 5, k * 5 + 5, False),))
    return ctx, ledger


def choices(cut, requests, _choose):
    return [_choose(cut, **request) for request in requests]


def run_pair(policy, old, length):
    from focus.engine.ledger import DutyLedger
    from tests.unit.test_crew_selection import _choose
    from tests.unit.test_eligibility import bundle

    cases = {"before": old, "after": DutyLedger}
    requests = []
    bundles = (bundle("A"), bundle("A", "B"), bundle("A", "B", "C"))
    for i in range(N):
        start = 90 + i % 40
        requests.append(
            {
                "count": SEATS[i % len(SEATS)],
                "segments": ((start, start + 15, False),),
                "bundle": bundles[i % 3],
                "window": (0, 200),
            }
        )
    records = {name: {"cpu_s": [], "wall_s": []} for name in cases}
    digest = None
    for trial in range(5):
        answers = {}
        for name in reversed(cases) if trial % 2 else cases:
            cut = prepare(cases[name], policy, length)
            record = records[name]
            if trial == 4:
                profiler = cProfile.Profile()
                results = profiler.runcall(choices, cut, requests, _choose)
                stats = pstats.Stats(profiler)
                record["profile_calls"] = stats.total_calls
                record["ledger_calls"] = {
                    key: n
                    for (source, _, key), (_, n, *_) in stats.stats.items()
                    if source.endswith("/ledger.py")
                    and key in ("_overlap", "_budget", "_derive", "plan", "_insert")
                }
            else:
                cpu, wall = process_time_ns(), monotonic_ns()
                results = choices(cut, requests, _choose)
                record["cpu_s"].append((process_time_ns() - cpu) / 1e9)
                record["wall_s"].append((monotonic_ns() - wall) / 1e9)
            answers[name] = results
        if answers["before"] != answers["after"]:
            raise RuntimeError("Different choice, diagnostic, preference, booking or proposed duty")
        fingerprint = sha256()
        for selected, code in answers["after"]:
            if selected is None:
                raise RuntimeError(code)
            fingerprint.update(repr((selected, code, dict(selected.booking.new_shift_items))).encode())
        if digest is not None and digest != fingerprint.hexdigest():
            raise RuntimeError("Not deterministic")
        digest = fingerprint.hexdigest()
    for record in records.values():
        record.update(median_wall_s=median(record["wall_s"]), median_cpu_s=median(record["cpu_s"]))
    return {"prior_bookings_per_active_person": length, "choices_sha256": digest, **records}


def main():
    with TemporaryDirectory() as tmp:
        # Historical crew selection must run with the original ledger API.
        root = Path(tmp)
        paths = ("focus", "tests", "fixtures", "schema", "sql", "pyproject.toml")
        data = subprocess.check_output(["git", "archive", AFTER, *paths], cwd=ROOT)
        with tarfile.open(fileobj=io.BytesIO(data)) as archive:
            archive.extractall(root, filter="data")
        sys.path.insert(0, str(root))
        from focus.config import load_settings
        from focus.policy import load_policy_set

        policy = load_policy_set(load_settings({})).planning
        old, sha = before(root)
        result = {
            "scope": "SYNTHETIC_DUTY_PROBES",
            "base": BASE,
            "source": str(TARGET),
            "before_sha256": sha,
            "after_sha256": sha256((root / TARGET).read_bytes()).hexdigest(),
            "policy_sha": policy.semantic_sha,
            "python": sys.version.split()[0],
            "platform": platform.platform(),
            "crew_requests_per_trial": N,
            "cases": [run_pair(policy, old, n) for n in (0, 9, 18)],
        }
        print(json.dumps(result, sort_keys=True, indent=2))


if __name__ == "__main__":
    main()
