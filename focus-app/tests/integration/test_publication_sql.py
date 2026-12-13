"""A98 and A143. Production-shaped permission boundaries on the isolated synthetic replica."""

import os
from contextlib import contextmanager
from dataclasses import replace
from datetime import timedelta
from uuid import uuid4

import pytest

from focus import plan_wire
from focus.clock import FixedClock
from focus.codec import canonical_bytes
from focus.config import load_settings
from focus.data.dispatch_store import DispatchStore, repair_request
from focus.data.runtime_store import RuntimeRepositories
from focus.data.sql import SqlError
from focus.data.sql_store import SqlStore
from focus.economics.rate_table_store import RateTableStore
from focus.engine.schedule_cli import _launch
from focus.publication import serializer, service
from focus.publication.dispatch import dispatch_check
from focus.publication.projections import verify
from focus.runtime import build_services
from tests.integration.test_economics_admission import _capture
from tests.integration.test_publication_serializer import check_prior_tampering
from tests.integration.test_rate_table_sql import _load


class _Principal(SqlStore):
    """Each repository transaction gets a fresh connection scoped to one role."""

    def __init__(self, admin, user):
        super().__init__(admin.factory, admin.catalog)
        self.user = user

    @contextmanager
    def transaction(self):
        with super().transaction() as cur:
            cur.execute(f"EXECUTE AS USER = '{self.user}'")
            yield cur
            cur.execute("REVERT")


@contextmanager
def _roles(admin, settings):
    names = {
        "app": "focus_pipeline_worker",
        "stager": "focus_stager",
        "signer": "focus_signer",
        "reader": "focus_app_reader",
        "command": "focus_app_command",
    }
    users = {role: "trial_" + role + "_" + uuid4().hex for role in names}
    with admin.transaction() as cur:
        for role, user in users.items():
            cur.execute(
                f"CREATE USER [{user}] WITHOUT LOGIN; ALTER ROLE [{names[role]}] ADD MEMBER [{user}]"
            )
    try:
        yield {
            role: build_services(
                replace(settings, role=role if role not in {"reader", "command"} else "web"),
                repositories=RuntimeRepositories(_Principal(admin, user)),
            )
            for role, user in users.items()
        }
    finally:
        with admin.transaction() as cur:
            for user in users.values():
                cur.execute(f"DROP USER [{user}]")


def _denied(services, sql):
    with pytest.raises(SqlError) as err, services.repositories.plans.store.transaction() as cur:
        cur.execute(sql)
    assert err.value.code == "SQL_PERMISSION_DENIED", err.value.code


@pytest.mark.sqlserver
@pytest.mark.skipif(
    os.environ.get("FOCUS_CONTRACT_SQL") != "1", reason="disposable SQL replica required"
)
@pytest.mark.parametrize("framed", [False, True], ids=["graph", "framed"])
def test_a98_a143_real_role_publications(_disposable, tmp_path, capsys, monkeypatch, framed):
    cfg = load_settings({"FOCUS_RUNTIME_DIR": str(tmp_path)})
    scope = cfg.scope_key + ":" + uuid4().hex
    cfg = replace(cfg, scope_key=scope)
    rates = RateTableStore(_disposable)
    revision = _load(rates, scope)
    assert rates.activate(scope, revision.rate_table_id, 0, "D-31") == 1
    evidence = []
    with _roles(_disposable, cfg) as roles:
        app, stager, signer = (roles[role] for role in ("app", "stager", "signer"))
        _denied(signer, "SELECT TOP (0) PayloadGzip FROM focus.Snapshot")
        _denied(stager, "SELECT TOP (0) PayloadGzip FROM focus.SourceDataset")
        for principal in (app, roles["reader"], roles["command"]):
            for proc in ("usp_AcceptPlan", "usp_StagePlan", "usp_FinalizePlanAcceptance"):
                _denied(principal, f"EXEC focus.{proc}")
        for step in (1, 2):
            # Retain the first cut in V1, then bind its commitments into the
            # V2 plan without granting the signer access to a source snapshot.
            if step == 2:
                monkeypatch.setattr(serializer, "_GRAPH_REFERENCE_JOBS", 1)
                if framed:
                    monkeypatch.setattr(plan_wire, "MIN_JOBS", 1)
            snap, _, _ = _capture(_disposable, sql=True, cfg=cfg)
            for purpose in ("EXECUTABLE", "FORECAST"):
                result = _launch(
                    app,
                    {
                        "source_run": snap.source_run_id,
                        "purpose": purpose,
                        "budget_seconds": 30,
                        "max_moves": 0,
                        "solver_enabled": False,
                    },
                )
                assert result["status"] == "ok", result.get("code")
                args = (result["candidate_id"], purpose, "cut-" + str(step) + "-" + purpose)
                ready = service.prepare_publication(app, *args[:2])
                assert ready.raw.startswith(plan_wire.PUBLICATION_START) == (framed and step == 2)
                doc = serializer.read_document(ready.raw)
                assert doc["publication_version"] == step
                staged = service.Publisher(stager, prepared=ready).publish(*args, until="readback")
                if step == 2:
                    failures = check_prior_tampering(app, stager, ready, staged.stage_id)
                    with capsys.disabled():
                        for (kind, name), code in failures.items():
                            print("S19SQL prior tampering", purpose, kind, name, code, flush=True)
                promote = service.Publisher(signer, accepted_by="fixture-acceptor")
                accepted = promote.publish(*args, until="accepted")
                assert accepted.current and accepted.head_version == step
                assert accepted.readback_validation_id == staged.readback_validation_id
                assert (accepted.goals > 0) == (purpose == "EXECUTABLE")
                assert (accepted.delivery is not None) == (purpose == "FORECAST")
                assert promote.recover(args[-1]).plan_id == accepted.plan_id
                assert verify(app, accepted.plan_id) == (
                    accepted.manifest_sha,
                    accepted.manifest_sha,
                    True,
                )
                if step == 2:
                    assert accepted.counts["CommitmentResult"] > 0
                if purpose == "EXECUTABLE":
                    action = doc["plan"].assignments[0].id
                    check = dispatch_check(app, accepted.plan_id, action)
                    assert check.plan_id == accepted.plan_id and check.validation_id
                    checks = DispatchStore(app.repositories.plans.store, scope)
                    assert checks.read(check.id) == (check, repair_request(check))
                    later = replace(app, clock=FixedClock(app.clock.now() + timedelta(days=1)))
                    other = doc["plan"].assignments[1].id
                    blocked = dispatch_check(later, accepted.plan_id, other)
                    assert not blocked.allowed and "SOURCE_STALE" in blocked.reasons
                    assert checks.read(blocked.id) == (blocked, repair_request(blocked))
                evidence.append(accepted)
        with _disposable.transaction() as cur:
            cur.execute("SELECT COUNT_BIG(*) FROM focus.PlanHeadHistory WHERE ScopeKey=%s", (scope,))
            assert cur.fetchone() == (4,)
    with capsys.disabled():
        print("S19SQL", canonical_bytes(evidence).decode(), flush=True)
