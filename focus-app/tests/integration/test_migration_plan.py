"""Stage 04 offline migration review. These tests do not install or execute SQL."""

import hashlib
import json
import shutil
import sys
from dataclasses import replace
from pathlib import Path

import pytest

from focus import cli, migrations
from focus.codec import canonical_bytes
from focus.data.sql import SqlCatalog, SqlError

ROOT = Path(__file__).resolve().parents[2]
BUILD = "--build --version 1 --name baseline"


@pytest.fixture
def app(tmp_path, monkeypatch):
    for directory in ("schema", "sql/ddl", "sql/programmability", "fixtures/policies"):
        shutil.copytree(ROOT / directory, tmp_path / directory)
    monkeypatch.setenv("FOCUS_APP_ROOT", str(tmp_path))
    monkeypatch.setenv("FOCUS_MODE", "fixture")
    for module in ("pymssql", "pyodbc"):
        monkeypatch.setitem(sys.modules, module, None)
    return tmp_path


def test_exact_script_order_and_manifest(app):
    baseline = migrations.build_baseline(app)
    result = migrations.dry_run(baseline, {})
    manifest = result["manifest"]
    catalog = SqlCatalog(app)
    ddl = sorted((app / "sql/ddl").glob("*.sql"))
    programs = sorted((app / "sql/programmability").glob("*.sql"))
    assert ddl[0].name == "01_source_web_app.sql"
    paths = [*ddl[1:], *programs]
    assert [p for p, _ in manifest["inputs"]] == [p.relative_to(app).as_posix() for p in paths]
    original = app / "schema/migration_inputs/0001/11_durations.sql"
    assert original.read_bytes() in baseline.script
    assert baseline.sha == "f28040fb91f97123caad71ca0f977a84cae55bd06dc8eceb941ed058d498388d"
    assert b"FromLine IS NOT NULL AND ToLine IS NOT NULL" in baseline.script
    assert baseline.manifest_sha == "1e4136e76dc9f7c14b7649b3aed2754f6565a344bad31a741f8f9e842d20cd37"
    assert (
        manifest["objects"].keys()
        == catalog.app_tables | catalog.landing_tables | catalog.programmability.keys()
    )
    assert manifest["external_sources"] == sorted(catalog.source_tables)
    assert b"CREATE TABLE [WEB_APP]" not in baseline.script
    assert b"CREATE TABLE [IE787]" not in baseline.script
    assert manifest["script_sha256"] == hashlib.sha256(baseline.script).hexdigest()
    assert result["manifest_sha256"] == hashlib.sha256(canonical_bytes(manifest)).hexdigest()
    assert not result["database_probed"]
    assert manifest["batches"] == len(migrations.split_on_go(baseline.script))
    assert migrations.split_on_go(b"a\n  GO \r\nb\n-- GO\nGO") == (b"a\n", b"b\n-- GO\n")


def test_cli_review_is_read_only_and_deterministic(app, capsys):
    reviews = []
    for command in ("", "plan", "--dry-run --catalog fixture", "dry-run --target test"):
        assert cli.main(["migrate", *command.split()]) == 0
        reviews.append(capsys.readouterr().out)
    assert len(set(reviews)) == 1
    report = json.loads(reviews[0])
    assert report["state"] == "PENDING" and report["catalog"] == "fixture"
    assert not (app / "sql/migrations").exists()


def test_explicit_build_is_atomic_and_never_replaces_existing_file(app):
    target = app / "sql/migrations/0001_baseline.sql"
    first = migrations.migrate(BUILD.split())
    assert first["status"] == "ok"
    assert first["file"] == "present" and first["state"] == "PENDING"

    # Verifying a checksum can update atime on a read. Check identity, content,
    # metadata and nanosecond write timestamps independently of the mount policy.
    def fingerprint():
        stat = target.stat()
        return (stat[:7], stat.st_mtime_ns, stat.st_ctime_ns, target.read_bytes())

    baseline = fingerprint()
    assert migrations.migrate(BUILD[2:].split()) == first
    assert fingerprint() == baseline
    assert list(target.parent.iterdir()) == [target]
    target.write_bytes(b"-- changed")
    for command in (BUILD, "--dry-run"):
        assert migrations.migrate(command.split())["code"] == "MIGRATION_CHECKSUM_MISMATCH"
    assert target.read_bytes() == b"-- changed"


def test_output_directory_symlinks_rejected(app):
    (app / "sql/migrations").symlink_to(app, target_is_directory=True)
    assert migrations.migrate(BUILD.split())["code"] == "SCHEMA_DRIFT"
    assert not (app / "0001_baseline.sql").exists()


def test_ledger_replay_and_reviewed_manifest_guard():
    v1 = migrations.build_baseline(ROOT)
    assert migrations.dry_run(v1, {1: v1.sha})["state"] == "APPLIED"
    v1.confirm(v1.manifest_sha)
    with pytest.raises(SqlError, match="MANIFEST_NOT_CONFIRMED"):
        v1.confirm("0" * 64)
    with pytest.raises(SqlError, match="MIGRATION_CHECKSUM_MISMATCH"):
        replace(v1, script=v1.script + b" ").confirm(v1.manifest_sha)
    with pytest.raises(SqlError, match="MIGRATION_CHECKSUM_MISMATCH"):
        migrations.plan([replace(v1, script=v1.script + b" ")], {})
    script = b"second migration"
    manifest = canonical_bytes({"version": 2, "script_sha256": hashlib.sha256(script).hexdigest()})
    v2 = migrations.Migration(2, script, manifest)
    assert migrations.plan([v1, v2], {1: v1.sha}) == (v2,)
    for ledger in ({1: "0" * 64}, {2: v2.sha}, {True: v1.sha}, {1: v1.sha, 2: v2.sha, 3: v2.sha}):
        with pytest.raises(SqlError, match="MIGRATION_CHECKSUM_MISMATCH"):
            migrations.plan([v1, v2], ledger)
    with pytest.raises(SqlError, match="MIGRATION_CHECKSUM_MISMATCH"):
        migrations.plan([v1, v1], {})


def test_missing_or_stale_inputs_block_build(app):
    path = app / "sql/programmability/02_source_runs.sql"
    path.write_bytes(path.read_bytes().replace(b"usp_BeginSourceRun", b"usp_Unknown"))
    assert migrations.migrate(BUILD.split())["code"] == "SCHEMA_DRIFT"
    path.rename(path.with_suffix(".missing"))
    assert migrations.migrate(BUILD.split())["code"] == "MIGRATION_OBJECTS_MISSING"
    assert not (app / "sql/migrations").exists()


@pytest.mark.parametrize(
    "args",
    [
        "--apply",
        "--rollback 1",
        "--catalog live",
        "--build",
        "--build --version 1 --name ../bad",
        "--dry-run --version 1 --name baseline",
        "build --dry-run --version 1 --name baseline",
    ],
)
def test_reject_nonfixture_or_ambiguous_operations(app, args):
    assert migrations.migrate(args.split())["code"] == "INVALID_ARGUMENTS"
    assert not (app / "sql/migrations").exists()


@pytest.mark.parametrize(
    ("setting", "value"), [("FOCUS_MODE", "live"), ("FOCUS_SQL_PLACEMENT", "webapp_prefix")]
)
def test_fixture_schema_only(app, monkeypatch, setting, value):
    monkeypatch.setenv(setting, value)
    assert migrations.migrate(BUILD.split())["code"] == "MIGRATION_FIXTURE_ONLY"
    assert not (app / "sql/migrations").exists()


def test_reject_unreviewed_input(app):
    (app / "sql/programmability/99_new.sql").write_text("SELECT 1;\nGO\n")
    assert migrations.migrate(BUILD.split())["code"] == "SCHEMA_DRIFT"
    assert not (app / "sql/migrations").exists()


@pytest.mark.parametrize(
    "edited", ["sql/migrations/0002_duration_groups.sql", "sql/programmability/11_durations.sql"]
)
def test_duration_upgrade_preserves_pinned_v1_and_rejects_drift(app, edited):
    from focus.duration_migration import duration_update

    shutil.copytree(ROOT / "sql/migrations", app / "sql/migrations")
    first = migrations.build_baseline(app)
    update, current = duration_update(app, first)
    assert first.manifest_sha == "1e4136e76dc9f7c14b7649b3aed2754f6565a344bad31a741f8f9e842d20cd37"
    assert update.manifest_sha == "86f35f7b8583ebd5e723c088b3c7a0530e59ba8339025c68a9ea6adc5365a754"
    assert migrations.plan([first, update], {1: first.sha}) == (update,)
    assert migrations.plan([first, update], {1: first.sha, 2: update.sha}) == ()
    with pytest.raises(SqlError, match="MIGRATION_CHECKSUM_MISMATCH"):
        migrations.plan([first, update], {1: first.sha, 2: first.sha})
    assert migrations.migrate(["--plan", "--version", "2"])["manifest_sha256"] == update.manifest_sha
    old = migrations._reference(app, first)
    assert {k for k in old if current[k] != old[k]} == {"modules"}
    assert {k for k, v in old["modules"].items() if current["modules"][k] != v} == {
        "focus.vDurationStatisticSql",
        "focus.usp_CheckDurationParity",
    }
    target = app / edited
    target.write_bytes(b"-- drift\n" + target.read_bytes())
    assert migrations.build_baseline(app) == first
    assert migrations.migrate(["--plan", "--version", "2"])["code"] == "MIGRATION_CHECKSUM_MISMATCH"


def test_travel_upgrade_preserves_predecessors_and_rejects_drift(app):
    from focus.duration_migration import update_chain

    shutil.copytree(ROOT / "sql/migrations", app / "sql/migrations")
    first = migrations.build_baseline(app)
    _, (second, before), (third, after) = update_chain(app, first, 3)
    assert third.manifest_sha == "ffbf3de464d3d9f6e0b19e16184c82f6548fb0bfe5f15b1dead1794771066a39"
    assert json.loads(third.manifest_bytes)["prior_manifest"] == second.manifest_sha
    assert {k for k in before if after[k] != before[k]} == {"checks"}
    assert {k for k in before["checks"] if after["checks"][k] != before["checks"][k]} == {
        "focus.PlanDuty.CK_PlanDuty_Travel"
    }
    assert migrations.migrate(["--plan", "--version", "3"])["manifest_sha256"] == third.manifest_sha
    target = app / "sql/migrations/0003_travel_origin.sql"
    target.write_bytes(b"-- drift\n" + target.read_bytes())
    assert migrations.migrate(["--plan", "--version", "3"])["code"] == "MIGRATION_CHECKSUM_MISMATCH"


def test_precise_economics_reason_widens_only_one_column_and_rejects_edits(app):
    from focus.duration_migration import update_chain

    shutil.copytree(ROOT / "sql/migrations", app / "sql/migrations")
    first = migrations.build_baseline(app)
    _, _, (third, before), (fourth, after) = update_chain(app, first, 4)
    assert fourth.manifest_sha == "46fc14ade1ccefbe7ce65425edd0fc0d01b56e6bc74363e3913564cc51a201b9"
    assert json.loads(fourth.manifest_bytes)["prior_manifest"] == third.manifest_sha
    assert {k for k in before if after[k] != before[k]} == {"columns"}
    key = "focus.PlanAircraftOutcome.CostUnknownReason"
    assert {k for k in before["columns"] if after["columns"][k] != before["columns"][k]} == {key}
    assert (before["columns"][key][3], after["columns"][key][3]) == (32, 48)
    assert migrations.migrate(["--plan", "--version", "4"])["manifest_sha256"] == fourth.manifest_sha
    target = app / "sql/migrations/0004_economic_reasons.sql"
    target.write_bytes(target.read_bytes() + b"-- drift\n")
    assert migrations.migrate(["--plan", "--version", "4"])["code"] == "MIGRATION_CHECKSUM_MISMATCH"


def test_commitment_upgrade_preserves_v1_and_adds_only_scoped_incumbent_access(app):
    from focus.duration_migration import update_chain

    shutil.copytree(ROOT / "sql/migrations", app / "sql/migrations")
    first = migrations.build_baseline(app)
    assert first.script == (app / "sql/migrations/0001_baseline.sql").read_bytes()
    chain = update_chain(app, first, 5)
    (fourth, before), (fifth, after) = chain[-2:]
    manifest = json.loads(fifth.manifest_bytes)
    assert manifest["prior_manifest"] == fourth.manifest_sha
    assert (
        manifest["roles_sha256"] == "5a57ad0fab58adefdcd6dc3e5f81a4cb285f2e218eddab5cd89a279905137edd"
    )
    assert fifth.manifest_sha == "442f4d7122f4814baf92eeda6b4b73fb368fc4e7a89eda38c9fa6c99fd14f8fa"
    assert update_chain(app, first, 6)[-1][1] == after
    assert {key for key in before if before[key] != after[key]} == {"permissions", "modules"}
    assert {key for key, row in before["modules"].items() if after["modules"][key] != row} == {
        "focus.vIncumbentAtHead"
    }
    permissions = before["permissions"]
    grant = permissions["focus_pipeline_worker.OBJECT_OR_COLUMN.focus.vIncumbentAtHead..SELECT"]
    assert after["permissions"] == permissions | {
        "focus_stager.OBJECT_OR_COLUMN.focus.vIncumbentAtHead..SELECT": grant,
        "focus_source_worker.OBJECT_OR_COLUMN.focus.PlanHead.ScopeKey.SELECT": grant,
        "focus_source_worker.OBJECT_OR_COLUMN.focus.PlanHead.Purpose.SELECT": grant,
        "focus_source_worker.OBJECT_OR_COLUMN.focus.PlanHead.PlanId.SELECT": grant,
    }
    # Include leading comments and whitespace as SQL Server does in sys.sql_modules.
    _, view, grants, description = migrations.split_on_go(fifth.script)
    programs = app / "sql/programmability"
    assert view in migrations.split_on_go((programs / "03_publication.sql").read_bytes())
    generated = (programs / "90_roles_and_grants.sql").read_bytes().splitlines()
    assert len(grants.splitlines()) == 2
    assert all(line in generated and line not in first.script for line in grants.splitlines())
    ddl = (app / "sql/ddl/11_focus_observations.sql").read_bytes()
    assert description.replace(b"sp_updateextendedproperty", b"sp_addextendedproperty") in ddl
    assert b"COMMITMENT_COHORT_REENTRY" in description
    assert b"COMMITMENT_SAFETY_ALERT" in description
    assert migrations.migrate(["--plan", "--version", "5"])["manifest_sha256"] == fifth.manifest_sha
    target = app / "sql/migrations/0005_commitment_access.sql"
    target.write_bytes(target.read_bytes() + b"-- drift\n")
    assert migrations.migrate(["--plan", "--version", "5"])["code"] == "MIGRATION_CHECKSUM_MISMATCH"


@pytest.mark.parametrize("path", ["schema/roles.yaml", "sql/programmability/90_roles_and_grants.sql"])
def test_source_role_cannot_silently_expand_the_incumbent_grant(app, path):
    target = app / path
    original = target.read_bytes()
    expanded = original.replace(b"focus.PlanHead.Version, ", b"").replace(
        b" ([ScopeKey], [Purpose], [PlanId]) TO [focus_source_worker]", b" TO [focus_source_worker]"
    )
    assert expanded != original
    target.write_bytes(expanded)
    assert migrations.migrate(BUILD.split())["code"] == "SCHEMA_DRIFT"


def test_validation_upgrade_only_changes_descriptions_and_preserves_prior_checksums(app):
    from focus.duration_migration import update_chain

    shutil.copytree(ROOT / "sql/migrations", app / "sql/migrations")
    first = migrations.build_baseline(app)
    assert first.script == (app / "sql/migrations/0001_baseline.sql").read_bytes()
    (previous, before), (latest, after) = update_chain(app, first, 6)[-2:]
    assert json.loads(latest.manifest_bytes)["prior_manifest"] == previous.manifest_sha
    assert latest.manifest_sha == "d955fc9a6f483d950308cc1948c9f285329030986293ee741d1e20b97a5afc82"
    assert before == after
    ddl = (app / "sql/ddl/08_focus_planning.sql").read_bytes()
    (descriptions,) = migrations.split_on_go(latest.script)
    assert len(descriptions.splitlines()) == 2
    for line in descriptions.splitlines():
        assert line.replace(b"sp_updateextendedproperty", b"sp_addextendedproperty") in ddl
    assert migrations.migrate(["--plan", "--version", "6"])["manifest_sha256"] == latest.manifest_sha
    target = app / "sql/migrations/0006_validation_descriptions.sql"
    target.write_bytes(target.read_bytes() + b"-- drift\n")
    assert migrations.migrate(["--plan", "--version", "6"])["code"] == "MIGRATION_CHECKSUM_MISMATCH"


def test_publication_upgrade_preserves_recognition_and_every_prior_manifest(app):
    from focus.duration_migration import update_chain

    shutil.copytree(ROOT / "sql/migrations", app / "sql/migrations")
    baseline = migrations.build_baseline(app)
    assert baseline.script == (app / "sql/migrations/0001_baseline.sql").read_bytes()
    chain = update_chain(app, baseline, 7)
    (prior, before), (latest, after) = chain[-2:]
    assert prior.manifest_sha == "d955fc9a6f483d950308cc1948c9f285329030986293ee741d1e20b97a5afc82"
    assert latest.manifest_sha == "7c56e56bcb7d0cc2c26b90e9845afffe92e1e656d2848e8aca5415750d96eb01"
    assert json.loads(latest.manifest_bytes)["prior_manifest"] == prior.manifest_sha
    assert {k for k in before if after[k] != before[k]} == {"columns", "modules"}
    columns = {"focus.GoalUnit.GateBasis", "gridiron.vCanonicalGoalUnit.GateBasis"}
    assert {k for k, v in before["columns"].items() if after["columns"][k] != v} == columns
    for key in columns:
        assert before["columns"][key][2:4] == ["varchar", 24]
        assert after["columns"][key][2:4] == ["varchar", 32]
    assert {k for k, v in before["modules"].items() if after["modules"][k] != v} == {
        "focus.usp_AcceptPlan"
    }
    _, alter, check, refresh, procedure, descriptions = migrations.split_on_go(latest.script)
    ddl = (app / "sql/ddl/03_focus_control.sql").read_bytes()
    ddl += (app / "sql/ddl/09_focus_publication.sql").read_bytes()
    assert b"[GateBasis] varchar(32) NULL" in alter and b"[GateBasis] varchar(32) NULL" in ddl
    assert b"already_grace_adjusted_proxy" in check and b"WITH CHECK" in check
    assert b"sp_refreshview N'gridiron.vCanonicalGoalUnit'" in refresh
    source = (app / "sql/programmability/03_publication.sql").read_bytes()
    assert procedure in migrations.split_on_go(source)
    assert b"GateBasis varchar(32)" in procedure
    assert len(descriptions.splitlines()) == 10
    for line in descriptions.splitlines():
        assert line.replace(b"sp_updateextendedproperty", b"sp_addextendedproperty") in ddl
    assert migrations.migrate(["--plan", "--version", "7"])["manifest_sha256"] == latest.manifest_sha
    target = app / "sql/migrations/0007_publication.sql"
    target.write_bytes(target.read_bytes() + b"-- drift\n")
    assert migrations.migrate(["--plan", "--version", "7"])["code"] == "MIGRATION_CHECKSUM_MISMATCH"


@pytest.mark.parametrize(
    "file",
    [
        "schema/migration_inputs/0008/13_pipeline_control.sql",
        "schema/migration_inputs/0008/09_retention.sql",
        "sql/migrations/0008_pipeline.sql",
    ],
)
def test_pipeline_upgrade_preserves_v1_to_v7_and_prevents_unreviewed_grants(app, file):
    from focus.duration_migration import update_chain

    shutil.copytree(ROOT / "sql/migrations", app / "sql/migrations")
    baseline = migrations.build_baseline(app)
    assert baseline.script == (app / "sql/migrations/0001_baseline.sql").read_bytes()
    (prior, before), (latest, after) = update_chain(app, baseline, 8)[-2:]
    meta = json.loads(latest.manifest_bytes)
    assert prior.manifest_sha == "7c56e56bcb7d0cc2c26b90e9845afffe92e1e656d2848e8aca5415750d96eb01"
    assert latest.manifest_sha == "b11d3b5da7bf09f31c4c7c3139fdaeee64c4904c6e22b1ac965cc2f0b4b4792f"
    assert meta["prior_manifest"] == prior.manifest_sha
    assert meta["roles_sha256"] == "8e0c7f80288d43c1ac23994b4f8f4810a9e8967da75db080851a1932df0e592e"
    assert {k for k in before if after[k] != before[k]} == {"modules", "permissions"}
    permissions = dict(before["permissions"])
    del permissions["focus_pipeline_worker.OBJECT_OR_COLUMN.focus.RetentionRun..INSERT"]
    assert after["permissions"] == permissions
    modules = {k for k, v in before["modules"].items() if after["modules"][k] != v}
    assert len(modules) == 10 and modules == {k for k, v in meta["objects"].items() if v == "PROCEDURE"}
    descriptions = migrations.split_on_go(latest.script)[-1].splitlines()
    assert len(descriptions) == 2
    ddl = (app / "sql/ddl/03_focus_control.sql").read_bytes()
    for line in descriptions:
        assert line.replace(b"sp_updateextendedproperty", b"sp_addextendedproperty") in ddl
    assert migrations.migrate(["--plan", "--version", "8"])["manifest_sha256"] == latest.manifest_sha
    changed = app / file
    changed.write_bytes(changed.read_bytes() + b"-- drift\nGO\n")
    assert migrations.migrate(["--plan", "--version", "8"])["code"] == "MIGRATION_CHECKSUM_MISMATCH"


@pytest.mark.parametrize(
    "file", ["sql/migrations/0009_evaluation.sql", "sql/programmability/09_retention.sql"]
)
def test_evaluation_upgrade_preserves_v1_to_v8(app, file):
    from focus.duration_migration import update_chain

    shutil.copytree(ROOT / "sql/migrations", app / "sql/migrations")
    baseline = migrations.build_baseline(app)
    (prior, before), (latest, after) = update_chain(app, baseline, 9)[-2:]
    assert prior.manifest_sha == "b11d3b5da7bf09f31c4c7c3139fdaeee64c4904c6e22b1ac965cc2f0b4b4792f"
    assert latest.manifest_sha == "26a216a229f8d90932ab3f538ff496fe89c0650b17cbad6f3b691005fe483fba"
    assert {k for k in before if after[k] != before[k]} == {"checks", "modules"}
    assert {k for k, v in before["modules"].items() if after["modules"][k] != v} == {
        "focus.usp_AppendEvaluation",
        "focus.usp_PurgeEvaluationEvidence",
    }
    assert {k for k, v in before["checks"].items() if after["checks"][k] != v} == {
        "focus.TeamShiftPerformance.CK_TeamShiftPerformance_Plan"
    }
    _, check, _, _, descriptions = migrations.split_on_go(latest.script)
    ddl = (app / "sql/ddl/12_focus_performance.sql").read_bytes()
    assert check.partition(b" CHECK ADD ")[2].strip().rstrip(b";") in ddl
    for line in descriptions.splitlines():
        assert line.replace(b"sp_updateextendedproperty", b"sp_addextendedproperty") in ddl
    assert migrations.migrate(["--plan", "--version", "9"])["manifest_sha256"] == latest.manifest_sha
    changed = app / file
    changed.write_bytes(changed.read_bytes() + b"-- drift\nGO\n")
    assert migrations.migrate(["--plan", "--version", "9"])["code"] == "MIGRATION_CHECKSUM_MISMATCH"


def test_gridiron_upgrade_preserves_v1_to_v9_and_scopes_grants(app):
    from focus.duration_migration import update_chain

    shutil.copytree(ROOT / "sql/migrations", app / "sql/migrations")
    baseline = migrations.build_baseline(app)
    assert baseline.script == (app / "sql/migrations/0001_baseline.sql").read_bytes()
    (prior, before), (latest, after) = update_chain(app, baseline, 10)[-2:]
    meta = json.loads(latest.manifest_bytes)
    assert prior.manifest_sha == "26a216a229f8d90932ab3f538ff496fe89c0650b17cbad6f3b691005fe483fba"
    assert latest.manifest_sha == "c42feb2b47bdc49ed47316e3dab21aaeca8c996213e0af955e53020dca2f5af4"
    assert meta["prior_manifest"] == prior.manifest_sha
    assert meta["roles_sha256"] == migrations._GRIDIRON_ROLES
    assert {key for key in before if before[key] != after[key]} == {"permissions", "modules"}
    assert {key for key in before["modules"] if before["modules"][key] != after["modules"][key]} == {
        "gridiron.vCanonicalTeamShift",
        "gridiron.usp_AddRosterEntry",
        "gridiron.usp_PurgeGameReplays",
        "gridiron.usp_PurgePlayerEvidence",
        "gridiron.usp_ErasePlayerEvidence",
    }

    prefix = "focus_gridiron_worker.OBJECT_OR_COLUMN.gridiron."
    permissions = after["permissions"]
    columns = {"League.RetiredAtUtc.UPDATE", "Season.ClosedAtUtc.UPDATE", "Player.RetiredAtUtc.UPDATE"}
    assert permissions.keys() - before["permissions"].keys() == {prefix + key for key in columns}
    revoked = before["permissions"].keys() - permissions.keys()
    assert len(revoked) == 26 and all(key.startswith(prefix) for key in revoked)
    worker = {key.removeprefix(prefix) for key in permissions if key.startswith(prefix)}
    assert {key for key in worker if key.endswith(".UPDATE")} == columns | {
        "StandingRow..UPDATE",
        "WeekRun..UPDATE",
    }
    inserts = {key for key in worker if key.endswith(".INSERT")}
    assert len(inserts) == 24 and "Week..INSERT" in inserts
    assert inserts.isdisjoint({"Franchise..INSERT", "RosterEntry..INSERT"})
    assert {key for key, kind in meta["objects"].items() if kind == "REVOKE"} == revoked

    _, *modules, grants, descriptions = migrations.split_on_go(latest.script)
    archive = (app / "schema/migration_inputs/0009/08_gridiron.sql").read_bytes()
    assert archive in baseline.script
    programs = app / "sql/programmability"
    current = (programs / "08_gridiron.sql").read_bytes()
    assert modules == [
        new
        for old, new in zip(
            migrations.split_on_go(archive)[1:], migrations.split_on_go(current)[1:], strict=True
        )
        if old != new
    ]
    generated = (programs / "90_roles_and_grants.sql").read_bytes().splitlines()
    changes = [line for line in grants.splitlines() if not line.startswith(b"--")]
    assert len(changes) == 29
    for line in changes:
        if line.startswith(b"REVOKE "):
            old = line.replace(b"REVOKE ", b"GRANT ").replace(b" FROM ", b" TO ")
            assert old in baseline.script and old not in generated
        else:
            assert line in generated and line not in baseline.script
    ddl = (app / "sql/ddl/14_gridiron.sql").read_bytes()
    assert len(descriptions.splitlines()) == 4
    for line in descriptions.splitlines():
        assert line.replace(b"sp_updateextendedproperty", b"sp_addextendedproperty") in ddl
    assert migrations.migrate(["--plan", "--version", "10"])["manifest_sha256"] == latest.manifest_sha


@pytest.mark.parametrize(
    "file",
    [
        "sql/migrations/0010_gridiron.sql",
        "schema/migration_inputs/0009/08_gridiron.sql",
        "sql/programmability/08_gridiron.sql",
    ],
)
def test_gridiron_upgrade_refuses_changed_inputs(app, file):
    shutil.copytree(ROOT / "sql/migrations", app / "sql/migrations")
    changed = app / file
    changed.write_bytes(changed.read_bytes() + b"-- drift\nGO\n")
    assert migrations.migrate(["--plan", "--version", "10"])["code"] == "MIGRATION_CHECKSUM_MISMATCH"


def test_gridiron_upgrade_rejects_restored_table_wide_grant(app):
    target = app / "sql/programmability/90_roles_and_grants.sql"
    before = target.read_bytes()
    after = before.replace(
        b"UPDATE ON [gridiron].[Season] ([ClosedAtUtc])", b"UPDATE ON [gridiron].[Season]"
    )
    assert before != after
    target.write_bytes(after)
    assert migrations.migrate(BUILD.split())["code"] == "SCHEMA_DRIFT"


def test_week_event_upgrade_preserves_signed_history_and_changes_only_key_character_class(app):
    from focus.duration_migration import update_chain

    shutil.copytree(ROOT / "sql/migrations", app / "sql/migrations")
    baseline = migrations.build_baseline(app)
    assert baseline.script == (app / "sql/migrations/0001_baseline.sql").read_bytes()
    (prior, before), (latest, after) = update_chain(app, baseline, 11)[-2:]
    assert prior.manifest_sha == "c42feb2b47bdc49ed47316e3dab21aaeca8c996213e0af955e53020dca2f5af4"
    assert latest.manifest_sha == "dacaedf531bd571f3f030b6f2000360008d1fddba3b71a8a263ceb9c9ed91fa7"
    meta = json.loads(latest.manifest_bytes)
    assert meta["prior_manifest"] == prior.manifest_sha
    assert {k for k in before if after[k] != before[k]} == {"modules"}
    changes = {k for k in before["modules"] if before["modules"][k] != after["modules"][k]}
    assert changes == {"focus.usp_CompletePipelineStep"}
    old = (app / "schema/migration_inputs/0008/13_pipeline_control.sql").read_bytes()
    current = (app / "sql/programmability/13_pipeline_control.sql").read_bytes()
    assert old.count(b"[^a-zA-Z0-9._:-]") == 1
    assert current == old.replace(b"[^a-zA-Z0-9._:-]", b"[^-a-zA-Z0-9._:]")
    assert migrations.split_on_go(latest.script)[1] in migrations.split_on_go(current)
    assert migrations.migrate(["--plan", "--version", "11"])["manifest_sha256"] == latest.manifest_sha


@pytest.mark.parametrize(
    "file",
    [
        "sql/migrations/0011_week_events.sql",
        "sql/programmability/13_pipeline_control.sql",
        "schema/migration_inputs/0008/13_pipeline_control.sql",
    ],
)
def test_week_event_upgrade_rejects_changed_programs(app, file):
    shutil.copytree(ROOT / "sql/migrations", app / "sql/migrations")
    changed = app / file
    changed.write_bytes(changed.read_bytes() + b"-- drift\nGO\n")
    assert migrations.migrate(["--plan", "--version", "11"])["code"] == "MIGRATION_CHECKSUM_MISMATCH"


def test_twin_upgrade_preserves_prior_manifests_and_removes_second_writer(app):
    from focus.duration_migration import current_catalog, update_chain

    shutil.copytree(ROOT / "sql/migrations", app / "sql/migrations")
    baseline = migrations.build_baseline(app)
    (prior, before), (latest, after) = update_chain(app, baseline, 12)[-2:]
    assert current_catalog(app, baseline) == after
    assert prior.manifest_sha == "dacaedf531bd571f3f030b6f2000360008d1fddba3b71a8a263ceb9c9ed91fa7"
    assert latest.manifest_sha == "f18da0d5d6d1fb46d9efb81edfc205d1ddd197444fb43b95ca22c545b0ff208a"
    assert json.loads(latest.manifest_bytes)["prior_manifest"] == prior.manifest_sha
    assert (
        json.loads(latest.manifest_bytes)["roles_sha256"]
        == hashlib.sha256((app / "schema/roles.yaml").read_bytes()).hexdigest()
    )
    assert {k for k in before if before[k] != after[k]} == {"columns", "permissions"}
    assert after["columns"].keys() - before["columns"].keys() == {"focus.TwinBuild.DisplayPayload"}
    assert before["permissions"].keys() - after["permissions"].keys() == {
        "focus_signer.OBJECT_OR_COLUMN.focus.TwinCell..INSERT"
    }
    assert "focus_evaluator.OBJECT_OR_COLUMN.focus.TwinCell..INSERT" in after["permissions"]
    assert migrations.migrate(["--plan", "--version", "12"])["manifest_sha256"] == latest.manifest_sha
    script = app / "sql/migrations/0012_twin_display.sql"
    script.write_bytes(script.read_bytes() + b"-- unexpected\n")
    assert migrations.migrate(["--plan", "--version", "12"])["code"] == "MIGRATION_CHECKSUM_MISMATCH"
