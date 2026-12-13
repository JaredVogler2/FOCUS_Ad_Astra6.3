"""Producer reuse and fresh, run-scoped admission are separate checks."""

from dataclasses import replace
from datetime import datetime
from hashlib import sha256
from pathlib import Path

import pytest

from focus.codec import canonical_bytes, content_sha256, strict_loads
from focus.data.acquisition import acquire_admit, readback
from focus.data.datasets import FixtureDatasetReader
from focus.data.freshness import run_rejection
from tests.unit.test_acquisition import pair  # noqa: F401
from tests.unit.test_freshness import policy, tz  # noqa: F401
from tests.unit.test_pnet_export import CUT, OPTIONS, read
from tests.unit.test_pnet_export import pair as job_pair
from tools.pnet_export import SPEC, ExportError, export_rows
from tools.pnet_preload import check, main, prepare

SCOPE = "SITE=DEMO;PROGRAM=787"
REV = "owner-snapshot-37"
ROOT = Path(__file__).resolve().parents[2]


def binding(out, rows, **opts):
    doc = export_rows(rows, out, **(opts or OPTIONS))
    pin = prepare(
        out,
        manifest_sha=sha256((out / "manifest.json").read_bytes()).hexdigest(),
        scope=SCOPE,
        upstream_revision=REV,
    )
    proof = {
        "scope": SCOPE,
        "upstream_revision": REV,
        "confirmed_at_utc": CUT,
        "rows": doc["rows"],
        "content_sha": doc["content_sha"],
    }
    return {"binding_sha": pin, "scope": SCOPE, "confirmation": proof, "cutoff_utc": CUT}


@pytest.fixture
def exchange(tmp_path):
    out = tmp_path / "current"
    args = binding(out, [job_pair(), job_pair(), job_pair(MINOR_MODEL="8")])
    return out, args


@pytest.mark.parametrize(
    "change",
    [
        {"scope": "wrong"},
        {"upstream_revision": "later"},
        {"rows": True},
        {"rows": 0},
        {"rows": 2},
        {"confirmed_at_utc": "2026-10-26T10:01:00Z"},
        {"confirmed_at_utc": None},
        {"content_sha": "f" * 64},
        {"content_sha": "x"},
        {"extra": False},
    ],
)
def test_independent_as_of_confirmation_required(exchange, change):
    out, args = exchange
    args["confirmation"].update(change)
    with pytest.raises(ValueError):
        check(out, **args)


@pytest.mark.parametrize("name", ["pnet_dag.json", "manifest.json", "audit.jsonl"])
@pytest.mark.parametrize("failure", ["edit", "replace", "delete"])
def test_immutable_exchange_checked_on_every_reuse(exchange, name, failure):
    out, args = exchange
    path = out / name
    if failure == "edit":
        path.write_bytes(path.read_bytes() + b" ")
    elif failure == "replace":
        path.rename(out / "different")
        path.symlink_to(out / "different")
    else:
        path.unlink()
    with pytest.raises(ExportError):
        check(out, **args)


@pytest.mark.parametrize(
    "change",
    [
        {"OFFSET_MINUTES": 0},
        {"IS_HARD": "N"},
        {"SUCCESSOR_SOI": "Z"},
        {"MINOR_MODEL": "10"},
        {"RELATIONSHIP_TYPE": "FINISH <= FINISH"},
    ],
)
def test_equal_count_and_clock_cannot_hide_corrections(exchange, change):
    out, args = exchange
    new = out.parent / "new"
    corrected = binding(new, [job_pair(), job_pair(**change), job_pair(MINOR_MODEL="8")])
    assert args["confirmation"]["rows"] == corrected["confirmation"]["rows"]
    assert check(out, **args)["latest_load_utc"] == check(new, **corrected)["latest_load_utc"]
    with pytest.raises(ExportError, match="FULL_REFRESH_REQUIRED"):
        check(out, **(args | {"confirmation": corrected["confirmation"]}))
    with pytest.raises(ExportError, match="REVISION_MISMATCH"):
        check(new, **args)


def test_age_limit_exact_without_restamping_or_hiding_future(tmp_path):
    out = tmp_path / "table"
    args = binding(out, [job_pair(LOAD_TIMESTAMP="2026-10-24T18:00:00")])
    assert check(out, **args)["latest_load_utc"] == "2026-10-24T22:00:00Z"
    args["cutoff_utc"] = args["confirmation"]["confirmed_at_utc"] = "2026-10-26T10:00:00.000001Z"
    with pytest.raises(ExportError, match="INVALID_SOURCE_CLOCK"):
        check(out, **args)
    with pytest.raises(ExportError, match="FUTURE_LOAD"):
        binding(tmp_path / "future", [job_pair(LOAD_TIMESTAMP="2026-10-26T06:00:00.001")])


def test_cli_binding_and_new_cut(exchange, capsys):
    out, args = exchange
    manifest = sha256((out / "manifest.json").read_bytes()).hexdigest()
    common = [str(out), "--scope", SCOPE]
    assert main(["prepare", *common, "--manifest-sha", manifest, "--upstream-revision", REV]) == 0
    assert strict_loads(capsys.readouterr().out) == {
        "approved_stage_receipt": False,
        "binding_sha": args["binding_sha"],
    }
    proof = out.parent / "confirmation.json"
    new = "2026-10-26T18:00:00Z"
    proof.write_bytes(canonical_bytes(args["confirmation"] | {"confirmed_at_utc": new}))
    command = [
        "check",
        *common,
        "--binding-sha",
        args["binding_sha"],
        "--confirmation",
        str(proof),
        "--cutoff-utc",
        new,
    ]
    assert main(command) == 0
    result = strict_loads(capsys.readouterr().out)
    assert result["approved_stage_receipt"] is False and "status" not in result
    assert result["pnet_generation"]["confirmed_at_utc"] == new
    assert result["pnet_generation"]["captured_at_utc"] == CUT
    proof.write_bytes(b'{"upstream_revision":"private value"}')
    assert main(command) == 2
    failure = capsys.readouterr()
    assert not failure.out and "private value" not in failure.err


def receipt(out, args):
    return {
        "loader_version": "fixture",
        "extraction_instant_utc": CUT,
        "datasets": [
            {
                "dataset": "pnet_dag",
                "rows": args["confirmation"]["rows"],
                "status": "PUBLISHED",
                "extraction_instant_utc": CUT,
                "pnet_generation": check(out, **args),
            }
        ],
    }


def request(req, stage, tmp_path):
    path = tmp_path / (req.idempotency_key + ".json")
    path.write_bytes(canonical_bytes(stage))
    return replace(req, stage_receipt_path=path, expected_stage_receipt_sha=content_sha256(stage))


@pytest.fixture
def admitted(pair, tmp_path):  # noqa: F811
    req, deps = pair
    out = tmp_path / "demo"
    raw = FixtureDatasetReader().capture(
        SPEC, ROOT / "fixtures/inputs/manufacturing_demo", datetime.fromisoformat(CUT)
    )
    args = binding(out, raw.rows)
    stage = receipt(out, args)
    req = request(req, stage, tmp_path)
    result = acquire_admit(req, deps)
    assert not result.reject_code and deps.repo.head(req.scope).run_id == result.run_id
    return req, deps, stage, result


@pytest.mark.parametrize("change", ["correct", "delete", "duplicate"])
def test_changed_authoritative_rows_never_replace_head(admitted, change, tmp_path):
    req, deps, _stage, first = admitted
    out = tmp_path / "changed"
    old = read(tmp_path / "demo")
    rows = [dict(row) for row in old.rows]
    if change == "correct":
        rows[0]["OFFSET_MINUTES"] += 10
    elif change == "delete":
        rows.pop()
    else:
        rows[-1] = rows[0]
    binding(out, rows)

    class Reader(FixtureDatasetReader):
        def capture(self, spec, path, cutoff):
            return super().capture(spec, out if spec.name == SPEC.name else path, cutoff)

    second = acquire_admit(replace(req, idempotency_key="second"), replace(deps, reader=Reader()))
    assert second.reject_code == "PNET_GENERATION_MISMATCH"
    assert deps.repo.head(req.scope).run_id == first.run_id
    assert deps.snapshots.for_run(second.run_id) is None
    captured = readback(deps.repo.read_run(second.run_id), deps.repo)
    assert captured["pnet_dag"].content_sha != old.content_sha


def test_marker_constraints_and_legacy_compatibility(admitted, policy, tz):  # noqa: F811
    req, deps, stage, first = admitted
    captures = readback(deps.repo.read_run(first.run_id), deps.repo)
    entry = stage["datasets"][0]
    marker = entry["pnet_generation"]

    def reject(row, *, scope=SCOPE, top=None, cut=req.cutoff_utc):
        return run_rejection(
            captures, cut, policy, tz, (top or stage) | {"datasets": [row]}, scope=scope
        )

    assert reject(entry) is None
    assert reject({k: v for k, v in entry.items() if k != "pnet_generation"}) is None
    assert reject(entry, scope="different").code == "PNET_GENERATION_MISMATCH"
    assert reject(entry, top=stage | {"pnet_generation": marker}).code == "PNET_GENERATION_MISMATCH"
    for item in (
        None,
        False,
        [],
        {},
        marker | {"version": True},
        marker | {"version": 2},
        marker | {"source_timezone": "UTC"},
        marker | {"latest_load_utc": "2026-10-26T09:59:59Z"},
        marker | {"confirmed_at_utc": "2026-10-26T10:00:01Z"},
        marker | {"captured_at_utc": "2026-10-26T11:00:00Z"},
        marker | {"manifest_sha": "G" * 64},
        marker | {"upstream_revision": ""},
        marker | {"unexpected": "field"},
    ):
        assert reject(entry | {"pnet_generation": item}).code == "PNET_GENERATION_MISMATCH"
    for change in (
        {"rows": True},
        {"rows": 0},
        {"rows": 4.0},
        {"status": "READY"},
        {"dataset": "other"},
    ):
        assert reject(entry | change).code == "PNET_GENERATION_MISMATCH"
    later = "2026-10-27T22:00:01Z"
    assert (
        reject(
            entry
            | {
                "extraction_instant_utc": later,
                "pnet_generation": marker | {"confirmed_at_utc": later},
            },
            top=stage | {"extraction_instant_utc": later},
            cut=datetime.fromisoformat(later),
        ).code
        == "PNET_GENERATION_MISMATCH"
    )
