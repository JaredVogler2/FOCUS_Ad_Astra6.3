"""Stage 24 producer gates. No league code, database access or real identity."""

from dataclasses import replace
from fractions import Fraction
from importlib import import_module
from pathlib import Path

from focus import retention, workers
from focus.config import load_settings, public_view
from focus.contracts.evaluation import Components
from focus.performance import score as canonical

ROOT = Path(__file__).resolve().parents[2]


def test_goal_unit_is_joinable():
    ddl = (ROOT / "sql/ddl/12_focus_performance.sql").read_text()
    job = ddl.split("CREATE TABLE [focus].[JobOutcome]", 1)[1].split("GO\n", 1)[0]
    assert "[UnitId] varchar(80) NULL" in job
    script = (ROOT / "sql/programmability/08_gridiron.sql").read_text()
    view = script.split("CREATE OR ALTER VIEW gridiron.vCanonicalJobOutcome", 1)[1].split("GO\n", 1)[0]
    assert "jo.UnitId" in view


def test_producers_pool_exact_components_and_preserve_unknown():
    def components(d, cp, affected):
        return Components(*(Fraction(v) for v in (d, d, 0, d, cp, 0, 0, 0, affected)), ())

    pooled = canonical.pooled((components(400, 200, 40), components(100, 100, 10)))
    shares = canonical.ratios(pooled)
    assert shares.adherence == Fraction(3, 5)
    assert shares.oos_affected_share == Fraction(1, 10)
    assert canonical.ratios(replace(pooled, oos_affected=None)) is None
    assert callable(canonical.period_reasons) and callable(canonical.status_and_score)


def test_gridiron_grants_match_minimal_boundary():
    _, roles, _ = import_module("evidence.04.check_roles")._matrix(ROOT)
    w = roles["focus_gridiron_worker"]
    assert {(obj, col) for obj, verb, col in w if verb == "UPDATE"} == {
        ("gridiron.League", "RetiredAtUtc"),
        ("gridiron.Season", "ClosedAtUtc"),
        ("gridiron.Player", "RetiredAtUtc"),
        ("gridiron.StandingRow", ""),
        ("gridiron.WeekRun", ""),
    }
    inserts = [obj for obj, verb, _ in w if verb == "INSERT"]
    assert len(inserts) == 24 and all(o.startswith("gridiron.") for o in inserts)
    assert {"gridiron.Franchise", "gridiron.RosterEntry"}.isdisjoint(inserts)
    assert not any(action == "DELETE" for _, action, _ in w)
    assert {obj for obj, action, _ in w if obj.startswith("focus.") and action == "SELECT"} == {
        "focus.Policy",
        "focus.PipelineRun",
        "focus.PipelineStep",
        "focus.WorkerRun",
    }
    assert not any(obj.startswith("gridiron.vCanonical") for obj, _, _ in roles["focus_app_reader"])
    for name in ("PurgeGameReplays", "PurgePlayerEvidence", "ErasePlayerEvidence"):
        permission = ("gridiron.usp_" + name, "EXECUTE", "")
        assert {r for r, grants in roles.items() if permission in grants} == {"focus_retention"}


def test_worker_role_and_retention_kinds_match_ddl():
    ddl = (ROOT / "sql/ddl/03_focus_control.sql").read_text().splitlines()
    for name in ("CK_WorkerRun_Role", "CK_PipelineStep_Role"):
        assert any(name in row and "'gridiron'" in row for row in ddl)
    assert workers.KINDS["gridiron_rebuild_week"].role == "gridiron"
    for kind in ("GRIDIRON_REPLAY", "GRIDIRON_PLAYER_EVIDENCE"):
        assert kind in retention.KINDS
        assert any("CK_RetentionRun_Kind" in row and "'" + kind + "'" in row for row in ddl)


def test_identity_reference_is_configured_without_disclosing_it():
    ref = "env:GRIDIRON_TEST_REFERENCE"
    settings = load_settings({"FOCUS_GRIDIRON_IDENTITY_KEY_REF": ref})
    assert settings.gridiron_identity_key_ref.reveal() == ref
    assert ref not in str(public_view(settings))
