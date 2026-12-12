"""Read the build register without exposing commands or changing human evidence."""

import json
import re
from datetime import date
from pathlib import Path, PurePosixPath, PureWindowsPath
from typing import Any

from focus.codec import strict_loads

# The source revision recorded in ROOTS.md is independent of the app checkout.
_SPEC_COMMIT = "d6ba4aaa75095ef674f8a3d517666ab5cae02c31"

# Direct prerequisites from prompts/README.md, in build order.
_STAGES = {
    "00": ("READ FIRST — mission, non-negotiables, how to work", ()),
    "01": ("Program setup, toolchain, execution register, policy registry", ("00",)),
    "02": ("Canonical domain, identity, time, money, serialization", ("01",)),
    "03": ("Runtime host, configuration, identity and security baseline", ("02",)),
    "04": ("SQL Server persistence: schema, migrations, roles, repositories", ("02", "03")),
    "05": ("Source contracts, discovery and the complete WIP census", ("04",)),
    "06": ("Source runs, supplemental feeds, admission and planning snapshots", ("05",)),
    "07": ("Workforce: people, teams, org chart, pools, availability, team inference", ("06",)),
    "08": ("Certifications and eligibility", ("06", "07")),
    "09": ("Durations, crew demand and SQL statistics", ("06", "08")),
    "10": ("Calendars, shifts, control-station windows and due dates", ("06", "09")),
    "11": ("Precedence, rework and parts graph", ("06", "08", "09", "10")),
    "12": ("Quality inspections, buyoffs and the phase model", ("08", "09", "10", "11")),
    "13": (
        "Duty ledger, travel, capacity, activation and crew selection",
        ("08", "09", "10", "11", "12"),
    ),
    "14": ("Economics: the late-delivery penalty objective", ("06", "10", "11", "13")),
    "15": ("Whole-fleet scheduler (rich MAX)", ("11", "12", "13", "14")),
    "16": ("Incumbent defense and delivery commitments", ("13", "14", "15")),
    "17": ("Plan repair between full solves and the search budget", ("15", "16")),
    "18": (
        "Independent validator and mutation corpus",
        ("06", "07", "08", "09", "10", "11", "12", "13", "14", "15", "16", "17"),
    ),
    "19": ("Publication, acceptance, frozen goals, read model and dispatch", ("16", "18")),
    "20": (
        "Pre-shift pipeline, workers and the 20-minute window",
        ("06", "07", "08", "09", "10", "11", "12", "13", "14", "15", "16", "17", "18", "19"),
    ),
    "21": ("Observations: actuals, plan of record, disruptions and excusals", ("19", "20")),
    "22": ("Canonical team-shift scoring, rollups and job outcomes", ("21",)),
    "23": ("Recognition, XP, badges and progression", ("22",)),
    "24": ("Gridiron I: league domain, canonical evidence and team ratings", ("22", "23")),
    "25": ("Gridiron II: game simulation, weekly worker and persistence", ("24",)),
    "26": ("Web shell, API, identity scopes and commands", ("19", "22")),
    "27": ("Operational dashboards (17 views)", ("26",)),
    "28": ("Gridiron III: cards, gamecenter and standings UI", ("25", "26", "27")),
    "29": ("Digital twin, scenarios and grounded explanations", ("19", "22", "27")),
    "30": (
        "Floor simulation, calibration, scale and performance",
        ("15", "16", "17", "18", "19", "20", "21", "22"),
    ),
    "31": (
        "Acceptance, release review, deployment and operations",
        tuple(f"{i:02}" for i in range(31)),
    ),
}
_GATE_IDS = tuple(f"LG-{i:02}" for i in range(1, 14)) + tuple(f"OPT-{i:02}" for i in range(1, 8))
_STATUSES = (
    "not_started",
    "in_progress",
    "implemented",
    "fixture_verified",
    "live_verified",
    "blocked_live",
)
_LISTS = ("changed_paths", "interfaces", "case_results", "commands", "evidence", "remaining_gaps")
_PROGRESS = """# Progress

See [owner requirements](OWNER_REQUIREMENTS.md) for dated quotations and [self-check](SELF_CHECK.md)
for the orientation answers.

## Current stage

See [the execution register](STATUS.json).

## Last session

- Done
- Measured
- Blocked (on whom)
- Next

## Open questions for the owner

## Deviations from the specification

Record each deviation in [the decisions register](DECISIONS.md).
"""


def _new_register(root: Path) -> dict:
    # Initialization itself verifies nothing, including the stage 00 self-check.
    return {
        "schema_version": 1,
        "app_root": str(root.resolve()),
        "spec_repository_commit": _SPEC_COMMIT,
        "spec_repository_sha": _SPEC_COMMIT,
        "stages": {
            number: {
                "title": title,
                "status": "not_started",
                "fixture_verified": False,
                "live_verified": False,
                **{key: [] for key in _LISTS},
            }
            for number, (title, _) in _STAGES.items()
        },
        "gates": {
            gate: {"status": "open", "evidence": None, "date": None, "reason": None}
            for gate in _GATE_IDS
        },
    }


def _create_missing(path: Path, content: str) -> None:
    try:
        with path.open("x", encoding="utf-8", newline="\n") as file:
            file.write(content)
    except FileExistsError:
        if not path.is_file():
            raise ValueError(f"{path.name} must be a file") from None


def _text(value: Any) -> bool:
    return isinstance(value, str) and bool(value.strip())


def _check_stage(number: str, entry: dict) -> None:
    if not isinstance(entry, dict) or not _text(entry.get("title")):
        raise ValueError(f"Stage {number} needs a title")
    state = entry.get("status")
    fixture = entry.get("fixture_verified")
    live = entry.get("live_verified")
    if (
        state not in _STATUSES
        or live is not (state == "live_verified")
        or not isinstance(fixture, bool)
        or (state != "blocked_live" and fixture != (state in ("fixture_verified", "live_verified")))
    ):
        raise ValueError(f"Stage {number} has inconsistent status or verification flags")
    for key in _LISTS:
        values = entry.get(key)
        if not isinstance(values, list) or (
            key not in ("case_results", "commands") and not all(map(_text, values))
        ):
            raise ValueError(f"Stage {number} has invalid {key}")

    # Stage 00 predates the structured command and case receipts (X-TEST-17).
    for item in entry["commands"]:
        if number == "00" and _text(item):
            continue
        if (
            not isinstance(item, dict)
            or not _text(item.get("cmd"))
            or type(item.get("exit")) is not int
        ):
            raise ValueError(f"Stage {number} needs a command and integer exit code")
    for case in entry["case_results"]:
        if number == "00" and _text(case):
            continue
        if (
            not isinstance(case, dict)
            or not _text(case.get("case"))
            or not _text(case.get("evidence"))
            or not {"expected", "observed"} <= case.keys()
            or not isinstance(case.get("pass"), bool)
        ):
            raise ValueError(f"Stage {number} has an incomplete case result")
        if fixture and not case["pass"]:
            raise ValueError(f"Stage {number} claims verification with a failing case")
    if fixture and (
        not entry["evidence"]
        or (number != "00" and not all((entry["case_results"], entry["commands"])))
    ):
        raise ValueError(f"Stage {number} lacks verification evidence")


def _gate_states(root: Path, gates: dict) -> dict:
    if not isinstance(gates, dict) or gates.keys() != set(_GATE_IDS):
        raise ValueError("Expected LG-01 through LG-13 and OPT-01 through OPT-07")
    states = {}
    for name in _GATE_IDS:
        gate = gates[name]
        if not isinstance(gate, dict) or not {"date", "reason", "evidence", "status"} <= gate.keys():
            raise ValueError(f"Gate {name} is incomplete")
        state = gate["status"]
        if state not in ("open", "in_progress", "closed", "not_applicable"):
            raise ValueError(f"Gate {name} has invalid status")
        if state == "closed":
            try:
                date.fromisoformat(gate["date"])
            except (TypeError, ValueError):
                raise ValueError(f"Gate {name} needs a date") from None
            if not _text(gate["evidence"]) or not (root / gate["evidence"]).is_file():
                raise ValueError(f"Gate {name} needs evidence")
        if state == "not_applicable" and not _text(gate["reason"]):
            raise ValueError(f"Gate {name} needs an owner reason")
        states[name] = state
    return states


def _summary(root: Path, data: dict) -> dict:
    if (
        not isinstance(data, dict)
        or type(data.get("schema_version")) is not int
        or data["schema_version"] != 1
    ):
        raise ValueError("Expected STATUS.json schema version 1")
    recorded_root = data.get("app_root")
    if not _text(recorded_root) or not (
        PurePosixPath(recorded_root).is_absolute() or PureWindowsPath(recorded_root).is_absolute()
    ):
        raise ValueError("STATUS.json needs the original absolute app_root")
    commit = data.get("spec_repository_commit")
    if (
        not _text(commit)
        or not re.fullmatch("[0-9a-f]{40}", commit)
        or commit != data.get("spec_repository_sha")
    ):
        raise ValueError("STATUS.json needs matching specification commit IDs")
    stages = data.get("stages")
    if not isinstance(stages, dict) or stages.keys() != _STAGES.keys():
        raise ValueError("STATUS.json must contain stages 00 through 31")
    next_stage = None
    for number, (_, needs) in _STAGES.items():
        stage = stages[number]
        _check_stage(number, stage)
        if stage["status"] != "not_started":
            for prior in needs:
                if not stages[prior]["fixture_verified"]:
                    raise ValueError(f"Stage {number} needs fixture verification of stage {prior}")
        if next_stage is None and not stage["fixture_verified"]:
            next_stage = number

    return {
        "spec_repository_commit": commit,
        "spec_repository_sha": commit,
        "stages": {number: stages[number]["status"] for number in _STAGES},
        "next_stage": next_stage,
        # An older register predating X-TEST-20 has no recorded go-live state.
        "gates": _gate_states(root, data["gates"]) if "gates" in data else None,
    }


def status(app_root: Path, *, init: bool = False) -> dict:
    """Report stage and gate states. With --init, create only missing files."""
    directory = app_root / "docs" / "execution"
    path = directory / "STATUS.json"
    if init:
        directory.mkdir(parents=True, exist_ok=True)
        if not path.exists():
            _create_missing(
                path, json.dumps(_new_register(app_root), indent=2, ensure_ascii=False) + "\n"
            )
    try:
        data = strict_loads(path.read_bytes())
    except FileNotFoundError:
        raise ValueError("Missing STATUS.json. Run status --init") from None
    except (OSError, ValueError):
        raise ValueError("Cannot read a valid STATUS.json") from None
    summary = _summary(app_root, data)
    if init:
        _create_missing(directory / "PROGRESS.md", _PROGRESS)
    return summary
