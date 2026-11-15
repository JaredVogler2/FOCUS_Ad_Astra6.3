# Prompt 03 — Runtime host, configuration, identity and security baseline

> Stage 03 of 31 · Needs: 02 · Produces: `app.py`, `focus/config.py`, `focus/clock.py`, `focus/runtime.py`,
> `focus/preflight.py`, `focus/web/{app,security,operations,openapi,routes,envelope}.py`, `focus/mcp/{catalog,server,stdio}.py`,
> base templates and static core, CLI `serve` / `preflight` / `mcp-stdio` · Requirement IDs: C56 (groundwork), C59,
> C68 · Acceptance cases: A01, A02, A68 (groundwork), A163, A164

## 1. Why this stage matters

FOCUS runs in three kinds of processes: the **web application** (display only, on Posit Connect first and VMware Tanzu
second), the **pipeline role processes** (source, app, stager, signer, evaluator — they acquire, schedule, stage, sign,
accept and score), and **operators' CLI**. They share one package and one configuration authority. This stage builds
the host they all start from and the security baseline every later stage relies on:

- an import-safe, injectable Flask application factory (importing FOCUS must never open a database, acquire data,
  write a file, start a thread, run a solver or touch a port — A01, A02, C59);
- one immutable, allowlisted settings object — the only place any `FOCUS_*` environment variable is read (A164);
- trusted identity (fixture demo, Posit Connect header, SSO trusted header), server-owned grants and scopes resolved
  **before** any data is fetched (A68, A163);
- CSRF, same-origin, idempotency and expected-version groundwork for commands, a strict security header set, and the
  single **operation registry** from which routes, OpenAPI 3.1 and the MCP catalog are generated;
- process separation: the web principal can never stage, sign or accept (C68), and secrets never reach the browser,
  logs or artifacts.

If this stage is weak, every later view leaks scope, every command can be forged, and production configuration drifts
into hidden environment reads — all three happened in the first build (§10).

## 2. Read first

1. `docs/reference/11_UI_AND_API.md` — §1 (principles), §2 (hosts, routes, readiness), §3 (identity, grants, scope,
   CSRF, headers), §4 (operation registry), §5 (envelope, errors, pagination, caching), §8 (MCP), §16 (lessons).
2. `docs/reference/02_ARCHITECTURE.md` — process boundaries (web vs pipeline roles vs CLI).
3. `docs/reference/03_POLICY_REGISTRY.md` — policy keys and authority labels (policy is not environment settings).
4. `docs/sql/00_SCHEMA_GUIDE.md` §5 — SQL roles; the web login is a member of `focus_app_reader` and
   `focus_app_command` only.
5. `docs/reference/13_ACCEPTANCE_CATALOG.md` — A01, A02, A68, and the proposed A163/A164 (listed in §9 below).
6. `docs/sql/03_focus_control.md` — `focus.WorkerRun` (commands enqueue runs here).

## 3. Inputs you can rely on

- From stage 01: the repository scaffold, `pyproject.toml` (Python 3.12, extras `verify`, `solver`, `live`), the policy
  files under `config/policies/` with authority labels, `docs/execution/STATUS.json`, `PROGRESS.md`, CI skeleton.
- From stage 02: `focus/domain.py` (frozen contracts, deterministic ids `PREFIX-<sha256>`, aware UTC), `focus/codec.py`
  (canonical JSON, strict decoder that rejects duplicate keys and non-finite numbers, content hashing),
  `focus/policy.py` (immutable policy bundle with hash).
- Stage 04 will provide the SQL repositories; until then the runtime uses the fixture repository (stage 01/02
  scaffold) or an `UnavailableRepositories` object. This stage must work with both.

## 4. Deliverables

### 4.1 Files

| Path | Contents |
| --- | --- |
| `app.py` (repository root of the application) | `from focus.web.app import create_app`; `app = create_app()` (WSGI object); `if __name__ == "__main__": serve()` using Waitress on `settings.bind:settings.port`. Never kills a port occupant. |
| `focus/config.py` | `Settings` (frozen dataclass), `Secret`, `ALLOWED_SETTINGS`, `OBSOLETE_SETTINGS`, `PLATFORM_KEYS`, `load_settings(environ: Mapping[str, str] = os.environ) -> Settings`, `detect_platform(environ) -> Literal["local","posit_connect","tanzu"]`, `public_view(settings) -> dict`, VCAP adapters. **The only module that reads `os.environ`.** |
| `focus/clock.py` | `Clock` protocol (`now() -> datetime` aware UTC), `SystemClock`, `FixedClock(at)`; fixture default `FixedClock(2026-10-26T10:00:00Z)`. |
| `focus/runtime.py` | `Services(settings, clock, policy, repositories)` frozen; `build_services(settings=None, *, repositories=None, clock=None) -> Services`. Builds lazily: no connection is opened until a repository method is called. |
| `focus/preflight.py` | `preflight(role: Literal["web","worker","signer","installer"], *, probe_sql: bool = False) -> PreflightResult` (checks in §6.6). |
| `focus/web/app.py` | `create_app(settings: Settings | None = None, repositories: Repositories | None = None, clock: Clock | None = None, *, services: Services | None = None) -> Flask`. |
| `focus/web/security.py` | Identity providers, `Identity`, `Scope`, `RequestContext`, grants, scope resolution, demo personas, CSRF token/verify, same-origin check, security headers, `require_grants`, `check_scope`. |
| `focus/web/operations.py` | `Operation` dataclass (exact fields in `11_UI_AND_API.md` §4), `Registry` with `register()`, `REGISTRY` containing this stage's operations: `get_context`, `get_run`, `cancel_run`. |
| `focus/web/envelope.py` | `envelope(...)`, `ApiError(code, message, http_status)`, `error_body(err, request_id)`, status constants. |
| `focus/web/openapi.py` | `build_openapi(registry, script_root) -> dict` (OpenAPI 3.1). |
| `focus/web/routes.py` | `register(app, services)`: non-API routes and the generic registry dispatcher with the request pipeline of §6.3. |
| `focus/mcp/catalog.py`, `server.py`, `stdio.py` | MCP catalog generated from the registry (read operations → tools), JSON-RPC 2.0 dispatcher, stdio transport. Disabled over HTTP unless `FOCUS_MCP_ENABLED=true`. |
| `focus/web/templates/base.html`, `landing.html`, `error.html`, `api_docs.html` | Base layout (§6.7), landing page (`11_UI_AND_API.md` §11.1), error page, generated API reference. |
| `focus/web/static/css/focus.css` | Design tokens (`11_UI_AND_API.md` §9.1) and base styles. |
| `focus/web/static/js/core.js`, `landing.js` | Fetch wrapper (CSRF header, envelope parsing, typed errors), landing readiness grid. |
| `focus/cli.py` (extend) | `serve --bind --port`, `preflight --role R [--probe-sql]`, `mcp-stdio [--persona P]`. |
| `tests/unit/test_settings.py`, `test_import_safety.py`, `test_security.py`, `test_registry.py`, `test_envelope.py`, `tests/integration/test_host.py` | Tests of §9. |

### 4.2 Settings (`ALLOWED_SETTINGS`)

Every name below is a field of `Settings`. Any other `FOCUS_*` variable present in the environment is ignored and
reported by name in `settings.ignored_keys` (preflight WARN `settings.ignored`); names in `OBSOLETE_SETTINGS`
(`FOCUS_DISPLAY_CACHE_MB`, `FOCUS_TWIN_FULL_LOAD`) are reported as `OBSOLETE_SETTING` with the replacement noted.
Platform keys (`PORT`, `VCAP_APPLICATION`, `VCAP_SERVICES`, `RSTUDIO_PRODUCT`, `CONNECT_CONTENT_GUID`, `CONNECT_SERVER`)
are read only by the platform adapters inside `config.py`.

| Setting | Default | Rule |
| --- | --- | --- |
| `FOCUS_MODE` | `fixture` | `fixture` or `live` (`BAD_CHOICE`). |
| `FOCUS_APP_ROOT` | package parent | Existing directory (`APP_ROOT_MISSING`). |
| `FOCUS_BIND` / `FOCUS_PORT` | `127.0.0.1` (`0.0.0.0` on Tanzu) / `5055` (Tanzu `PORT`) | Port 1–65,535. |
| `FOCUS_LOG_LEVEL` | `INFO` | `DEBUG`, `INFO`, `WARNING`, `ERROR`. |
| `FOCUS_POLICY_ID` | `rebuild-v1` | File `config/policies/<id>.json` must exist. |
| `FOCUS_SCENARIO_ID` | `manufacturing_demo` | Fixture runtime directory name (`[A-Za-z0-9_-]+`). |
| `FOCUS_RUNTIME_DIR` | `<app_root>/fixtures/runtime` | Fixture store base. |
| `FOCUS_SCOPE_KEY` / `FOCUS_SITE` / `FOCUS_PROGRAM` | `DEMO-787` / `DEMO` / `787` | Scope key of heads; site prefix of shift ids `SITE:YYYY-MM-DD:S1`. |
| `FOCUS_SQL_HOST`, `FOCUS_SQL_PORT`, `FOCUS_SQL_DATABASE` | none, `1433`, `SHARED` | Consumed by stage 04; Tanzu service `FOCUS_SQL_SERVICE_NAME` (`focus-sql`) fills unset values. |
| `FOCUS_SQL_DRIVER` | `pyodbc` | `pyodbc` (ODBC Driver 18, recommended) or `pymssql`; imported lazily. |
| `FOCUS_SQL_ODBC_DRIVER` | `ODBC Driver 18 for SQL Server` | Driver name for pyodbc. |
| `FOCUS_SQL_AUTH` | `sql` | `sql` (user/password) or `integrated` (Kerberos/Windows). |
| `FOCUS_SQL_USER` / `FOCUS_SQL_PASSWORD` | none | Password is a `Secret`; one login per process role (web, source, stager, signer, evaluator). |
| `FOCUS_SQL_ENCRYPT` / `FOCUS_SQL_TRUST_SERVER_CERTIFICATE` | `true` / `false` | TLS to SQL Server; trusting a self-signed certificate is allowed only in fixture/test databases. |
| `FOCUS_SQL_LOGIN_TIMEOUT_SECONDS` / `FOCUS_SQL_READ_TIMEOUT_SECONDS` | `15` / `60` | 1–600 / 1–3,600. |
| `FOCUS_SQL_PLACEMENT` | `schemas` | `schemas` or `webapp_prefix` (`docs/sql/00_SCHEMA_GUIDE.md` §2). |
| `FOCUS_SOURCE_TIMEZONE_MAP_JSON` | `{}` | JSON object dataset → IANA zone; live `{"*": "UTC"}`; missing map raises `SOURCE_TIMEZONE_POLICY_MISSING` where required (stage 06). |
| `FOCUS_WORKER_BUDGET_SECONDS` / `FOCUS_WORKER_MAX_BUDGET_SECONDS` | `30` / `600` | Default and maximum compute budget for commands; a request above the maximum is rejected (never clamped). |
| `FOCUS_INPROCESS_WORKER` | `true` in fixture, `false` in live | Fixture/dev convenience only; runs **app-role** kinds only. Live preflight FAILs if true. |
| `FOCUS_SOLVER_ENABLED` / `FOCUS_NATIVE_CORE` | `false` / `false` | Optional CP-SAT probe and native core (stages 15, 30). |
| `FOCUS_LLM_PROVIDER` | `none` | `none`, `mock`, `recorded` (fixture only), `bcai` (stage 29). |
| `FOCUS_BCAI_ENDPOINT` / `FOCUS_BCAI_CREDENTIAL_REF` | none | `https://` only (`BCAI_ENDPOINT_NOT_TLS`); credential `env:NAME` or `vcap:service/field`. |
| `FOCUS_SESSION_SECRET` | random per process (ephemeral) | `Secret`; live preflight FAILs when ephemeral; Tanzu `focus-secrets.session_secret`. |
| `FOCUS_SIGN_KEY_ID` / `FOCUS_SIGN_KEY_REF` | none | **Signer processes only** (stage 19); preflight WARNs if present in a web/worker process. |
| `FOCUS_GRIDIRON_IDENTITY_KEY_REF` | none | **Gridiron worker only** (stage 24): the person-token HMAC key; preflight WARNs if present in a web process and FAILs live when Gridiron is enabled without it. |
| `FOCUS_IDENTITY_PROVIDER` | `posit_connect` on Connect, `trusted_header` on Tanzu, `fixture` locally (`none` for live + local) | `fixture` in live → `FIXTURE_IDENTITY_IN_LIVE`; `posit_connect` off Connect → `IDENTITY_PROVIDER_PLATFORM_MISMATCH`. |
| `FOCUS_TRUSTED_USER_HEADER` / `FOCUS_TRUSTED_GROUPS_HEADER` | `X-Forwarded-User` / none | Required header name for `trusted_header`. |
| `FOCUS_TRUSTED_PROXY_SECRET_REF` | none | When set, every request must carry `X-Focus-Proxy-Auth` equal to this secret (constant-time). |
| `FOCUS_GRANTS_JSON` | `{"subjects":{}, "groups":{}, "default":[], "scopes":{}}` | Only those four sections; grants from the closed grant list; scopes `{teams: [...] or "*", person: id}` (`BAD_GRANTS`). |
| `FOCUS_SECURE_COOKIES` | `true` unless platform `local` | Session cookie `Secure`. |
| `FOCUS_PROXY_FIX` | `1` on Connect/Tanzu, `0` locally | 0–5 hops for Werkzeug ProxyFix. |
| `FOCUS_MAX_CONTENT_LENGTH` | `1048576` | 1,024 – 16,777,216 bytes (413 `PAYLOAD_TOO_LARGE`). |
| `FOCUS_SECRETS_SERVICE_NAME` / `FOCUS_SQL_SERVICE_NAME` | `focus-secrets` / `focus-sql` | Tanzu user-provided services. |
| `FOCUS_MCP_ENABLED` | `false` | Exposes `POST /mcp`. |
| `FOCUS_GRIDIRON_ENABLED` | `true` | Registers Gridiron routes, views and the `gridiron_week` step; `false` must leave every other output byte-identical (A91). |
| `FOCUS_LIVE_VERIFY`, `FOCUS_AUTO_ACCEPT`, `FOCUS_PIPELINE_PART` | `merged`, `false`, `all` | Read by the pipeline (stage 20); allowlisted here so they are never read outside `config.py`. `FOCUS_AUTO_ACCEPT` (signer environment only) replaces the first build's `FOCUS_AUTO_SIGN`; automatic acceptance also needs `publication.auto_accept` ≠ `OFF` (DEC-11). |
| `FOCUS_SIM_DB` | `<app_root>/runtime/sim/fleet.db` | Floor-simulation store (stage 30). |

`Secret` wraps a value: `reveal()` returns it; `repr`, `str`, JSON and logging render `"***"`. `public_view(settings)`
returns only non-secret facts (mode, platform, bind, port, policy id, scope key, sql_configured, driver, placement,
identity provider, flags, `session_secret: "configured" | "ephemeral"`, `sign_key: "configured" | "absent"`,
ignored and obsolete names).

## 5. Rules

1. **Import safety (C59, A01, A02).** Importing `app`, `focus` or any `focus.*` module MUST NOT open a database
   connection or socket, read or write a file outside the package, start a thread or process, run a solver, register
   signal handlers or execute DDL. `create_app()` MUST NOT do so either; connections open lazily on the first
   repository call inside a request or worker.
2. **One configuration authority (A164).** `focus/config.py` MUST be the only module that reads `os.environ` (or
   `os.getenv`). Every other module receives `Settings` by injection. A static test enforces this.
3. **Optional dependencies are lazy (A02).** `pyodbc`, `pymssql`, `ortools`, `playwright` and any HTTP client used by
   the BCAI provider MUST be imported inside the function that needs them. Removing them MUST NOT break import or the
   fixture path.
4. **Secrets.** Secrets MUST be read only from the environment, `env:` references or Tanzu `vcap:` references; MUST
   never appear in `.env.example`, artifacts, cookies, logs, error bodies, templates or the browser. Fixture test keys
   are fixture-only.
5. **Identity is trusted, grants are server-owned (A163).** The subject comes only from the configured provider; grants
   and scopes come only from `FOCUS_GRANTS_JSON`. A request body or query parameter can never carry grants, scope,
   subject or role. `posit_connect` is accepted only on a detected Connect platform; `fixture` is refused in live mode.
6. **Scope before fetch (A68).** Grants and scope MUST be resolved before the handler runs; explicit `team`/`person`
   parameters MUST be checked before any repository read; out-of-scope resources MUST return the same 404 as missing ones.
7. **GET is read-only.** A GET handler MUST NOT write, enqueue, acquire, schedule, validate, sign or grade. The registry
   rejects a GET operation without `read_only=True` at registration.
8. **Commands are durable requests.** A POST command MUST pass same-origin, JSON content type, CSRF, grants, schema
   (`additionalProperties: false`), scope and idempotency checks, then insert one `focus.WorkerRun` and return 202 with
   the run view. Budgets outside the schema range are rejected with 422, never clamped.
9. **Process separation (C68).** The web process MUST hold only the `focus_app_reader` and `focus_app_command` SQL
   logins; it MUST NOT receive signer keys or installer credentials. Preflight warns when signing material is present
   in a non-signer role and fails when the in-process worker is enabled in live mode.
10. **Strict decoding.** Request bodies MUST be decoded with the stage-02 strict decoder (duplicate keys, NaN,
    Infinity and non-object roots rejected).
11. **Security headers** of `11_UI_AND_API.md` §3.5 MUST be on every response; no inline script or style; no external
    asset; `Cache-Control: no-store` on everything except `/static`.
12. **The registry is the single source** of `/api/v1` routes, OpenAPI 3.1 and the MCP catalog. A route outside the
    registry is a test failure.
13. **Honest readiness.** `/health/live` reports process liveness only; `/health/ready` reports repository, policy,
    heads (and from stage 04 schema checksums) with typed reasons; neither ever reports "ready" without evidence.
14. **No hard-coded truths.** Templates and scripts MUST NOT contain hard-coded "Ready", "100", "optimal" or reference
    dates; the landing page reads `/api/v1/context`.

## 6. Algorithms and data flow

### 6.1 Loading settings

```python
def load_settings(environ: Mapping[str, str] = os.environ) -> Settings:
    platform = detect_platform(environ)        # tanzu if VCAP_APPLICATION; posit_connect if RSTUDIO_PRODUCT=CONNECT
                                               # or CONNECT_CONTENT_GUID; else local
    raw = {k: v for k, v in environ.items() if k.startswith("FOCUS_")}
    ignored = sorted(k for k in raw if k not in ALLOWED_SETTINGS and k not in OBSOLETE_SETTINGS)
    obsolete = sorted(k for k in raw if k in OBSOLETE_SETTINGS)
    values = {name: parse(name, raw.get(name), platform, environ) for name in ALLOWED_SETTINGS}   # typed, ranged
    values = apply_platform_adapters(values, platform, environ)       # PORT, VCAP_SERVICES focus-sql / focus-secrets
    s = Settings(**values, platform=platform, ignored_keys=tuple(ignored), obsolete_keys=tuple(obsolete))
    validate_combinations(s)   # FIXTURE_IDENTITY_IN_LIVE, IDENTITY_PROVIDER_PLATFORM_MISMATCH, TRUSTED_HEADER_MISSING,
                               # BCAI_ENDPOINT_NOT_TLS, BAD_GRANTS, INPROCESS_WORKER_IN_LIVE (preflight FAIL, not raise)
    return s
```

Parsing errors raise `SettingsError(code, name)` with codes `BAD_CHOICE`, `BAD_INTEGER`, `OUT_OF_RANGE`, `BAD_JSON`,
`BAD_GRANTS`, `APP_ROOT_MISSING`, `BAD_REFERENCE`. Error messages name the setting, never its value.

### 6.2 Identity, grants and scope

```python
def resolve_identity(request, settings) -> Identity:
    match settings.identity_provider:
        case "fixture":       persona = session.get("persona"); subject = f"demo:{persona}" if persona else None
        case "posit_connect": payload = strict_json(request.headers["RStudio-Connect-Credentials"])  # BAD_IDENTITY_HEADER
                              subject, groups = f"posit:{payload['user']}", tuple(payload.get("groups", ()))
        case "trusted_header":
            if settings.trusted_proxy_secret and not hmac.compare_digest(request.headers.get("X-Focus-Proxy-Auth", ""),
                                                                         settings.trusted_proxy_secret.reveal()):
                raise ApiError("UNTRUSTED_PROXY", 401)
            user = request.headers.get(settings.trusted_user_header); subject = f"sso:{user}" if user else None
        case "none":          subject = None
    grants = default ∪ subjects[subject] ∪ subjects[bare_user] ∪ ⋃ groups[g]     # from FOCUS_GRANTS_JSON only
    scope = all_teams if grants & BROAD_GRANTS else scopes.get(subject) or scopes.get(bare_user) or AGGREGATES_ONLY
    return Identity(subject, groups, frozenset(grants), scope, demo=(provider == "fixture"))
```

`BROAD_GRANTS = {manager, IE, supply_chain, QA, excusal_decider, scenario_planner, source_worker, signer, installer}`.
The demo personas of `11_UI_AND_API.md` §3.4 exist only in fixture mode.

### 6.3 Request pipeline (one dispatcher for every registry operation)

1. Assign `request_id` (incoming `X-Request-ID` if `^[A-Za-z0-9._-]{8,64}$`, else 32 hex).
2. Reject repeated query parameters (400 `REPEATED_PARAMETER`).
3. Resolve identity (§6.2).
4. For POST: same-origin (`Sec-Fetch-Site: cross-site` → 403 `CROSS_SITE_REQUEST`; `Origin` ≠ scheme://host → 403
   `ORIGIN_MISMATCH`), `Content-Type: application/json` (415), CSRF (403 `CSRF_INVALID`).
5. Grants: unauthenticated → 401 `UNAUTHENTICATED`; missing grant → 403 `FORBIDDEN`.
6. Validate path and query against the operation's JSON Schemas (400 `INVALID_PARAMETER`); strict-decode the body
   (400 `MISSING_BODY` / `BAD_JSON`; 422 `INVALID_BODY`; body repeating a path/query parameter → 422).
7. Scope check for `team`/`person`/resource parameters (403 `OUT_OF_SCOPE`, 404 `NOT_FOUND`) — before the handler.
8. Call the handler with a `RequestContext(identity, settings, services, request_id, revision_stamp_fn)`.
9. Wrap the result in the envelope (`11_UI_AND_API.md` §5.1); map `ApiError` to the error body.
10. Add security headers; log `{request_id, subject_hash, operation, status, duration_ms}`.

### 6.4 CSRF

`token = hmac_sha256(key=sha256(b"FOCUS_CSRF_V1\0" + session_secret), msg=f"{subject}\0{nonce}\0{bucket}")`,
`bucket = floor(epoch_seconds / 43_200)`; accept the current or previous bucket; nonce = session `csrf_nonce`
(fixture) or the constant `header-identity` (header providers, which additionally rely on the same-origin checks).

### 6.5 Commands (generic enqueue used by every later command)

```python
def enqueue(ctx, op, body) -> WorkerRunView:
    key = body["idempotency_key"]                                   # ^[A-Za-z0-9._:-]{8,128}$
    request = canonical({"op": op.name, "body": body, "_server": server_facts(ctx, op, body)})
    run_id = digest_id("WRK", (op.kind, ctx.scope_key, key))
    existing = repo.worker_runs.get(run_id)
    if existing:
        if existing.request_sha != sha256(request): raise ApiError("IDEMPOTENCY_CONFLICT", 409)
        return view(existing, replayed=True)
    budget = body.get("budget_seconds", settings.worker_budget_seconds)
    if not (0.1 <= budget <= settings.worker_max_budget_seconds): raise ApiError("INVALID_BODY", 422)
    repo.worker_runs.insert(WorkerRun(run_id, op.kind, ctx.scope_key, key, op.role, "queued", ctx.subject, ...))
    return view(..., replayed=False)                                 # HTTP 202, reason QUEUED
```

### 6.6 Preflight

`python -m focus.cli preflight --role web|worker|signer|installer [--probe-sql]` returns
`{status: ok|error, role, mode, platform, checks[{name, status PASS|WARN|FAIL, detail}], failed[], note}`:
`interpreter` (CPython 3.12.x, else FAIL), `settings` (parse ok), `settings.ignored` / `settings.obsolete` (WARN),
`platform`, live-only `identity` (posit_connect on Connect or trusted_header, else FAIL), `session_secret` (ephemeral
→ FAIL live / WARN fixture), `cookies` (WARN if not secure on a hosted platform), `inprocess_worker` (FAIL live),
`signing` (signer live needs key id + ref; key ref present in another role → WARN), `mcp` (WARN when enabled),
`explanations` (bcai without endpoint/credential → FAIL), `policy` (id and hash prefix), `storage` (fixture runtime
writable or SQL configured), `app` (web role: `create_app` builds and the route count matches the registry). Stage 04
adds `migrations` and `schema` (with `--probe-sql`: role membership and checksum ledger). Preflight never prints a secret.

### 6.7 Base template and landing page

`base.html`: `<html lang="en" data-layout="{{ layout }}" data-page="{{ page }}">`; metas `viewport`, `focus-base`
(`request.script_root`), `focus-site-tz` (policy `shift.timezone`), `focus-csrf` (when authenticated); stylesheet
`css/focus.css`; skip link "Skip to content" → `#main`; when `demo`: banner "DEMONSTRATION: invented fixture data and
demo personas, not real people or live feeds." (`role="note"`). `landing.html` per `11_UI_AND_API.md` §11.1, with the
readiness grid filled by `landing.js` from `/api/v1/context` and a typed no-data state when nothing is published.

## 7. SQL Server objects

- `focus.WorkerRun` (`docs/sql/03_focus_control.md`): inserted by commands (role `focus_app_command`: INSERT, and
  UPDATE of `CancelRequestedAtUtc` only); read by `get_run`.
- Read for context and readiness (after stage 04): `focus.SourceHead`, `focus.PlanHead`, `focus.Policy` (header),
  `focus.ObservationHead`, `focus.SchemaVersion`.
- This stage creates no SQL object and runs no DDL. The SQL logins and role memberships are configured by the DBA from
  `sql/programmability/90_roles_and_grants.sql` (stage 04).

## 8. Failure behavior and reason codes

| Situation | Behavior |
| --- | --- |
| No SQL credentials, no source run (fixture or live) | Pages and `/api/v1/context` succeed with status `unknown`/`empty` and reasons `NO_SOURCE_RUN`, `NO_ACCEPTED_PLAN`; `/health/ready` 503. |
| Live mode, repositories unavailable | `/health/live` 200; `/health/ready` 503 `REPOSITORY_UNAVAILABLE`; data reads 503 `REPOSITORY_UNAVAILABLE`. |
| Settings invalid | Process exits non-zero at startup with `SettingsError(code, name)`; preflight reports FAIL. |
| `fixture` identity in live | Startup refused `FIXTURE_IDENTITY_IN_LIVE`. |
| `posit_connect` off Connect | Startup refused `IDENTITY_PROVIDER_PLATFORM_MISMATCH`. |
| Missing/invalid proxy secret | 401 `UNTRUSTED_PROXY`. |
| Malformed Connect header | 400 `BAD_IDENTITY_HEADER`. |
| Command replayed with different body | 409 `IDEMPOTENCY_CONFLICT`. |
| Command budget out of range | 422 `INVALID_BODY` naming the maximum. |
| Unhandled exception | 500 `INTERNAL_ERROR` with request id only; full trace in server logs without secrets or payloads. |

## 9. Tests to write

- **`test_import_has_no_side_effects` (A01, A02, C59)** — GIVEN a subprocess whose `sitecustomize` makes
  `socket.socket.connect`, `socket.create_connection`, file opens for writing outside a temp dir, `threading.Thread.start`,
  `subprocess.Popen` and `os.fork` raise WHEN it imports `app` and walks every `focus.*` module with `pkgutil` and calls
  `create_app()` THEN nothing raises.
- **`test_optional_dependencies_absent` (A02)** — GIVEN `pyodbc`, `pymssql`, `ortools`, `playwright` hidden via an import
  hook WHEN the app is created in fixture mode and `/`, `/dashboard`, `/api/v1/context` are requested THEN all succeed.
- **`test_no_data_launch` (A01)** — GIVEN fixture mode with an empty runtime and no SQL settings WHEN GET `/`,
  `/dashboard`, `/api/v1/context`, `/health/ready` THEN 200/200/200 (status `unknown` with `NO_SOURCE_RUN`)/503, and the
  runtime directory is unchanged byte for byte.
- **`test_settings_allowlist_is_the_only_env_reader` (A164)** — GIVEN the source tree WHEN scanned with `ast` for
  `os.environ`, `os.getenv`, `environ[` outside `focus/config.py` THEN none found.
- **`test_unknown_and_obsolete_settings_reported`** — GIVEN `FOCUS_FOO=1` and `FOCUS_TWIN_FULL_LOAD=true` WHEN loading
  THEN `ignored_keys == ("FOCUS_FOO",)` and `obsolete_keys == ("FOCUS_TWIN_FULL_LOAD",)`; preflight WARNs.
- **`test_secret_never_rendered`** — `repr`, `str`, `json.dumps(public_view)`, log records and error bodies never contain
  the session secret or SQL password.
- **`test_connect_identity_requires_connect_platform` (A163)** — GIVEN `FOCUS_IDENTITY_PROVIDER=posit_connect` without
  `RSTUDIO_PRODUCT`/`CONNECT_CONTENT_GUID` WHEN loading THEN `IDENTITY_PROVIDER_PLATFORM_MISMATCH`; with them, a valid
  header yields subject `posit:alice`; a malformed header yields 400 `BAD_IDENTITY_HEADER`.
- **`test_trusted_proxy_secret` (A163)** — GIVEN `trusted_header` with a proxy secret WHEN a request lacks
  `X-Focus-Proxy-Auth` or sends a wrong value THEN 401 `UNTRUSTED_PROXY`; with the right value the subject resolves.
- **`test_fixture_identity_refused_in_live`** — live + fixture provider → startup refused.
- **`test_grants_are_server_owned` (A68)** — GIVEN a body or query with `grants`, `scope` or `role` WHEN posting a
  command THEN 422 (unknown field) and no run is created.
- **`test_scope_before_fetch` (A68)** — GIVEN a repository spy WHEN a scoped lead requests another team THEN 403
  `OUT_OF_SCOPE` and the spy recorded zero reads; a missing and an out-of-scope run id both give the same 404.
- **`test_post_requires_same_origin_json_and_csrf` (A68)** — cross-site, wrong origin, non-JSON, missing/invalid CSRF →
  403/403/415/403; valid → 202.
- **`test_command_idempotency` (A68)** — same key + same body → same run with `replayed: true`; same key + different
  body → 409 `IDEMPOTENCY_CONFLICT`; budget 601 → 422.
- **`test_get_never_writes` (A68)** — every registered GET executed against a repository that raises on any write.
- **`test_security_headers`** — every route (HTML, JSON, error) carries the header set; Connect mode uses
  `frame-ancestors 'self'` without `X-Frame-Options`.
- **`test_registry_generates_routes_openapi_mcp`** — route set == registry set; OpenAPI paths/methods == registry;
  MCP tools == read operations; commands are never tools; `/api/docs` lists every operation.
- **`test_strict_body_decoding`** — duplicate keys, NaN, a JSON array root → 400/422.
- **`test_preflight_roles`** — live web role with ephemeral secret → FAIL; signer without key → FAIL; web with
  `FOCUS_SIGN_KEY_REF` → WARN; `FOCUS_INPROCESS_WORKER=true` live → FAIL.
- **`test_health`** — live always 200; ready 503 with typed reasons until a source run and an accepted plan exist.
- **`test_mcp_disabled_by_default`** — `POST /mcp` → 404 unless enabled; when enabled, `tools/call get_context`
  returns the envelope as `structuredContent`; `GET /mcp` → 405.

## 10. Lessons from the first build

1. **Hidden environment reads.** `FOCUS_DISPLAY_CACHE_MB` and `FOCUS_SIM_DB` were read through `os.environ` outside
   the settings allowlist, and four CI variables were `FOCUS_*` names outside it, so every CI preflight warned. Here
   one module reads the environment and a static test enforces it.
2. **Header trust.** The Connect identity header was accepted whenever the provider was configured, on any platform —
   a spoofable identity off Connect. It is now tied to platform detection, and the trusted-header provider can require
   a proxy secret.
3. **Silent clamps.** Command budgets above 4 × the worker budget were silently reduced. Out-of-range requests are now
   rejected.
4. **In-process worker scope.** The fixture convenience worker ran every run kind (including evaluator kinds) inside the
   web process. It now runs app-role kinds only, and never in live mode.
5. **Memory.** The Tanzu manifest gave the web 1 GB; the first build measured 857 MB peaks at 50 aircraft with blob
   display parts. Plan for ≥ 1.5 GB and measure again with read models.
6. **Fixture key naming drift.** A decision said fixture key ids start with `TEST-`; the code used
   `fixture-test-key-v1`. Stage 19 owns signing; this stage's preflight checks only presence and role.
7. **What worked and is kept.** The injectable `create_app`, the immutable allowlisted settings, the operation registry
   generating routes + OpenAPI + MCP, scope-before-fetch, strict JSON decoding, the CSP without inline code, and honest
   `/health/ready`.

## 11. Acceptance gate

```bash
python -m pytest -q tests/unit/test_settings.py tests/unit/test_import_safety.py tests/unit/test_security.py \
    tests/unit/test_registry.py tests/unit/test_envelope.py tests/integration/test_host.py
python -m focus.cli preflight --role web            # fixture: status ok (WARN for ephemeral secret is expected)
python -m focus.cli serve --bind 127.0.0.1 --port 5055 &   # then:
curl -s http://127.0.0.1:5055/health/live           # {"status":"live",...}
curl -s -o /dev/null -w '%{http_code}\n' http://127.0.0.1:5055/health/ready   # 503 with NO_SOURCE_RUN before any run
curl -s http://127.0.0.1:5055/api/v1/openapi.json | python -m json.tool > /dev/null
```

Record in `evidence/03/REPORT.md`: changed paths, settings table hash, registry operation count, test results, the
preflight output, and A01/A02/A68 (groundwork)/A163/A164 observed results. Set stage 03 to `fixture_verified` in
`STATUS.json` only when every command above passes.

## 12. Do not

- Do not read `os.environ` anywhere but `focus/config.py`.
- Do not open connections, start threads or write files at import or in `create_app()`.
- Do not accept grants, scope, subject or role from a client.
- Do not trust identity headers on a platform that does not set them.
- Do not put secrets in templates, cookies, logs, artifacts, `.env.example` or error messages.
- Do not let a GET write anything or enqueue anything.
- Do not add a route outside the registry or an inline script/style.
- Do not give the web process signer, stager, source or installer credentials.

## 13. Hand-off

Stage 04 adds the SQL repositories behind `Services.repositories`, schema checks in preflight and `/health/ready`, and
the role grant matrix. Stage 26 registers every read operation and command of `11_UI_AND_API.md` §6–7 through the
registry built here and builds the full iOS/Classic shell on these templates. Stage 20 consumes `FOCUS_LIVE_VERIFY`,
`FOCUS_AUTO_ACCEPT` and `FOCUS_PIPELINE_PART`. Stage 29 consumes the explanation provider settings.
