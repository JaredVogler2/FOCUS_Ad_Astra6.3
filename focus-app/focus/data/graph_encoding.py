"""Losslessly dictionary-encode the per-aircraft instances of common dependency rules."""

from focus.data.graph_types import JobEdge

_FIELDS = (
    "type",
    "lag_minutes",
    "hard",
    "rule",
    "raw_type",
    "raw_hard",
    "concurrency_mode",
    "bridged_task_count",
    "evidence",
)


def encode_job_edges(edges: tuple[JobEdge, ...], order: tuple[str, ...]) -> dict:
    """Job indices address the existing stable topology order. Retain exact source evidence."""
    ids = {job: i for i, job in enumerate(order)}
    attributes = {}
    lines = []
    current = None
    for e in edges:
        if e.line != current:
            current = e.line
            triples = []
            lines.append((current, triples))
        key = (
            e.type,
            e.lag_minutes,
            e.hard,
            e.rule,
            e.raw_type,
            e.raw_hard,
            e.concurrency_mode,
            e.bridged_task_count,
            e.evidence,
        )
        index = attributes.setdefault(key, len(attributes))
        triples.extend((ids[e.pred_job], ids[e.succ_job], index))
    return {"version": 1, "fields": _FIELDS, "attributes": tuple(attributes), "lines": lines}


def _lookup(values, index):
    if type(index) is not int or not 0 <= index < len(values):
        raise ValueError("INVALID_JOB_EDGE_INDEX")
    return values[index]


def iter_job_edges(graph, line=None):
    """Yield only the requested line's edges without expanding the rest of the fleet."""
    data = graph["job_edges"]
    if data["version"] != 1 or tuple(data["fields"]) != _FIELDS:
        raise ValueError("INVALID_JOB_EDGE_SCHEMA")
    order = graph["topo_order"]
    for number, triples in data["lines"]:
        if line is not None and number != line:
            continue
        stream = iter(triples)
        for pred, succ, index in zip(stream, stream, stream, strict=True):
            attrs = _lookup(data["attributes"], index)
            yield {
                "line": number,
                "pred_job": _lookup(order, pred),
                "succ_job": _lookup(order, succ),
                **dict(zip(_FIELDS, attrs, strict=True)),
            }
