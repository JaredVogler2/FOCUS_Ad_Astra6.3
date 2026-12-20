"""Keep all captured values and digests. Share repeated, identical rows in the review copy."""

from argparse import ArgumentParser
from hashlib import sha256
from pathlib import Path

from focus.codec import canonical_bytes, strict_loads
from tools.order_refresh import FEEDS

ORDER = ("full", "changes", "stream", "both", "both", "stream", "changes", "full")


def pack(folder):
    common = {}
    rows = []
    for i, arm in enumerate(ORDER, 1):
        raw = (folder / f"{i}-{arm}.json").read_bytes()
        record = strict_loads(raw)
        if canonical_bytes(record) + b"\n" != raw or record["mode"] != arm:
            raise ValueError("Unexpected source output")
        if i == 1:
            common = record["feeds"]
        if record["feeds"].keys() != FEEDS | {"team_inference"}:
            raise ValueError("Incomplete registry")
        record["feeds"] = {k: v for k, v in record["feeds"].items() if v != common[k]}
        rows.append({"sha256": sha256(raw).hexdigest(), "values": record})
    return {"first": common, "rows": rows}


def restore(packet):
    for r in packet["rows"]:
        result = dict(r["values"], feeds=packet["first"] | r["values"]["feeds"])
        if sha256(canonical_bytes(result) + b"\n").hexdigest() != r["sha256"]:
            raise ValueError("Changed receipt")
        yield result


if __name__ == "__main__":
    parser = ArgumentParser(description=__doc__)
    parser.add_argument("source", type=Path)
    parser.add_argument("output", type=Path)
    args = parser.parse_args()
    data = pack(args.source)
    for study in restore(data):
        print(study["mode"], study["combined_ns"], study["peak_mib"])
    with args.output.open("xb") as file:
        file.write(canonical_bytes(data) + b"\n")
