# Stage 03 host verification, 2026-12-12

The fixture host runs on CPython 3.12.14 and Waitress. It shows the absence of an accepted plan. [Desktop](landing.png) and [mobile](phone.png) show the anonymous landing page. No upstream data was acquired.

## Results

- [157 gate tests](gate.txt) and [509 total tests](tests.txt) passed. [Ruff](lint.txt) and the [import probe](imports.json) passed. Commands and paths are in [STATUS.json](../../docs/execution/STATUS.json).
- A01 and A02 passed. The server answered [liveness](live.json) with 200 and [readiness](ready.json) with 503, `NO_SOURCE_RUN` and `NO_ACCEPTED_PLAN`. No runtime records were created by GET. The optional-driver test and full module walk checked import and application creation.
- A68 groundwork passed. Tests exercised eleven fixture personas, scope before reads, indistinguishable missing and unauthorized runs, same-origin and CSRF enforcement, strict input, identity binding, cancellation requests and concurrent replay. P03-25 uses a test-only enqueue operation. The deployed registry has three operations. The host cannot enqueue a schedule.
- A163 and A164 passed against simulated platform headers and variable maps. [Configuration preflight](preflight.json) reports an ephemeral fixture session key warning. The SHA-256 of the 62 allowlisted environment names in ascending order, each followed by LF, is `9b19e450e234327ce767181a4901bd00ff440f7f9a0dd99c0834e1b5ffb2af0b`.
- [OpenAPI](openapi.json) and [read-only tool catalog](mcp-catalog.json) are generated from one registry. The MCP response strips the browser write token. HTTP MCP is disabled by default.
- [Local Chromium checks](browser.json) exercised login, Classic and iOS layouts, refresh, sign-out and API documentation at 320, 390, 768 and 1,390 pixels. Run [the check](check_browser.py) with a fixture server on port 5055.

## Boundaries

P03-04 uses an in-memory repository. Test requests are process-local. The SQL repository and external deployment remain unverified. The UI shows readiness and access scope. Plans, full dashboards, grading and live observation feeds belong to later stages. P03-26 leaves the queued state intact until a worker acknowledges cancellation. These checks cannot establish production throughput or security on a workplace platform.
