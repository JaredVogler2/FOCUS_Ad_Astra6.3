# Prompt 01 — Program setup, toolchain, execution register and policy registry

> Stage 01 of 31 · Needs: 00 · Produces: the application repository skeleton (Python 3.12 package `focus`), the execution
> register (`STATUS.json`, `PROGRESS.md`, `ROOTS.md`, `DECISIONS.md`, `BUILD_PLAN.md`), the policy loader with semantic and
> content hashes, the CLI skeleton, import-safety checks and the CI skeleton · Requirement IDs: C59, C60, C70 (groundwork),
> C44 (policy support) · Acceptance cases: A02 (groundwork), A72 (groundwork), A144

## 1. Why this stage matters

Everything later depends on three things being right from the first commit: **one place for every number** (the policy
registry), **one honest record of progress** (the execution register), and **a package that is safe to import** (no database,
file write, solver or network action on import). The first build kept its constants in one policy file but put grading values
inside the planning hash — so changing a grade band would have invalidated the accepted incumbent plan and forced a full solve —
and it hashed values without their references, so corrections to decision texts were invisible. Its settings were read from the
environment in places outside the allowlist. This stage fixes all of that before any domain code exists.

## 2. Read first

| File | Sections | Why |
| --- | --- | --- |
| `AGENTS.md` | all | The three jobs, non-negotiables, progress-file protocol |
| `prompts/README.md` | all | Stage list, gates, the template every prompt follows |
| `docs/reference/02_ARCHITECTURE.md` | §1–§3, §6 | Process roles, the module map you are scaffolding, repository protocol |
| `docs/reference/03_POLICY_REGISTRY.md` | all | Every key, authority labels, bundles, hashing rules, environment settings |
| `fixtures/policies/*.json` | all four files | The reference bundles you load and test against |
| `docs/reference/10_PIPELINE_AND_OPERATIONS.md` | §6 (CLI), §7 (CI) | CLI conventions and CI jobs you skeleton now |
| `docs/reference/04_DECISIONS_AND_LESSONS.md` | D-01, D-02, D-06, D-15, R-01…R-15 | Decisions this stage implements |
| `docs/sql/00_SCHEMA_GUIDE.md` | §1, §3, §4 | Id conventions (`PREFIX-<sha256>`) that the codec in stage 02 will implement |
| `docs/reference/13_ACCEPTANCE_CATALOG.md` | Part 1 | Requirement ids you will tag in `DECISIONS.md` |

## 3. Inputs you can rely on

- Stage 00 produced `docs/execution/PROGRESS.md` with the owner's requirements and your self-check answers. If it does not
  exist, stop and run stage 00 first.
- This specification repository (read-only for you): `schema/`, `tools/schema_tool.py`, `tools/verify_sql_server.sh`,
  `sql/ddl/`, `sql/programmability/`, `fixtures/policies/`, `fixtures/economics/`, `docs/`, `prompts/`.

## 4. Deliverables

Create the application in **APP_ROOT** — an empty directory the operator chose (default: a new repository named `focus-app`).
Record the absolute path once in `docs/execution/ROOTS.md`. Never write into the specification repository.

```
APP_ROOT/
  pyproject.toml            # name "focus", version "1.0.0", requires-python ">=3.12", console script focus = focus.cli:main
  requirements.lock         # exact pinned versions of every runtime + verify + dev dependency, generated and recorded
  README.md                 # what it is, local setup (POSIX + Windows), how to run the demo, links to docs/
  .gitignore                # .venv, __pycache__, fixtures/runtime/, runtime/, evidence/**/tmp, *.pyc, .env
  .env.example              # FOCUS_* names with safe placeholder values only (no secret values, ever)
  app.py                    # app = create_app() — import-safe; guarded __main__ calls the serve command
  focus/__init__.py         # __version__ only
  focus/config.py           # Settings (immutable, allowlisted FOCUS_* names from 03 §7), Secret wrapper, parse errors
  focus/policy.py           # Policy bundles: load, validate, semantic/content hash, typed getters, overrides, live gaps
  focus/cli.py              # python -m focus.cli <command>; JSON results; exit codes; lazy handler registry
  focus/<every package in 02 §3>/__init__.py   # empty packages so later stages only add modules
  schema/ tools/schema_tool.py tools/verify_sql_server.sh sql/   # copied unchanged from the spec repository (SHA-256 in ROOTS.md)
  fixtures/policies/*.json fixtures/economics/*.csv              # copied unchanged (SHA-256 in ROOTS.md)
  tools/check_imports.py    # import-safety checker (§6.4)
  docs/execution/STATUS.json  docs/execution/PROGRESS.md  docs/execution/ROOTS.md
  docs/execution/DECISIONS.md docs/execution/BUILD_PLAN.md
  evidence/01/REPORT.md
  tests/unit/test_policy_registry.py tests/unit/test_settings.py tests/unit/test_cli_contract.py tests/unit/test_import_safety.py
  .gitlab-ci.yml  .github/workflows/ci.yml                        # skeleton jobs: lint_imports, schema, unit_integration
```

**Dependencies (`pyproject.toml`).** Runtime: `Flask>=3.1,<4`, `waitress>=3,<4`, `pyodbc>=5.1,<6`, `tzdata>=2025.2`,
`PyYAML>=6,<7`. Extras: `pymssql = ["pymssql>=2.3,<3"]` (supported alternative driver, R-10); `verify = ["pytest>=8,<10",
"playwright>=1.50,<2"]`; `solver = ["ortools>=9.12,<10"]`; `dev = ["ruff>=0.6"]`. No NumPy/SciPy/pandas in the runtime. Resolve and
lock exact versions in your environment; record Python and package versions in `ROOTS.md`. Never promise an untested version.

**Functions and classes (exact names).**

```python
# focus/policy.py
class PolicyError(Exception): code: str            # POLICY_INVALID | POLICY_INCOMPLETE | POLICY_UNKNOWN_KEY | POLICY_LIVE_GAP
@dataclass(frozen=True)
class PolicyValue: value: Any; unit: str; authority: str; ref: str
@dataclass(frozen=True)
class Policy:
    policy_key: str; revision: int; scope: str; mode: str; purpose: str
    values: Mapping[str, PolicyValue]               # merged parts (rebuild-v1 + shift-fixture-v1)
    open_decisions: tuple[OpenDecision, ...]; decided_decisions: tuple[DecidedDecision, ...]
    semantic_sha: str                               # SHA-256 of canonical {policy_key, revision, scope, mode, purpose, values:{k:{value,unit,authority}}}
    content_sha: str                                # SHA-256 of the whole canonical merged document
    policy_id: str                                  # "POL-" + semantic_sha  (the id plans and evaluations bind)
    def int(self, key) -> int; def decimal(self, key) -> Decimal; def str(self, key) -> str
    def bool(self, key) -> bool; def seq(self, key) -> tuple; def map(self, key) -> Mapping; def raw(self, key) -> PolicyValue
    def with_overrides(self, overrides: Mapping[str, Any]) -> "Policy"   # only TOGGLEABLE_KEYS; new revision, new hashes
    def live_gaps(self) -> list[ReadinessGapSpec]  # one POLICY-scope gap per open decision (code = decision id) + its effect text
def load_policy(app_root: Path, policy_id: str) -> Policy          # reads fixtures/policies/<file>.json (+ includes)
def load_policy_set(settings) -> PolicySet                          # planning, grading, gridiron bundles (independent hashes)
TOGGLEABLE_KEYS = frozenset({"duration.default_statistic"})
REQUIRED_KEYS: dict[str, frozenset[str]]                            # per policy_key; every key listed in 03_POLICY_REGISTRY.md
```

```python
# focus/config.py
@dataclass(frozen=True) class Secret: _value: str; def reveal(self) -> str; __repr__ returns "Secret(***)"
@dataclass(frozen=True) class Settings: ...one typed field per FOCUS_* setting in 03 §7...
def load_settings(environ: Mapping[str, str] | None = None) -> Settings   # never reads os.environ elsewhere in the package
def public_view(settings) -> dict                                          # no secrets; 'configured'/'absent' flags only
```

```python
# focus/cli.py
COMMANDS: dict[str, str]   # command -> "module:function" (lazy import); later stages register more
def main(argv: list[str] | None = None) -> int   # prints exactly one JSON object; exit 0/1/2/3 per 10 §6
```

Commands implemented now: `status [--init]`, `policy show|verify|diff`, `preflight --role <role>` (checks available now:
interpreter is CPython 3.12.x, settings parse, ignored settings, policy bundles verify; later stages add checks).

## 5. Rules

1. **MUST** make `import focus`, `import app` and `import focus.cli` side-effect free: no database connection, file write,
   network call, solver import, thread start or port action (C59 groundwork, A01/A02 groundwork).
2. **MUST** read every constant from the active policy revision; a literal number in rule code is a defect unless it is a unit
   conversion (60, 1440), a structural constant named in a reference document, or an engine constant listed in
   `03_POLICY_REGISTRY.md` §3 "Engine constants" (changed only with a new algorithm version) (C70 groundwork).
3. **MUST** keep three independent bundles — planning (`rebuild-v1` + part `shift-fixture-v1`), grading (`grading-demo-v1`),
   Gridiron (`gridiron-v1`) — each with its own `policy_id`, semantic hash and content hash (A144).
4. **MUST** refuse a bundle with duplicate keys, an unknown authority label, a missing required key, a non-finite number, a float
   where a ratio is meant (ratios are decimal strings, e.g. `"0.80"`), an unknown top-level field or a key that is not in the
   registry (`POLICY_INVALID`, `POLICY_INCOMPLETE`, `POLICY_UNKNOWN_KEY`).
5. **MUST** compute the semantic hash over `{policy_key, revision, scope, mode, purpose, values{key:{value, unit, authority}}}`
   and the content hash over the whole canonical merged document (§6.5); `policy_id = "POL-" + semantic_sha` (C60). The golden
   vectors of §6.6 are a unit test.
6. **MUST** allow only `duration.default_statistic` to be overridden at run time, producing a new revision and new hashes; every
   other change is a new bundle revision committed to the repository.
7. **MUST** expose `Policy.live_gaps()` returning one gap per open decision with code = decision id, scope `POLICY`, the effect
   text from the bundle; stage 06 raises them on every live snapshot (C44 support).
8. **MUST** read `FOCUS_*` environment names only in `focus/config.py`, only from the allowlist in `03_POLICY_REGISTRY.md` §7; any
   other `FOCUS_*` name is ignored and listed by `preflight` (`settings.ignored`) — the first build read two settings elsewhere.
9. **MUST** wrap secrets (`FOCUS_SQL_PASSWORD`, `FOCUS_SESSION_SECRET`, `FOCUS_SIGN_KEY_REF`, `FOCUS_BCAI_CREDENTIAL_REF`) so they are
   never printed, logged, serialized or returned; `.env.example` contains placeholders only.
10. **MUST** copy `schema/`, `tools/schema_tool.py`, `tools/verify_sql_server.sh`, `sql/`, `fixtures/policies/`, `fixtures/economics/`
    from the specification repository unchanged and record each file's SHA-256 in `ROOTS.md`; from now on the application repository
    owns them and `python tools/schema_tool.py generate --check` runs in CI (C59).
11. **MUST** keep `STATUS.json` truthful: statuses `not_started | in_progress | implemented | fixture_verified | live_verified |
    blocked_live`; never mark `fixture_verified` without the stage's tests and cases observed; never claim an install, deployment,
    signature, acceptance or review that did not happen.
12. **MUST** print exactly one JSON object per CLI command with `schema_version`, `command`, `status`; exit 0 for
    ok/completed/served, 1 for error/blocked/busy, 2 for invalid, 3 for unavailable.
13. **MUST NOT** add a dependency that is not in §4 without recording why in `DECISIONS.md` (A-decision) and updating the lock.
14. **SHOULD** run `ruff check` in CI with the default rule set plus import sorting; failures block merge.

## 6. Algorithms and data flow

### 6.1 Policy loading

```
load_policy(app_root, policy_id):
    root = read_json(fixtures/policies/<file for policy_id>)          # strict decoder: duplicate keys / NaN refused
    check root.type == "PolicyFile" and root.schema_version == 2
    parts = [read_json(p) for p in root.includes]                      # each part has policy_key == root.policy_key
    values = merge(root.values, *[p.values for p in parts])            # a key defined twice -> POLICY_INVALID
    for k, v in values: check v has exactly {value, unit, authority, ref}; authority in AUTHORITIES; ratio/units well-typed
    check REQUIRED_KEYS[root.policy_key] <= values.keys() and values.keys() <= REGISTRY_KEYS[root.policy_key]
    semantic = canonical({policy_key, revision, scope, mode, purpose, values: {k: {value, unit, authority}}})
    content  = canonical(merged document incl. refs, notes, open_decisions, decided_decisions)
    return Policy(..., semantic_sha=sha256(semantic), content_sha=sha256(content), policy_id="POL-"+sha256(semantic))
```

Canonical JSON is the one in stage 02 (sorted keys, compact separators, UTF-8, `allow_nan=False`, decimals as strings). Until
stage 02 lands, implement it in `focus/codec.py` minimally and let stage 02 extend it — never two encoders.

### 6.2 Registry page check

`tests/unit/test_policy_registry.py` parses the markdown tables in `docs/reference/03_POLICY_REGISTRY.md` (copied into
`docs/reference/` of the app or read from the spec path recorded in `ROOTS.md`) and asserts equality of key, value (JSON),
unit, authority and ref with the bundles. A drift fails the build.

### 6.3 Execution register

`STATUS.json` (written by `status --init`, updated at every stage end):

```json
{"schema_version": 1, "app_root": "<absolute>", "spec_repository_sha": "<git sha of the spec repo>",
 "stages": {"00": {"status": "fixture_verified", "fixture_verified": true, "live_verified": false,
                   "changed_paths": [], "interfaces": [], "case_results": [{"case": "A..", "expected": "..", "observed": "..", "pass": true}],
                   "commands": [{"cmd": "..", "exit": 0}], "evidence": ["evidence/00/REPORT.md"], "remaining_gaps": []},
            "01": {"status": "in_progress", ...}, "...": {}, "31": {"status": "not_started"}}}
```

`PROGRESS.md` sections: *Owner requirements (verbatim, dated)*, *Current stage*, *Done*, *Measured*, *Blocked (on whom)*, *Next*.
`DECISIONS.md` records app-level decisions as `A-NN` with date, context, decision, alternatives, consequences, and links to the
specification's D-/OD-/DEC-/R- ids it implements. `BUILD_PLAN.md` lists the 32 stages, dependencies and the external actions
that need environment authority (SQL install, keys, deployment), each with its gate.

### 6.4 Import safety (`tools/check_imports.py`)

Run `python -X importtime -c "import focus, app, focus.cli"` in a subprocess with: a fake `pyodbc`/`pymssql`/`ortools`/`playwright`
that raises on import (proves optional/lazy imports), `sys.setprofile` or audit hooks (`sys.addaudithook`) that fail on
`open` for write, `socket.connect`, `subprocess.Popen`, thread start; assert the imported modules are all under `focus/` or the
standard library or Flask/Werkzeug/Jinja; no `sys.path` mutation. Output one JSON result; exit 1 on any violation.

### 6.5 Bundle file format (`PolicyFile`, schema version 2)

| Field | Type | Rule |
| --- | --- | --- |
| `schema_version` | integer | Exactly 2 |
| `type` | string | Exactly `"PolicyFile"` |
| `policy_key` | string | Bundle name (`rebuild-v1`, `grading-demo-v1`, `gridiron-v1`); a part carries its root's key |
| `part` | string | Only in part files (e.g. `"shift-fixture-v1"`); absent in roots |
| `revision` | integer ≥ 1 | Any change of any byte is a new revision |
| `scope` | string | `DEMO` for fixtures; a business scope key for live revisions |
| `mode` | enum | `fixture` or `live`; a live process refuses a `fixture` bundle unless the readiness gaps say so |
| `purpose` | enum | `ALL` (planning), `GRADING`, `GRIDIRON` |
| `effective_from_utc`, `effective_to_utc` | RFC 3339 / null | Map to `focus.Policy.EffectiveFromUtc/ToUtc` |
| `includes` | list of file names | Roots only; parts never include; order is significant for the content hash |
| `note` | string | Free text (content hash only) |
| `values` | object | `key → {value, unit, authority, ref}`; exactly these four fields |
| `open_decisions` | list (roots only) | `{id, topic, keys[], fixture_choice, live_effect}`; every key listed must exist in the merged `values` with authority `open_decision` |
| `decided_decisions` | list (roots only) | `{id, decision, decided_by, decided_on, policy_key}` |
| `authority_legend` | object (roots only) | The six labels → meaning; an unknown label anywhere is `POLICY_INVALID` |

Value typing: integers are JSON integers (never `true`/`false`, never `2.0`); exact ratios and money are decimal strings matching
`^-?[0-9]+(\.[0-9]+)?$`; lists are JSON arrays (read as tuples); maps are JSON objects (read as read-only mappings, e.g.
`optimizer.budget_seconds_by_purpose = {"EXECUTABLE": 30, "FORECAST": 30}`); enums are strings. The **merged document** used for
the content hash is the root object with `values` replaced by the merged values and one added field `parts` = the part objects
without their `values`, in `includes` order (`[]` when there are none).

### 6.6 Golden hash vectors (put them in `tests/unit/test_policy_registry.py`)

A two-key bundle `example-v1` (`revision` 1, `scope` `DEMO`, `mode` `fixture`, `purpose` `ALL`, `includes` `[]`, `note`
`"Golden vector."`, `open_decisions` and `decided_decisions` empty) with `due.grace_days = {value 2, unit "days", authority
"owner_decision", ref "OD-06; D-31"}` and `score.attainment_weight = {value "0.80", unit "ratio", authority "owner_decision",
ref "D-27"}`. Its canonical semantic document is exactly:

```
{"mode":"fixture","policy_key":"example-v1","purpose":"ALL","revision":1,"scope":"DEMO","values":{"due.grace_days":{"authority":"owner_decision","unit":"days","value":2},"score.attainment_weight":{"authority":"owner_decision","unit":"ratio","value":"0.80"}}}
```

| Variant | Semantic SHA-256 | Content SHA-256 |
| --- | --- | --- |
| As above | `29b3c9dbf6e5a135f99962ab5ec0e2c6ea37ece94c8df982271281088bf94f82` | `fddb7074b22c92e71947a20774a5766a92b55d5966d75c4b547e6d7f480c4746` |
| `ref` of `due.grace_days` → `"OD-06; D-31 (corrected)"` | unchanged (`29b3c9db…`) | `483a523e1d3aa076dc52469fc6b058ad308c681197ab4ab4a3564dcd624b0ae3` |
| `score.attainment_weight` value → `"0.75"` | `599685d7d261f7a26eb1e03f3ecff9b4f7cc4a0851c484b433dedfc3f7c948da` | changed |

So `policy_id = "POL-29b3c9dbf6e5a135f99962ab5ec0e2c6ea37ece94c8df982271281088bf94f82"`. The canonical encoder is stage 02's
(UTF-8, `sort_keys=True`, `separators=(",", ":")`, `ensure_ascii=False`, `allow_nan=False`); the example is ASCII-only, so the
vectors hold for any correct implementation.

### 6.7 Typed getters

`int(key)` refuses booleans, floats and strings; `decimal(key)` accepts only decimal strings (returns `Decimal`) and refuses
floats; `str`, `bool`, `seq` (tuple), `map` (`MappingProxyType`) check the JSON type; every getter raises `POLICY_UNKNOWN_KEY`
for a key outside the bundle and `POLICY_TYPE_MISMATCH` for a wrong type. `raw(key)` returns the `PolicyValue` (value, unit,
authority, ref) for receipts and the registry page. Fallback rules belong to the consumer, never to `Policy` — e.g. the
scheduler reads `map("optimizer.budget_seconds_by_purpose").get(purpose)` and, only when the purpose is absent, `int(
"optimizer.budget_seconds")`, and records which one it used in the receipt.

## 7. SQL Server objects

None are written in this stage. The bundles you load are later stored as rows of `focus.Policy`
([`docs/sql/03_focus_control.md`](../docs/sql/03_focus_control.md)) by stage 04: `PolicyId = policy_id` (semantic),
`PolicyKey`, `Revision`, `ScopeKey`, `Purpose` (`ALL`, `GRADING`, `GRIDIRON`), `Status` (`DEMONSTRATION` | `OFFICIAL` with
`ApprovalRef`), `EffectiveFromUtc/ToUtc`, `ContentSha = content_sha`, `Payload` = canonical merged document. Design the `Policy`
object so that mapping is direct. If the installed schema still lacks `GRIDIRON` in `CK_Policy_Purpose` or describes `PolicyId`
as a content hash, stop and report the conflict (file and line) — do not work around it.

## 8. Failure behavior and reason codes

| Code | When | Effect |
| --- | --- | --- |
| `POLICY_INVALID` | Malformed bundle, duplicate key, unknown authority, float ratio, unknown field | CLI exit 2; app refuses to start in live mode |
| `POLICY_INCOMPLETE` | Required key missing | exit 2 |
| `POLICY_UNKNOWN_KEY` | Key not in the registry | exit 2 |
| `POLICY_NOT_TOGGLEABLE` | Override of a non-toggleable key | exit 2 |
| `POLICY_TYPE_MISMATCH` | A getter's JSON type check failed (e.g. a float where a decimal string is required) | exit 2 |
| `POLICY_MODE_MISMATCH` | A `fixture` bundle loaded by a live process without the matching readiness gaps | live start refused |
| `SETTINGS_INVALID` (`BAD_CHOICE`, `BAD_INT`, `APP_ROOT_MISSING`, `BAD_JSON`) | Settings parse failure | exit 2 |
| `INTERPRETER_UNSUPPORTED` | Not CPython 3.12.x | preflight FAIL |
| `COMMAND_UNAVAILABLE` | Handler import failed | exit 3 |

## 9. Tests to write

| Test | GIVEN / WHEN / THEN | Case |
| --- | --- | --- |
| `test_policy_registry.py::test_registry_page_matches_bundles` | GIVEN the four bundles and the registry page WHEN parsed THEN every row matches value, unit, authority, ref | A144 |
| `::test_every_required_key_present` | GIVEN each bundle minus one required key WHEN loaded THEN `POLICY_INCOMPLETE` names the key | — |
| `::test_grading_change_keeps_planning_hash` | GIVEN `grading-demo-v1` with `score.bands` changed WHEN all bundles load THEN `rebuild-v1.semantic_sha` is unchanged and `grading-demo-v1.semantic_sha` changed | A144 |
| `::test_ref_edit_changes_content_not_semantic_hash` | GIVEN a `ref` text edit WHEN loaded THEN content hash changes, semantic hash does not | A144 |
| `::test_float_ratio_refused` | GIVEN `score.attainment_weight` = 0.8 (float) THEN `POLICY_INVALID` | — |
| `::test_only_duration_statistic_toggles` | WHEN `with_overrides({"duration.default_statistic": "P90"})` THEN new revision + new `policy_id`; overriding `qa.final_minutes` → `POLICY_NOT_TOGGLEABLE` | A18 groundwork |
| `::test_live_gaps_one_per_open_decision` | GIVEN the planning bundle WHEN `live_gaps()` THEN exactly the open decision ids of its `open_decisions` list, scope POLICY | C44 |
| `::test_golden_hash_vectors` | GIVEN the `example-v1` document of §6.6 and its two variants THEN the semantic and content SHA-256 values equal the table exactly | A144 |
| `::test_merged_document_includes_part_headers` | GIVEN `rebuild-v1` WHEN the part's `note` changes THEN only the content hash changes; a part `values` change changes the semantic hash | A144 |
| `::test_engine_constants_are_not_policy_keys` | THEN none of `COD_STEP_MINUTES`, `LONG_WAIT_MINUTES`, `LONG_WAIT_FOCUS`, `SPECULATION`, `RESOURCE_REASONS` (any case, dotted or not) is a key of any bundle | — |
| `::test_map_and_decimal_getters` | `map("optimizer.budget_seconds_by_purpose")["EXECUTABLE"] == 30`; `decimal("optimizer.first_pass_budget_share") == Decimal("0.5")`; `int("optimizer.first_pass_budget_share")` → `POLICY_TYPE_MISMATCH` | — |
| `::test_open_decision_keys_are_labeled` | THEN every key in every `open_decisions[].keys` has authority `open_decision` and every `open_decision` value is listed by exactly one decision | C44 |
| `::test_owner_values_exact` | THEN `pipeline.pre_shift_budget_minutes` = 20 (owner_decision D-28), `score.attainment_weight` = "0.80" (D-27), `due.grace_days` = 2 (OD-06/D-31), `economics.cap_policy` = "EXPLICIT_ONLY" (D-31), `objective.order` equals the six levels in order | — |
| `test_settings.py::test_only_allowlisted_names_read` | GIVEN env with `FOCUS_UNKNOWN=1` WHEN settings load THEN it is ignored and listed; no module other than `focus/config.py` reads `os.environ` (static scan) | — |
| `::test_secrets_never_rendered` | WHEN `repr(settings)`, `public_view(settings)`, `json.dumps(public_view)` THEN no secret value appears | — |
| `test_cli_contract.py::test_one_json_object_and_exit_codes` | WHEN each implemented command runs with valid/invalid/unavailable inputs THEN one JSON object, exit 0/2/3 respectively | — |
| `test_import_safety.py::test_import_is_side_effect_free` | WHEN `tools/check_imports.py` runs THEN status ok, no write/socket/thread/subprocess, optional packages not imported | A02 |
| `::test_status_init_is_idempotent` | WHEN `status --init` runs twice THEN the second run changes nothing (byte-identical files) | A72 groundwork |

## 10. Lessons from the first build

1. **Grading inside the planning hash coupled unrelated decisions.** A grade-band change would have changed the plan's policy hash
   and broken incumbent compatibility (forcing a full solve and losing commitment defense). Keep bundles independent.
2. **Refs outside the hash hid corrections.** Correcting an out-of-date live-effect text changed nothing anyone could detect. The
   content hash now covers it; the semantic hash keeps behavior identity stable.
3. **The due date reused the recognition grace key.** The first build computed the delivery due from `gate.proxy_grace_days`;
   the rebuild has `due.grace_days` (owner decision) so recognition tuning can never move a due date.
4. **Settings leaked outside the allowlist** (`FOCUS_DISPLAY_CACHE_MB`, `FOCUS_SIM_DB` read via `os.environ`; CI variables triggered
   warnings in every job). Every name is a `Settings` field now.
5. **A missing policy key silently fell back** (`planning.default_mode` → `"full"`). Required keys have no fallback.
6. **Never claim what did not happen.** The first build's documents were careful to label migrations "proposed, not executed";
   keep that honesty in `STATUS.json` and every report.
7. **A key name is an interface.** Renaming a key without updating every consumer leaves two names for one number. A rename is a
   new key, a crosswalk row in `03_POLICY_REGISTRY.md` §8 and every consumer changed in the same revision — or keep the old name
   (as the rebuild does for `planning.cutoff_lead_minutes`).
8. **Algorithm constants are not policy.** Making a decoder constant configurable invites tuning to one fleet (D-32); the
   registry lists engine constants separately and the registry test refuses them as keys.

## 11. Acceptance gate

```bash
python -m venv .venv && . .venv/bin/activate          # Windows: .venv\Scripts\activate
pip install -e ".[verify,dev]" -c requirements.lock
python tools/check_imports.py
python tools/schema_tool.py generate --check
python -m focus.cli policy verify --policy rebuild-v1
python -m focus.cli policy verify --policy grading-demo-v1
python -m focus.cli policy verify --policy gridiron-v1
python -m focus.cli status --init && python -m focus.cli status
python -m focus.cli preflight --role web
pytest -q tests/unit
```

Expected: every command exits 0 (preflight may WARN for the ephemeral session secret in fixture mode); `policy verify` prints the
three `policy_id`s and semantic/content hashes; tests green. Save the outputs to `evidence/01/` and write `evidence/01/REPORT.md`
(changed paths, commands with exit codes, policy ids and hashes, case results, gaps). Set stage 01 to `fixture_verified` in
`STATUS.json` only when all of this holds.

## 12. Do not

- Do not hard-code a number from a prompt or a document in rule code — read the policy.
- Do not merge the grading or Gridiron bundles into the planning bundle.
- Do not read `os.environ` outside `focus/config.py`.
- Do not write into the specification repository or edit the copied schema/policy files without a recorded decision.
- Do not install optional packages at import time or make them required.
- Do not start the web server, open SQL or create runtime directories during import or tests that did not ask for it.

## 13. Hand-off to the next stage

Stage 02 builds the canonical domain on top of: `focus/codec.py` (the one canonical encoder — extend, do not duplicate),
`focus/policy.py` (`Policy`, `policy_id`, typed getters), `focus/config.py` (`Settings`), `focus/cli.py` (`COMMANDS`), the
execution register, and CI running import safety, the schema check and unit tests. Stage 04 will persist `Policy` rows; stage 06
will raise `Policy.live_gaps()` on every live snapshot.
