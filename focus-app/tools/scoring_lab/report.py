"""Synthetic reports. Private root selection is mandatory for later company studies."""

import json
import os
from collections.abc import Mapping
from dataclasses import fields, is_dataclass
from datetime import date
from decimal import Decimal
from fractions import Fraction
from pathlib import Path
from tempfile import NamedTemporaryFile

LABEL = "Synthetic — internal consistency only"
ROOT = Path(__file__).resolve().parents[3]


def private_path(out):
    configured = os.environ.get("FOCUS_LAB_PRIVATE_DIR")
    if not configured:
        raise ValueError("PRIVATE_OUTPUT_REQUIRED")
    base = Path(configured).expanduser().resolve()
    path = Path(out).expanduser().resolve()
    if (
        not Path(configured).is_absolute()
        or not path.is_relative_to(base)
        or path.is_relative_to(ROOT)
        or base.is_relative_to(ROOT)
    ):
        raise ValueError("PRIVATE_OUTPUT_REQUIRED")
    return path


def plain(data):
    if is_dataclass(data):
        return {
            f.name: plain(getattr(data, f.name))
            for f in fields(data)
            if not f.metadata.get("omit_if_none") or getattr(data, f.name) is not None
        }
    if isinstance(data, Mapping):
        return {str(k): plain(v) for k, v in data.items()}
    if isinstance(data, (tuple, list)):
        return [plain(v) for v in data]
    if isinstance(data, (Fraction, Decimal, date, Path)):
        return str(data)
    return data


def encode(data):
    return json.dumps(
        plain(data), sort_keys=True, separators=(",", ":"), ensure_ascii=False, allow_nan=False
    ).encode()


def write(path, data):
    path = Path(path)
    path.parent.mkdir(parents=True, exist_ok=True)
    raw = (
        data.encode() if isinstance(data, str) else encode({"label": LABEL, "synthetic": True, **data})
    )
    with NamedTemporaryFile(dir=path.parent, delete_on_close=False) as stream:
        stream.write(raw)
        stream.close()
        Path(stream.name).replace(path)
    return path


def axiom_report(out, table):
    from focus.simulation.benchmark_receipts import provenance
    from tools.scoring_lab.facts import grading

    write(
        out / "axioms.json",
        {
            **table,
            "grading_policy_id": grading().policy_id,
            "grading_policy_sha": grading().semantic_sha,
            **provenance(),
        },
    )
    body = [
        "# Team scoring axioms",
        "",
        LABEL,
        "",
        f"Each method was checked on {table['examples_per_variant']} inputs, including {table['mixed_examples_per_variant']} with mixed tiers, multiple aircraft and heterogeneous pooling.",
        "Negative controls are retained only to check the method.",
        "",
        "| Candidate | Observed failures | Expected controls matched |",
        "| --- | --- | --- |",
    ]
    for name, row in table["candidates"].items():
        body.append(f"| {name} | {', '.join(row['failures']) or 'None'} | {row['control_matched']} |")
    return write(out / "AXIOMS.md", "\n".join(body) + "\n")
