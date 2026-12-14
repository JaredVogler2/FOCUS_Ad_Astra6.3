"""Offline variants only. No policy file, plan, evaluation or ranking is written."""

from dataclasses import replace
from pathlib import Path
from types import MappingProxyType

from focus.performance import score
from focus.policy import _freeze, load_policy, policy_hashes

HERE = Path(__file__).resolve().parent
ACTIVE = load_policy(HERE.parents[2], "grading-demo-v1")


def _variant(weight):
    if weight == 80:
        return ACTIVE
    source = dict(ACTIVE.content_document)
    values = dict(ACTIVE.values)
    rows = dict(source["values"])
    for key, part in (("score.attainment_weight", weight), ("score.adherence_weight", 100 - weight)):
        fields = {"value": f"0.{part:02d}", "authority": "demo_default", "ref": "Offline sensitivity"}
        rows[key] = {**rows[key], **fields}
        values[key] = replace(values[key], **fields)
    document = _freeze({**source, "values": rows})
    semantic, content = policy_hashes(document)
    trial = replace(
        ACTIVE,
        values=MappingProxyType(values),
        semantic_sha=semantic,
        content_sha=content,
        content_document=document,
    )
    if score.score_policy_errors(trial):
        raise ValueError("Invalid study weights")
    return trial


POLICIES = {f"{w}/{100 - w}": _variant(w) for w in range(60, 81, 5)}
