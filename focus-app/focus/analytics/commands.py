"""Run one named supplementary command on the configured synthetic deployment."""

from dataclasses import replace
from pathlib import Path
from uuid import uuid4

from focus import workers
from focus.codec import content_sha256, strict_loads
from focus.commands import InvalidArguments, _guard, _Parser, demo_clock
from focus.config import load_settings
from focus.data.fixture_access import fixture_store
from focus.data.runtime_store import RuntimeRepositories
from focus.data.sql import SqlError
from focus.runtime import RepositoryUnavailable, build_services
from focus.web.command_api import _assignment_targets, _repo, submit_command
from focus.web.envelope import ApiError
from focus.web.operations import REGISTRY, validate_body
from focus.web.security import DEMO_PERSONAS, RequestContext

_KINDS = {"twin": "twin_build", "scenario": "scenario", "explain": "explanation"}


def _services(command):
    cfg = load_settings()
    role = "evaluator" if command == "twin" else "app"
    if cfg.mode != "fixture" or (command == "record-explanation" and cfg.sql_configured):
        raise workers.WorkerError("FIXTURE_ONLY")
    if (cfg.sql_configured or cfg.role_configured) and cfg.role != role:
        raise workers.WorkerError("ROLE_MISMATCH")
    cfg = replace(cfg, role=role)
    store = fixture_store(cfg)
    if store is None:
        raise RepositoryUnavailable
    closed = (
        not cfg.sql_configured
        and cfg.scenario_id == "manufacturing_demo"
        and cfg.scope_key == "SITE=DEMO;PROGRAM=787"
    )
    return build_services(cfg, repositories=RuntimeRepositories(store), clock=demo_clock(cfg, closed))


def _submit(services, command, args):
    """Use the same closed schemas and server-side target resolution as REST."""
    if command == "scenario":
        op = REGISTRY["create_scenario"]
        try:
            changes = strict_loads(args.changes.encode())
        except ValueError:
            raise InvalidArguments from None
        body = {
            "source_run_id": args.source_run,
            "changes": changes,
            "budget_seconds": args.budget_seconds,
        }
        persona = "manager"
    else:
        op = REGISTRY["create_explanation"]
        body = {"plan_id": args.plan, "candidate_ids": args.candidates.split(",")}
        persona = args.persona or {"PROD-A": "lead-prod-a", "PROD-B": "lead-prod-b"}.get(args.team)
        if persona is None:
            raise workers.WorkerError("TEAM_LEAD_NOT_CONFIGURED")
    ctx = RequestContext(DEMO_PERSONAS[persona], services.settings, services, "analytics-cli")
    # Provider selection is process configuration, never a client body field.
    key = args.key or "cli:" + content_sha256(
        (op.name, ctx.subject, body, services.settings.llm_provider if command == "explain" else None)
    )
    body = validate_body(op, dict(body, idempotency_key=key))
    if command == "explain":
        facts = _assignment_targets(ctx, _repo(ctx), body)
        if (facts["team"], facts["shift_id"]) != (args.team, args.shift_id):
            raise workers.WorkerError("MIXED_TEAM_SHIFT")
    return submit_command(ctx, op, {}, body)["data"]["run_id"]


def _record(services, args):
    from focus.explanations.pipeline import record_response

    path = Path(args.response)
    if not path.is_file():
        raise InvalidArguments
    with path.open("rb") as stream:
        raw = stream.read(262145)
    if len(raw) > 262144:
        raise workers.WorkerError("RESPONSE_TOO_LARGE")
    return record_response(services, args.request_sha, raw)


def _invoke(command, args):
    try:
        services = _services(command)
        if command == "record-explanation":
            return _record(services, args)
        kind = _KINDS[command]
        settings = services.settings
        if command == "twin":
            if args.scope is not None and args.scope != settings.scope_key:
                raise workers.WorkerError("SCOPE_MISMATCH")
            # An explicit refresh should observe a new head. The build itself is
            # content-addressed and retries with --key replay the same worker.
            run_id = workers.enqueue(
                kind,
                settings.scope_key,
                args.key or "cli:" + uuid4().hex,
                {},
                "demo:operator",
                services=services,
            )[0].run_id
        else:
            run_id = _submit(services, command, args)
        run = workers.run_requested(services, settings.role, run_id, kind=kind)
        if run.status != "completed" or not run.result_receipt:
            return {
                "status": "blocked" if run.status in {"queued", "running", "cancelled"} else "error",
                "code": run.error_code or run.status.upper(),
                "run_id": run_id,
            }
        return {**strict_loads(run.result_receipt), "run_id": run_id}
    except (SqlError, workers.WorkerError, ApiError) as exc:
        return {"status": "error", "code": exc.code}
    except RepositoryUnavailable:
        return {"status": "unavailable", "code": "REPOSITORY_UNAVAILABLE"}
    except (ValueError, OSError):
        return {"status": "invalid", "code": "INVALID_ARGUMENTS"}


@_guard
def twin(argv):
    parser = _Parser("twin")
    parser.add_argument("--build", action="store_true", required=True)
    parser.add_argument("--scope")
    parser.add_argument("--key")
    return _invoke("twin", parser.parse_args(argv))


@_guard
def scenario(argv):
    parser = _Parser("scenario")
    parser.add_argument("--source-run", required=True)
    parser.add_argument("--changes", required=True)
    parser.add_argument("--budget-seconds", type=int, required=True)
    parser.add_argument("--key")
    return _invoke("scenario", parser.parse_args(argv))


@_guard
def explain(argv):
    parser = _Parser("explain")
    parser.add_argument("--plan", required=True)
    parser.add_argument("--team", required=True)
    parser.add_argument("--shift-id", required=True)
    parser.add_argument("--candidates", required=True)
    parser.add_argument("--persona", choices=("lead-prod-a", "lead-prod-b", "manager"))
    parser.add_argument("--key")
    return _invoke("explain", parser.parse_args(argv))


@_guard
def record_explanation(argv):
    parser = _Parser("record-explanation")
    parser.add_argument("--request-sha", required=True)
    parser.add_argument("--response", required=True)
    return _invoke("record-explanation", parser.parse_args(argv))
