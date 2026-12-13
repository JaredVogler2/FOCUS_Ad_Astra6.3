"""Embed the six-team synthetic league only, with no person or ranking inputs."""

import argparse
import json
import re
from pathlib import Path

HERE = Path(__file__).resolve().parent
ROOT = HERE.parents[2]
ARCHIVE = ROOT / "evidence/24/game.json"
HTML = HERE / "index.html"
MARKER = b'<script type="application/json" id="game-data">'
TEAMS = {
    "FLT": "Flight",
    "RIV": "Riveters",
    "STL": "Steel",
    "TRQ": "Torque",
    "VLT": "Volt",
    "WNG": "Wing",
}
MEASURES = {
    "FIRST_PASS_QUALITY",
    "GATE_RECOVERY",
    "OUTPUT_ATTAINMENT",
    "PLAN_ADHERENCE",
    "SEQUENCE_DISCIPLINE",
}
FEEDS = {"JOB_OUTCOME", "TEAM_SHIFT_PERFORMANCE", "DEFECT_EVIDENCE", "GOAL_UNITS"}
COMPONENTS = {"B0", "B", "D", "E", "O", "Cp", "U", "Uc", "oos_affected"}
CASES = {
    (4, "TRQ"): ("NEUTRAL", "neutral", ["NO_PLANNED_WORK"]),
    (6, "VLT"): ("UNKNOWN", "unknown", ["SHIFTS_NOT_SCORED: 1 of 10"]),
    (7, "STL"): ("UNKNOWN", "demonstration", ["RECONCILIATION_FAILED:R1"]),
}
CONTRACT = {
    "authority": "GAME_ONLY",
    "official_employment_grade": False,
    "league": "DEMO-LEAGUE",
    "league_mode": "FIXTURE",
    "policy_status": "DEMONSTRATION",
}


def require(value, code):
    if not value:
        raise ValueError(code)


def number(row, *, ratio=False):
    require(
        isinstance(row, dict)
        and set(row) == {"den", "num"}
        and all(type(x) is int for x in row.values()),
        "INVALID_QUANTITY",
    )
    n, d = row["num"], row["den"]
    if ratio:
        require(0 <= n <= d <= 1_000_000 and d > 0, "INVALID_RATIO")
        return [n, d]
    # Only this fixture has integral inputs. Never truncate fractional work.
    require(d == 1 and 0 <= n <= 1_000_000, "INVALID_SAMPLE")
    return n


def measures_for(team):
    rows = team["measures"]
    require(len(rows) == 5 and {r["code"] for r in rows} == MEASURES, "INVALID_MEASURES")
    out = {}
    for m in rows:
        require(
            set(m) == {"code", "numerator", "denominator", "unit", "raw", "reason", "source_digest_sha"}
            and re.fullmatch("[a-f0-9]{64}", m["source_digest_sha"]),
            "INVALID_MEASURE",
        )
        key = m["code"]
        require(m["unit"] == ("jobs" if key == "FIRST_PASS_QUALITY" else "minutes"), "WRONG_UNIT")
        missing = team["canonical_status"] == "unknown" and key not in {
            "FIRST_PASS_QUALITY",
            "GATE_RECOVERY",
        }
        reason = "INPUT_UNKNOWN" if missing else "NO_SAMPLE" if team["status"] == "NEUTRAL" else None
        require(m["reason"] == reason and (m["raw"] is None) == bool(reason), "UNSUPPORTED_RATE")
        n, d = number(m["numerator"]), number(m["denominator"])
        require((d == 0) == (reason == "NO_SAMPLE"), "INVALID_SAMPLE")
        out[key] = {
            "top": n,
            "base": d,
            "raw": None if reason else number(m["raw"], ratio=True),
            "reason": reason,
            "digest": m["source_digest_sha"],
        }
    return out


def team_for(team, week):
    require(
        set(team)
        == {
            "name",
            "short_name",
            "code",
            "status",
            "canonical_status",
            "reasons",
            "overall",
            "offense",
            "defense",
            "components",
            "checks",
            "measures",
        },
        "INVALID_TEAM",
    )
    code = team["code"]
    require(team["short_name"] == code and team["name"] == TEAMS[code], "INVALID_LABEL")
    disposition = CASES.get((week, code), ("READY", "demonstration", []))
    require((team["status"], team["canonical_status"], team["reasons"]) == disposition, "INVALID_STATE")
    for key in ("overall", "offense", "defense"):
        value = team[key]
        if team["status"] == "UNKNOWN":
            require(value is None, "RATING_MUST_BE_WITHHELD")
        else:
            require(
                isinstance(value, str) and re.fullmatch(r"(?:\d{1,2}\.\d|100\.0)", value),
                "INVALID_RATING",
            )
    checks = team["checks"]
    require(
        len(checks) == 6 and {r["id"] for r in checks} == {f"R{i}" for i in range(1, 7)},
        "INCOMPLETE_CHECKS",
    )
    for row in checks:
        failed = week == 7 and code == "STL" and row["id"] == "R1"
        require(set(row) == {"id", "passed"} and row["passed"] is (not failed), "INVALID_CHECK")
    require(set(team["components"]) == COMPONENTS, "INVALID_TOTALS")
    return {
        **{k: team[k] for k in ("code", "name", "status", "overall", "offense", "defense")},
        "components": {k: number(v) for k, v in team["components"].items()},
        "checks": {r["id"]: r["passed"] for r in checks},
        "measures": measures_for(team),
    }


def project(source):
    require(
        set(source) == set(CONTRACT) | {"weeks"}
        and source["official_employment_grade"] is False
        and all(source[k] == v for k, v in CONTRACT.items()),
        "NOT_THE_DEMO",
    )
    history = []
    versions = [(n, 1) for n in range(1, 9)] + [(8, 2)]
    for w, (week, revision) in zip(source["weeks"], versions, strict=True):
        require(
            set(w) == {"week", "revision", "iso_week", "teams", "feeds"}
            and type(w["week"]) is int
            and type(w["revision"]) is int
            and (w["week"], w["revision"], w["iso_week"]) == (week, revision, f"2026-W{32 + week}"),
            "INVALID_VERSION",
        )
        require(len(w["teams"]) == 6 and {t["code"] for t in w["teams"]} == set(TEAMS), "INVALID_TEAMS")
        feeds = w["feeds"]
        require(len(feeds) == 4 and {r["code"] for r in feeds} == FEEDS, "INVALID_FEEDS")
        for row in feeds:
            require(
                set(row) == {"code", "rows", "status"}
                and row["status"] == "ROWS"
                and type(row["rows"]) is int
                and 0 < row["rows"] < 1_000_000,
                "INVALID_FEED",
            )
        history.append(
            {
                "week": week,
                "revision": revision,
                "iso_week": w["iso_week"],
                "feeds": {r["code"]: r["rows"] for r in feeds},
                "teams": {
                    t["code"]: team_for(t, week) for t in sorted(w["teams"], key=lambda t: t["code"])
                },
            }
        )
    prior, current = (w["teams"] for w in history[-2:])
    require([code for code in TEAMS if prior[code] != current[code]] == ["RIV"], "INVALID_REVISION")
    require(
        [k for k in COMPONENTS if prior["RIV"]["components"][k] != current["RIV"]["components"][k]]
        == ["Cp"],
        "FROZEN_SCOPE_CHANGED",
    )
    require(
        (prior["RIV"]["components"]["Cp"], current["RIV"]["components"]["Cp"]) == (29790, 29850),
        "WRONG_CREDIT",
    )
    for key in ("overall", "offense", "defense"):
        require(
            history[2]["teams"]["TRQ"][key] == history[3]["teams"]["TRQ"][key], "NEUTRAL_MUST_CARRY"
        )
    return {**CONTRACT, "weeks": history}


def archive():
    require(ARCHIVE.stat().st_size <= 128 * 1024, "UNEXPECTED_ARCHIVE_SIZE")
    return project(json.loads(ARCHIVE.read_text(encoding="utf-8")))


def embed(check):
    current = HTML.read_bytes()
    require(current.count(MARKER) == 1, "MARKER_REQUIRED")
    prefix, body = current.split(MARKER)
    _, tail = body.split(b"</script>", 1)
    content = json.dumps(archive(), allow_nan=False, separators=(",", ":"))
    safe = content.replace("<", r"\u003c").replace(">", r"\u003e").replace("&", r"\u0026")
    output = prefix + MARKER + safe.encode("ascii") + b"</script>" + tail
    if check:
        require(output == current, "STALE_GAME_ARCHIVE")
    elif output != current:
        require(current == HTML.read_bytes(), "PREVIEW_CHANGED")
        HTML.write_bytes(output)


if __name__ == "__main__":
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("--check", action="store_true")
    embed(parser.parse_args().check)
