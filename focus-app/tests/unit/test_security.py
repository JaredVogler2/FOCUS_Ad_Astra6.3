"""Provider trust, scope and request protections at the Flask boundary (A68, A163)."""

import hmac
import json
import logging
from datetime import timedelta
from hashlib import sha256
from types import SimpleNamespace

import pytest
from flask import Flask, Response, request, session

from focus.config import SettingsError, load_settings, public_view
from focus.timebase import EPOCH
from focus.web.app import create_app
from focus.web.envelope import ApiError, error_body
from focus.web.security import (
    DEMO_PERSONAS,
    RequestContext,
    apply_headers,
    check_scope,
    csrf_token,
    demo_login,
    fixture_identity,
    public_identity,
    public_scope,
    require_grants,
    resolve_identity,
    same_origin,
    verify_csrf,
)


@pytest.fixture
def app():
    application = Flask(__name__)
    application.secret_key = load_settings({}).session_secret.reveal()
    application.add_url_rule("/logout", endpoint="logout", methods=["POST"])
    return application


def context(identity, settings, when=EPOCH):
    services = SimpleNamespace(clock=SimpleNamespace(now=lambda: when))
    return RequestContext(identity, settings, services, "test-request-id")


def test_connect_identity_requires_connect_platform(app):
    with pytest.raises(SettingsError, match="IDENTITY_PROVIDER_PLATFORM_MISMATCH"):
        load_settings({"FOCUS_IDENTITY_PROVIDER": "posit_connect"})
    settings = load_settings({"RSTUDIO_PRODUCT": "CONNECT"})
    header = {"RStudio-Connect-Credentials": '{"user":"alice","groups":["Planning"]}'}
    with app.test_request_context(headers=header):
        identity = resolve_identity(request, settings)
        assert identity.subject == "posit:alice"
        assert identity.groups == ("Planning",)
        assert identity.grants == frozenset()
        assert "groups" not in public_identity(identity)
        assert identity.scope.label == "AGGREGATES_ONLY"


def test_secret_never_rendered(caplog):
    settings = load_settings(
        {
            "RSTUDIO_PRODUCT": "CONNECT",
            "FOCUS_SESSION_SECRET": "private-test-session-" * 2,
            "FOCUS_SQL_PASSWORD": "private-test-password",
        }
    )
    client = create_app(settings).test_client()
    with caplog.at_level(logging.INFO, logger="focus.requests"):
        response = client.get(
            "/api/v1/context",
            headers={"RStudio-Connect-Credentials": '{"user":"private-name","groups":true}'},
        )
    assert response.status_code == 400
    assert response.get_json()["error"]["code"] == "BAD_IDENTITY_HEADER"
    assert response.headers["X-Request-ID"] in caplog.text
    for text in (
        repr(settings),
        str(settings),
        json.dumps(public_view(settings)),
        caplog.text,
        response.get_data(as_text=True),
    ):
        assert "private-" not in text


@pytest.mark.parametrize(
    "payload",
    [
        "{",
        "[]",
        "{}",
        '{"user":true}',
        '{"user":""}',
        '{"user":"alice","user":"other"}',
        '{"user":"alice","groups":"staff"}',
        '{"user":"alice","groups":[null]}',
        '{"user":"alice","grants":["manager"]}',
    ],
)
def test_bad_connect_header_fails_closed(app, payload):
    settings = load_settings({"CONNECT_CONTENT_GUID": "demo"})
    with app.test_request_context(headers={"RStudio-Connect-Credentials": payload}):
        with pytest.raises(ApiError, match="BAD_IDENTITY_HEADER") as failure:
            resolve_identity(request, settings)
        assert failure.value.http_status == 400
        assert "alice" not in json.dumps(error_body(failure.value, "request-123"))


def test_trusted_proxy_secret(app):
    settings = load_settings(
        {
            "FOCUS_IDENTITY_PROVIDER": "trusted_header",
            "FOCUS_TRUSTED_PROXY_SECRET_REF": "env:PROXY_KEY",
            "PROXY_KEY": "private-fixture-proxy-value",
            "FOCUS_TRUSTED_USER_HEADER": "X-User",
            "FOCUS_TRUSTED_GROUPS_HEADER": "X-Teams",
            "FOCUS_GRANTS_JSON": json.dumps(
                {
                    "default": ["reader"],
                    "subjects": {"sso:alice": ["team_lead"], "alice": ["mechanic"]},
                    "groups": {"Planning": ["scenario_planner"]},
                    "scopes": {"alice": {"teams": ["A"]}},
                }
            ),
        }
    )
    headers = {"X-User": "alice", "X-Teams": "Operations, Planning"}
    for extra in ({}, {"X-Focus-Proxy-Auth": "private-wrong"}, {"X-Focus-Proxy-Auth": "***"}):
        with app.test_request_context(headers=headers | extra):
            with pytest.raises(ApiError, match="UNTRUSTED_PROXY") as failure:
                resolve_identity(request, settings)
            assert failure.value.http_status == 401
            assert "private" not in json.dumps(error_body(failure.value, "request-123"))
    headers["X-Focus-Proxy-Auth"] = "private-fixture-proxy-value"
    with app.test_request_context(headers=headers):
        identity = resolve_identity(request, settings)
        assert identity.subject == "sso:alice"
        assert identity.groups == ("Operations", "Planning")
        assert identity.grants == {"reader", "mechanic", "team_lead", "scenario_planner"}
        assert identity.scope.all_teams
        assert "Planning" not in json.dumps(public_identity(identity))


def test_fixture_identity_refused_in_live(app):
    with pytest.raises(SettingsError, match="FIXTURE_IDENTITY_IN_LIVE"):
        load_settings({"FOCUS_MODE": "live", "FOCUS_IDENTITY_PROVIDER": "fixture"})
    with app.test_request_context():
        with pytest.raises(ApiError, match="NOT_FOUND"):
            demo_login("manager", load_settings({"FOCUS_MODE": "live"}))
        with pytest.raises(ApiError, match="INVALID_PARAMETER"):
            demo_login("made-up", load_settings({}))
        assert not session


def test_grants_are_server_owned(app):
    settings = load_settings(
        {
            "FOCUS_IDENTITY_PROVIDER": "trusted_header",
            "FOCUS_GRANTS_JSON": json.dumps(
                {
                    "default": ["reader"],
                    "subjects": {"alice": ["team_lead"]},
                    "scopes": {"alice": {"teams": "*"}, "sso:alice": {"teams": ["A"]}},
                }
            ),
        }
    )
    with app.test_request_context(
        "/?grants=manager&persona=manager",
        method="POST",
        json={"role": "manager", "scope": {"teams": "*"}},
        headers={"X-Forwarded-User": "alice", "X-Groups": "managers"},
    ):
        identity = resolve_identity(request, settings)
        assert identity.grants == {"reader", "team_lead"}
        assert public_scope(identity) == {
            "all_teams": False,
            "teams": ["A"],
            "person": None,
            "label": "A",
        }
        require_grants(identity, frozenset())
        require_grants(identity, frozenset({"manager", "team_lead"}))
        with pytest.raises(ApiError, match="FORBIDDEN") as failure:
            require_grants(identity, frozenset({"manager"}))
        assert failure.value.http_status == 403


@pytest.mark.parametrize("provider", ["none", "fixture", "trusted_header", "posit_connect"])
def test_missing_identity_never_inherits_default_grants(app, provider):
    settings = load_settings(
        {
            "FOCUS_IDENTITY_PROVIDER": provider,
            "FOCUS_GRANTS_JSON": '{"default":["manager"]}',
            **({"CONNECT_CONTENT_GUID": "demo"} if provider == "posit_connect" else {}),
        }
    )
    with app.test_request_context("/?persona=manager"):
        identity = resolve_identity(request, settings)
        assert not identity.authenticated and not identity.grants
        assert csrf_token(context(identity, settings)) is None
        require_grants(identity, None)
        with pytest.raises(ApiError, match="UNAUTHENTICATED") as failure:
            require_grants(identity, frozenset())
        assert failure.value.http_status == 401


def test_explicit_empty_subject_scope_never_inherits_bare_wildcard(app):
    settings = load_settings(
        {
            "FOCUS_IDENTITY_PROVIDER": "trusted_header",
            "FOCUS_GRANTS_JSON": '{"scopes":{"alex":{"teams":"*"},"sso:alex":{}}}',
        }
    )
    with app.test_request_context(headers={"X-Forwarded-User": "alex"}):
        identity = resolve_identity(request, settings)
        assert identity.scope.label == "NO_TEAM_SCOPE"
        with pytest.raises(ApiError, match="OUT_OF_SCOPE"):
            check_scope(identity, {"team": "PROD-A"})


def test_explicit_person_team_and_amendment_scope():
    lead = DEMO_PERSONAS["lead-prod-a"]
    mechanic = DEMO_PERSONAS["mechanic-a05"]
    check_scope(lead, {"team": "PROD-A"})
    check_scope(mechanic, {"person": "DEMO-A1-05"})
    check_scope(DEMO_PERSONAS["manager"], {"team": "PROD-A", "person": "DEMO-A1-05"})
    for identity, params in (
        (lead, {"team": "PROD-B"}),
        (lead, {"change": {"team": "PROD-B"}}),
        (mechanic, {"person": "DEMO-A1-06"}),
    ):
        with pytest.raises(ApiError, match="OUT_OF_SCOPE") as failure:
            check_scope(identity, params)
        assert failure.value.http_status == 403


def test_fixture_session_nonce_rotates_and_no_grants_are_stored(app):
    settings = load_settings({})
    with app.test_request_context():
        for name, persona in DEMO_PERSONAS.items():
            assert "reader" in persona.grants
            assert fixture_identity(name, settings) == persona
        demo_login("mechanic-a05", settings)
        identity = resolve_identity(request, settings)
        assert identity.demo and identity.persona == "mechanic-a05"
        assert identity.scope.person == "DEMO-A1-05" and identity.scope.teams == {"PROD-A"}
        assert set(session) == {"_permanent", "csrf_nonce", "persona"}
        ctx = context(identity, settings)
        assert ctx.scope_key == settings.scope_key and ctx.subject == "demo:mechanic-a05"
        previous_token = csrf_token(ctx)
        assert previous_token
        demo_login("mechanic-a05", settings)
        assert csrf_token(ctx) != previous_token


def test_each_fixture_persona_round_trips_through_the_signed_session():
    client = create_app(load_settings({})).test_client()
    for name, expected in DEMO_PERSONAS.items():
        login = client.post("/auth/demo-login", data={"persona": name})
        assert login.status_code == 303
        cookie = login.headers["Set-Cookie"]
        assert cookie.startswith("focus_session=") and "HttpOnly" in cookie and "SameSite=Lax" in cookie
        data = client.get("/api/v1/context").get_json()["data"]
        assert data["identity"] == public_identity(expected)
        assert data["scope"] == public_scope(expected)
        inbox = [v for v in data["views"] if v["id"] == "inbox"]
        if name in {"me", "ie", "quality", "fulfillment", "supply"}:
            assert len(inbox) == 1 and inbox[0]["label"] == "Support inbox"
        else:
            assert not inbox
        logout = client.post("/auth/logout", data={"csrf_token": data["csrf_token"]})
        assert logout.status_code == 303
        anonymous = client.get("/api/v1/context").get_json()["data"]
        assert not anonymous["identity"]["authenticated"] and anonymous["csrf_token"] is None


def test_header_csrf_vector_current_previous_and_expired(app):
    settings = load_settings(
        {"FOCUS_IDENTITY_PROVIDER": "trusted_header", "FOCUS_SESSION_SECRET": "k" * 32}
    )
    headers = {"X-Forwarded-User": "alice"}
    with app.test_request_context(headers=headers):
        identity = resolve_identity(request, settings)
        key = sha256(b"FOCUS_CSRF_V1\x00" + b"k" * 32).digest()
        token = hmac.new(key, b"sso:alice\x00header-identity\x000", sha256).hexdigest()
        assert csrf_token(context(identity, settings)) == token
        assert not session
    headers["X-CSRF-Token"] = token
    with app.test_request_context(method="POST", headers=headers):
        verify_csrf(request, context(identity, settings))
        verify_csrf(
            request, context(identity, settings, EPOCH + timedelta(hours=24) - timedelta.resolution)
        )
        with pytest.raises(ApiError, match="CSRF_INVALID"):
            verify_csrf(request, context(identity, settings, EPOCH + timedelta(hours=24)))
    with (
        app.test_request_context(method="POST", headers=headers | {"X-Forwarded-User": "other"}),
        pytest.raises(ApiError, match="CSRF_INVALID"),
    ):
        verify_csrf(request, context(resolve_identity(request, settings), settings))


def test_only_logout_accepts_a_form_csrf_token(app):
    settings = load_settings({"FOCUS_IDENTITY_PROVIDER": "trusted_header"})
    headers = {"X-Forwarded-User": "alice"}
    with app.test_request_context(headers=headers):
        ctx = context(resolve_identity(request, settings), settings)
        token = csrf_token(ctx)
    with app.test_request_context(
        "/logout", method="POST", headers=headers, data={"csrf_token": token}
    ):
        verify_csrf(request, ctx)
    with (
        app.test_request_context(
            "/api/v1/test", method="POST", headers=headers, data={"csrf_token": token}
        ),
        pytest.raises(ApiError, match="CSRF_INVALID"),
    ):
        verify_csrf(request, ctx)


@pytest.mark.parametrize(
    ("headers", "code"),
    [
        ({"Sec-Fetch-Site": "cross-site"}, "CROSS_SITE_REQUEST"),
        ({"Origin": "https://elsewhere.invalid"}, "ORIGIN_MISMATCH"),
        ({"Origin": "null"}, "ORIGIN_MISMATCH"),
        ({"Origin": "http://example.test"}, "ORIGIN_MISMATCH"),
    ],
)
def test_same_origin(app, headers, code):
    with app.test_request_context(method="POST", base_url="https://example.test", headers=headers):
        with pytest.raises(ApiError, match=code) as failure:
            same_origin(request)
        assert failure.value.http_status == 403
    with app.test_request_context(
        method="POST", base_url="https://example.test", headers={"Origin": "https://example.test"}
    ):
        same_origin(request)


@pytest.mark.parametrize("connect", [True, False])
def test_security_headers(app, connect):
    settings = load_settings({"RSTUDIO_PRODUCT": "CONNECT"} if connect else {})
    with app.test_request_context("/unknown"):
        response = apply_headers(Response(status=404), settings, "test-request-id")
        headers = response.headers
        assert headers["X-Request-ID"] == "test-request-id"
        assert headers["X-Content-Type-Options"] == "nosniff"
        assert headers["Referrer-Policy"] == headers["Cross-Origin-Opener-Policy"] == "same-origin"
        assert headers["Cache-Control"] == "no-store"
        csp = headers["Content-Security-Policy"]
        assert "script-src 'self'" in csp and "style-src 'self'" in csp
        assert "unsafe-inline" not in csp
        if connect:
            assert "frame-ancestors 'self'" in csp and "X-Frame-Options" not in headers
        else:
            assert "frame-ancestors 'none'" in csp and headers["X-Frame-Options"] == "DENY"
    with app.test_request_context("/static/app.css"):
        assert "Cache-Control" not in apply_headers(Response(), settings, "test-request-id").headers


@pytest.mark.parametrize("persona,grant", [("me", "ME"), ("fulfillment", "fulfillment")])
def test_support_persona_matches_server_grant_without_manager_or_ie_permissions(app, persona, grant):
    user = DEMO_PERSONAS[persona]
    assert user.grants == {"reader", grant} and user.scope.all_teams
    settings = load_settings(
        {
            "FOCUS_IDENTITY_PROVIDER": "trusted_header",
            "FOCUS_GRANTS_JSON": json.dumps({"subjects": {"sso:alex": [grant]}}),
        }
    )
    with app.test_request_context(headers={"X-Forwarded-User": "alex"}):
        identity = resolve_identity(request, settings)
        assert identity.grants == {grant} and identity.scope == user.scope
        with pytest.raises(ApiError, match="FORBIDDEN"):
            require_grants(identity, frozenset({"IE", "manager", "excusal_decider"}))
