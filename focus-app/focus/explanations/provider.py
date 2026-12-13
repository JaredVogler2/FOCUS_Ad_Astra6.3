"""Data-only explanation contracts and optional, non-decision providers."""

from dataclasses import dataclass, field
from http.client import HTTPException, HTTPSConnection
from ssl import CERT_REQUIRED, SSLContext, create_default_context
from urllib.parse import urlsplit

from focus.codec import canonical_bytes, content_sha256
from focus.config import Secret

EXPLAIN_VERSION = "focus-explain-v1"
PROMPT_VERSION = "focus-explain-prompt-v1"
MAX_RESPONSE_BYTES = 262_144
METRIC_UNITS = {
    "rank": "rank",
    "job": "label",
    "dispatch_status": "state",
    "blocked_reason": "code",
    "ready_after": "label",
    "crew_size": "people",
    "duration_minutes": "min",
    "duration_basis": "basis",
    "shift": "shift",
    "start": "utc",
    "end": "utc",
    "commitment": "outcome",
    "line_marginal_day_cost": "USD_cents",
    "travel_minutes": "min",
    "unknown_fact": "code",
}
METRICS = frozenset(METRIC_UNITS)
UNITS = frozenset(METRIC_UNITS.values())


@dataclass(frozen=True, slots=True)
class FactRow:
    candidate_id: str
    metric_key: str
    entity_id: str
    value: str | int | None
    unit: str
    evidence_id: str


@dataclass(frozen=True, slots=True)
class Claim:
    metric_key: str
    entity_id: str
    value: str | int | None
    unit: str
    evidence_id: str


@dataclass(frozen=True, slots=True)
class ExplainItem:
    candidate_id: str
    summary: str
    claims: tuple[Claim, ...]
    uncertainty: str
    reason_codes: tuple[str, ...]


@dataclass(frozen=True, slots=True)
class ExplainRequest:
    facts: tuple[FactRow, ...]
    version: str = EXPLAIN_VERSION
    prompt_version: str = PROMPT_VERSION


@dataclass(frozen=True, slots=True)
class ExplainResponse:
    items: tuple[ExplainItem, ...]
    version: str = EXPLAIN_VERSION


class ProviderUnavailable(Exception):
    """Safe reason only. Never include a URL, response, prompt or credential in an error."""

    def __init__(self, code="PROVIDER_UNAVAILABLE"):
        self.code = (
            code
            if code in ("TIMEOUT", "INJECTION_DETECTED", "SCHEMA_INVALID")
            else "PROVIDER_UNAVAILABLE"
        )
        super().__init__(self.code)


def _check_input(request):
    from focus.explanations.validators import InvalidResponse, request_facts

    try:
        return request_facts(request)
    except InvalidResponse as exc:
        raise ProviderUnavailable(exc.code) from None


class NoneProvider:
    def respond(self, request, prompt):
        raise ProviderUnavailable()


class MockProvider:
    """Repeat a small subset of each candidate's own facts in supplied order."""

    def respond(self, request, prompt):
        from focus.explanations.validators import uncertainty

        grouped = _check_input(request)
        items = []
        for key, facts in grouped.items():
            values = {f.metric_key: f.value for f in facts}
            phrases = [
                f"{label} {values[name]}"
                for name, label in (
                    ("rank", "Rank"),
                    ("job", "job"),
                    ("dispatch_status", "dispatch"),
                    ("crew_size", "crew"),
                    ("duration_minutes", "duration"),
                )
                if values.get(name) is not None
            ]
            codes = dict.fromkeys(
                f.value for f in facts if f.metric_key in ("blocked_reason", "unknown_fact") and f.value
            )
            claims = tuple(
                Claim(f.metric_key, f.entity_id, f.value, f.unit, f.evidence_id) for f in facts[:32]
            )
            items.append(
                ExplainItem(
                    key, ", ".join(phrases) or key, claims, uncertainty(facts), tuple(codes)[:8]
                )
            )
        return canonical_bytes(ExplainResponse(tuple(items)))


@dataclass(frozen=True, slots=True)
class RecordedProvider:
    repos: object = field(repr=False)

    def respond(self, request, prompt):
        _check_input(request)
        raw = self.repos.recorded(content_sha256(request))
        if raw is None:
            raise ProviderUnavailable()
        if not isinstance(raw, bytes) or len(raw) > MAX_RESPONSE_BYTES:
            raise ProviderUnavailable("SCHEMA_INVALID")
        return raw


@dataclass(frozen=True, slots=True)
class BcaiProvider:
    """Verified loopback HTTPS adapter for contract tests while OD-18 is open.

    The factory below never authorizes a remote endpoint. A future adoption
    must bind the approved origin, credential and response contract together.
    """

    endpoint: str = field(repr=False)
    credential: Secret | None = field(repr=False)
    timeout_seconds: int
    max_retries: int
    context: SSLContext | None = field(default=None, repr=False)

    def respond(self, request, prompt):
        _check_input(request)
        if not self.credential or not self.endpoint:
            raise ProviderUnavailable()
        url = urlsplit(self.endpoint)
        if (
            url.scheme != "https"
            or url.hostname not in ("127.0.0.1", "::1")
            or url.username is not None
            or url.query
            or url.fragment
        ):
            raise ProviderUnavailable()
        value = self.credential.reveal()
        if not value or any(not 33 <= ord(c) <= 126 for c in value):
            raise ProviderUnavailable()
        if not 0 < self.timeout_seconds <= 10 or not 0 <= self.max_retries <= 1:
            raise ProviderUnavailable()
        context = self.context or create_default_context()
        if context.verify_mode != CERT_REQUIRED or not context.check_hostname:
            raise ProviderUnavailable()
        body = canonical_bytes(
            {"schema": EXPLAIN_VERSION, "prompt_version": PROMPT_VERSION, "input": prompt}
        )
        headers = {
            "Authorization": "Bearer " + value,
            "Content-Type": "application/json",
            "Accept": "application/json",
        }
        for attempt in range(self.max_retries + 1):
            # Direct HTTPS only. No proxies, cookies, redirects or provider tools.
            connection = HTTPSConnection(
                url.hostname, url.port, context=context, timeout=self.timeout_seconds
            )
            try:
                connection.request("POST", url.path or "/", body, headers)
                with connection.getresponse() as reply:
                    if reply.status != 200:
                        raise ProviderUnavailable()
                    raw = reply.read(MAX_RESPONSE_BYTES + 1)
                    if len(raw) > MAX_RESPONSE_BYTES:
                        raise ProviderUnavailable("SCHEMA_INVALID")
                    return raw
            except TimeoutError:
                if attempt == self.max_retries:
                    raise ProviderUnavailable("TIMEOUT") from None
            except (OSError, HTTPException, ValueError):
                raise ProviderUnavailable() from None
            finally:
                connection.close()
        raise ProviderUnavailable()


def provider_for(settings, repos, *, policy=None):
    selected = settings.llm_provider
    if selected == "none":
        return NoneProvider()
    if settings.mode != "fixture":
        raise ProviderUnavailable()
    # The fixture overrides only exercise the shipped deterministic policy.
    # A policy with an approved external contract needs a separate adapter.
    if policy is not None and policy.str("llm.provider") != "none":
        raise ProviderUnavailable()
    if selected == "mock":
        return MockProvider()
    if selected == "recorded":
        return RecordedProvider(repos)
    if selected == "bcai" and settings.role == "app" and policy is not None:
        if policy.raw("explanations.bcai_approval").value is not None:
            raise ProviderUnavailable()
        # Local contract tests are the only permitted transport before OD-18.
        return BcaiProvider(
            settings.bcai_endpoint or "",
            settings.bcai_credential,
            policy.int("explanations.timeout_seconds"),
            policy.int("explanations.max_retries"),
        )
    raise ProviderUnavailable()
