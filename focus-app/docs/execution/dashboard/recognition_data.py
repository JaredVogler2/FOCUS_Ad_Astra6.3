"""Export the two dated, team-scoped demonstration streams as safe offline data."""

from __future__ import annotations

import argparse
import json
import sys
from collections import Counter
from datetime import date, datetime
from fractions import Fraction
from pathlib import Path

if __package__:
    from . import performance_data
else:
    import performance_data

ROOT = performance_data.ROOT
HTML = performance_data.HTML
ARCHIVE = ROOT / "evidence/23/dashboard-recognition.json"
MARKER = b'<script type="application/json" id="recognition-data">'
WEEK = "2026-W44"
AT = "2026-10-26T20:00:00Z"
SHIFT = "DEMO:2026-10-26:S1"
TYPES = ("completion_credited", "dependency_unlocked", "excusal_decided")
TEAMS = {6: ["PROD-A", "PROD-B"], 50: ["PROD-B"]}


def require(ok, code):
    if not ok:
        raise ValueError(code)


def xp(value):
    """Display these samples exactly. Refuse any value needing finer precision."""
    tenths = Fraction(value) * 10
    require(tenths.denominator == 1 and tenths >= 0, "XP_PRECISION")
    units, remainder = divmod(tenths.numerator, 10)
    return str(units) + (f".{remainder}" if remainder else "")


def sample(root, results):
    from dataclasses import replace

    from focus.config import load_settings
    from focus.data.recognition_store import RecognitionStore
    from focus.performance import history
    from focus.runtime import build_services
    from focus.web.recognition_api import recognition_report
    from focus.web.security import DEMO_PERSONAS

    # Use the fixture evaluator for the source census and retained evaluation evidence only.
    cfg = load_settings(
        {
            "FOCUS_ROLE": "evaluator",
            "FOCUS_MODE": "fixture",
            "FOCUS_RUNTIME_DIR": str(root.resolve(strict=True)),
        }
    )
    svc = build_services(cfg)
    aircraft = results["aircraft"]
    require(performance_data.export(svc, aircraft) == results, "SHIFT_ARCHIVE_MISMATCH")
    units = {}
    for row in history.rows(svc):
        e = row.evaluation
        require(
            row.shift_id == SHIFT and e.knowledge_time_utc == datetime.fromisoformat(AT), "WRONG_SHIFT"
        )
        for job in history.evidence(svc, e)["shift"]["jobs"]:
            uid = job["unit_id"]
            require(uid and uid not in units, "UNEXPECTED_UNIT")
            units[uid] = (e, row.shift.plan_of_record_id, job)

    # Read the exact web report. Resolve links offline, then discard all internal identifiers.
    reader = replace(svc, settings=replace(cfg, role="web"))
    scope = DEMO_PERSONAS["manager"].scope
    data = recognition_report(reader, scope, week=WEEK)
    require(
        data["policy"]["status"] == "DEMONSTRATION" and not data["badge_history"],
        "UNEXPECTED_POLICY_OR_BADGES",
    )
    activity = []
    records = RecognitionStore(reader.repositories.plans.store, role="web").events(cfg.scope_key)
    references = {(r.team, r.event_type, r.earning_unit_ids): r for r in records}
    require(0 < len(records) == len(references) == len(data["events"]) <= 32, "UNEXPECTED_EVENT_COUNT")
    teams = []
    for team in data["teams"]:
        key = team["team"]
        scoped = recognition_report(reader, scope, team=key, week=WEEK)
        events = [r for r in data["events"] if r["team"] == key]
        require(scoped["teams"] == [team] and scoped["events"] == events, "TEAM_SCOPE_MISMATCH")
        (count,) = scoped["inflation"]["awards_per_team_week"]
        require(
            count["week"] == WEEK and count["team"] == key and count["code"] is None, "UNEXPECTED_ALERT"
        )
        teams.append(
            {
                "team": key,
                "xp": xp(team["xp"]),
                "level": team["level"],
                "into": xp(scoped["into_level"][key]),
                "threshold": team["next_threshold"],
                "badges": len(team["badges"]),
                "awards": count["awards"],
                "alert_above": count["threshold"],
            }
        )
        for event in events:
            kind = event["type"]
            require(
                kind in TYPES
                and len(event["units"]) == 1
                and event["created_at"] == datetime.fromisoformat(AT),
                "UNEXPECTED_EVENT",
            )
            stored = references.pop((key, kind, event["units"]))
            context = stored.frozen_context
            e, plan_id, job = units[event["units"][0]]
            require(
                e.team == key
                and e.evaluation_id == context["evaluation_id"]
                and context["plan_id"] == plan_id
                and context["shift_id"] == SHIFT
                and stored.value == event["value"]
                and event["revision"] == 1
                and job["minutes"]["den"] == 1
                and job["outcome"] == ("excused" if kind == "excusal_decided" else "done"),
                "UNVERIFIED_EVENT",
            )
            detail = {}
            if kind == "completion_credited":
                detail = {
                    "gate": context["effective_gate_date"],
                    "valuation": context["valuation_date"],
                    "basis": context["gate_basis"],
                    "factor": context["behind_factor"],
                }
            elif kind == "dependency_unlocked":
                detail = {
                    "released": len({ref for ref in stored.evidence_refs if ref.startswith("JOB-")})
                }
            else:
                detail = {"decision": context["decision"]}
            activity.append(
                {
                    "team": key,
                    "type": kind,
                    "line": job["line_number"],
                    "job": job["soi"],
                    "minutes": job["minutes"]["num"],
                    "xp": xp(event["value"]),
                    "detail": detail,
                }
            )
    require(not references, "INCOMPLETE_WEEK")
    activity.sort(key=lambda e: (e["team"], e["line"], e["job"], TYPES.index(e["type"]), -e["minutes"]))
    return {"aircraft": aircraft, "teams": teams, "events": activity}


def validate(data):
    """Only these two samples and tightly restricted display fields may be embedded."""
    require(
        set(data) == {"synthetic", "policy", "week", "as_of", "shift", "samples"}
        and data["synthetic"] is True
        and data["policy"] == "DEMONSTRATION"
        and data["week"] == WEEK
        and data["as_of"] == AT
        and data["shift"] == SHIFT,
        "INVALID_HEADER",
    )
    require([r["aircraft"] for r in data["samples"]] == [6, 50], "WRONG_SAMPLE")
    for item, official in zip(data["samples"], performance_data.archives(), strict=True):
        n = item["aircraft"]
        require(
            set(item) == {"aircraft", "teams", "events"}
            and type(n) is int
            and [t["team"] for t in item["teams"]] == TEAMS[n],
            "WRONG_TEAMS",
        )
        rows = item["events"]
        require(
            Counter(r["type"] for r in rows)
            == Counter(dict(zip(TYPES, (2, 1, 1) if n == 6 else (14, 12, 0)))),
            "WRONG_COUNTS",
        )
        for r in rows:
            require(
                set(r) == {"team", "type", "line", "job", "minutes", "xp", "detail"}
                and r["team"] in TEAMS[n]
                and r["type"] in TYPES
                and type(r["line"]) is int
                and 1300 < r["line"] <= 1350
                and type(r["minutes"]) is int
                and 0 < r["minutes"] <= 240
                and xp(r["xp"]) == r["xp"],
                "INVALID_EVENT",
            )
            allowed = (
                {"DEMO-1301-A1", "DEMO-1302-B1", "DEMO-1303-ROOT3"}
                if n == 6
                else {f"R-{r['line']}-00001"}
            )
            require(r["job"] in allowed and str(r["line"]) in r["job"], "INVALID_JOB_LABEL")
            detail = r["detail"]
            if r["type"] == "completion_credited":
                require(
                    set(detail) == {"basis", "valuation", "gate", "factor"}
                    and detail["basis"] == "actual_cs_gate"
                    and detail["factor"] == "0"
                    and detail["valuation"] == "2026-10-26"
                    and date.fromisoformat(detail["gate"]).isoformat() == detail["gate"]
                    and detail["gate"] > detail["valuation"],
                    "INVALID_GATE",
                )
            else:
                expected = (
                    {"decision": "APPROVED"} if r["type"] == "excusal_decided" else {"released": 1}
                )
                require(detail == expected and r["xp"] == "0", "INVALID_NONVALUED_EVENT")
        for team in item["teams"]:
            require(
                set(team)
                == {"team", "xp", "into", "level", "threshold", "awards", "badges", "alert_above"}
                and team["badges"] == 0
                and team["level"] == 1
                and team["threshold"] == 1000
                and team["alert_above"] == 40
                and team["into"] == team["xp"],
                "INVALID_TEAM",
            )
            events = [r for r in rows if r["team"] == team["team"]]
            (shift,) = [s for s in official["cohorts"][0]["teams"] if s["team"] == team["team"]]
            require(
                sum(r["type"] != "excusal_decided" for r in events) == team["awards"]
                and xp(sum(Fraction(r["xp"]) for r in events)) == team["xp"]
                and sum(r["minutes"] for r in events if r["type"] == "completion_credited")
                == shift["cp"],
                "TEAM_RECONCILIATION",
            )
    return data


def archive():
    return validate(json.loads(ARCHIVE.read_text()))


def embed(check):
    current = HTML.read_bytes()
    require(current.count(MARKER) == 1, "MARKER_REQUIRED")
    prefix, body = current.split(MARKER)
    _, tail = body.split(b"</script>", 1)
    content = json.dumps(archive(), allow_nan=False, separators=(",", ":"))
    safe = content.replace("<", r"\u003c").replace(">", r"\u003e").replace("&", r"\u0026")
    output = prefix + MARKER + safe.encode("ascii") + b"</script>" + tail
    if check:
        require(output == current, "STALE_RECOGNITION")
    elif output != current:
        require(HTML.read_bytes() == current, "PREVIEW_CHANGED")
        HTML.write_bytes(output)


def main():
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("--six", type=Path)
    parser.add_argument("--fleet", type=Path)
    parser.add_argument("--check", action="store_true")
    args = parser.parse_args()
    if args.six and args.fleet:
        sys.path.insert(0, str(ROOT))
        data = validate(
            {
                "synthetic": True,
                "policy": "DEMONSTRATION",
                "week": WEEK,
                "as_of": AT,
                "shift": SHIFT,
                "samples": [
                    sample(root, reference)
                    for root, reference in zip(
                        (args.six, args.fleet), performance_data.archives(), strict=True
                    )
                ],
            }
        )
        if args.check:
            require(data == archive(), "STALE_ARCHIVE")
        else:
            ARCHIVE.write_text(json.dumps(data, indent=2) + "\n")
    elif args.six or args.fleet:
        parser.error("Pass both evaluated fixture roots")
    embed(args.check)


if __name__ == "__main__":
    main()
