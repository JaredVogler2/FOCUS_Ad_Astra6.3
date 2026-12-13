"""Flask application factory. Importing this module never opens a listener."""

from datetime import timedelta

from flask import Flask
from werkzeug.middleware.proxy_fix import ProxyFix

from focus.config import SettingsError
from focus.runtime import build_services
from focus.web.operations import REGISTRY
from focus.web.routes import register


def create_app(
    settings=None, repositories=None, clock=None, *, services=None, registry=REGISTRY
) -> Flask:
    if services is not None and any(arg is not None for arg in (settings, repositories, clock)):
        raise ValueError("AMBIGUOUS_SERVICES")
    if services is None:
        services = build_services(settings, repositories=repositories, clock=clock)
    cfg = services.settings
    if cfg.role != "web":
        raise SettingsError("WEB_ROLE_REQUIRED", "FOCUS_ROLE")
    if cfg.mode == "live" and (
        cfg.session_secret_ephemeral
        or cfg.identity_provider in {"none", "fixture"}
        or cfg.inprocess_worker
        or cfg.sign_key_ref
    ):
        raise SettingsError("UNSAFE_WEB_CONFIGURATION", "FOCUS_MODE")

    app = Flask(__name__, static_folder="static", template_folder="templates")
    app.config.update(
        SECRET_KEY=cfg.session_secret.reveal(),
        SESSION_COOKIE_NAME="focus_session",
        SESSION_COOKIE_HTTPONLY=True,
        SESSION_COOKIE_SAMESITE="Lax",
        SESSION_COOKIE_SECURE=cfg.secure_cookies,
        PERMANENT_SESSION_LIFETIME=timedelta(hours=12),
        SESSION_REFRESH_EACH_REQUEST=False,
        MAX_CONTENT_LENGTH=cfg.max_content_length,
    )
    if cfg.proxy_fix:
        # Only an explicitly configured reverse proxy may supply forwarding headers.
        hops = cfg.proxy_fix
        app.wsgi_app = ProxyFix(
            app.wsgi_app, x_for=hops, x_host=hops, x_proto=hops, x_port=hops, x_prefix=hops
        )
    if registry is REGISTRY and cfg.gridiron_enabled:
        from focus.web.api_gridiron import with_league

        registry = with_league(services, registry)
    app.extensions["focus"] = services
    app.extensions["focus_registry"] = registry
    register(app, services, registry)
    return app


def serve(app, *, bind=None, port=None) -> None:
    from waitress import serve as listen

    settings = app.extensions["focus"].settings
    listen(app, host=bind or settings.bind, port=port or settings.port, expose_tracebacks=False)
