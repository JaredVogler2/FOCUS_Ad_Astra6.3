"""Inspect team recognition without advancing a worker or modifying the stream."""

from focus.commands import _guard, _Parser
from focus.config import load_settings
from focus.data.fixture_access import fixture_store
from focus.data.runtime_store import RuntimeRepositories
from focus.data.sql import SqlError
from focus.runtime import RepositoryUnavailable, build_services
from focus.web.envelope import ApiError
from focus.web.recognition_api import READ_ROLES, recognition_report
from focus.web.security import Scope


@_guard
def recognition(argv):
    parser = _Parser("recognition")
    parser.add_argument("--scope")
    parser.add_argument("--team")
    parser.add_argument("--week")
    args = parser.parse_args(argv)
    cfg = load_settings()
    if args.scope is not None and cfg.scope_key != args.scope:
        return {"status": "error", "code": "SCOPE_MISMATCH"}
    if cfg.role not in READ_ROLES:
        return {"status": "error", "code": "ROLE_MISMATCH"}
    try:
        store = fixture_store(cfg)
        if store is None:
            raise RepositoryUnavailable
        services = build_services(cfg, repositories=RuntimeRepositories(store))
        # The command runs under a configured service principal within exactly one deployment scope.
        data = recognition_report(
            services, Scope(True, frozenset(), None, "ALL_TEAMS"), team=args.team, week=args.week
        )
        return {"status": "ok", "scope": cfg.scope_key, **data}
    except RepositoryUnavailable:
        return {"status": "unavailable", "code": "STORE_UNAVAILABLE"}
    except SqlError as exc:
        unavailable = exc.code in {"SQL_UNAVAILABLE", "SQL_NOT_CONFIGURED", "REPOSITORY_UNAVAILABLE"}
        return {"status": "unavailable" if unavailable else "error", "code": exc.code}
    except ApiError as exc:
        return {"status": "invalid" if exc.http_status == 400 else "error", "code": exc.code}
    except ValueError as exc:
        if str(exc) not in {"RECOGNITION_POLICY_INVALID", "AWARD_EVIDENCE_MISSING"}:
            raise
        return {"status": "error", "code": str(exc)}
