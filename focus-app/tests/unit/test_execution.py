"""Execution register checks, including the A72 initialization groundwork."""

import json
from pathlib import Path

import pytest

from focus.execution import status

_REGISTER = Path("docs/execution/STATUS.json")
_PROGRESS = _REGISTER.with_name("PROGRESS.md")


@pytest.fixture
def register(tmp_path):
    status(tmp_path, init=True)
    return json.loads((tmp_path / _REGISTER).read_bytes())


def test_status_requires_explicit_init(tmp_path):
    with pytest.raises(ValueError, match="--init"):
        status(tmp_path)
    assert not list(tmp_path.iterdir())


def test_status_init_is_idempotent(tmp_path):
    first = status(tmp_path, init=True)
    assert first["stages"] == {f"{index:02}": "not_started" for index in range(32)}
    assert first["next_stage"] == "00"
    assert first["gates"] == {
        **{f"LG-{i:02}": "open" for i in range(1, 14)},
        **{f"OPT-{i:02}": "open" for i in range(1, 8)},
    }
    original = {p: (tmp_path / p).read_bytes() for p in (_REGISTER, _PROGRESS)}
    created = json.loads(original[_REGISTER])
    assert created["spec_repository_commit"] == created["spec_repository_sha"]
    assert created["app_root"] == str(tmp_path.resolve())
    assert all(stage["title"] and not stage["evidence"] for stage in created["stages"].values())
    assert b"OWNER_REQUIREMENTS.md" in original[_PROGRESS]
    assert status(tmp_path, init=True) == status(tmp_path) == first
    assert {p: (tmp_path / p).read_bytes() for p in original} == original


def test_keep_human_evidence_and_progress_in_moved_checkout(tmp_path):
    shipped = Path(__file__).resolve().parents[2] / _REGISTER
    path = tmp_path / _REGISTER
    path.parent.mkdir(parents=True)
    source = json.loads(shipped.read_bytes())
    # Model the original register before the go-live fields were introduced.
    source.pop("gates", None)
    source["stages"]["00"]["commands"].append("local witness only")
    saved = json.dumps(source, indent=4).encode()
    path.write_bytes(saved)
    (tmp_path / _PROGRESS).write_bytes(b"Handwritten\r\n")
    report = status(tmp_path, init=True)
    assert report["stages"]["00"] == "fixture_verified"
    assert report["gates"] is None
    assert "local witness" not in json.dumps(report)
    assert path.read_bytes() == saved
    assert (tmp_path / _PROGRESS).read_bytes() == b"Handwritten\r\n"


@pytest.mark.parametrize("bad", [b"{", b'{"a":1,"a":2}', b"[]", b"null", b"\xff"])
def test_init_never_repairs_an_invalid_register(tmp_path, bad):
    path = tmp_path / _REGISTER
    path.parent.mkdir(parents=True)
    path.write_bytes(bad)
    with pytest.raises(ValueError):
        status(tmp_path, init=True)
    assert path.read_bytes() == bad
    assert not (tmp_path / _PROGRESS).exists()


@pytest.mark.parametrize(
    "field,value",
    [
        ("schema_version", True),
        ("spec_repository_sha", "0" * 40),
        ("app_root", "relative"),
        ("stages", {"00": {}}),
        ("gates", {}),
    ],
)
def test_register_schema(tmp_path, register, field, value):
    register[field] = value
    (tmp_path / _REGISTER).write_text(json.dumps(register))
    with pytest.raises(ValueError):
        status(tmp_path)


@pytest.mark.parametrize(
    "field,value",
    [
        ("title", " "),
        ("status", "started"),
        ("status", "fixture_verified"),
        ("status", []),
        ("fixture_verified", 0),
        ("live_verified", True),
        ("changed_paths", None),
        ("evidence", [""]),
        ("case_results", [{"case": "A02", "pass": True}]),
        ("commands", [{"cmd": "test", "exit": False}]),
    ],
)
def test_invalid_stage(tmp_path, register, field, value):
    register["stages"]["00"][field] = value
    (tmp_path / _REGISTER).write_text(json.dumps(register))
    with pytest.raises(ValueError, match="00"):
        status(tmp_path)


def test_dependencies_require_fixture_evidence(tmp_path, register):
    stages = register["stages"]
    stages["00"]["status"] = "implemented"
    stages["01"]["status"] = "in_progress"
    (tmp_path / _REGISTER).write_text(json.dumps(register))
    with pytest.raises(ValueError, match="01.*00"):
        status(tmp_path)

    stages["00"].update(status="fixture_verified", fixture_verified=True)
    (tmp_path / _REGISTER).write_text(json.dumps(register))
    with pytest.raises(ValueError, match="evidence"):
        status(tmp_path)


def test_fixture_gate_and_live_verification_are_separate(tmp_path, register):
    stages = register["stages"]
    stages["00"].update(
        status="live_verified",
        fixture_verified=True,
        live_verified=True,
        evidence=["evidence/00/REPORT.md"],
    )
    result = {
        "case": "A144",
        "expected": "same",
        "observed": "same",
        "evidence": "evidence/01/REPORT.md",
        "pass": True,
    }
    stages["01"].update(
        status="blocked_live",
        fixture_verified=True,
        case_results=[result],
        commands=[{"cmd": "pytest", "exit": 0}],
        evidence=[result["evidence"]],
        remaining_gaps=["Awaiting operator"],
    )
    (tmp_path / _REGISTER).write_text(json.dumps(register))
    assert status(tmp_path)["next_stage"] == "02"
    result["pass"] = False
    (tmp_path / _REGISTER).write_text(json.dumps(register))
    with pytest.raises(ValueError, match="01"):
        status(tmp_path)


def test_gate_closure_requires_dated_evidence_or_owner_reason(tmp_path, register):
    gate = register["gates"]["LG-01"]
    gate.update(status="closed", evidence="evidence.txt", date="2026-12-12")
    path = tmp_path / _REGISTER
    path.write_text(json.dumps(register))
    with pytest.raises(ValueError, match="LG-01"):
        status(tmp_path)
    (tmp_path / "evidence.txt").write_text("Installer's receipt")
    assert status(tmp_path)["gates"]["LG-01"] == "closed"

    gate.update(status="not_applicable", date=None, evidence=None)
    path.write_text(json.dumps(register))
    with pytest.raises(ValueError, match="LG-01"):
        status(tmp_path)
    gate["reason"] = "Owner documented the exception"
    path.write_text(json.dumps(register))
    assert status(tmp_path)["gates"]["LG-01"] == "not_applicable"


def test_branch_must_meet_its_own_dependencies(tmp_path, register):
    # Dashboard 27 needs web 26. Gridiron views 28 additionally need the league in 25.
    stages = register["stages"]
    for number, stage in stages.items():
        if number <= "22" or number in {"26", "27"}:
            evidence = f"evidence/{number}/REPORT.md"
            stage.update(
                status="fixture_verified",
                fixture_verified=True,
                evidence=[evidence],
                commands=[{"cmd": "pytest", "exit": 0}],
                case_results=[
                    {"case": "sample", "expected": 1, "observed": 1, "pass": True, "evidence": evidence}
                ],
            )
    path = tmp_path / _REGISTER
    path.write_text(json.dumps(register))
    assert status(tmp_path)["next_stage"] == "23"
    stages["28"]["status"] = "in_progress"
    path.write_text(json.dumps(register))
    with pytest.raises(ValueError, match="28.*25"):
        status(tmp_path)
