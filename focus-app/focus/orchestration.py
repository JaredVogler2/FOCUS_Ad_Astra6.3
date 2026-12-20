"""Leased shift pipeline. A caller runs only its own configured role."""

from __future__ import annotations

from dataclasses import dataclass, replace
from datetime import timedelta
from hashlib import sha256
from time import monotonic_ns
from uuid import uuid4

from focus.codec import canonical_bytes, strict_loads
from focus.data.runtime_store import PipelineRequest, Pipelines, StepDefinition
from focus.data.sql import SqlError
from focus.pipeline_status import index_receipts, report
from focus.runtime import RepositoryUnavailable, Services


def lease_seconds(policy):
    return policy.int("pipeline.lease_seconds")


def max_attempts(policy):
    return policy.int("pipeline.step_max_attempts")


@dataclass(frozen=True, slots=True)
class StepSpec(StepDefinition):
    in_window: bool = False
    allow_failure: bool = False


PLAN_STEPS = (
    StepSpec("acquire_admit", 1, "source", (), (), True, False),
    StepSpec("schedule_executable", 2, "app", ("acquire_admit",), (), True, False),
    StepSpec("validate_executable", 3, "app", ("schedule_executable",), (), True, False),
    StepSpec("stage_readback_executable", 4, "stager", ("validate_executable",), (), True, False),
    StepSpec("sign_accept_executable", 5, "signer", ("stage_readback_executable",), (), True, False),
    StepSpec("project_executable", 6, "app", ("sign_accept_executable",), (), False, False),
    StepSpec(
        "schedule_forecast", 7, "app", ("acquire_admit",), ("sign_accept_executable",), False, False
    ),
    StepSpec("validate_forecast", 8, "app", ("schedule_forecast",), (), False, False),
    StepSpec("stage_readback_forecast", 9, "stager", ("validate_forecast",), (), False, False),
    StepSpec("sign_accept_forecast", 10, "signer", ("stage_readback_forecast",), (), False, False),
    StepSpec("project_forecast", 11, "app", ("sign_accept_forecast",), (), False, False),
    StepSpec("retention", 12, "retention", (), ("project_forecast",), False, True),
)
EVALUATE_STEPS = (
    StepSpec("collect_observations", 1, "evaluator", (), (), False, False),
    StepSpec("evaluate", 2, "evaluator", ("collect_observations",), (), False, False),
    StepSpec("gridiron_week", 3, "gridiron", ("evaluate",), (), False, True),
)

_REFUSED = {
    "EXECUTABLE_INVALID",
    "FORECAST_INVALID",
    "STAGE_REJECTED",
    "CUTOFF_MISMATCH",
    "ACQUISITION_REJECTED",
    "UNPROTECTED_CODE_REF",
    "BUDGET_TOO_LARGE",
    "STAGE_RECEIPT_MISMATCH",
    "INVALID_STAGE_DURATION",
    "STAGE_IDEMPOTENCY_CONFLICT",
    "CANCELLED",
    "INVALID_SEARCH_BOUND",
    "FORECAST_WINDOW_EXPIRED",
    "SOURCE_SUPERSEDED",
    "STAGE_RECEIPT_MISSING",
    "OBSERVATION_RECEIPT_MISMATCH",
    "REVISION_CONTENT_CONFLICT",
    "OBSERVATION_HEAD_ONLY_MOVES_FORWARD_IN_AS_OF_TIME",
}
_TERMINAL = {"completed", "failed", "blocked"}


def late_risk_lead(policy):
    return timedelta(minutes=policy.int("pipeline.late_risk_alert_minutes_before_shift"))


class Pipeline:
    """Read request and data dependencies from committed bytes on each invocation."""

    def __init__(
        self,
        services: Services,
        request: PipelineRequest,
        *,
        checkpoint=None,
        acquisition_observer=None,
        lease_seconds=None,
        accepted_by=None,
    ):
        self.services = services
        self.request = request
        self.scope = request.scope
        self.pid = request.pipeline_id
        self.role = services.settings.role
        self.policy = services.policies.planning
        self.owner = uuid4().hex
        self.checkpoint = checkpoint
        self.acquisition_observer = acquisition_observer
        self.accepted_by = accepted_by
        self.limit = max_attempts(self.policy)
        self.seconds = lease_seconds if lease_seconds is not None else _default_lease(self.policy)
        cfg = services.settings
        if cfg.scope_key != request.scope:
            raise SqlError("SCOPE_MISMATCH")
        if cfg.mode == "live" and (not cfg.ci_ref_protected or cfg.ci_code_ref != request.code_ref):
            raise SqlError("UNPROTECTED_CODE_REF")
        data = strict_loads(request.payload)
        if (
            data["policy_id"] != self.policy.policy_id
            or data["source_mode"] != cfg.mode
            or data["scenario"] != cfg.scenario_id
            or data["grading_policy_id"] != services.policies.grading.policy_id
            or data["gridiron_policy_id"] != services.policies.gridiron.policy_id
        ):
            raise SqlError("IDEMPOTENCY_CONFLICT")
        if (
            not self.policy.bool("pipeline.executable_first")
            or self.policy.str("pipeline.forecast_after") != "EXECUTABLE_TERMINAL"
        ):
            raise SqlError("UNSUPPORTED_PIPELINE_ORDER")
        self.specs = PLAN_STEPS if data["part"] == "plan" else EVALUATE_STEPS
        if data["part"] == "evaluate" and not weekly_enabled(services):
            self.specs = EVALUATE_STEPS[:-1]
        if not hasattr(services.repositories, "plans"):
            raise RepositoryUnavailable
        self.store = Pipelines(services.repositories.plans.store, clock=services.clock)

    def ensure_pipeline(self):
        if self.role == self.specs[0].role:
            return self.store.ensure(self.request, self.specs)
        previous = self.store.request(self.scope, self.pid)
        if previous is None:
            raise SqlError("BLOCKED")
        if previous != self.request:
            raise SqlError("IDEMPOTENCY_CONFLICT")
        return True

    def steps(self):
        return self.store.steps(self.scope, self.pid)

    def events(self):
        return self.store.outbox_for(self.scope, self.pid)

    def window(self):
        from focus.pipeline_status import window

        return window(self.services, self.request, self.steps())

    def status(self):
        return report(self.services, self.request, self.steps(), self.events())

    def _save(self):
        for attempt in range(3):
            try:
                current = self.status()
                self.store.save_status(self.scope, self.pid, current)
                return current
            except SqlError as exc:
                if exc.code != "CONTENDED" or attempt == 2:
                    raise

    def late_risk_check(self):
        if self.role != "app" or self.specs != PLAN_STEPS:
            raise SqlError("ROLE_MISMATCH")
        lead = late_risk_lead(self.policy)
        until = self.request.shift_start - self.services.clock.now()
        if not timedelta(0) <= until <= lead:
            return False
        inserted = self.store.late_risk(self.scope, self.pid)
        self._save()
        return inserted

    def reconcile_outbox(self):
        if self.role != "app":
            raise SqlError("ROLE_MISMATCH")
        count = self.store.reconcile_outbox(self.scope, self.pid)
        self._save()
        return count

    def _dispatch(self, lease, inputs):
        name = lease.step
        svc, request = self.services, self.request
        if name == "acquire_admit":
            from focus.pipeline_source import acquire_step

            if self.acquisition_observer is not None:
                return acquire_step(svc, request, timing_callback=self.acquisition_observer)
            return acquire_step(svc, request)
        if name.startswith("schedule_"):
            from focus.pipeline_schedule import schedule_step

            return schedule_step(
                svc, request, name.removeprefix("schedule_").upper(), inputs["acquire_admit"]
            )
        if name == "retention":
            from focus.retention import run

            return run(svc, kind="ALL", apply=True, key=request.key)
        if name == "collect_observations":
            from focus.pipeline_evaluate import collect_step

            return collect_step(svc, request)
        if name == "evaluate":
            from focus.pipeline_evaluate import evaluate_step

            return evaluate_step(svc, request, inputs["collect_observations"])
        if name == "gridiron_week":
            return weekly_step(svc, request.cutoff, self.pid, "PIPELINE")
        from focus.pipeline_publication import publish_step

        def checked(point):
            if self.checkpoint and not lease.completion_only:
                self.checkpoint(point)
            if lease.role == "signer":
                self.store.check_lease(lease)

        return publish_step(
            svc, request, lease, inputs, checkpoint=checked, accepted_by=self.accepted_by
        )

    def claim_step(self, spec, row):
        if spec not in self.specs or spec.role != self.role or row.name != spec.name:
            raise SqlError("ROLE_MISMATCH")
        return self.store.claim(
            self.scope,
            self.pid,
            spec,
            role=self.role,
            owner=self.owner,
            expected_version=row.version,
            lease_seconds=self.seconds,
            max_attempts=self.limit,
        )

    def _record_step(self, lease, inputs, start):
        body = self._dispatch(lease, inputs)
        raw = canonical_bytes(body)
        self.store.complete(lease, sha256(raw).hexdigest(), raw, (monotonic_ns() - start) // 1_000_000)

    def run_step(self, spec, row):
        lease = self.claim_step(spec, row)
        start = monotonic_ns()
        try:
            _, inputs = index_receipts(self.services, self.request, self.steps())
            try:
                self._record_step(lease, inputs, start)
            except Exception as exc:
                if (
                    lease.role != "signer"
                    or lease.attempts < self.limit
                    or lease.completion_only
                    or isinstance(exc, SqlError)
                    and exc.code == "LEASE_LOST"
                ):
                    raise
                # A timeout can mean the last signer already finalized. Reconcile
                # just the authenticated post-commit work, never a fourth signing.
                current = next(s for s in self.steps() if s.name == spec.name)
                if current.status == "completed":
                    return None
                self.store.check_lease(lease)
                self._record_step(replace(lease, completion_only=True), inputs, start)
            return None
        except Exception as exc:
            code = exc.code if isinstance(exc, SqlError) else "STEP_FAILED"
            if code == "LEASE_LOST":
                raise
            self.store.fail(lease, code, retryable=code not in _REFUSED, max_attempts=self.limit)
            if isinstance(exc, RepositoryUnavailable):
                raise
            failed = next(s for s in self.steps() if s.name == spec.name)
            return failed.error_code or code

    def run_role(self, *, step=None, through_validation=False):
        if through_validation:
            from focus.data.snapshot_store import paired_replay

            if self.role != "app" or step not in ("schedule_executable", "schedule_forecast"):
                raise SqlError("ROLE_MISMATCH")
            names = (step, step.replace("schedule_", "validate_"))
            selected = [s for s in self.specs if s.name in names and s.role == "app"]
            if tuple(s.name for s in selected) != names:
                raise SqlError("ROLE_MISMATCH")
            # Each step still acquires a fresh lease and reads its committed inputs.
            # This context ends on success, contention, exception or early exit.
            with paired_replay(self.services, purpose=step.removeprefix("schedule_").upper()) as pair:
                result = self._run_selected(selected, paired=pair)
                pair.completed = result["status"] == "ok" and tuple(result["completed"]) == names
                return dict(result, verified_input_reused=pair.reused)
        selected = [s for s in self.specs if s.role == self.role and (step is None or step == s.name)]
        return self._run_selected(selected)

    def _run_selected(self, selected, *, paired=None):
        if not selected:
            raise SqlError("ROLE_MISMATCH")
        replay = self.ensure_pipeline()
        completed = []
        failure = None
        waiting = []
        wait_code = None
        replay_failure = None
        for spec in selected:
            rows = {s.name: s for s in self.steps()}
            row = rows[spec.name]
            if row.status in _TERMINAL:
                if row.status == "failed":
                    replay_failure = replay_failure or row.error_code
                if row.status == "blocked":
                    # A failed dependency can block an entire role. Still try
                    # independent work such as the forecast before returning.
                    wait_code = "BLOCKED"
                    if row.error_code and row.error_code not in waiting:
                        waiting.append(row.error_code)
                continue
            waiting = [n for n in spec.needs if rows[n].status != "completed"]
            waiting.extend(n for n in spec.after if rows[n].status not in _TERMINAL)
            if waiting:
                wait_code = "BLOCKED"
                break
            try:
                if paired is None:
                    error = self.run_step(spec, row)
                else:
                    paired.validating = spec.name.startswith("validate_")
                    try:
                        error = self.run_step(spec, row)
                    finally:
                        paired.validating = False
            except SqlError as exc:
                if exc.code in {"BLOCKED", "LEASED", "CONTENDED"}:
                    wait_code = exc.code
                    break
                if exc.code == "ALREADY_COMPLETED":
                    continue
                self._save()
                raise
            except RepositoryUnavailable:
                self._save()
                raise
            if error:
                failure = failure or error
                if next(s for s in self.steps() if s.name == spec.name).status not in _TERMINAL:
                    break
            else:
                completed.append(spec.name)
        current = self._save()
        result = {
            "pipeline_id": self.pid,
            "role": self.role,
            "completed": completed,
            "state": current["state"],
            "replayed": replay and not completed,
        }
        if not completed or paired:
            failure = failure or replay_failure
        if failure:
            return {**result, "status": "error", "code": failure}
        if wait_code and (not completed or paired):
            return {**result, "status": "blocked", "code": wait_code, "waiting_for": waiting}
        return {**result, "status": "ok"}


_default_lease = lease_seconds


def cli_pipeline(argv):
    from focus.pipeline_cli import command

    return command(argv)


def weekly_enabled(services):
    """Only register the optional step when a valid, enabled league is installed."""
    if not services.settings.gridiron_enabled:
        return False
    from focus.cli import gridiron_policy_projection

    try:
        return gridiron_policy_projection(services.policies.gridiron).enabled
    except (ImportError, ValueError):
        return False


def weekly_services(services, as_of, *, inputs=None, spec=None, checkpoint=None):
    """Bind the previously registered synthetic league. No implicit seeding or live fallback."""
    from datetime import UTC, datetime
    from uuid import uuid4

    from focus.cli import gridiron_policy_projection
    from focus.codec import content_sha256
    from focus.data.fixture_store import FixtureStore
    from focus.data.gridiron_fixture import FixtureGames, FixtureWeeks
    from focus.data.gridiron_games import SqlGames
    from focus.data.gridiron_inputs import FixtureInputs, SqlInputs
    from focus.data.gridiron_results import FixtureResults, SqlResults
    from focus.data.gridiron_setup import verify_setup
    from focus.data.gridiron_weeks import SqlWeeks
    from focus.gridiron import game_contracts, league, sim
    from focus.gridiron.contracts import Phase
    from focus.gridiron.evidence import EvidenceReader
    from focus.gridiron.serializers import decode_rating, rating_payload
    from focus.gridiron.worker import WeeklyServices

    cfg = services.settings
    if cfg.role != "gridiron":
        raise SqlError("ROLE_MISMATCH")
    if cfg.mode != "fixture":
        raise SqlError("GRIDIRON_LIVE_NOT_CONFIRMED")
    if as_of.utcoffset() is None:
        raise ValueError("NAIVE_DATETIME")
    sp = gridiron_policy_projection(services.policies.gridiron)
    if not cfg.gridiron_enabled or not sp.enabled:
        raise SqlError("GRIDIRON_DISABLED")
    root = cfg.app_root / "fixtures/gridiron"
    scope = cfg.scope_key
    store = services.repositories.plans.store
    fixture = isinstance(store, FixtureStore)
    if spec is None:
        spec = strict_loads((root / "demo_league.json").read_bytes())
        # A manufacturing-only scope has no implicit right to the bundled
        # league. Stop before opening any roster or team-authority stream.
        if spec["scope_key"] != scope:
            raise SqlError("GRIDIRON_SETUP_REQUIRED")
        if not fixture:
            from focus.data.gridiron_store import Gridiron
            from focus.gridiron.identity import gridiron_id

            league_id = gridiron_id("GLG", scope, spec["league_code"])
            season_id = gridiron_id("GSN", league_id, spec["season_code"])
            if Gridiron(store).season(scope, season_id) is None:
                raise SqlError("GRIDIRON_SETUP_REQUIRED")
    if inputs is None:
        inputs = (
            FixtureInputs.from_directory(
                scope,
                root / "demo_history",
                corrected=as_of >= datetime(2026, 10, 23, tzinfo=UTC),
            )
            if fixture
            else SqlInputs(scope, store)
        )
    key = b"TEST-GRIDIRON-IDENTITY"
    setup = league.build_setup(
        spec,
        cfg,
        sp,
        identity_key=key,
        authorities=inputs,
    )
    verify_setup(services, setup)
    reader = EvidenceReader(
        inputs,
        cfg,
        services.policies.grading,
        setup.franchises,
        setup.players,
        setup.enrollments,
        setup.roster,
    )
    actor = content_sha256(("synthetic-gridiron-worker", scope))
    weeks = (FixtureWeeks if fixture else SqlWeeks)(
        scope,
        store,
        fixture_type=game_contracts.FixtureSpec,
        standing_type=league.StandingRow,
        award_type=league.Award,
        phase_type=Phase,
        standing_check=league.validate_standings,
        award_check=league.validate_awards,
        actor=actor,
        request_id=content_sha256((setup.season.id, as_of)),
    )
    ratings = (FixtureResults if fixture else SqlResults)(
        scope, store, encode=rating_payload, decode=decode_rating
    )
    games = (FixtureGames if fixture else SqlGames)(
        scope,
        store,
        contracts=game_contracts,
        guard=lambda n: sim.at_guard(n, sp),
        validate=lambda result: sim.validate_result(result, sp),
    )
    return WeeklyServices(
        setup,
        sp,
        reader,
        weeks,
        ratings,
        games,
        actor,
        uuid4().hex,
        services.clock.now,
        key,
        checkpoint,
    )


def weekly_step(services, at, key, trigger_kind, *, only=None, rebuild=False):
    from focus.gridiron.worker import run_closed_weeks

    try:
        weekly = weekly_services(services, at)
    except SqlError as error:
        if error.code not in (
            "GRIDIRON_DISABLED",
            "GRIDIRON_LIVE_NOT_CONFIRMED",
            "GRIDIRON_SETUP_REQUIRED",
        ):
            raise
        return {"status": "ok", "weeks": [], "not_due": [{"week": "*", "reason": error.code}]}
    return run_closed_weeks(at, weekly, key, trigger_kind, only=only, rebuild=rebuild)


def queued_week(services, run):
    from datetime import datetime

    from focus.gridiron.worker import worker_rebuild_week
    from focus.workers import checkpoint

    at = datetime.fromisoformat(strict_loads(run.request_payload)["as_of"])
    weekly = weekly_services(services, at, checkpoint=lambda _: checkpoint(services, run))
    return worker_rebuild_week(run, weekly)
