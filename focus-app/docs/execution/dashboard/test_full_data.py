"""Verify the public field allowlist, exact cost rounding and receipt gates."""

import json

import pytest

if __package__:
    from . import full_data
else:
    import full_data


ARCHIVE = full_data.ROOT / "evidence/30"
CONTROL = ARCHIVE / "dated/1/python.json"


def test_projection_uses_only_public_scalars_and_local_times():
    data = full_data._payload(CONTROL, aircraft=1)
    assert data == {
        "jobs": 4688,
        "crew": 99,
        "scheduled": 442,
        "reasons": {"PART_NOT_RECEIVED": 891, "PREDECESSOR_NOT_EXECUTABLE": 3355},
        "cost": "$329,090.51",
        "late": 1,
        "links": 22004,
        "elapsed": "68.828",
        "executableTime": "54.260",
        "forecastTime": "13.732",
        "peak": 564,
        "input": "50.856",
        "rows": [
            {
                "line": 1201,
                "model": 10,
                "estimated": True,
                "unload": "2026-11-16",
                "due": "2026-11-19T00:00:00-05:00",
                "finish": "2026-11-24T02:35:00-05:00",
                "delay": 7355,
                "rate": "$64,431.05",
                "cost": "$329,090.51",
                "cents": 32909051,
                "stations": [
                    [700, "2026-10-26", 1125, 188],
                    [9901, "2026-10-30", 1125, 0],
                    [9902, "2026-11-05", 1125, 0],
                    [9903, "2026-11-11", 1125, 0],
                ],
            }
        ],
    }
    assert json.loads(json.dumps(data)) == data


@pytest.mark.parametrize(
    "source", [CONTROL, ARCHIVE / "staggered/50/native.json", ARCHIVE / "dated/reduced.json"]
)
def test_public_api_rejects_wrong_scale_suite_or_incomplete_forecast(source):
    with pytest.raises(ValueError):
        full_data.payload(source)


@pytest.mark.parametrize("issue", ["unplaced", "price", "skips", "station"])
def test_projection_fails_closed_for_invalid_evidence(tmp_path, issue):
    doc = json.loads(CONTROL.read_bytes())
    plan = doc["purposes"]["FORECAST"]
    if issue == "unplaced":
        plan["disposition_counts"] = {"BLOCKED": 1, "CONDITIONAL": 4687}
    elif issue == "price":
        plan["deliveries"][0]["penalty_cents"]["num"] += 1
    elif issue == "skips":
        doc["purposes"]["EXECUTABLE"]["required_skips"] = 1
    else:
        doc["release_window"]["lines"][0]["stations"][0][1] = "</script>"
    path = tmp_path / "tampered.json"
    path.write_text(json.dumps(doc))
    with pytest.raises(ValueError):
        full_data._payload(path, aircraft=1)
