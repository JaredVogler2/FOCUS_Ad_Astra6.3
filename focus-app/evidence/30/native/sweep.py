"""Run the test-only candidate-start adapter. No change to the Python scheduler."""

import json
import platform
import statistics
import subprocess
from hashlib import sha256
from pathlib import Path
from tempfile import TemporaryDirectory
from time import monotonic_ns, process_time_ns
from types import SimpleNamespace

import focus_native

from focus.codec import content_sha256
from focus.engine.max.optimizer import slots
from focus.native import PROTOCOL, resolve_engine
from focus.simulation.benchmark_receipts import peak_rss_mb, provenance
from tests.native.test_ledger import SEEDS, STEPS
from tests.native.test_sweep import SweepTrial, _ledger_trial, synthetic_sweeps
from tests.unit.test_engine_context import snapshot


def trial(fragmented, first_only):
    cases = tuple(synthetic_sweeps(SEEDS[0], 256, fragmented=fragmented))
    adapter = SweepTrial(focus_native)
    samples = {name: {"cpu_us": [], "elapsed_us": []} for name in ("python", "trial")}
    expected = None
    for i in range(7):
        pair = (("python", slots._possible), ("trial", adapter.possible))
        for name, method in pair[:: 1 if i % 2 else -1]:
            adapter.calls.clear()
            cpu, wall = process_time_ns(), monotonic_ns()
            if first_only:
                actual = tuple(next(method(*case), None) for case in cases)
            else:
                actual = tuple(tuple(method(*case)) for case in cases)
            samples[name]["cpu_us"].append((process_time_ns() - cpu) // 1000)
            samples[name]["elapsed_us"].append((monotonic_ns() - wall) // 1000)
            if expected is None:
                expected = actual
            assert actual == expected
            if name == "trial":
                assert adapter.calls["rust"] > 0
                assert adapter.calls["unsupported_input"] == adapter.calls["unsupported_role"] == 0
                samples[name]["calls_per_sample"] = dict(adapter.calls)
    for sample in samples.values():
        for key in ("cpu_us", "elapsed_us"):
            sample["median_" + key] = statistics.median(sample[key])
    return {"input_cases": len(cases), "output_sha256": content_sha256(expected), "samples": samples}


def run():
    assert type(focus_native.PROTOCOL) is int and focus_native.PROTOCOL == PROTOCOL == 3
    assert resolve_engine("native")["used"] == "python"
    files = (
        "native/Cargo.lock",
        "native/Cargo.toml",
        "native/src/lib.rs",
        "native/src/sweep.rs",
        "native/src/tokens.rs",
        "focus/engine/max/optimizer/slots.py",
        "focus/engine/ledger.py",
        "focus/engine/crew_selection.py",
        "tests/native/test_ledger.py",
        "tests/native/test_sweep.py",
        "evidence/30/native/sweep.py",
    )
    output = {
        **provenance(),
        "scope": "Synthetic isolated _possible with precomputed eligibility and free intervals. Python ledger, crew and scheduler.",
        "python": platform.python_version(),
        "rustc": subprocess.check_output(["rustc", "--version"], text=True).strip(),
        "files": {p: sha256(Path(p).read_bytes()).hexdigest() for p in files},
        "module_sha256": sha256(Path(focus_native.focus_native.__file__).read_bytes()).hexdigest(),
        "protocol": PROTOCOL,
        "timing": {
            "seed": SEEDS[0],
            "people": 24,
            "minutes": 451,
            "open_first": trial(False, True),
            "open_all": trial(False, False),
            "fragmented_first": trial(True, True),
            "fragmented_all": trial(True, False),
        },
    }
    with TemporaryDirectory() as temp:
        cut = snapshot.__wrapped__(SimpleNamespace(mktemp=lambda name: Path(temp) / name))
        output.update(snapshot=cut.id, policy_sha=cut.policy.semantic_sha)
        output["ledger"] = []
        for seed in SEEDS:
            counts, calls = _ledger_trial(focus_native, cut, seed)
            output["ledger"].append(
                {
                    "seed": seed,
                    "operations": STEPS,
                    "results": {
                        f"{op}_{'ok' if placed else 'rejected'}": n
                        for (op, placed), n in counts.items()
                    },
                    "sweep_calls": dict(calls),
                    "fallbacks": calls["unsupported_input"] + calls["unsupported_role"],
                }
            )
    output["process_peak_mb"] = peak_rss_mb()
    return output


if __name__ == "__main__":
    print(json.dumps(run(), indent=2, sort_keys=True))
