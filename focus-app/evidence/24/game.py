"""Rebuild the strictly team-only, offline dashboard archive from the shipped inputs."""

import argparse
from pathlib import Path

from focus.codec import canonical_bytes, strict_loads
from focus.config import load_settings
from focus.data.gridiron_inputs import FixtureInputs
from focus.gridiron.cards import CardCaller, CardReader, team_card
from focus.gridiron.evidence import EvidenceReader, collect_week_evidence
from focus.gridiron.league import build_setup, is_due
from focus.gridiron.policy import GridironPolicy
from focus.gridiron.ratings import latest_priors, rate_week
from focus.performance import score as canonical
from focus.runtime import build_services

HERE = Path(__file__).resolve().parent
DEMO = HERE.parents[1] / "fixtures" / "gridiron"
KEY = b"TEST-GRIDIRON-IDENTITY"


def select(row, names):
    return {key: getattr(row, key) for key in names.split()}


def team_archive(setup, ev, run, history):
    """Do not serialize a player, token, id, freeform log or crew input."""
    week = ev.week
    teams = []
    reader = CardReader(
        ev.context,
        setup.season,
        setup.roster,
        setup.players,
        setup.enrollments,
        setup.franchises,
        setup.weeks,
        tuple(history + [run]),
        CardCaller(setup.league.scope, broad=True),
        heads=tuple({r.week_id: r.id for r in history + [run]}.items()),
    )
    for f in sorted(setup.franchises, key=lambda x: x.code):
        result = next(r for r in run.franchises if r.franchise_id == f.id)
        card = team_card(reader, f.id, week.number)["data"]
        assert card["authority"] == "GAME_ONLY" and not card["official_employment_grade"]
        proof = next(p for p in run.proofs if p.franchise_id == f.id)
        assert proof.sha == result.reconciliation_sha
        components = canonical.pooled(s.components for s in ev.shifts if s.team == f.focus_team)
        measures = [
            select(m, "code numerator denominator unit raw reason source_digest_sha")
            for m in run.measures
            if m.subject_id == f.id
        ]
        teams.append(
            {
                "name": f.display_name,
                "short_name": f.short_name,
                "code": f.code,
                **select(result, "status overall offense defense canonical_status reasons"),
                "components": select(components, "B0 B E D Cp U Uc O oos_affected"),
                "measures": measures,
                "checks": [{"id": c["id"], "passed": c["passed"]} for c in proof.checks],
            }
        )
    return {
        "week": week.number,
        "iso_week": week.iso_week,
        "revision": run.revision,
        "teams": teams,
        "feeds": [
            {"code": r.code, "status": r.status, "rows": r.rows_read}
            for r in run.feeds
            if r.code not in ("CREW_MEMBERSHIP", "TEAM_MEMBERSHIP")
        ],
    }


def generate():
    cfg = load_settings({"FOCUS_ROLE": "gridiron", "FOCUS_MODE": "fixture"})
    svc = build_services(cfg)
    policy = GridironPolicy.from_policy(svc.policies.gridiron)
    spec = strict_loads((DEMO / "demo_league.json").read_bytes())
    folder = DEMO / "demo_history"
    source = FixtureInputs.from_directory(cfg.scope_key, folder)
    setup = build_setup(spec, cfg, policy, identity_key=KEY, authorities=source)
    entries = []
    history = []
    for week in setup.weeks[:8]:
        for revision in [1, 2] if week.number == 8 else [1]:
            if revision == 2:
                source = FixtureInputs.from_directory(cfg.scope_key, folder, corrected=True)
            repo = EvidenceReader(
                source,
                cfg,
                svc.policies.grading,
                setup.franchises,
                setup.players,
                setup.enrollments,
                setup.roster,
            )
            watermark = source.evaluate_watermark(cfg.scope_key)
            assert is_due(week, watermark, watermark, len(history) >= week.number - 1, policy) is None
            ev = collect_week_evidence(
                repo, setup.league, setup.season, week, policy, identity_key=KEY, revision=revision
            )
            run = rate_week(
                ev,
                latest_priors(history[: week.number - 1]),
                policy,
                revision=revision,
                supersedes=history[-1].id if revision == 2 else None,
                reason="LATE_CORRECTION" if revision == 2 else None,
            )
            assert run.outcome == "FROZEN"
            entries.append(team_archive(setup, ev, run, history))
            history.append(run)
    assert entries[-1]["teams"] != entries[-2]["teams"]
    data = canonical_bytes(
        {
            "authority": "GAME_ONLY",
            "official_employment_grade": False,
            "league": setup.league.code,
            "league_mode": "FIXTURE",
            "policy_status": "DEMONSTRATION",
            "weeks": entries,
        }
    )
    assert not any(tag in data for tag in (b"PER-", b"GPL-", b"player_id", b"token", KEY))
    return data + b"\n"


if __name__ == "__main__":
    parser = argparse.ArgumentParser()
    parser.add_argument("--check", action="store_true")
    args = parser.parse_args()
    target = HERE / "game.json"
    data = generate()
    if args.check:
        if target.read_bytes() != data:
            raise SystemExit("GRIDIRON_ARCHIVE_DRIFT")
    else:
        target.write_bytes(data)
