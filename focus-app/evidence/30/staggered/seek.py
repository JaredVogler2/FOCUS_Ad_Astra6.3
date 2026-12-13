import gc
import resource
import subprocess
import sys
from importlib.util import module_from_spec, spec_from_file_location
from pathlib import Path
from random import Random
from statistics import median
from tempfile import TemporaryDirectory
from time import process_time_ns
from types import SimpleNamespace

from focus.engine.max.optimizer import slots
from focus.engine.max.optimizer.greedy import DecodeResult
from tests.unit.test_shift_floor_seek import _calendar


def load_control():
    data = subprocess.check_output(
        [
            "git",
            "show",
            "19e73a29c6b5f83c04fddebdebc1fb4f72c824e6:focus-app/focus/engine/max/optimizer/slots.py",
        ]
    )
    with TemporaryDirectory() as tmp:
        path = Path(tmp) / "control.py"
        path.write_bytes(data)
        spec = spec_from_file_location("slots_control", path)
        old = module_from_spec(spec)
        sys.modules[spec.name] = old
        spec.loader.exec_module(old)
    return old


rows = _calendar(120)
ctx = SimpleNamespace(
    eligibility=None, _qualified={}, line_shifts=lambda line: list(rows), pool_for=lambda team, s: pool
)
pool = SimpleNamespace(id="pool")
role = SimpleNamespace(team="T1", count=1, bundle=None)
rng = Random(2601027)
queries = []
for n in range(50):
    p = SimpleNamespace(
        line=1201 + n, retained_crew_from=None, elapsed_minutes=10, role_demands=(role,)
    )
    for _ in range(240):
        slot = rows[(2 * n + rng.randrange(16)) * 3 + rng.randrange(3)]
        floor = slot.start + rng.randrange(0, 300)
        queries.append((p, slots.Bounds(floor, floor, None, None)))
rng.shuffle(queries)


def visit(module):
    start = process_time_ns()
    search = module.SlotSearch(ctx, DecodeResult(None), False)
    search.book = lambda phase, slot, *args: ((slot.shift.id, slot.segments), "")
    values = [search.find(p, bounds, "probe") for p, bounds in queries]
    return (process_time_ns() - start) / 1e6, values


control = load_control()
times = [[], []]
for round in range(12):
    result = {}
    for idx in (0, 1) if round % 2 else (1, 0):
        gc.collect()
        elapsed, values = visit((control, slots)[idx])
        result[idx] = values
        if round >= 2:
            times[idx].append(elapsed)
    assert result[0] == result[1]
print(
    "queries",
    len(queries),
    "series",
    times,
    "medians",
    list(map(median, times)),
    "rss",
    resource.getrusage(resource.RUSAGE_SELF).ru_maxrss,
)
