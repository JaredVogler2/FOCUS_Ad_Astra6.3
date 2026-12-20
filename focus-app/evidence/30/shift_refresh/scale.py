"""Independent fixture census of the actual exchange. Never a display or SQL timing receipt."""

import sys
from pathlib import Path
from shutil import copytree
from tempfile import TemporaryDirectory
from time import perf_counter_ns

from focus.data.datasets import CaptureResult, _Rows
from focus.data.source_values import canonical_row, capture_converter
from focus.simulation.benchmark_receipts import provenance
from focus.simulation.released_fleet import expected_window
from tools.benchmark_cycle import _Clock, _require
from tools.order_delta import _SPEC

from ..released_fleet.extended import save
from .orders import RECOVERY, refresh
from .scenario import CUTOFF, NEXT, PRIMARY, SCENARIOS, Cut


def reference(size, scenario):
    """Independent full scan of source records. Do not derive expected rows from changes."""
    fixture = Cut(size, scenario)
    result = _Rows(_SPEC)
    convert = capture_converter()
    counts = {False: 0, True: 0}
    lines = set()
    for raw in sorted(
        fixture.iter_rows(_SPEC.name),
        key=lambda row: (row["LINE_NUMBER"], row["SHOP_ORDER_IDENTIFIER"].encode("utf-16-le")),
    ):
        counts[raw["IS_REWORK"]] += 1
        lines.add(raw["LINE_NUMBER"])
        result.add(*canonical_row(_SPEC, raw, result.count, convert=convert))
    _require(
        not result.errors
        and result.count == size
        and lines == (set(range(1201, 1250)) | {1251 if scenario == "prior" else 1250}),
        "INCOMPLETE_ORDER_CUT",
    )
    if size == PRIMARY:
        pinned = expected_window(size)
        _require(counts == {False: pinned["visible_baseline"], True: pinned["visible_rework"]})
    return CaptureResult(
        _SPEC.name, "ROWS", tuple(result.rows), _SPEC.projection, content_sha=result.hasher.hexdigest()
    ), {"aircraft": len(lines), "baseline": counts[False], "rework": counts[True]}


def run(out, *, size=PRIMARY):
    out.mkdir(mode=0o700)
    info = provenance()
    _require(not info["dirty"])
    save(out / "checkout.json", {**info, "synthetic": True, "jobs": size, "display_verified": False})
    with TemporaryDirectory() as directory:
        state = Path(directory) / "prior"
        state.mkdir()
        for scenario in SCENARIOS:
            prior = scenario == "prior"
            for arm in ("prior",) if prior else ("full", "changes", RECOVERY):
                print(scenario, arm, flush=True)
                with TemporaryDirectory() as trial:
                    root = state if prior else copytree(state, Path(trial) / "root")
                    clock = _Clock(CUTOFF if prior else NEXT, perf_counter_ns())
                    pull = clock.now()
                    census, counts = reference(size, scenario)
                    verified, receipt = refresh(
                        census,
                        scope="SITE=DEMO;PROGRAM=787:order-check",
                        root=root,
                        clock=clock,
                        first_pull=pull,
                        size=size,
                        scenario=scenario,
                        arm=arm,
                    )
                    _require(verified.content_sha == census.content_sha and len(verified.rows) == size)
                    save(
                        out / f"{scenario}-{arm}.json",
                        {
                            "scenario": scenario,
                            "arm": arm,
                            "scope": "master orders only",
                            **counts,
                            "receipt": receipt,
                            "synthetic": True,
                            "display_verified": False,
                        },
                    )
                    del census, verified


if __name__ == "__main__":
    run(Path(sys.argv[1]))
