"""Identity, authorization and HTTP protections shared by the web and MCP transports."""

from __future__ import annotations

import hmac
import re
import secrets
from collections.abc import Mapping
from dataclasses import dataclass
from datetime import timedelta
from hashlib import sha256
from types import MappingProxyType
from typing import TYPE_CHECKING, Any

from flask import Request, Response, has_request_context, session
from flask import request as current_request

from focus.codec import CodecError, strict_loads
from focus.config import SUPPORT_GRANTS, Settings
from focus.timebase import EPOCH, as_utc
from focus.web.envelope import ApiError

if TYPE_CHECKING:
    from focus.runtime import Services

BROAD_GRANTS = frozenset(
    {
        "manager",
        *SUPPORT_GRANTS,
        "excusal_decider",
        "scenario_planner",
        "source_worker",
        "signer",
        "installer",
    }
)
_CSRF_PERIOD = timedelta(hours=12)


@dataclass(frozen=True, slots=True)
class Scope:
    all_teams: bool
    teams: frozenset[str]
    person: str | None
    label: str


_ALL = Scope(True, frozenset(), None, "ALL_TEAMS")
_AGGREGATES = Scope(False, frozenset(), None, "AGGREGATES_ONLY")


@dataclass(frozen=True, slots=True, repr=False)
class Identity:
    subject: str | None
    groups: tuple[str, ...]
    grants: frozenset[str]
    scope: Scope
    demo: bool
    provider: str
    persona: str | None = None

    @property
    def authenticated(self) -> bool:
        return self.subject is not None


@dataclass(frozen=True, slots=True, repr=False)
class RequestContext:
    identity: Identity
    settings: Settings
    services: Services
    request_id: str

    @property
    def subject(self) -> str | None:
        return self.identity.subject

    @property
    def scope_key(self) -> str:
        return self.settings.scope_key


def public_identity(identity: Identity) -> dict[str, Any]:
    return {
        "authenticated": identity.authenticated,
        "subject": identity.subject,
        "display_name": identity.subject.partition(":")[2] if identity.subject else None,
        "provider": identity.provider,
        "demo": identity.demo,
        "persona": identity.persona,
        "grants": sorted(identity.grants),
    }


def public_scope(identity: Identity) -> dict[str, Any]:
    scope = identity.scope
    return {
        "all_teams": scope.all_teams,
        "teams": sorted(scope.teams),
        "person": scope.person,
        "label": scope.label,
    }


def _demo(name: str, *grants: str, team: str | None = None, person: str | None = None) -> Identity:
    scope = Scope(False, frozenset({team}), person, team) if team else _ALL
    return Identity(f"demo:{name}", (), frozenset(("reader", *grants)), scope, True, "fixture", name)


# Synthetic grants from the server-owned fixture table (UI and API §3.4).
DEMO_PERSONAS = MappingProxyType(
    {
        item.persona: item
        for item in (
            _demo("manager", "manager", "scenario_planner"),
            _demo("lead-prod-a", "team_lead", team="PROD-A"),
            _demo("lead-prod-b", "team_lead", team="PROD-B"),
            _demo("mechanic-a05", "mechanic", team="PROD-A", person="DEMO-A1-05"),
            _demo("ie", "IE"),
            _demo("me", "ME"),
            _demo("fulfillment", "fulfillment"),
            _demo("supply", "supply_chain"),
            _demo("quality", "QA"),
            _demo("excusal", "excusal_decider", "manager"),
            _demo("operator", "manager", "source_worker", "signer", "scenario_planner"),
            _demo("gr-player", "mechanic", team="DEMO-RIV", person="DEMO-R1-01"),
            _demo("gr-lead", "team_lead", team="DEMO-RIV"),
        )
    }
)


def fixture_identity(persona: str, settings: Settings) -> Identity:
    """Only trusted fixture entry points may choose a synthetic identity."""
    if settings.mode != "fixture" or settings.identity_provider != "fixture":
        raise ApiError("NOT_FOUND", "Resource not found.", 404)
    if not isinstance(persona, str) or persona not in DEMO_PERSONAS:
        raise ApiError("INVALID_PARAMETER", "Unknown demo persona.", 400)
    return DEMO_PERSONAS[persona]


def demo_login(persona: str, settings: Settings) -> Identity:
    identity = fixture_identity(persona, settings)
    session.clear()
    session.permanent = True
    session["persona"] = persona
    session["csrf_nonce"] = secrets.token_hex(32)
    return identity


def _anonymous(provider: str) -> Identity:
    return Identity(None, (), frozenset(), _AGGREGATES, provider == "fixture", provider)


def _valid_name(value: object) -> bool:
    return isinstance(value, str) and bool(value.strip()) and value.isprintable()


def _header_identity(settings: Settings, user: str, groups: tuple[str, ...]) -> Identity:
    provider = settings.identity_provider
    prefix = "posit" if provider == "posit_connect" else "sso"
    subject = f"{prefix}:{user}"
    rules = settings.grants_json
    grants = set(rules["default"])
    for key in (subject, user):
        grants.update(rules["subjects"].get(key, ()))
    for group in groups:
        grants.update(rules["groups"].get(group, ()))

    # An explicit empty subject scope is restrictive, so never fall through to
    # a more permissive bare-account scope just because this mapping is empty.
    entry = rules["scopes"].get(subject, rules["scopes"].get(user))
    if grants & BROAD_GRANTS:
        scope = _ALL
    elif entry is None:
        scope = _AGGREGATES
    else:
        person = entry.get("person") if grants & {"mechanic", "team_lead"} else None
        teams = entry.get("teams", ())
        if teams == "*":
            scope = Scope(True, frozenset(), person, "ALL_TEAMS")
        else:
            allowed = frozenset(teams)
            scope = Scope(False, allowed, person, ", ".join(sorted(allowed)) or "NO_TEAM_SCOPE")
    return Identity(subject, groups, frozenset(grants), scope, False, provider)


def reviewer_authorized(identity: Identity, settings: Settings, grading) -> bool:
    """OD-17 requires a named mapping and an explicit reviewer grant in live mode."""
    if not identity.authenticated or "excusal_decider" not in identity.grants:
        return False
    if identity.demo:
        return (
            settings.mode == grading.mode == "fixture"
            and settings.identity_provider == "fixture"
            and DEMO_PERSONAS.get(identity.persona) == identity
        )
    provider = settings.identity_provider
    if provider not in ("posit_connect", "trusted_header") or identity.provider != provider:
        return False
    if settings.mode != grading.mode or (
        settings.mode != "fixture" and not grading.raw("disruption.reviewer_identity_mapping").value
    ):
        return False
    # An organization-wide default role is never reviewer authorization.
    rules = settings.grants_json
    user = identity.subject.partition(":")[2]
    explicit = [
        *(rules["groups"].get(group, ()) for group in identity.groups),
        *(rules["subjects"].get(key, ()) for key in (identity.subject, user)),
    ]
    return any("excusal_decider" in grants for grants in explicit)


def resolve_identity(request: Request, settings: Settings) -> Identity:
    """Resolve trusted credentials independently of request path, arguments and body."""
    provider = settings.identity_provider
    if provider == "fixture":
        persona = session.get("persona")
        return fixture_identity(persona, settings) if persona is not None else _anonymous(provider)
    if provider == "none":
        return _anonymous(provider)

    bad_identity = ApiError("BAD_IDENTITY_HEADER", "Invalid identity credentials.", 400)
    if provider == "posit_connect":
        if settings.platform != "posit_connect":
            raise bad_identity
        header = request.headers.get("RStudio-Connect-Credentials")
        if header is None:
            return _anonymous(provider)
        try:
            data = strict_loads(header)
        except CodecError:
            raise bad_identity from None
        if not isinstance(data, dict) or data.keys() - {"user", "groups"}:
            raise bad_identity
        user = data.get("user")
        groups = data.get("groups", [])
        if not isinstance(groups, list):
            raise bad_identity
    elif provider == "trusted_header":
        if settings.trusted_proxy_secret is not None:
            supplied = request.headers.get("X-Focus-Proxy-Auth", "")
            expected = settings.trusted_proxy_secret.reveal()
            if not hmac.compare_digest(supplied.encode(), expected.encode()):
                raise ApiError("UNTRUSTED_PROXY", "Trusted proxy authentication required.", 401)
        user = request.headers.get(settings.trusted_user_header)
        if user is None:
            return _anonymous(provider)
        header = (
            request.headers.get(settings.trusted_groups_header)
            if settings.trusted_groups_header
            else None
        )
        groups = [group.strip() for group in header.split(",")] if header else []
    else:
        raise bad_identity

    if not _valid_name(user) or not all(_valid_name(group) for group in groups):
        raise bad_identity
    return _header_identity(settings, user, tuple(groups))


def require_grants(identity: Identity, grants: frozenset[str] | None) -> None:
    """None is public. An empty set requires authentication alone. Other sets list alternatives."""
    if grants is None:
        return
    if not identity.authenticated:
        raise ApiError("UNAUTHENTICATED", "Sign in to continue.", 401)
    if grants and identity.grants.isdisjoint(grants):
        raise ApiError("FORBIDDEN", "This operation requires another grant.", 403)


def check_scope(identity: Identity, params: Mapping[str, Any]) -> None:
    """Check explicit coordinates before any read, including a proposed amendment's team."""
    scope = identity.scope
    team = params.get("team")
    person = params.get("person")
    if team is not None and not scope.all_teams and team not in scope.teams:
        raise ApiError("OUT_OF_SCOPE", "Team outside your scope.", 403)
    if (
        person is not None
        and person != scope.person
        and (not scope.all_teams or "mechanic" in identity.grants)
    ):
        raise ApiError("OUT_OF_SCOPE", "Person outside your scope.", 403)
    # A team rollup identifies its team by node. Check it before preparing SQL reads.
    if params.get("level") == "team" and "node" in params:
        check_scope(identity, {"team": params["node"]})
    if isinstance(params.get("change"), Mapping):
        check_scope(identity, params["change"])


def same_origin(request: Request) -> None:
    if request.headers.get("Sec-Fetch-Site", "").strip().lower() == "cross-site":
        raise ApiError("CROSS_SITE_REQUEST", "Cross-site requests are not allowed.", 403)
    origin = request.headers.get("Origin")
    if origin is not None and origin.lower() != f"{request.scheme}://{request.host}".lower():
        raise ApiError("ORIGIN_MISMATCH", "Request origin does not match this site.", 403)


def _csrf_at(ctx: RequestContext, bucket: int) -> str | None:
    if not ctx.identity.authenticated:
        return None
    if ctx.identity.demo and not has_request_context():
        return None
    nonce = session.get("csrf_nonce") if ctx.identity.demo else "header-identity"
    if not nonce:
        return None
    key = sha256(b"FOCUS_CSRF_V1\0" + ctx.settings.session_secret.reveal().encode()).digest()
    message = f"{ctx.subject}\0{nonce}\0{bucket}".encode()
    return hmac.new(key, message, sha256).hexdigest()


def _bucket(ctx: RequestContext) -> int:
    return (as_utc(ctx.services.clock.now()) - EPOCH) // _CSRF_PERIOD


def csrf_token(ctx: RequestContext) -> str | None:
    return _csrf_at(ctx, _bucket(ctx))


def verify_csrf(request: Request, ctx: RequestContext) -> None:
    value = request.headers.get("X-CSRF-Token", "")
    if not value and request.endpoint == "logout" and request.method == "POST":
        value = request.form.get("csrf_token", "")
    if re.fullmatch("[0-9a-f]{64}", value):
        current = _bucket(ctx)
        for bucket in (current, current - 1):
            expected = _csrf_at(ctx, bucket)
            if expected and hmac.compare_digest(value, expected):
                return
    raise ApiError("CSRF_INVALID", "Missing or expired request token.", 403)


def apply_headers(response: Response, settings: Settings, request_id: str) -> Response:
    connect = settings.platform == "posit_connect"
    ancestors = "'self'" if connect else "'none'"
    headers = response.headers
    headers["X-Request-ID"] = request_id
    headers["X-Content-Type-Options"] = "nosniff"
    headers["Referrer-Policy"] = "same-origin"
    headers["Cross-Origin-Opener-Policy"] = "same-origin"
    headers["Content-Security-Policy"] = (
        "default-src 'self'; img-src 'self' data:; style-src 'self'; script-src 'self'; "
        f"connect-src 'self'; frame-ancestors {ancestors}; base-uri 'self'; form-action 'self'"
    )
    if connect:
        headers.pop("X-Frame-Options", None)
    else:
        headers["X-Frame-Options"] = "DENY"
    if not has_request_context() or current_request.endpoint != "static":
        headers["Cache-Control"] = "no-store"
    return response
