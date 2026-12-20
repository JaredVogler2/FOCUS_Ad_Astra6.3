"""Profile the first synthetic graph separately. Never turn on tracing for a timed cycle."""

import sys
import tracemalloc
from contextlib import contextmanager
from dataclasses import fields
from sys import getsizeof
from unittest.mock import patch

from focus.codec import canonical_bytes
from focus.data import graph
from focus.simulation.benchmark_receipts import peak_rss_mb, provenance
from tools.benchmark_cycle import _require
from tools.template_pair import TemplatePair

from .prepare import producer_pair


def retained(bundle):
    """Count every reachable data value once. Include the dict behind the read-only view."""
    seen = set()

    def visit(obj):
        if id(obj) in seen:
            return 0
        seen.add(id(obj))
        total = getsizeof(obj)
        if isinstance(obj, tuple):
            total += sum(map(visit, obj))
        elif obj is bundle.entries:
            total += getsizeof(dict(obj))
            total += sum(visit(k) + visit(v) for k, v in obj.items())
        elif obj is bundle:
            total += sum(visit(getattr(obj, f.name)) for f in fields(bundle))
        return total

    return visit(bundle)


def profile():
    origin = provenance()
    _require(not origin["dirty"] and not tracemalloc.is_tracing())
    counts = {}
    producer = {}
    original = graph.instantiate_template
    cut = TemplatePair.cut

    def measure(*args, **kwargs):
        _require("peak" not in counts)
        tracemalloc.start()
        try:
            result = original(*args, **kwargs)
            counts["live_at_return"], counts["peak"] = tracemalloc.get_traced_memory()
        finally:
            tracemalloc.stop()
        return result

    @contextmanager
    def inspect(pair, *args, **kwargs):
        with cut(pair, *args, **kwargs) as active:
            yield active
        bundle = pair._bundle
        counts.update(
            retained=retained(bundle),
            charged=bundle.charged_bytes,
            budget=pair.budget,
            payload_limit=512 << 20,
            entries=len(bundle.entries),
        )
        _require(0 < counts["retained"] <= counts["charged"] <= counts["budget"])
        _require(counts["peak"] + counts["charged"] <= counts["payload_limit"])

    scope = "SITE=DEMO;PROGRAM=787:dated-722-demo-50-2601027:b4621f0ca9bb4518a4cf03d17b18d722:0"
    with (
        patch.object(TemplatePair, "cut", inspect),
        patch.object(graph, "instantiate_template", measure),
        producer_pair(scope, False, producer),
    ):
        pass
    return dict(origin, synthetic=True, graph_bytes=counts, producer=producer, rss_mib=peak_rss_mb())


if __name__ == "__main__":
    sys.stdout.buffer.write(canonical_bytes(profile()) + b"\n")
