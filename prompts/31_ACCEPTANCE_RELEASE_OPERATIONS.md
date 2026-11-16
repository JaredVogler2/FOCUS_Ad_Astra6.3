# Prompt 31 — Acceptance, release review, deployment and operations

> Stage 31 of 31 · Needs: all stages 00–30 · Produces: the acceptance runner and traceability matrix (A01–A100 and every added
> case; C01–C70), the fresh-environment run-through, versioned review artifacts, deployment artifacts for Posit Connect, VMware
> Tanzu and Waitress, operator runbooks, alert definitions, backup/restore and rollback rehearsals, supply-chain security
> evidence, the go-live gate register and the cutover plan · Requirement IDs: C01–C70 (all), C70 (port) · Acceptance cases: all,
> in particular A72, A89, A98, A100, A145

## 1. Why this stage matters

A production system at an aircraft manufacturer is finished when its claims are **proven, reproducible from a clean checkout,
reviewable by someone who did not build it, deployable by an operator who has the runbook, and reversible**. The first build
ended with a local acceptance run and an implementer self-check — honest, but its live gates (SQL install, repository adapter,
grants, keys, producers, approvals) were all still open, and its documents had to say "proposed, not executed" for every piece of
SQL. This stage closes everything the build itself can close and lists, precisely and by owner, everything it cannot.

## 2. Read first

| File | Sections | Why |
| --- | --- | --- |
| `docs/reference/13_ACCEPTANCE_CATALOG.md` | all | Every requirement and case you must judge |
| `docs/reference/10_PIPELINE_AND_OPERATIONS.md` | §7 (CI/CD), §8 (deployment, go-live gates), §10–§13 | Release, deployment, monitoring, backup/rollback, retention, runbooks |
| `docs/reference/02_ARCHITECTURE.md` | §2, §6, §9 | Roles, persistence, security boundaries |
| `docs/reference/03_POLICY_REGISTRY.md` | §5, §6 | Open decisions and fixture-only values that gate live use |
| `docs/reference/04_DECISIONS_AND_LESSONS.md` | open owner questions, first-build defects | What must be shown fixed; what is the owner's |
| `docs/reference/16_SCORING_LAB_TESTING_GUIDE.md` | §7–§10, §13 | Scoring lab phases 4–6 on real data (retrospective, pilot, decision report) in company storage |
| `docs/reference/15_SCORING_POLICY_DECISION.md` | §6, §8 | The proposals the owner decides (OD-21) and how an adopted one enters a grading revision |
| `docs/sql/00_SCHEMA_GUIDE.md` | §5, §9 | Roles and installation |
| `AGENTS.md` | Non-negotiables | The bar every claim is held to |

## 3. Inputs you can rely on

All stages at least `fixture_verified` in `STATUS.json`, their evidence reports, the benchmark evidence of stage 30, the SQL
repository verified on a disposable SQL Server 2022, the CI verification jobs, and every test tagged with case and requirement ids
(`@pytest.mark.case("A57")`, `@pytest.mark.req("C52")` — add the markers now where earlier stages did not).

## 4. Deliverables

| Path | Contents |
| --- | --- |
| `focus/release/receipts.py` | pytest plugin writing one receipt per test: node id, outcome, duration, case ids, requirement ids, commit, environment hash |
| `focus/release/acceptance.py` | `judge(receipts, catalog) -> AcceptanceResult`; `cli_acceptance` (`python -m focus.cli acceptance --out evidence/31`) |
| `focus/release/traceability.py` | Builds `docs/execution/TRACEABILITY.md`: C-id → rule modules/functions → every caller path → tests → cases → evidence |
| `focus/release/review.py`, `hashes.py` | `review/REVIEW-NNN.md` + `review/VERDICT-NNN.json` writer (never overwrites), `--verify NNN`, `--list` |
| `focus/release/gates.py` | Go-live gate register (LG-01…LG-13, OPT-01…OPT-05) with status, owner, evidence |
| `docs/execution/ACCEPTANCE.md`, `evidence/31/acceptance.json` | Human and machine acceptance results |
| `docs/execution/RELEASE_CHECKLIST.md`, `CUTOVER_PLAN.md`, `ROLLBACK.md`, `RUNBOOKS.md`, `OPERATOR_GUIDE.md` | Operations documents with exact commands |
| `docs/user/` | Short role guides: team lead, mechanic, manager, industrial engineer, supply chain, quality, excusal reviewer, operator (what each view shows, what each state means, what null/unknown means) |
| `deploy/connect/` | `manifest.json` (from `rsconnect write-manifest api --entrypoint app:app`), environment variable template |
| `deploy/tanzu/manifest.yml`, `Procfile`, `runtime.txt` | web `memory: 1536M`, `health-check-http-endpoint: /health/live`; worker process; services `focus-sql`, `focus-secrets`; role apps/tasks per pipeline role |
| `deploy/windows/` | Waitress service wrapper (e.g. WinSW XML) and reverse-proxy notes (IIS ARR / TLS) |
| `ops/alerts.yml` | Declarative alert definitions from 10 §10 (signal, query/source, warn, page, runbook link) mapped by the operator to their tool |
| `ops/schedules.md` | Plan/evaluate crons in America/New_York and the DST check |
| `security/` | `SBOM.cdx.json` (CycloneDX), `pip-audit.json`, secret-scan report, license report, threat model (`THREAT_MODEL.md`), ASVS-style checklist results |
| `docs/execution/ACCESSIBILITY.md` | WCAG 2.2 AA conformance summary from stages 27/28 (both layouts, 375/390/820/1280 px) |
| `evidence/31/` | Fresh-environment transcript, acceptance, review, rehearsal logs |
| `$FOCUS_LAB_PRIVATE_DIR/` (company storage, never the repository) | Scoring lab phases 4–6 (`16` §7–§10): retrospective report with 100% parity, weekly pilot reports, the final `DECISION_REPORT.md` |
| `docs/execution/SCORING_LAB.md` | What the lab ran, where the private reports live, and the owner's recorded decisions (OD-16, OD-21a/b/c, DEC-20, DEC-23, DEC-33) — no real rows, team names or scores |

## 5. Rules

1. **MUST** judge **every** case in `13_ACCEPTANCE_CATALOG.md` (A01–A100 and every case added after it) and **every** requirement
   C01–C70 from test receipts produced in this release's run — never from historical results, never from a mirror test that
   compares a helper with itself (C01–C70).
2. **MUST** trace each requirement to its single rule authority and to **every caller path** that can mutate or publish a plan
   (seed, redispatch, delay repair, neighborhoods, repair mode, solver probe, scenario, amendment, serializer, readback, dispatch);
   a requirement with a caller path not covered by a test is `PARTIAL`, not `PASS`.
3. **MUST** run the fresh-environment run-through from an empty directory (A72): clone, create the venv, install from
   `requirements.lock`, `demo-bootstrap`, `demo-run`, the pipeline by roles, the evaluate part, `serve` with UI checks, the
   acceptance runner — recording every command, exit code and duration.
4. **MUST** label results honestly per stage and capability: `implemented`, `fixture_verified`, `live_verified`, `blocked_live`
   (with the gate and the owner). Disabled optional features (CP-SAT, BCAI, MCP, Gridiron player cards) may be acceptable;
   a missing mandatory scheduling, validation, publication or scoring rule is not.
5. **MUST** write review artifacts as the next unused `NNN` with both `review/REVIEW-NNN.md` and `review/VERDICT-NNN.json` absent;
   never overwrite; bind exact hashes (implementation tree, tests, schema spec, policy semantic/content hashes, spec repository
   commit, acceptance file); label the kind truthfully (`IMPLEMENTER_SELF_CHECK` vs `INDEPENDENT_REVIEW`).
   `review --verify NNN` must print `"matches": true` before any deployment.
6. **MUST** prove the port (C70, A100): run the full suite with the SQL repository on a disposable SQL Server 2022 seeded from the
   fixtures; only adapter tests are added; no rule changes.
7. **MUST** rehearse rollback (A145) and backup/restore on non-production: deploy the previous reviewed commit, verify heads and
   signatures unchanged, `review --verify` matches; restore a backup and re-verify every head's signature (signer environment)
   and content hash, re-hash every current read model to its manifest (`project --current-plans`), and confirm no plan was left
   accepted but not finalized.
8. **MUST** produce supply-chain evidence: CycloneDX SBOM of the locked environment, `pip-audit` with no unresolved high/critical
   findings (or each accepted with a dated owner decision), a secret scan of the repository history, and a license report with no
   copyleft dependency in the runtime without legal approval.
9. **MUST** keep the deployment least-privilege: the web content holds only reader/command credentials and the session secret;
   the signing key exists only in the signer environment; one SQL login per role; identity provider per host; `Cache-Control:
   no-store` on every non-static response; CSP without external origins.
10. **MUST** list every live gate with owner, action and evidence needed (10 §8), and every open owner decision (OD-02…OD-05,
    OD-07…OD-21, DEC-11, DEC-23, DEC-26, DEC-31…DEC-39) with the default in force and its live effect.
11. **MUST NOT** deploy, push to a remote, apply DDL to a shared server, rotate keys, activate CI schedules or change grants unless
    the executing session holds that authority for that exact environment; otherwise deliver the exact, reviewable artifacts and
    commands and mark the gate `blocked_live`.
12. **MUST NOT** claim an install, signature, acceptance, deployment or review that did not happen.
13. **MUST** run scoring lab phases 4–6 (`16` §7–§10) only against company storage with outputs in
    `$FOCUS_LAB_PRIVATE_DIR`: retrospective parity must be 100% before any analysis (`RETRO_PARITY_FAILED` otherwise); the
    pilot shows teams and supervisors only D-27; the final decision report goes to the owner, who records OD-16, OD-21a/b/c,
    DEC-20, DEC-23 and DEC-33. Until the owner decides OD-21, A134–A136 are proven by their `tools/` tests and the
    proposals stay out of `focus/`; `blocked_live` on OPT-06 is the honest label.

## 6. Algorithms and data flow

### 6.1 Acceptance judgment

```
judge(receipts, catalog):
    for case in catalog.cases:                         # A01…A100 + additions
        tests = [r for r in receipts if case.id in r.cases]
        status = "PASS" if tests and all(r.outcome == "passed" for r in tests) else
                 "FAIL" if any(r.outcome == "failed" for r in tests) else
                 "NOT_RUN"
        if case.live_only: status = status if status != "PASS" else "PASS_FIXTURE"   # live proof is separate
    for req in catalog.requirements:                    # C01…C70
        paths = traceability.caller_paths(req)          # static call graph from rule authority to mutation/publication entry points
        covered = {p for p in paths if any(t.covers(p) for t in tests_for(req))}
        status = "PASS" if all cases PASS and covered == paths else "PARTIAL" if covered else "FAIL"
    result = {summary{pass, partial, fail, not_run}, cases[], requirements[], implementation_sha, tests_sha, schema_spec_sha,
              policy_ids, environment{python, packages, platform}, commit}
```

Release criterion for a **local application complete** verdict: every case `PASS` or `PASS_FIXTURE`, every requirement `PASS`,
zero `NOT_RUN`. Anything else is listed with the reason and the stage that owns it.

### 6.2 Fresh-environment run-through (A72)

```bash
git clone <app repo> focus-fresh && cd focus-fresh
python3.12 -m venv .venv && . .venv/bin/activate
pip install --no-deps -r requirements.lock && pip install --no-deps -e .
python tools/check_imports.py && python tools/schema_tool.py generate --check
python -m focus.cli preflight --role web
python -m focus.cli demo-bootstrap --scenario manufacturing_demo
python -m focus.cli demo-run --scenario manufacturing_demo          # rerun: runtime byte-identical
for r in source app stager signer app stager signer app retention; do FOCUS_ROLE=$r python -m focus.cli pipeline --key fresh --role $r; done
python -m focus.cli pipeline --key fresh --status
FOCUS_ROLE=evaluator python -m focus.cli pipeline --key fresh-eval --part evaluate --role evaluator
python -m focus.cli serve --port 5055 &   # then: pytest tests/ui against it; curl /health/live, /health/ready, /api/v1/context
python -m focus.cli acceptance --out evidence/31
```

Repeat the SQL leg with `SQLCMD=… FOCUS_VERIFY_PASSWORD=… tools/verify_sql_server.sh` and `FOCUS_REPOSITORY=sql` against a
disposable SQL Server 2022 (A89, A100).

### 6.3 Review artifact

`REVIEW-NNN.md` sections: scope (commit, spec repository commit, policy ids, schema spec SHA), method (who, kind, tools),
acceptance summary, requirement table with evidence links, defects found (id, severity, file:line, reproduction), deviations from the
specification (each with the reconciling decision or the open question), live gates and owners, verdict. `VERDICT-NNN.json`:
`{schema_version, review_id, kind, reviewer, created_utc, bound_hashes{implementation, tests, schema_spec, policies{…},
acceptance}, verdict: APPROVE_LOCAL|APPROVE_WITH_CONDITIONS|REJECT, conditions[], live_gates_open[]}`. `review --verify NNN`
recomputes every bound hash and prints `{"matches": true|false, "differences": [...]}`.

### 6.4 Cutover plan (live)

1. **Shadow** (≥ 2 weeks): live pipeline 3×/day on non-production SQL Server with protected environments; nothing dispatched; daily
   check of `objective` (forecast `cost_steering = full`), `readiness_gaps`, `window` (within 20 minutes 3×/day for a week), withheld
   executable jobs vs supervisor knowledge, `evaluate` honest UNKNOWN until producers exist.
2. **Pilot** (≥ 4 weeks): some teams dispatched from the accepted executable plan; first executable acceptance manual; dispatch
   rechecks (A53) monitored; scores computed but not used for any personnel purpose (demonstration policy, OD-16); calibration
   (stage 30 tools) for bands (DEC-23) and search budgets (DEC-34).
3. **Production**: owner decisions recorded as new policy revisions; gates LG-01…LG-13 closed with evidence; rollback rehearsed.

### 6.5 Threat model (minimum content)

Assets: accepted plans and their signatures, frozen goals and evaluations, personal data (person ids, attendance), signing key,
SQL credentials. Threats and controls: forged plan (HMAC signature + readback receipt binding + immutability triggers); privilege
misuse (one login per role, grant tests A89/A98); data leak across teams (scope-before-fetch, redaction, 404 for out-of-scope);
CSRF/XSS (same-origin checks, CSRF token, CSP self-only, output encoding); injection (parameterized SQL, allowlisted object names,
strict JSON decoder); tampered read model (signed manifest, `project` verification); prompt injection into explanations (data-only
prompts, strict output validation, deterministic fallback); denial of service (bounded pagination, body limits, worker budgets);
supply chain (lockfile, SBOM, audit).

### 6.6 Case register (what proves each case, and which live gate it waits for)

Evidence kinds: **U** unit · **I** integration on the fixture store · **S** disposable SQL Server 2022 (`-m sql`) · **W** UI
(Playwright, both layouts) · **N** nightly/opt-in suite. The live gate is what must close before the case can be called
`live_verified`; `—` means fixture proof is the whole proof. Generate `focus/release/case_register.json` from this table.
Cases added to the catalog after this prompt was written (for example A161–A170 from stages 03 and 26–29) take their stage
from the catalog and their evidence kind and gate from the owning prompt's tests table; the runner refuses a case without one.

| Case | Stage | Evidence | Live gate |
| --- | --- | --- | --- |
| A01 | 03 | I, W | LG-11 |
| A02 | 03 | U | — |
| A03 | 05 | I | LG-06 |
| A04 | 02, 05 | U, I | — |
| A05 | 06 | I, S | LG-02 |
| A06 | 06 | I | LG-06 |
| A07 | 06 | I, S | LG-02 |
| A08 | 07 | I, S | LG-06 |
| A09 | 07 | I | LG-06 |
| A10 | 07 | I | LG-06 |
| A11 | 08 | U, I | — |
| A12 | 08 | U | — |
| A13 | 08 | U | LG-06 |
| A14 | 08 | U, I | LG-06 |
| A15 | 09 | U | — |
| A16 | 09 | U | — |
| A17 | 09 | U, S | LG-06 |
| A18 | 09 | I | — |
| A19 | 10 | U | LG-06 |
| A20 | 10 | U | — |
| A21 | 10 | U | — |
| A22 | 10, 13 | U | — |
| A23 | 10, 14 | U | — |
| A24 | 10 | U, I | LG-06 |
| A25 | 11 | U | — |
| A26 | 11, 18, 21 | U, I | — |
| A27 | 11 | U | — |
| A28 | 11 | U, I | — |
| A29 | 11 | U, I | LG-06 |
| A30 | 11 | U, I | LG-06 |
| A31 | 12 | U | LG-06 |
| A32 | 12 | U | — |
| A33 | 12 | U, I | — |
| A34 | 13 | U | — |
| A35 | 13 | U | — |
| A36 | 13 | U | — |
| A37 | 13 | U | — |
| A38 | 13, 15, 18 | U, I | — |
| A39 | 13 | U | — |
| A40 | 13 | U | — |
| A41 | 13 | U, I | — |
| A42 | 16 | I | — |
| A43 | 16 | I | — |
| A44 | 14, 15 | I | — |
| A45 | 14 | U | — |
| A46 | 14 | U, I | — |
| A47 | 18 | U | — |
| A48 | 19 | I, S | LG-05 |
| A49 | 16 | I, S | LG-05 |
| A50 | 16 | I, S | LG-05 |
| A51 | 19 | I, S | LG-05 |
| A52 | 19 | I, S | LG-04, LG-05 |
| A53 | 19 | I | LG-05 |
| A54 | 21 | I | LG-07 |
| A55 | 21 | I | LG-07 |
| A56 | 21 | I | LG-07 |
| A57 | 22 | U | LG-08 |
| A58 | 22 | U | LG-08 |
| A59 | 22 | U, I | LG-08 |
| A60 | 22 | U | LG-08 |
| A61 | 23 | U | — |
| A62 | 23 | U, I | — |
| A63 | 23, 27 | I, W | — |
| A64 | 07, 18, 29 | I | — |
| A65 | 29 | I, S | — |
| A66 | 29 | I | OPT-02 |
| A67 | 29 | I | OPT-02 |
| A68 | 26 | I, W | LG-10 |
| A69 | 27 | W | — |
| A70 | 30 | N | — |
| A71 | 20 | I, S | LG-13 |
| A72 | 31 | N | LG-12 |
| A73 | 14 | U, I | — |
| A74 | 10, 14 | U | — |
| A75 | 14 | U | — |
| A76 | 14, 20 | I | — |
| A77 | 14 | U | — |
| A78 | 05 | I | LG-06 |
| A79 | 15, 20 | I | LG-05 |
| A80 | 17 | I | — |
| A81 | 20 | I | LG-05, LG-13 |
| A82 | 21 | U, I | — |
| A83 | 21 | U, I | LG-07 |
| A84 | 22 | U | LG-08 |
| A85 | 22 | I, S | — |
| A86 | 22 | I, S | — |
| A87 | 19, 26 | I | — |
| A88 | 10 | U, I | LG-06 |
| A89 | 04 | S | LG-02, LG-03 |
| A90 | 02, 04 | I, S | — |
| A91 | 24, 25 | I | — |
| A92 | 24, 28 | I, W | OPT-05 |
| A93 | 24, 25 | U, I | — |
| A94 | 25 | U | — |
| A95 | 27, 28 | U, W | — |
| A96 | 15, 17, 30 | I, N | — |
| A97 | 30 | I | — |
| A98 | 19, 20 | S | LG-03 |
| A99 | 21 | I | LG-07 |
| A100 | 31 | S | LG-02 |
| A101 | 24 | U | — |
| A102 | 24 | U | — |
| A103 | 24 | U, I | LG-10 |
| A104 | 25 | U | — |
| A105 | 25 | U, S, N | — |
| A106 | 25 | N | — |
| A107 | 25 | I, S | — |
| A108 | 28 | W | — |
| A109 | 24 | I | — |
| A110 | 24 | S | LG-02 |
| A121 | 21 | S | LG-02, LG-09 |
| A122 | 21 | S | LG-02 |
| A123 | 22 | S | LG-02 |
| A124 | 21 | S | LG-02, LG-07 |
| A125 | 21 | S | LG-02 |
| A126 | 22 | S | LG-02 |
| A127 | 23 | S | LG-02 |
| A128 | 19, 21, 22 | U, I | — |
| A129 | 22, 27 | U, W | — |
| A130 | 22, 27 | U, I, W | — |
| A131 | 22 | U | — |
| A132 | 30 | U, N | — |
| A133 | 30, 31 | U, N | LG-08 |
| A134 | 30 (21 after OD-21a) | U | OPT-06 |
| A135 | 30 (23 after OD-21b) | U | OPT-06 |
| A136 | 22, 30 | U | OPT-06 |
| A141 | 20 | I | LG-05 |
| A142 | 20 | I | — |
| A143 | 20 | I | — |
| A144 | 01 | U | — |
| A145 | 31 | S | LG-11 |
| A146 | 30 | N | — |
| A147 | 20 | I | LG-13 |
| A161 | 26 | S | LG-03 |
| A162 | 26 | U, I | — |
| A163 | 03 | U | LG-10 |
| A164 | 03 | U | — |
| A165 | 27 | U, W | — |
| A166 | 27 | I, W | — |
| A167 | 29 | I | — |
| A168 | 29 | I | — |
| A169 | 26 | I | — |
| A170 | 26 | I, S | LG-02 |
| A201 | 06 | S | LG-05 |
| A202 | 06 | I | LG-05 |
| A203 | 05, 10 | U | — |
| A204 | 06 | I | — |
| A205 | 05 | S | LG-05 |
| A206 | 06, 14 | I | — |
| A207 | 06 | U | — |
| A208 | 05 | U | — |
| A209 | 11 | U | — |
| A210 | 05 | U | — |
| A211 | 06 | S, I | LG-06 |
| A212 | 14, 06 | U, S | LG-06 |
| A221 | 09 | S | LG-06 |
| A222 | 09 | U | — |
| A223 | 09 | U | — |
| A224 | 09 | U | — |
| A225 | 10 | U | — |
| A226 | 10 | I, S | — |
| A227 | 10 | U | — |
| A228 | 10 | U | — |
| A229 | 11 | U | — |
| A230 | 11 | U | — |
| A231 | 11 | U, S | — |
| A232 | 11 | U | — |
| A233 | 12 | U | — |
| A234 | 12 | U | — |
| A235 | 12 | U | — |
| A236 | 12 | U, S | — |
| A237 | 12 | U, S | — |
| A241 | 07 | S | LG-02 |
| A242 | 07 | U | LG-06 |
| A243 | 08 | U | — |
| A244 | 08 | U | LG-06 |
| A245 | 08 | U | — |
| A246 | 08 | S | LG-02 |
| A247 | 07 | U | LG-06 |
| A248 | 08 | U | — |
| A249 | 08 | U, S | — |
| A250 | 07 | U | — |

### 6.7 Go-live gate register (`focus/release/gates.py`, rendered into `RELEASE_CHECKLIST.md`)

| Gate | Owner | Action | Evidence that closes it |
| --- | --- | --- | --- |
| LG-01 | DBA | Collision probe on the target server; installer session opened | `migrate --dry-run --catalog live` output with only `PENDING` |
| LG-02 | DBA + implementer | Schema installed and SQL repository verified on non-production SQL Server | `verify_sql_server.sh` log, `pytest -m sql` receipts (A89, A100) |
| LG-03 | DBA | Generated grants applied; one login per role | Grant test receipts per role, positive and negative (A89, A98) |
| LG-04 | Security | Signing key created in the secret store and bound only to the signer environment | Key id (never the key), preflight of every role showing signing material only on the signer |
| LG-05 | Operator | Stage → readback → sign → accept → read model → finalize rehearsed on non-production with the staging loader | Pipeline status JSON, window minutes, recovery drill log (A48–A53, A79, A81, A141) |
| LG-06 | Data owners | Workforce, certification, calendar, CS, parts and economics feeds populated; producer cadences agreed and written into `admission.max_source_age_hours` (new policy revision replacing the fixture placeholders); OD-02…OD-14 decided or accepted as gaps; the owner's airline rate table loaded and activated in SQL Server (`rates load --activate`, decision D-31) | Source run receipts with readiness gaps (no `SOURCE_STALE`/`SOURCE_CLOCK_UNKNOWN` at the agreed cadence); policy revision; decision records; `rates verify` = match and the active `RateTableId` recorded |
| LG-07 | Data team | Observation producers with receipts for the eight feeds (OD-15) | `ObservationFeedReceipt` rows with ROWS/CERTIFIED_EMPTY (A99) |
| LG-08 | Owner + HR/labor relations | Score policy approved (OD-16); bands from pilot data (DEC-23) | `grading` revision with `Status = OFFICIAL` and `ApprovalRef` |
| LG-09 | Owner | Excusal reviewers mapped (OD-17) | Grants with `excusal_decider` scopes |
| LG-10 | Platform team | Identity provider and grants per host (Connect, Tanzu, Waitress) | `FOCUS_GRANTS_JSON` review, A68 run against the host |
| LG-11 | Operator | Reviewed commit deployed (Connect, then Tanzu); rollback and restore rehearsed | Deployment record, `review --verify NNN` = matches, A145 log |
| LG-12 | Independent reviewer | Review of the bound hashes (`INDEPENDENT_REVIEW`) | `review/REVIEW-NNN.md` + `VERDICT-NNN.json` |
| LG-13 | Operator | CI activated with protected environments per role and schedules in America/New_York | CI configuration lint, first live run status, a week of window minutes (A71, A81, A147) |
| OPT-01 | Owner | CP-SAT proposer enabled after a shadow run | Shadow comparison report |
| OPT-02 | Owner + security | BCAI explanation provider (OD-18) | Provider contract, credential reference, A66/A67 |
| OPT-03 | Owner | Read-only MCP endpoint | Persona grants, catalog review |
| OPT-04 | Owner | Economic curves beyond `LINEAR_DAILY` | Policy revision with owner authority |
| OPT-05 | Owner + HR/labor relations | Gridiron player cards (OD-19) | Adopted card policy; `gridiron` revision; A92 |
| OPT-06 | Owner + HR/labor relations | Scoring proposals SP-B1 … SP-B3 decided (OD-21a/b/c) on the lab's decision report | OD-21 rows decided in `04`; each approved item applied through the adoption steps of `15` §6 in a new grading revision at a period boundary, acceptance re-recorded (L-40) |

A gate is `open`, `in_progress`, `closed` (with an evidence path that exists and a date) or `not_applicable` (with the owner's
reason). The release script refuses a production deployment while any mandatory gate (LG-xx) is open (`GATE_OPEN`).

## 7. SQL Server objects

Every table, view, procedure, trigger and role in `docs/sql/` is installed by `tools/verify_sql_server.sh` on a fresh database and
exercised by `tests/sql/` (repository contract tests for every repository interface; grant tests for every role — positive and
negative; immutability trigger tests for every append-only table; head-version race tests for every versioned head; retention
procedure tests). The release checklist's database section uses the migration runner: `migrate --dry-run --catalog live` (expect
only PENDING), `migrate --emit-dir install-bundle` (review `MANIFEST.json` and its SHA-256), `migrate --apply --installer <subject>
--confirm-manifest <sha>` by a DBA, then the generated grants, then one login per role.

## 8. Failure behavior and reason codes

| Code | Meaning |
| --- | --- |
| `CASE_NOT_RUN` | A catalog case has no receipt in this run |
| `REQUIREMENT_PARTIAL` | A caller path of the rule is not covered by a test |
| `REVIEW_EXISTS` | The chosen `NNN` already has an artifact (choose the next) |
| `REVIEW_HASH_MISMATCH` | `--verify` found a changed bound hash |
| `GATE_OPEN` | A live gate lacks evidence; deployment refused by the release script |
| `SBOM_STALE`, `AUDIT_FINDING_OPEN` | Supply-chain evidence missing or findings unresolved |

## 9. Tests to write

| Test | GIVEN / WHEN / THEN | Case |
| --- | --- | --- |
| `tests/release/test_acceptance_runner.py::test_every_catalog_case_judged` | GIVEN the catalog and this run's receipts THEN every case id has a status and none is `NOT_RUN` | all |
| `::test_register_covers_catalog` | GIVEN `focus/release/case_register.json` (§6.6) and the catalog THEN every catalog case has an evidence kind and a live gate (or `—`), and the register has no case the catalog lacks | all |
| `::test_gate_register_complete` | GIVEN `focus/release/gates.py` THEN LG-01…LG-13 and OPT-01…OPT-05 exist with owner, action and evidence fields; a gate cannot be `closed` without an evidence path | — |
| `::test_requirement_partial_when_caller_path_uncovered` | GIVEN a synthetic catalog where one caller path lacks a test THEN `PARTIAL` | — |
| `tests/release/test_fresh_environment.py::test_documented_commands_complete` (nightly) | Run §6.2 in a temp dir; every command exits as documented; demo-run rerun byte-identical | A72 |
| `tests/release/test_review.py::test_never_overwrites_and_verify_matches` | Create review 001 then 002; 001 unchanged; `--verify 002` matches; change a file → mismatch | A72 |
| `tests/sql/test_port_sql_repository.py` (marked `sql`) | The integration suite with `FOCUS_REPOSITORY=sql` on SQL Server 2022 seeded from fixtures passes | A100 |
| `tests/sql/test_grants.py::test_each_role_exactly_its_rights` | Positive and negative grant checks for every role | A89, A98 |
| `tests/release/test_rollback_rehearsal.py::test_previous_commit_keeps_heads_and_signatures` | Deploy previous commit in a sandbox, heads/signatures unchanged, verify matches; restore from backup and re-verify signatures and content hashes | A145 |
| `tests/release/test_deploy_artifacts.py::test_manifests_are_least_privilege` | Tanzu web memory ≥ 1536M; health endpoint `/health/live`; no signing key variable in web/worker manifests; Connect env template has no secret values | — |
| `tests/release/test_security_headers.py` | Every non-static response has `Cache-Control: no-store`, CSP self-only, `X-Content-Type-Options: nosniff` | A68 |

## 10. Lessons from the first build

1. **Acceptance from receipts, not memory.** The first build judged A01–A72 from per-test receipts with bound hashes — keep that,
   and add caller-path coverage so a rule enforced in the seed but not in repair cannot pass.
2. **Its reviews predated every owner decision from 2026-10-31 on**, and its acceptance figures (e.g. demonstration scores) came
   from a superseded formula. Re-run acceptance after every owner decision; reviews bind exact hashes so staleness is visible.
3. **Every live gate was open at the end**: schema not installed, repository adapter pending, grant gaps, producers missing,
   approvals missing. This rebuild closes the engineering gates locally (schema installed and tested on SQL Server 2022, SQL
   repository, grants tested) and leaves only environment and owner gates, each with an owner.
4. **Deployment sizing was wrong in one manifest** (web 1 GB vs ≥ 1.5 GB measured need). Test the manifests.
5. **CI syntax was never validated** (job-level `when` beside `rules`). Lint CI configuration in CI.
6. **Rollback was rehearsed only on fixtures.** Rehearse on non-production SQL Server with real role logins before cutover.

## 11. Acceptance gate

```bash
pytest -q -p focus.release.receipts tests                       # full suite with receipts (UI included)
SQLCMD=... FOCUS_VERIFY_PASSWORD=... tools/verify_sql_server.sh && FOCUS_REPOSITORY=sql pytest -q -m sql tests
python -m focus.cli acceptance --out evidence/31
python -m focus.cli review --acceptance evidence/31/acceptance.json --reviewer "<name>" --kind IMPLEMENTER_SELF_CHECK
python -m focus.cli review --verify <NNN>
cyclonedx-py environment -o security/SBOM.cdx.json && pip-audit -r requirements.lock -f json -o security/pip-audit.json
```

Expected: acceptance summary with zero `FAIL`/`NOT_RUN`/`PARTIAL` (or each listed with its owning stage and reason), review
written and verified, SBOM and audit produced, fresh-environment transcript and rehearsal logs in `evidence/31/`. Update
`STATUS.json` for stage 31 and write the final `evidence/31/REPORT.md`: what is verified locally, what is verified live (if any),
every open gate with its owner, every open owner decision with the default in force. Then present the application, the evidence and
the exact remaining external actions to the owner.

## 12. Do not

- Do not count historical test results or a test that compares a helper to itself.
- Do not mark a requirement PASS while a caller path is untested.
- Do not overwrite review artifacts or let a review bind stale hashes.
- Do not deploy, apply DDL, change grants, rotate keys or activate schedules without that environment's authority.
- Do not put signing material or secret values in any manifest, template, log or artifact.
- Do not call the application live-ready while any mandatory live gate is open — say exactly which and whose it is.

## 13. Hand-off

This is the last stage. The hand-off is to the owner and the operators: the verified application, `ACCEPTANCE.md`,
`TRACEABILITY.md`, the review artifacts, `RELEASE_CHECKLIST.md` with the live gate register, `CUTOVER_PLAN.md`, `RUNBOOKS.md`,
`OPERATOR_GUIDE.md`, the user guides, the security evidence and the list of open owner decisions with their defaults. Future changes
start again at the stage that owns the rule, with its tests, and end with this stage's acceptance run.
