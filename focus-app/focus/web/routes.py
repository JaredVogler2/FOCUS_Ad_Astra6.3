"""The HTTP boundary. REST and read-only tools share the same scope checks."""

from __future__ import annotations

import hashlib
import logging
import re
import secrets
import time
from contextlib import nullcontext
from functools import partial

from flask import Response, g, redirect, render_template, request, session, url_for
from werkzeug.exceptions import HTTPException

from focus.calendar import site_timezone
from focus.codec import canonical_bytes, strict_loads
from focus.web import api
from focus.web.envelope import ApiError, error_body
from focus.web.openapi import build_openapi
from focus.web.operations import REGISTRY, validate_body, validate_parameters
from focus.web.security import (
    DEMO_PERSONAS,
    RequestContext,
    apply_headers,
    check_scope,
    csrf_token,
    demo_login,
    public_identity,
    require_grants,
    resolve_identity,
    same_origin,
    verify_csrf,
)

_LOG = logging.getLogger("focus.requests")
_HTTP_ERRORS = {
    400: "BAD_REQUEST",
    401: "UNAUTHENTICATED",
    403: "FORBIDDEN",
    404: "NOT_FOUND",
    405: "METHOD_NOT_ALLOWED",
    413: "PAYLOAD_TOO_LARGE",
    415: "UNSUPPORTED_MEDIA_TYPE",
    422: "INVALID_BODY",
    503: "REPOSITORY_UNAVAILABLE",
}


def _json(data, code=200):
    return Response(canonical_bytes(data), status=code, mimetype="application/json")


def _json_only():
    if request.mimetype != "application/json":
        raise ApiError("UNSUPPORTED_MEDIA_TYPE", "Send application/json.", 415)


def _body():
    data = request.get_data()
    if not data:
        raise ApiError("MISSING_BODY", "Send a JSON object.", 400)
    try:
        obj = strict_loads(data)
    except ValueError:
        raise ApiError("BAD_JSON", "Invalid JSON.", 400) from None
    if not isinstance(obj, dict):
        raise ApiError("INVALID_BODY", "Expected an object.", 422)
    return obj


def _unique(values):
    if any(len(items) != 1 for _, items in values.lists()):
        raise ApiError("REPEATED_PARAMETER", "Send a parameter only once.", 400)
    return values.to_dict()


def _handler(ctx, op, params, body):
    check_scope(ctx.identity, {**params, **(body or {})})
    name = op.handler.removeprefix("focus.web.api.")
    from focus.data.sql import SqlError
    from focus.runtime import RepositoryUnavailable

    try:
        # Authorize explicit coordinates before touching even the connection provider.
        reads = nullcontext()
        if op.method == "GET" and op.read_only and op.name in _DASHBOARD_READS:
            from focus.data.sql_store import dashboard_reads

            reads = dashboard_reads(
                getattr(getattr(ctx.services.repositories, "plans", None), "store", None)
            )
        with reads:
            return getattr(api, name)(ctx, op, params, body)
    except (RepositoryUnavailable, SqlError):
        raise ApiError("REPOSITORY_UNAVAILABLE", "The read store is unavailable.", 503) from None


def invoke_read(ctx, op, params: dict):
    """Registered reads only, including those called from MCP without a Flask request."""
    if not op.read_only or op.method != "GET" or not isinstance(params, dict):
        raise ApiError("FORBIDDEN", "A read operation is required.", 403)
    require_grants(ctx.identity, op.grants)
    path_keys = op.path_schema["properties"]
    path = {k: v for k, v in params.items() if k in path_keys}
    query = {k: v for k, v in params.items() if k not in path_keys}
    return _handler(ctx, op, validate_parameters(op, path, query), None)


def _context(services):
    if "ctx" not in g:
        identity = resolve_identity(request, services.settings)
        g.ctx = RequestContext(identity, services.settings, services, g.request_id)
    return g.ctx


# No session-wide settings, application writes or repeated temp tables in these GETs.
_DASHBOARD_READS = frozenset(
    {
        "get_context",
        "get_performance_rollup",
        "get_performance_jobs",
        "get_team_lead",
        "get_fleet",
    }
)


def _dispatch(services, op, **path):
    query = _unique(request.args)
    ctx = _context(services)
    if not op.read_only:
        same_origin(request)
        _json_only()
        verify_csrf(request, ctx)
    require_grants(ctx.identity, op.grants)
    params = validate_parameters(op, path, query)
    body = None
    if not op.read_only:
        raw = _body()
        if params.keys() & raw.keys():
            raise ApiError("INVALID_BODY", "Do not repeat path or query parameters.", 422)
        body = validate_body(op, raw)
    return _json(_handler(ctx, op, params, body), op.success_status)


def register(app, services, registry=REGISTRY):
    settings = services.settings
    fixture = settings.mode == "fixture" and settings.identity_provider == "fixture"

    @app.before_request
    def start_request():
        supplied = request.headers.get("X-Request-ID", "")
        g.request_id = (
            supplied if re.fullmatch(r"[A-Za-z0-9._-]{8,64}", supplied) else secrets.token_hex(16)
        )
        g.start_ns = time.monotonic_ns()

    @app.after_request
    def finish_request(response):
        ctx = g.get("ctx")
        subject = ctx.identity.subject if ctx else None
        _LOG.info(
            "%s",
            canonical_bytes(
                {
                    "request_id": g.request_id,
                    "subject_hash": hashlib.sha256(subject.encode()).hexdigest() if subject else None,
                    "operation": request.endpoint,
                    "status": response.status_code,
                    "duration_ms": (time.monotonic_ns() - g.start_ns) // 1_000_000,
                }
            ).decode(),
        )
        return apply_headers(response, settings, g.request_id)

    def dashboard_path(target):
        allowed = (
            url_for("dashboard"),
            url_for("classic"),
            url_for("simulation"),
            url_for("simulation_ios"),
        )
        return target if target in allowed else allowed[0]

    def page(template, *, page, layout="ios", **values):
        ctx = g.get("ctx")
        return render_template(
            template,
            page=page,
            layout=layout,
            site_tz=site_timezone(services.policies.planning),
            csrf_token=csrf_token(ctx) if ctx and ctx.identity.authenticated else None,
            demo=settings.mode == "fixture",
            can_simulate=bool(ctx and ctx.identity.scope.all_teams),
            league_assets=any(op.name == "get_gridiron_context" for op in registry),
            personas=list(DEMO_PERSONAS) if fixture else [],
            identity=public_identity(ctx.identity) if ctx else {"authenticated": False},
            **values,
        )

    @app.errorhandler(Exception)
    def failure(exc):
        if isinstance(exc, ApiError):
            error = exc
        elif isinstance(exc, HTTPException):
            status = exc.code or 500
            error = ApiError(_HTTP_ERRORS.get(status, "HTTP_ERROR"), exc.name, status)
        else:
            # No exception detail or submitted data crosses the web boundary.
            error = ApiError("INTERNAL_ERROR", "The request could not be completed.", 500)
        if (
            request.path.startswith(("/api/v1/", "/health/"))
            or request.path == "/mcp"
            or request.is_json
        ):
            return _json(error_body(error, g.request_id), error.http_status)
        return page(
            "error.html", page="error", error=error, status_code=error.http_status
        ), error.http_status

    @app.get("/health/live")
    def live():
        return _json(
            {"status": "live", "service": "focus", "mode": settings.mode, "platform": settings.platform}
        )

    @app.get("/health/ready")
    def ready():
        report = api.readiness(services)
        return _json(report, 200 if report["status"] == "ready" else 503)

    @app.get("/")
    def landing():
        _context(services)
        return page("landing.html", page="landing", next_path=dashboard_path(request.args.get("next")))

    @app.get("/dashboard/classic", endpoint="classic")
    @app.get("/dashboard")
    def dashboard():
        ctx = _context(services)
        if not ctx.identity.authenticated and fixture:
            if request.endpoint == "classic":
                return redirect(url_for("landing", next=url_for("classic")))
            return redirect(url_for("landing"))
        require_grants(ctx.identity, frozenset())
        return page(
            "dashboard.html",
            page="dashboard",
            layout="classic" if request.endpoint == "classic" else "ios",
        )

    @app.get("/simulation/ios", endpoint="simulation_ios")
    @app.get("/simulation")
    def simulation():
        from focus.web.sim_api import require_all_teams

        ctx = _context(services)
        if not ctx.identity.authenticated and fixture:
            return redirect(url_for("landing", next=url_for(request.endpoint)))
        require_all_teams(ctx)
        return page(
            "simulation.html",
            page="simulation",
            layout="ios" if request.endpoint == "simulation_ios" else "classic",
        )

    @app.get("/api/docs")
    def docs():
        return page("api_docs.html", page="api-docs", operations=registry)

    @app.get("/api/v1/openapi.json")
    def openapi():
        return _json(build_openapi(registry, request.script_root))

    @app.post("/auth/demo-login")
    def login():
        if not fixture:
            raise ApiError("NOT_FOUND", "Page not found.", 404)
        same_origin(request)
        if request.mimetype == "application/x-www-form-urlencoded":
            form = _unique(request.form)
        else:
            _json_only()
            form = _body()
        if form.keys() - {"persona", "next"} or type(form.get("persona")) is not str:
            raise ApiError("INVALID_BODY", "Choose a demo persona.", 422)
        demo_login(form["persona"], settings)
        return redirect(dashboard_path(form.get("next")), code=303)

    @app.post("/auth/logout")
    def logout():
        same_origin(request)
        ctx = _context(services)
        if request.mimetype != "application/x-www-form-urlencoded":
            _json_only()
        verify_csrf(request, ctx)
        session.clear()
        return redirect(url_for("landing"), code=303)

    if settings.mcp_enabled:

        @app.post("/mcp")
        def mcp():
            from focus.mcp.server import dispatch, rpc_error

            same_origin(request)
            _json_only()
            ctx = _context(services)
            if fixture and ctx.identity.authenticated:
                verify_csrf(request, ctx)
            try:
                payload = strict_loads(request.get_data())
            except ValueError:
                return _json(rpc_error(-32700), 400)
            if not isinstance(payload, dict):
                return _json(rpc_error(-32600), 400)
            result = dispatch(payload, ctx, registry)
            return Response(status=202) if result is None else _json(result)

    for op in registry:
        path = re.sub(r"\{(\w+)\}", r"<\1>", op.path)
        app.add_url_rule(
            "/api/v1" + path,
            endpoint=op.name,
            view_func=partial(_dispatch, services, op),
            methods=[op.method],
        )
