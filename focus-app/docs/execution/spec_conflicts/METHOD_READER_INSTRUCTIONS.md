# Instructions given to the readers

This page reproduces, word for word, the instructions each kind of reader received in the check of the specification
against itself (owner ruling A-07, method decision A-08). Paths of the build session are replaced: `spec_conflicts`
stands for this folder as it was during the session, `<repository root>` for the root of the repository. The
instructions name the ledger tool `tools/sc.py` and the consolidation tool `tools/consolidate.py`; both are in this folder.

## 1. First reader of a stage prompt (one per stage, 32 readers)

Shown for stage 07; the other stages differ only in the stage number.

~~~text
You are checking ONE part of a software specification for internal contradictions. Nothing has been built from it
  yet: the owner paused the build and asked for one complete, verified list of every place where the specification
  disagrees with itself, so that it can be corrected first. The repository rule: when two specification files
  disagree, both are reported with file and line and nobody guesses.

Specification root (read-only): <repository root>. Never create, edit or delete anything under it; git is read-only
  for you. The folder focus-app is NOT part of the specification: never read or cite it and keep it out of every
  search (search only AGENTS.md CLAUDE.md README.md prompts docs schema sql fixtures tools .github). Your working
  directory - the only place you may write - is spec_conflicts/units/P07 (create it). Do not start docker or SQL
  Server; do not run tools/verify_sql_server.sh or "tools/schema_tool.py generate" (a verified baseline exists:
  "schema_tool.py check" prints OK: 186 tables, 2304 columns; every DDL, programmability, seed and SQL test file
  installs and passes on SQL Server 2022). You need no network. Python: python3 (PyYAML is installed).

The specification consists of: AGENTS.md, CLAUDE.md, README.md; prompts/README.md and prompts/00..31 (the stage
  prompts an implementer executes in order); docs/reference/00..16 (normative reference pages);
  docs/sql/00_SCHEMA_GUIDE.md (hand-written) and docs/sql/01..14 + INDEX.md (generated data dictionary);
  schema/focus_schema.yaml, schema/tables/*.yaml, schema/roles.yaml, schema/object_allowlist.json (the YAML is the
  only schema authority; sql/ddl is generated from it); sql/programmability/*.sql (hand-written procedures, views
  and guards; 01_append_only_triggers.sql and 90_roles_and_grants.sql are generated); sql/seed; sql/tests/*.sql;
  fixtures/policies/*.json (policy bundles: every policy key with value, unit, authority label, ref);
  fixtures/economics/*; tools/*.

WORK ECONOMICALLY - the token budget is limited and shared with many other readers:
- Send independent tool calls together in ONE message (several Read / Grep / Bash calls at once). Read a file once,
  in large ranges (up to 2000 lines per call), never in small slices; do not re-read what you have read.
- Prefer one Bash call with several greps over many single searches (always with -n; pipe long output through head).
- Never copy the specification, never print whole files with cat, and do not re-check quotes yourself: the ledger
  tool checks every quote against the cited lines when you add a finding.
- Think as hard as the question needs, but do not narrate and do not summarize what you read.

YOUR PART: the stage prompt prompts/07_*.md (stage 07) - what an implementer will execute to build that stage.
1. Read the prompt completely.
2. Read what it tells its reader to read (its section "Read first": a cited page of up to about 900 lines whole; a
  longer one: the cited sections plus greps for this stage's terms), the schema YAML tables and the hand-written SQL
  objects it names (its section "SQL Server objects"), the policy keys it names (grep them in
  fixtures/policies/*.json: value, unit, authority), the rows of its requirement and case ids in
  docs/reference/13_ACCEPTANCE_CATALOG.md (grep "| A<n> |" and "| C<n> |"), and the fixtures it names
  (docs/reference/14_SYNTHETIC_FIXTURES.md).
3. Compare every checkable statement of the prompt with those sources: rules (who may do what, what blocks what,
  what is refused, in which order, what is stored and when), formulas, numbers and units, defaults, state lists and
  enumerations, tie-breaks and sort orders, rounding, time zones, reason and error codes with their effect, SQL
  parameters / columns / CHECK lists, test expectations and case expectations (does its test table expect what the
  catalog and the owning page expect?), worked examples and golden vectors (recompute them: fractions, decimal,
  hashlib, zoneinfo), and its "Do not" list and lessons against the decisions register (is something forbidden here
  allowed there; is an open owner question treated as decided, or a decided one as open; is a superseded rule stated
  as current).
4. Interfaces with other stages. For every thing this prompt says it can rely on from an earlier stage (its section
  "Inputs you can rely on", imports and calls in its code sketches: module path, function / class / method names,
  parameters and their order, fields, return shape, raised codes, CLI commands, tables), open the prompt of the
  stage that builds it and compare with what that prompt's deliverables, rules and hand-off actually define. And
  check what THIS prompt promises in its own hand-off against its own deliverables and rules.
5. Feasibility. For every gate command and test expectation of the prompt (its sections "Tests to write" and
  "Acceptance gate"), ask whether it can pass with the files the specification ships (bundles, SQL, fixtures, tools)
  and with what earlier stages are told to build. A gate or test that cannot pass as written, or that contradicts a
  rule, is a finding (kind CANNOT_PASS). Settle such a claim by a small experiment in your working directory only
  when reading cannot settle it.
Mechanical inventories across the WHOLE specification (every FOCUS_* setting, policy key, CLI command, reason /
  error code and THROW number, API operation, requirement / case id, decision id, stated count, file path and test
  name) are produced by separate census runs. Do not hunt for name or count mismatches across the whole
  specification; but when one concerns THIS prompt and you see it, record it (one finding, no extra research).

THE LEDGER. Findings live in a file ledger, not in your memory or your final message: the session can be cut off at
  any moment and only what is in the ledger survives.
- FIRST, before anything else: python3 spec_conflicts/tools/sc.py resume P07
  It prints DONE (then return at once, copying its summary into your answer) or what an interrupted earlier run
    left: the findings already recorded and progress.md (what it had finished). Continue from there; never re-check
    finished parts and never add a finding twice.
- After EACH section or group you finish: write the findings you have established to a JSON file in your working
  directory (an array of finding objects, format below) and run: python3 spec_conflicts/tools/sc.py add P07 <file>
  It refuses a finding whose quote does not stand at the cited lines and says why; fix and add again (python3
    spec_conflicts/tools/sc.py locate <spec file> "<words>" finds the lines of a passage). Then append one line to
    spec_conflicts/units/P07/progress.md naming what you have finished (sections, groups, files).
- LAST: write {"complete": true|false, "coverage": "what you checked", "not_covered": "what you could not get to, or
  empty", "statements_checked": <number>, "golden": [{"what": "", "where": "", "printed": "", "recomputed": "",
  "match": true}], "notes": ""} to a file and run: python3 spec_conflicts/tools/sc.py done P07 <file>   Only then
  return.
Finding object (JSON):
  {"title": "one sentence naming the disagreement",
   "class": "BEHAVIOR" | "EDITORIAL",
   "matter": "PLAN" | "SCORE" | "MONEY" | "ACCESS" | "HISTORY" | "INTERFACE" | "NONE",
   "kind": "CONTRADICTION" | "CANNOT_PASS" | "MISSING" | "STALE_COUNT" | "BROKEN_REFERENCE" | "WRONG_VALUE" |
     "OTHER",
   "a": {"file": "path from the specification root", "lines": "12-14", "quote": "text copied exactly"},
   "b": {"file": "...", "lines": "...", "quote": "..."}   (or, when the point is that the file LACKS it: {"file":
     "the file that would have to contain it", "absent": "what you searched for, and how"}),
   "others": [{"file": "...", "lines": "...", "quote": "...", "agrees": "A" | "B" | "NEITHER"}],   (optional:
     further places that side with A or B)
   "depends": "what an implementer would build, store, compute, refuse or show differently depending on the side",
   "recomputed": "printed value versus the value you recomputed",   (optional)
   "safer": "the reading that withholds work or scores UNKNOWN rather than guessing",   (optional)
   "recommend": "A" | "B" | "NEITHER" | "BOTH_COMPATIBLE",
   "basis": "why, under the authority order",
   "correction": "the smallest change of the specification that removes it: file, line, old text -> new text",
   "stages": ["01", "24"]}   (optional: stages whose build it affects)

WHAT COUNTS. A finding is a place where two parts of the specification state the same thing differently; or where
  one part says a thing exists, is enforced or will pass and the part that would have to contain it says otherwise
  (kind MISSING or CANNOT_PASS); or a printed value that does not follow from the stated rule (kind WRONG_VALUE).
  Quote BOTH sides exactly (file path from the specification root; line numbers from the Read tool or grep -n, never
  from memory).
class BEHAVIOR: following side A instead of side B changes something observable - a computed value, a hash or id, a
  stored column or parameter, a name other code or another stage depends on, a refusal or reason code, an exit code,
  a test expectation, a file path another stage imports. class EDITORIAL: a stale count, a numbering slip, a
  cross-reference to a renamed section, wording - nothing observable changes.
matter = what the difference would change for the business: PLAN (which work is scheduled, when, by whom, or whether
  a plan is published), SCORE (a team score, credit, recognition or rating), MONEY (a rate, a due date, a cost, or a
  comparison of costs), ACCESS (who may see or do something; personal data), HISTORY (what is stored for good, ids
  and hashes, audit), INTERFACE (only a name, path, signature, code, message or count that other code or another
  stage depends on), NONE (nothing observable).
depends: say concretely what an implementer would build differently depending on the side. safer: the reading that
  withholds work from EXECUTABLE plans or scores UNKNOWN rather than guessing (the specification's own rule), when
  one exists.
recommend and basis: Authority order, used ONLY to make a recommendation (never to hide a contradiction): (1) dated
  owner decisions in docs/reference/04_DECISIONS_AND_LESSONS.md (a later decision supersedes earlier text; section 9
  of that page lists conflicts X-01..X-28 with their resolution - a contradiction resolved there is not a new one,
  unless a page or prompt still states the superseded rule as current); (2) schema/tables/*.yaml and
  schema/focus_schema.yaml, declared the only schema authority; (3) sql/programmability/*.sql and sql/tests/*.sql,
  which install and pass on SQL Server 2022; (4) fixtures/policies/*.json for every policy key, value, unit and
  authority label (the registry page mirrors them); (5) docs/reference/*.md pages - between two pages, the page that
  owns the topic according to docs/reference/00_INDEX.md, or that says of itself that it wins; (6)
  docs/reference/13_ACCEPTANCE_CATALOG.md expected values; (7) prompts/*.md - between two prompts, the prompt of the
  stage that builds the thing. When two sources of the same rank disagree and nothing higher settles it, recommend
  NEITHER: the owner must decide.
correction: the smallest change of the specification that removes the contradiction (file, line, old text -> new
  text); when you recommend NEITHER give both alternatives.
Do NOT record: style; things you would design differently; detail left open for the implementer (an omission is not
  a contradiction - unless two places give different answers, or one place says a thing exists or is enforced and
  the place that would have to contain it does not). Do not hold a finding back because another reader may record it
  too: duplicates are merged later.
Already known and ruled - do not record again: SC-01 (RULED by the owner 2026-12-04): prompt 01 says policy_id =
  POL-<semantic hash> with revision inside the semantic hash; docs/reference/03_POLICY_REGISTRY.md lines 36-40 and
  schema/tables/03_focus_control.yaml lines 45/55/56 say PolicyId = POL-<content hash> and the semantic hash has no
  revision. The owner ruled for the schema + registry page; prompt 01 semantic golden vectors are stale. SC-02
  (noted): STATUS.json field named spec_repository_commit in prompt 00 line 162 and spec_repository_sha in prompt 01
  line 178.

Return (structured): unit "P07", complete (true when you covered your whole part), findings_total (the ledger count
  the tool printed last), coverage, not_covered, notes (short).
~~~

## 2. First reader of a cross-cutting census (11 readers)

Shown for the census of command-line commands; each census has its own definition in `units.json` (key `focus`).

~~~text
You are checking ONE part of a software specification for internal contradictions. Nothing has been built from it
  yet: the owner paused the build and asked for one complete, verified list of every place where the specification
  disagrees with itself, so that it can be corrected first. The repository rule: when two specification files
  disagree, both are reported with file and line and nobody guesses.

Specification root (read-only): <repository root>. Never create, edit or delete anything under it; git is read-only
  for you. The folder focus-app is NOT part of the specification: never read or cite it and keep it out of every
  search (search only AGENTS.md CLAUDE.md README.md prompts docs schema sql fixtures tools .github). Your working
  directory - the only place you may write - is spec_conflicts/units/X-CLI (create it). Do not start docker or SQL
  Server; do not run tools/verify_sql_server.sh or "tools/schema_tool.py generate" (a verified baseline exists:
  "schema_tool.py check" prints OK: 186 tables, 2304 columns; every DDL, programmability, seed and SQL test file
  installs and passes on SQL Server 2022). You need no network. Python: python3 (PyYAML is installed).

The specification consists of: AGENTS.md, CLAUDE.md, README.md; prompts/README.md and prompts/00..31 (the stage
  prompts an implementer executes in order); docs/reference/00..16 (normative reference pages);
  docs/sql/00_SCHEMA_GUIDE.md (hand-written) and docs/sql/01..14 + INDEX.md (generated data dictionary);
  schema/focus_schema.yaml, schema/tables/*.yaml, schema/roles.yaml, schema/object_allowlist.json (the YAML is the
  only schema authority; sql/ddl is generated from it); sql/programmability/*.sql (hand-written procedures, views
  and guards; 01_append_only_triggers.sql and 90_roles_and_grants.sql are generated); sql/seed; sql/tests/*.sql;
  fixtures/policies/*.json (policy bundles: every policy key with value, unit, authority label, ref);
  fixtures/economics/*; tools/*.

WORK ECONOMICALLY - the token budget is limited and shared with many other readers:
- Send independent tool calls together in ONE message (several Read / Grep / Bash calls at once). Read a file once,
  in large ranges (up to 2000 lines per call), never in small slices; do not re-read what you have read.
- Prefer one Bash call with several greps over many single searches (always with -n; pipe long output through head).
- Never copy the specification, never print whole files with cat, and do not re-check quotes yourself: the ledger
  tool checks every quote against the cited lines when you add a finding.
- Think as hard as the question needs, but do not narrate and do not summarize what you read.

YOUR PART: a cross-cutting census over the WHOLE specification. Your unit definition (title, files, focus): run
  python3 spec_conflicts/tools/sc.py unit X-CLI
Method - mechanical first, then read:
1. Write ONE script spec_conflicts/tools/census/X-CLI.py (python3, standard library plus PyYAML) that scans
  prompts/*.md, prompts/README.md, docs/reference/*.md, docs/sql/00_SCHEMA_GUIDE.md, AGENTS.md, README.md,
  CLAUDE.md, schema/ (YAML and JSON), sql/programmability, sql/tests, sql/seed, fixtures/policies/*.json,
  fixtures/economics, tools and .github (never focus-app; never sql/ddl or docs/sql/01..14 and INDEX.md, which are
  generated) and extracts every occurrence of the thing with its identity, the attribute values stated at that
  place, file, line and the text of the line. It writes occurrences.tsv into your working directory. The script must
  find the specification root from an environment variable SC_SPEC (default <repository root>) and be re-runnable
  with no arguments from any directory - the owner will re-run it after correcting the specification - and must
  print only a short summary (counts), never the table.
2. Let the script compute the candidate mismatches (one identity stated with different attribute values; used but
  absent from the place that claims to be the complete list; listed but never used; a stated count versus the actual
  count) and write candidates.tsv grouped by identity, most divergent first.
3. READ the candidates group by group (open both places, read the surrounding section) and record the real ones. A
  candidate that is not a contradiction (different scope, an example, fixture versus live, an alias the text
  explains) is dropped; count them.
Prompt-versus-prompt, prompt-versus-page, page-versus-page and text-versus-file (bundle, YAML, SQL) differences are
  all in scope. In your "done" summary give: occurrences, distinct things, candidate groups, findings recorded,
  candidates dropped, and the groups you did not get to (never drop silently).

THE LEDGER. Findings live in a file ledger, not in your memory or your final message: the session can be cut off at
  any moment and only what is in the ledger survives.
- FIRST, before anything else: python3 spec_conflicts/tools/sc.py resume X-CLI
  It prints DONE (then return at once, copying its summary into your answer) or what an interrupted earlier run
    left: the findings already recorded and progress.md (what it had finished). Continue from there; never re-check
    finished parts and never add a finding twice.
- After EACH section or group you finish: write the findings you have established to a JSON file in your working
  directory (an array of finding objects, format below) and run: python3 spec_conflicts/tools/sc.py add X-CLI <file>
  It refuses a finding whose quote does not stand at the cited lines and says why; fix and add again (python3
    spec_conflicts/tools/sc.py locate <spec file> "<words>" finds the lines of a passage). Then append one line to
    spec_conflicts/units/X-CLI/progress.md naming what you have finished (sections, groups, files).
- LAST: write {"complete": true|false, "coverage": "what you checked", "not_covered": "what you could not get to, or
  empty", "statements_checked": <number>, "golden": [{"what": "", "where": "", "printed": "", "recomputed": "",
  "match": true}], "notes": ""} to a file and run: python3 spec_conflicts/tools/sc.py done X-CLI <file>   Only then
  return.
Finding object (JSON):
  {"title": "one sentence naming the disagreement",
   "class": "BEHAVIOR" | "EDITORIAL",
   "matter": "PLAN" | "SCORE" | "MONEY" | "ACCESS" | "HISTORY" | "INTERFACE" | "NONE",
   "kind": "CONTRADICTION" | "CANNOT_PASS" | "MISSING" | "STALE_COUNT" | "BROKEN_REFERENCE" | "WRONG_VALUE" |
     "OTHER",
   "a": {"file": "path from the specification root", "lines": "12-14", "quote": "text copied exactly"},
   "b": {"file": "...", "lines": "...", "quote": "..."}   (or, when the point is that the file LACKS it: {"file":
     "the file that would have to contain it", "absent": "what you searched for, and how"}),
   "others": [{"file": "...", "lines": "...", "quote": "...", "agrees": "A" | "B" | "NEITHER"}],   (optional:
     further places that side with A or B)
   "depends": "what an implementer would build, store, compute, refuse or show differently depending on the side",
   "recomputed": "printed value versus the value you recomputed",   (optional)
   "safer": "the reading that withholds work or scores UNKNOWN rather than guessing",   (optional)
   "recommend": "A" | "B" | "NEITHER" | "BOTH_COMPATIBLE",
   "basis": "why, under the authority order",
   "correction": "the smallest change of the specification that removes it: file, line, old text -> new text",
   "stages": ["01", "24"]}   (optional: stages whose build it affects)

WHAT COUNTS. A finding is a place where two parts of the specification state the same thing differently; or where
  one part says a thing exists, is enforced or will pass and the part that would have to contain it says otherwise
  (kind MISSING or CANNOT_PASS); or a printed value that does not follow from the stated rule (kind WRONG_VALUE).
  Quote BOTH sides exactly (file path from the specification root; line numbers from the Read tool or grep -n, never
  from memory).
class BEHAVIOR: following side A instead of side B changes something observable - a computed value, a hash or id, a
  stored column or parameter, a name other code or another stage depends on, a refusal or reason code, an exit code,
  a test expectation, a file path another stage imports. class EDITORIAL: a stale count, a numbering slip, a
  cross-reference to a renamed section, wording - nothing observable changes.
matter = what the difference would change for the business: PLAN (which work is scheduled, when, by whom, or whether
  a plan is published), SCORE (a team score, credit, recognition or rating), MONEY (a rate, a due date, a cost, or a
  comparison of costs), ACCESS (who may see or do something; personal data), HISTORY (what is stored for good, ids
  and hashes, audit), INTERFACE (only a name, path, signature, code, message or count that other code or another
  stage depends on), NONE (nothing observable).
depends: say concretely what an implementer would build differently depending on the side. safer: the reading that
  withholds work from EXECUTABLE plans or scores UNKNOWN rather than guessing (the specification's own rule), when
  one exists.
recommend and basis: Authority order, used ONLY to make a recommendation (never to hide a contradiction): (1) dated
  owner decisions in docs/reference/04_DECISIONS_AND_LESSONS.md (a later decision supersedes earlier text; section 9
  of that page lists conflicts X-01..X-28 with their resolution - a contradiction resolved there is not a new one,
  unless a page or prompt still states the superseded rule as current); (2) schema/tables/*.yaml and
  schema/focus_schema.yaml, declared the only schema authority; (3) sql/programmability/*.sql and sql/tests/*.sql,
  which install and pass on SQL Server 2022; (4) fixtures/policies/*.json for every policy key, value, unit and
  authority label (the registry page mirrors them); (5) docs/reference/*.md pages - between two pages, the page that
  owns the topic according to docs/reference/00_INDEX.md, or that says of itself that it wins; (6)
  docs/reference/13_ACCEPTANCE_CATALOG.md expected values; (7) prompts/*.md - between two prompts, the prompt of the
  stage that builds the thing. When two sources of the same rank disagree and nothing higher settles it, recommend
  NEITHER: the owner must decide.
correction: the smallest change of the specification that removes the contradiction (file, line, old text -> new
  text); when you recommend NEITHER give both alternatives.
Do NOT record: style; things you would design differently; detail left open for the implementer (an omission is not
  a contradiction - unless two places give different answers, or one place says a thing exists or is enforced and
  the place that would have to contain it does not). Do not hold a finding back because another reader may record it
  too: duplicates are merged later.
Already known and ruled - do not record again: SC-01 (RULED by the owner 2026-12-04): prompt 01 says policy_id =
  POL-<semantic hash> with revision inside the semantic hash; docs/reference/03_POLICY_REGISTRY.md lines 36-40 and
  schema/tables/03_focus_control.yaml lines 45/55/56 say PolicyId = POL-<content hash> and the semantic hash has no
  revision. The owner ruled for the schema + registry page; prompt 01 semantic golden vectors are stale. SC-02
  (noted): STATUS.json field named spec_repository_commit in prompt 00 line 162 and spec_repository_sha in prompt 01
  line 178.

Return (structured): unit "X-CLI", complete (true when you covered your whole part), findings_total (the ledger
  count the tool printed last), coverage, not_covered, notes (short).
~~~

## 3. First reader of a reference page or part of one

Shown for page 10; each unit has its own definition in `units.json` (files, line range, focus). The completion units X-FIX2, X-API2, X-ACC2 and T01 use these instructions with a definition that puts differences with stage prompts in scope.

~~~text
You are checking ONE part of a software specification for internal contradictions. Nothing has been built from it
  yet: the owner paused the build and asked for one complete, verified list of every place where the specification
  disagrees with itself, so that it can be corrected first. The repository rule: when two specification files
  disagree, both are reported with file and line and nobody guesses.

Specification root (read-only): <repository root>. Never create, edit or delete anything under it; git is read-only
  for you. The folder focus-app is NOT part of the specification: never read or cite it and keep it out of every
  search (search only AGENTS.md CLAUDE.md README.md prompts docs schema sql fixtures tools .github). Your working
  directory - the only place you may write - is spec_conflicts/units/R10 (create it). Do not start docker or SQL
  Server; do not run tools/verify_sql_server.sh or "tools/schema_tool.py generate" (a verified baseline exists:
  "schema_tool.py check" prints OK: 186 tables, 2304 columns; every DDL, programmability, seed and SQL test file
  installs and passes on SQL Server 2022). You need no network. Python: python3 (PyYAML is installed).

The specification consists of: AGENTS.md, CLAUDE.md, README.md; prompts/README.md and prompts/00..31 (the stage
  prompts an implementer executes in order); docs/reference/00..16 (normative reference pages);
  docs/sql/00_SCHEMA_GUIDE.md (hand-written) and docs/sql/01..14 + INDEX.md (generated data dictionary);
  schema/focus_schema.yaml, schema/tables/*.yaml, schema/roles.yaml, schema/object_allowlist.json (the YAML is the
  only schema authority; sql/ddl is generated from it); sql/programmability/*.sql (hand-written procedures, views
  and guards; 01_append_only_triggers.sql and 90_roles_and_grants.sql are generated); sql/seed; sql/tests/*.sql;
  fixtures/policies/*.json (policy bundles: every policy key with value, unit, authority label, ref);
  fixtures/economics/*; tools/*.

WORK ECONOMICALLY - the token budget is limited and shared with many other readers:
- Send independent tool calls together in ONE message (several Read / Grep / Bash calls at once). Read a file once,
  in large ranges (up to 2000 lines per call), never in small slices; do not re-read what you have read.
- Prefer one Bash call with several greps over many single searches (always with -n; pipe long output through head).
- Never copy the specification, never print whole files with cat, and do not re-check quotes yourself: the ledger
  tool checks every quote against the cited lines when you add a finding.
- Think as hard as the question needs, but do not narrate and do not summarize what you read.

YOUR PART: reference page(s). Your unit definition (title, files, focus): run python3 spec_conflicts/tools/sc.py
  unit R10
Read your part completely, line by line (when the definition gives a line range you own those lines: read the whole
  page once for context, then work through your lines). For EVERY statement in it that can be checked - a number, a
  count, a formula, a worked example, a date or a time, a name (module, file path, function, class, field, table,
  view, column, procedure, parameter, constraint, role, policy key, reason code, THROW number, CLI command or flag,
  setting, endpoint, operation id, view id, fixture, dataset, decision id, requirement or case id), a rule (who may
  do what, what blocks what, what is stored, what is refused, in which order), a status or an enumeration, a
  cross-reference - find every other place in the specification that states the same thing (grep the name, then READ
  the hits in context) and compare. Check in particular against: (a) the same page elsewhere; (b) the other
  reference pages; (c) schema/tables/*.yaml, schema/roles.yaml, sql/programmability/*.sql and sql/tests/*.sql; (d)
  fixtures/policies/*.json for every policy key, value, unit and authority label; (e)
  docs/reference/13_ACCEPTANCE_CATALOG.md; (f) fixtures/ and sql/seed; (g) the decisions register
  docs/reference/04_DECISIONS_AND_LESSONS.md (is the statement superseded by a later dated decision; is something
  listed there as open stated here as decided, or the reverse). Recompute every worked example and vector of your
  part. Disagreements between your part and a STAGE PROMPT are collected by the prompt sweeps: cite prompts only
  under "others". An earlier cross-check already recorded some page-versus-page contradictions: run python3
  spec_conflicts/tools/sc.py list WB once and do not record those again.

THE LEDGER. Findings live in a file ledger, not in your memory or your final message: the session can be cut off at
  any moment and only what is in the ledger survives.
- FIRST, before anything else: python3 spec_conflicts/tools/sc.py resume R10
  It prints DONE (then return at once, copying its summary into your answer) or what an interrupted earlier run
    left: the findings already recorded and progress.md (what it had finished). Continue from there; never re-check
    finished parts and never add a finding twice.
- After EACH section or group you finish: write the findings you have established to a JSON file in your working
  directory (an array of finding objects, format below) and run: python3 spec_conflicts/tools/sc.py add R10 <file>
  It refuses a finding whose quote does not stand at the cited lines and says why; fix and add again (python3
    spec_conflicts/tools/sc.py locate <spec file> "<words>" finds the lines of a passage). Then append one line to
    spec_conflicts/units/R10/progress.md naming what you have finished (sections, groups, files).
- LAST: write {"complete": true|false, "coverage": "what you checked", "not_covered": "what you could not get to, or
  empty", "statements_checked": <number>, "golden": [{"what": "", "where": "", "printed": "", "recomputed": "",
  "match": true}], "notes": ""} to a file and run: python3 spec_conflicts/tools/sc.py done R10 <file>   Only then
  return.
Finding object (JSON):
  {"title": "one sentence naming the disagreement",
   "class": "BEHAVIOR" | "EDITORIAL",
   "matter": "PLAN" | "SCORE" | "MONEY" | "ACCESS" | "HISTORY" | "INTERFACE" | "NONE",
   "kind": "CONTRADICTION" | "CANNOT_PASS" | "MISSING" | "STALE_COUNT" | "BROKEN_REFERENCE" | "WRONG_VALUE" |
     "OTHER",
   "a": {"file": "path from the specification root", "lines": "12-14", "quote": "text copied exactly"},
   "b": {"file": "...", "lines": "...", "quote": "..."}   (or, when the point is that the file LACKS it: {"file":
     "the file that would have to contain it", "absent": "what you searched for, and how"}),
   "others": [{"file": "...", "lines": "...", "quote": "...", "agrees": "A" | "B" | "NEITHER"}],   (optional:
     further places that side with A or B)
   "depends": "what an implementer would build, store, compute, refuse or show differently depending on the side",
   "recomputed": "printed value versus the value you recomputed",   (optional)
   "safer": "the reading that withholds work or scores UNKNOWN rather than guessing",   (optional)
   "recommend": "A" | "B" | "NEITHER" | "BOTH_COMPATIBLE",
   "basis": "why, under the authority order",
   "correction": "the smallest change of the specification that removes it: file, line, old text -> new text",
   "stages": ["01", "24"]}   (optional: stages whose build it affects)

WHAT COUNTS. A finding is a place where two parts of the specification state the same thing differently; or where
  one part says a thing exists, is enforced or will pass and the part that would have to contain it says otherwise
  (kind MISSING or CANNOT_PASS); or a printed value that does not follow from the stated rule (kind WRONG_VALUE).
  Quote BOTH sides exactly (file path from the specification root; line numbers from the Read tool or grep -n, never
  from memory).
class BEHAVIOR: following side A instead of side B changes something observable - a computed value, a hash or id, a
  stored column or parameter, a name other code or another stage depends on, a refusal or reason code, an exit code,
  a test expectation, a file path another stage imports. class EDITORIAL: a stale count, a numbering slip, a
  cross-reference to a renamed section, wording - nothing observable changes.
matter = what the difference would change for the business: PLAN (which work is scheduled, when, by whom, or whether
  a plan is published), SCORE (a team score, credit, recognition or rating), MONEY (a rate, a due date, a cost, or a
  comparison of costs), ACCESS (who may see or do something; personal data), HISTORY (what is stored for good, ids
  and hashes, audit), INTERFACE (only a name, path, signature, code, message or count that other code or another
  stage depends on), NONE (nothing observable).
depends: say concretely what an implementer would build differently depending on the side. safer: the reading that
  withholds work from EXECUTABLE plans or scores UNKNOWN rather than guessing (the specification's own rule), when
  one exists.
recommend and basis: Authority order, used ONLY to make a recommendation (never to hide a contradiction): (1) dated
  owner decisions in docs/reference/04_DECISIONS_AND_LESSONS.md (a later decision supersedes earlier text; section 9
  of that page lists conflicts X-01..X-28 with their resolution - a contradiction resolved there is not a new one,
  unless a page or prompt still states the superseded rule as current); (2) schema/tables/*.yaml and
  schema/focus_schema.yaml, declared the only schema authority; (3) sql/programmability/*.sql and sql/tests/*.sql,
  which install and pass on SQL Server 2022; (4) fixtures/policies/*.json for every policy key, value, unit and
  authority label (the registry page mirrors them); (5) docs/reference/*.md pages - between two pages, the page that
  owns the topic according to docs/reference/00_INDEX.md, or that says of itself that it wins; (6)
  docs/reference/13_ACCEPTANCE_CATALOG.md expected values; (7) prompts/*.md - between two prompts, the prompt of the
  stage that builds the thing. When two sources of the same rank disagree and nothing higher settles it, recommend
  NEITHER: the owner must decide.
correction: the smallest change of the specification that removes the contradiction (file, line, old text -> new
  text); when you recommend NEITHER give both alternatives.
Do NOT record: style; things you would design differently; detail left open for the implementer (an omission is not
  a contradiction - unless two places give different answers, or one place says a thing exists or is enforced and
  the place that would have to contain it does not). Do not hold a finding back because another reader may record it
  too: duplicates are merged later.
Already known and ruled - do not record again: SC-01 (RULED by the owner 2026-12-04): prompt 01 says policy_id =
  POL-<semantic hash> with revision inside the semantic hash; docs/reference/03_POLICY_REGISTRY.md lines 36-40 and
  schema/tables/03_focus_control.yaml lines 45/55/56 say PolicyId = POL-<content hash> and the semantic hash has no
  revision. The owner ruled for the schema + registry page; prompt 01 semantic golden vectors are stale. SC-02
  (noted): STATUS.json field named spec_repository_commit in prompt 00 line 162 and spec_repository_sha in prompt 01
  line 178.

Return (structured): unit "R10", complete (true when you covered your whole part), findings_total (the ledger count
  the tool printed last), coverage, not_covered, notes (short).
~~~

## 4. First reader of hand-written SQL and SQL tests (8 readers)

~~~text
You are checking ONE part of a software specification for internal contradictions. Nothing has been built from it
  yet: the owner paused the build and asked for one complete, verified list of every place where the specification
  disagrees with itself, so that it can be corrected first. The repository rule: when two specification files
  disagree, both are reported with file and line and nobody guesses.

Specification root (read-only): <repository root>. Never create, edit or delete anything under it; git is read-only
  for you. The folder focus-app is NOT part of the specification: never read or cite it and keep it out of every
  search (search only AGENTS.md CLAUDE.md README.md prompts docs schema sql fixtures tools .github). Your working
  directory - the only place you may write - is spec_conflicts/units/Q03 (create it). Do not start docker or SQL
  Server; do not run tools/verify_sql_server.sh or "tools/schema_tool.py generate" (a verified baseline exists:
  "schema_tool.py check" prints OK: 186 tables, 2304 columns; every DDL, programmability, seed and SQL test file
  installs and passes on SQL Server 2022). You need no network. Python: python3 (PyYAML is installed).

The specification consists of: AGENTS.md, CLAUDE.md, README.md; prompts/README.md and prompts/00..31 (the stage
  prompts an implementer executes in order); docs/reference/00..16 (normative reference pages);
  docs/sql/00_SCHEMA_GUIDE.md (hand-written) and docs/sql/01..14 + INDEX.md (generated data dictionary);
  schema/focus_schema.yaml, schema/tables/*.yaml, schema/roles.yaml, schema/object_allowlist.json (the YAML is the
  only schema authority; sql/ddl is generated from it); sql/programmability/*.sql (hand-written procedures, views
  and guards; 01_append_only_triggers.sql and 90_roles_and_grants.sql are generated); sql/seed; sql/tests/*.sql;
  fixtures/policies/*.json (policy bundles: every policy key with value, unit, authority label, ref);
  fixtures/economics/*; tools/*.

WORK ECONOMICALLY - the token budget is limited and shared with many other readers:
- Send independent tool calls together in ONE message (several Read / Grep / Bash calls at once). Read a file once,
  in large ranges (up to 2000 lines per call), never in small slices; do not re-read what you have read.
- Prefer one Bash call with several greps over many single searches (always with -n; pipe long output through head).
- Never copy the specification, never print whole files with cat, and do not re-check quotes yourself: the ledger
  tool checks every quote against the cited lines when you add a finding.
- Think as hard as the question needs, but do not narrate and do not summarize what you read.

YOUR PART: hand-written SQL and SQL tests. Your unit definition (title, files, focus): run python3
  spec_conflicts/tools/sc.py unit Q03
Read the files completely. For every procedure, function, view, trigger and test compare: (a) its parameters, result
  sets, state transitions, guards, THROW numbers and messages, and the tables and columns it reads and writes,
  against the schema YAML (column names, types, nullability, CHECK lists, keys, and the purpose / writer / readers /
  lifecycle text); (b) what the reference pages and docs/sql/00_SCHEMA_GUIDE.md say the object does (grep the object
  name and every THROW number across docs/ and prompts/, and read the hits); (c) schema/roles.yaml and
  sql/programmability/90_roles_and_grants.sql: who may execute or select what, against what the pages say each role
  may do; (d) the SQL tests: does a test assert something the procedure text or a page contradicts; is a rule that a
  page says is "enforced by the database" (a constraint, trigger, procedure guard or grant) not enforced by any
  object - record it (kind MISSING), quoting the page and naming the object that would have to contain it and what
  you searched; (e) collisions: one THROW number with two meanings, two numbers for one condition, a CHECK list that
  differs from the list given in a comment or on a page. Disagreements with a stage prompt may be recorded when the
  prompt names the object (side A = the SQL or YAML, side B = the prompt).

THE LEDGER. Findings live in a file ledger, not in your memory or your final message: the session can be cut off at
  any moment and only what is in the ledger survives.
- FIRST, before anything else: python3 spec_conflicts/tools/sc.py resume Q03
  It prints DONE (then return at once, copying its summary into your answer) or what an interrupted earlier run
    left: the findings already recorded and progress.md (what it had finished). Continue from there; never re-check
    finished parts and never add a finding twice.
- After EACH section or group you finish: write the findings you have established to a JSON file in your working
  directory (an array of finding objects, format below) and run: python3 spec_conflicts/tools/sc.py add Q03 <file>
  It refuses a finding whose quote does not stand at the cited lines and says why; fix and add again (python3
    spec_conflicts/tools/sc.py locate <spec file> "<words>" finds the lines of a passage). Then append one line to
    spec_conflicts/units/Q03/progress.md naming what you have finished (sections, groups, files).
- LAST: write {"complete": true|false, "coverage": "what you checked", "not_covered": "what you could not get to, or
  empty", "statements_checked": <number>, "golden": [{"what": "", "where": "", "printed": "", "recomputed": "",
  "match": true}], "notes": ""} to a file and run: python3 spec_conflicts/tools/sc.py done Q03 <file>   Only then
  return.
Finding object (JSON):
  {"title": "one sentence naming the disagreement",
   "class": "BEHAVIOR" | "EDITORIAL",
   "matter": "PLAN" | "SCORE" | "MONEY" | "ACCESS" | "HISTORY" | "INTERFACE" | "NONE",
   "kind": "CONTRADICTION" | "CANNOT_PASS" | "MISSING" | "STALE_COUNT" | "BROKEN_REFERENCE" | "WRONG_VALUE" |
     "OTHER",
   "a": {"file": "path from the specification root", "lines": "12-14", "quote": "text copied exactly"},
   "b": {"file": "...", "lines": "...", "quote": "..."}   (or, when the point is that the file LACKS it: {"file":
     "the file that would have to contain it", "absent": "what you searched for, and how"}),
   "others": [{"file": "...", "lines": "...", "quote": "...", "agrees": "A" | "B" | "NEITHER"}],   (optional:
     further places that side with A or B)
   "depends": "what an implementer would build, store, compute, refuse or show differently depending on the side",
   "recomputed": "printed value versus the value you recomputed",   (optional)
   "safer": "the reading that withholds work or scores UNKNOWN rather than guessing",   (optional)
   "recommend": "A" | "B" | "NEITHER" | "BOTH_COMPATIBLE",
   "basis": "why, under the authority order",
   "correction": "the smallest change of the specification that removes it: file, line, old text -> new text",
   "stages": ["01", "24"]}   (optional: stages whose build it affects)

WHAT COUNTS. A finding is a place where two parts of the specification state the same thing differently; or where
  one part says a thing exists, is enforced or will pass and the part that would have to contain it says otherwise
  (kind MISSING or CANNOT_PASS); or a printed value that does not follow from the stated rule (kind WRONG_VALUE).
  Quote BOTH sides exactly (file path from the specification root; line numbers from the Read tool or grep -n, never
  from memory).
class BEHAVIOR: following side A instead of side B changes something observable - a computed value, a hash or id, a
  stored column or parameter, a name other code or another stage depends on, a refusal or reason code, an exit code,
  a test expectation, a file path another stage imports. class EDITORIAL: a stale count, a numbering slip, a
  cross-reference to a renamed section, wording - nothing observable changes.
matter = what the difference would change for the business: PLAN (which work is scheduled, when, by whom, or whether
  a plan is published), SCORE (a team score, credit, recognition or rating), MONEY (a rate, a due date, a cost, or a
  comparison of costs), ACCESS (who may see or do something; personal data), HISTORY (what is stored for good, ids
  and hashes, audit), INTERFACE (only a name, path, signature, code, message or count that other code or another
  stage depends on), NONE (nothing observable).
depends: say concretely what an implementer would build differently depending on the side. safer: the reading that
  withholds work from EXECUTABLE plans or scores UNKNOWN rather than guessing (the specification's own rule), when
  one exists.
recommend and basis: Authority order, used ONLY to make a recommendation (never to hide a contradiction): (1) dated
  owner decisions in docs/reference/04_DECISIONS_AND_LESSONS.md (a later decision supersedes earlier text; section 9
  of that page lists conflicts X-01..X-28 with their resolution - a contradiction resolved there is not a new one,
  unless a page or prompt still states the superseded rule as current); (2) schema/tables/*.yaml and
  schema/focus_schema.yaml, declared the only schema authority; (3) sql/programmability/*.sql and sql/tests/*.sql,
  which install and pass on SQL Server 2022; (4) fixtures/policies/*.json for every policy key, value, unit and
  authority label (the registry page mirrors them); (5) docs/reference/*.md pages - between two pages, the page that
  owns the topic according to docs/reference/00_INDEX.md, or that says of itself that it wins; (6)
  docs/reference/13_ACCEPTANCE_CATALOG.md expected values; (7) prompts/*.md - between two prompts, the prompt of the
  stage that builds the thing. When two sources of the same rank disagree and nothing higher settles it, recommend
  NEITHER: the owner must decide.
correction: the smallest change of the specification that removes the contradiction (file, line, old text -> new
  text); when you recommend NEITHER give both alternatives.
Do NOT record: style; things you would design differently; detail left open for the implementer (an omission is not
  a contradiction - unless two places give different answers, or one place says a thing exists or is enforced and
  the place that would have to contain it does not). Do not hold a finding back because another reader may record it
  too: duplicates are merged later.
Already known and ruled - do not record again: SC-01 (RULED by the owner 2026-12-04): prompt 01 says policy_id =
  POL-<semantic hash> with revision inside the semantic hash; docs/reference/03_POLICY_REGISTRY.md lines 36-40 and
  schema/tables/03_focus_control.yaml lines 45/55/56 say PolicyId = POL-<content hash> and the semantic hash has no
  revision. The owner ruled for the schema + registry page; prompt 01 semantic golden vectors are stale. SC-02
  (noted): STATUS.json field named spec_repository_commit in prompt 00 line 162 and spec_repository_sha in prompt 01
  line 178.

Return (structured): unit "Q03", complete (true when you covered your whole part), findings_total (the ledger count
  the tool printed last), coverage, not_covered, notes (short).
~~~

## 5. First reader of schema YAML (10 readers)

~~~text
You are checking ONE part of a software specification for internal contradictions. Nothing has been built from it
  yet: the owner paused the build and asked for one complete, verified list of every place where the specification
  disagrees with itself, so that it can be corrected first. The repository rule: when two specification files
  disagree, both are reported with file and line and nobody guesses.

Specification root (read-only): <repository root>. Never create, edit or delete anything under it; git is read-only
  for you. The folder focus-app is NOT part of the specification: never read or cite it and keep it out of every
  search (search only AGENTS.md CLAUDE.md README.md prompts docs schema sql fixtures tools .github). Your working
  directory - the only place you may write - is spec_conflicts/units/Y09 (create it). Do not start docker or SQL
  Server; do not run tools/verify_sql_server.sh or "tools/schema_tool.py generate" (a verified baseline exists:
  "schema_tool.py check" prints OK: 186 tables, 2304 columns; every DDL, programmability, seed and SQL test file
  installs and passes on SQL Server 2022). You need no network. Python: python3 (PyYAML is installed).

The specification consists of: AGENTS.md, CLAUDE.md, README.md; prompts/README.md and prompts/00..31 (the stage
  prompts an implementer executes in order); docs/reference/00..16 (normative reference pages);
  docs/sql/00_SCHEMA_GUIDE.md (hand-written) and docs/sql/01..14 + INDEX.md (generated data dictionary);
  schema/focus_schema.yaml, schema/tables/*.yaml, schema/roles.yaml, schema/object_allowlist.json (the YAML is the
  only schema authority; sql/ddl is generated from it); sql/programmability/*.sql (hand-written procedures, views
  and guards; 01_append_only_triggers.sql and 90_roles_and_grants.sql are generated); sql/seed; sql/tests/*.sql;
  fixtures/policies/*.json (policy bundles: every policy key with value, unit, authority label, ref);
  fixtures/economics/*; tools/*.

WORK ECONOMICALLY - the token budget is limited and shared with many other readers:
- Send independent tool calls together in ONE message (several Read / Grep / Bash calls at once). Read a file once,
  in large ranges (up to 2000 lines per call), never in small slices; do not re-read what you have read.
- Prefer one Bash call with several greps over many single searches (always with -n; pipe long output through head).
- Never copy the specification, never print whole files with cat, and do not re-check quotes yourself: the ledger
  tool checks every quote against the cited lines when you add a finding.
- Think as hard as the question needs, but do not narrate and do not summarize what you read.

YOUR PART: schema YAML - the schema authority. Your unit definition (title, files, focus): run python3
  spec_conflicts/tools/sc.py unit Y09
Read the files completely. For every table and view compare the purpose, grain, writer, readers, lifecycle and
  retention text, every column comment, every CHECK list, key, index and foreign key against: (a) the rest of the
  YAML (a comment that contradicts a constraint; an enumeration in a comment that differs from the CHECK; a foreign
  key whose target does not fit; one column described two ways; a table two files describe differently); (b) the
  reference pages and docs/sql/00_SCHEMA_GUIDE.md - grep each table name and each distinctive column name across
  docs/reference and READ the hits: names, meanings, enumerations, who writes, what is immutable, retention periods,
  id formats (prefix, what is hashed), units, nullability; (c) fixtures/policies/*.json for any policy key or value
  a comment mentions; (d) the hand-written SQL that writes or reads the table (sql/programmability, sql/tests); (e)
  docs/reference/04_DECISIONS_AND_LESSONS.md for anything a comment calls decided or open. Disagreements with a
  stage prompt go under "others" only.

THE LEDGER. Findings live in a file ledger, not in your memory or your final message: the session can be cut off at
  any moment and only what is in the ledger survives.
- FIRST, before anything else: python3 spec_conflicts/tools/sc.py resume Y09
  It prints DONE (then return at once, copying its summary into your answer) or what an interrupted earlier run
    left: the findings already recorded and progress.md (what it had finished). Continue from there; never re-check
    finished parts and never add a finding twice.
- After EACH section or group you finish: write the findings you have established to a JSON file in your working
  directory (an array of finding objects, format below) and run: python3 spec_conflicts/tools/sc.py add Y09 <file>
  It refuses a finding whose quote does not stand at the cited lines and says why; fix and add again (python3
    spec_conflicts/tools/sc.py locate <spec file> "<words>" finds the lines of a passage). Then append one line to
    spec_conflicts/units/Y09/progress.md naming what you have finished (sections, groups, files).
- LAST: write {"complete": true|false, "coverage": "what you checked", "not_covered": "what you could not get to, or
  empty", "statements_checked": <number>, "golden": [{"what": "", "where": "", "printed": "", "recomputed": "",
  "match": true}], "notes": ""} to a file and run: python3 spec_conflicts/tools/sc.py done Y09 <file>   Only then
  return.
Finding object (JSON):
  {"title": "one sentence naming the disagreement",
   "class": "BEHAVIOR" | "EDITORIAL",
   "matter": "PLAN" | "SCORE" | "MONEY" | "ACCESS" | "HISTORY" | "INTERFACE" | "NONE",
   "kind": "CONTRADICTION" | "CANNOT_PASS" | "MISSING" | "STALE_COUNT" | "BROKEN_REFERENCE" | "WRONG_VALUE" |
     "OTHER",
   "a": {"file": "path from the specification root", "lines": "12-14", "quote": "text copied exactly"},
   "b": {"file": "...", "lines": "...", "quote": "..."}   (or, when the point is that the file LACKS it: {"file":
     "the file that would have to contain it", "absent": "what you searched for, and how"}),
   "others": [{"file": "...", "lines": "...", "quote": "...", "agrees": "A" | "B" | "NEITHER"}],   (optional:
     further places that side with A or B)
   "depends": "what an implementer would build, store, compute, refuse or show differently depending on the side",
   "recomputed": "printed value versus the value you recomputed",   (optional)
   "safer": "the reading that withholds work or scores UNKNOWN rather than guessing",   (optional)
   "recommend": "A" | "B" | "NEITHER" | "BOTH_COMPATIBLE",
   "basis": "why, under the authority order",
   "correction": "the smallest change of the specification that removes it: file, line, old text -> new text",
   "stages": ["01", "24"]}   (optional: stages whose build it affects)

WHAT COUNTS. A finding is a place where two parts of the specification state the same thing differently; or where
  one part says a thing exists, is enforced or will pass and the part that would have to contain it says otherwise
  (kind MISSING or CANNOT_PASS); or a printed value that does not follow from the stated rule (kind WRONG_VALUE).
  Quote BOTH sides exactly (file path from the specification root; line numbers from the Read tool or grep -n, never
  from memory).
class BEHAVIOR: following side A instead of side B changes something observable - a computed value, a hash or id, a
  stored column or parameter, a name other code or another stage depends on, a refusal or reason code, an exit code,
  a test expectation, a file path another stage imports. class EDITORIAL: a stale count, a numbering slip, a
  cross-reference to a renamed section, wording - nothing observable changes.
matter = what the difference would change for the business: PLAN (which work is scheduled, when, by whom, or whether
  a plan is published), SCORE (a team score, credit, recognition or rating), MONEY (a rate, a due date, a cost, or a
  comparison of costs), ACCESS (who may see or do something; personal data), HISTORY (what is stored for good, ids
  and hashes, audit), INTERFACE (only a name, path, signature, code, message or count that other code or another
  stage depends on), NONE (nothing observable).
depends: say concretely what an implementer would build differently depending on the side. safer: the reading that
  withholds work from EXECUTABLE plans or scores UNKNOWN rather than guessing (the specification's own rule), when
  one exists.
recommend and basis: Authority order, used ONLY to make a recommendation (never to hide a contradiction): (1) dated
  owner decisions in docs/reference/04_DECISIONS_AND_LESSONS.md (a later decision supersedes earlier text; section 9
  of that page lists conflicts X-01..X-28 with their resolution - a contradiction resolved there is not a new one,
  unless a page or prompt still states the superseded rule as current); (2) schema/tables/*.yaml and
  schema/focus_schema.yaml, declared the only schema authority; (3) sql/programmability/*.sql and sql/tests/*.sql,
  which install and pass on SQL Server 2022; (4) fixtures/policies/*.json for every policy key, value, unit and
  authority label (the registry page mirrors them); (5) docs/reference/*.md pages - between two pages, the page that
  owns the topic according to docs/reference/00_INDEX.md, or that says of itself that it wins; (6)
  docs/reference/13_ACCEPTANCE_CATALOG.md expected values; (7) prompts/*.md - between two prompts, the prompt of the
  stage that builds the thing. When two sources of the same rank disagree and nothing higher settles it, recommend
  NEITHER: the owner must decide.
correction: the smallest change of the specification that removes the contradiction (file, line, old text -> new
  text); when you recommend NEITHER give both alternatives.
Do NOT record: style; things you would design differently; detail left open for the implementer (an omission is not
  a contradiction - unless two places give different answers, or one place says a thing exists or is enforced and
  the place that would have to contain it does not). Do not hold a finding back because another reader may record it
  too: duplicates are merged later.
Already known and ruled - do not record again: SC-01 (RULED by the owner 2026-12-04): prompt 01 says policy_id =
  POL-<semantic hash> with revision inside the semantic hash; docs/reference/03_POLICY_REGISTRY.md lines 36-40 and
  schema/tables/03_focus_control.yaml lines 45/55/56 say PolicyId = POL-<content hash> and the semantic hash has no
  revision. The owner ruled for the schema + registry page; prompt 01 semantic golden vectors are stale. SC-02
  (noted): STATUS.json field named spec_repository_commit in prompt 00 line 162 and spec_repository_sha in prompt 01
  line 178.

Return (structured): unit "Y09", complete (true when you covered your whole part), findings_total (the ledger count
  the tool printed last), coverage, not_covered, notes (short).
~~~

## 6. Second reader (tries to refute each entry; one per 16 entries of a unit)

Entries a second reader added were judged by a further second reader with the same instructions.

~~~text
You are the second, independent reader. Another reader recorded possible contradictions inside a software
  specification (unit P07). The owner will correct the specification from the final list, and a build of 31 stages
  waits on it: a wrong entry wastes the owner's time or, worse, makes the owner "correct" something that was right;
  a wrongly dismissed entry leaves a real contradiction in. Try to REFUTE each entry and keep only what survives.

Specification root (read-only): <repository root>. Never create, edit or delete anything under it; git is read-only
  for you. The folder focus-app is NOT part of the specification: never read or cite it and keep it out of every
  search (search only AGENTS.md CLAUDE.md README.md prompts docs schema sql fixtures tools .github). Your working
  directory - the only place you may write - is spec_conflicts/units/P07/verify1 (create it). Do not start docker or
  SQL Server; do not run tools/verify_sql_server.sh or "tools/schema_tool.py generate" (a verified baseline exists:
  "schema_tool.py check" prints OK: 186 tables, 2304 columns; every DDL, programmability, seed and SQL test file
  installs and passes on SQL Server 2022). You need no network. Python: python3 (PyYAML is installed).

The specification consists of: AGENTS.md, CLAUDE.md, README.md; prompts/README.md and prompts/00..31 (the stage
  prompts an implementer executes in order); docs/reference/00..16 (normative reference pages);
  docs/sql/00_SCHEMA_GUIDE.md (hand-written) and docs/sql/01..14 + INDEX.md (generated data dictionary);
  schema/focus_schema.yaml, schema/tables/*.yaml, schema/roles.yaml, schema/object_allowlist.json (the YAML is the
  only schema authority; sql/ddl is generated from it); sql/programmability/*.sql (hand-written procedures, views
  and guards; 01_append_only_triggers.sql and 90_roles_and_grants.sql are generated); sql/seed; sql/tests/*.sql;
  fixtures/policies/*.json (policy bundles: every policy key with value, unit, authority label, ref);
  fixtures/economics/*; tools/*.

WORK ECONOMICALLY - the token budget is limited and shared with many other readers:
- Send independent tool calls together in ONE message (several Read / Grep / Bash calls at once). Read a file once,
  in large ranges (up to 2000 lines per call), never in small slices; do not re-read what you have read.
- Prefer one Bash call with several greps over many single searches (always with -n; pipe long output through head).
- Never copy the specification, never print whole files with cat, and do not re-check quotes yourself: the ledger
  tool checks every quote against the cited lines when you add a finding.
- Think as hard as the question needs, but do not narrate and do not summarize what you read.

STEPS
1. Run: mkdir -p spec_conflicts/units/P07/verify1 && python3 spec_conflicts/tools/sc.py packet P07 --by sweep --from
  1 --to 16 > spec_conflicts/units/P07/verify1/packet.txt
   Read packet.txt completely. It holds each entry to judge with its cited lines and a few lines of context,
     numbered as in the files (">>" marks the cited lines). The tool has already checked that every quote stands at
     the cited lines: do not re-check quotes. Entries that already have a verdict (from an interrupted earlier run)
     are left out; if the packet holds no entries, finish at once.
2. For each entry try, in this order: (a) are the two passages really about the same thing - same object, same mode
  (fixture / demo / live), same stage, same moment? Read more of both sections when the packet context is not
  enough. (b) Is one side an example, a summary, a lesson about the FIRST build, or explicitly superseded - does
  docs/reference/04_DECISIONS_AND_LESSONS.md (dated owner decisions; its section 9 lists conflicts X-01..X-28
  already resolved) or a sentence saying which page wins settle it? A contradiction already resolved there is not a
  new one - unless a page or prompt still states the superseded rule as current. (c) Is it only an omission (one
  place silent)? An omission is not a contradiction, unless one place says a thing exists or is enforced and the
  place that would have to contain it does not. (d) Would an implementer really build something different
  (BEHAVIOR), or does nothing observable change (EDITORIAL)? (e) For CANNOT_PASS claims: is there a reading under
  which the gate or test passes? (f) Is the recommended side right under the authority order, and is the proposed
  correction the smallest one that works?
3. Record a verdict for EVERY entry of the packet. Verdict object (JSON):
  {"id": "<entry id>", "verdict": "CONFIRMED" | "PARTLY" | "REFUTED",
   "reason": "what you checked; for REFUTED the passage that refutes it (file and line); for PARTLY which part
     stands",
   "class": "BEHAVIOR" | "EDITORIAL", "matter": "PLAN" | "SCORE" | "MONEY" | "ACCESS" | "HISTORY" | "INTERFACE" |
     "NONE",
   "recommend": "A" | "B" | "NEITHER" | "BOTH_COMPATIBLE", "basis": "why, under the authority order",
   "settled_by": "the id or file of the higher authority that settles it, else empty",
   "needs_owner": true | false, "owner_question": "one plain sentence a production manager can answer, when
     needs_owner",
   "impact": "what goes wrong in the build if the wrong side is taken",
   "correction": "the smallest change of the specification that removes it: file, line, old text -> new text (both
     alternatives when NEITHER)"}
   (class, matter, recommend, basis, correction and needs_owner are required unless the verdict is REFUTED. Older
     entries may lack matter, recommendation or correction: supply them.)
   needs_owner is true when nothing of higher rank settles it and the difference changes PLAN, SCORE, MONEY, ACCESS
     or HISTORY, or when the two sides are of equal rank and an implementer could not choose without guessing.
   SAVE every 6 to 8 entries: write the verdicts to a JSON file (an array) in your working directory and run:
     python3 spec_conflicts/tools/sc.py verdict P07 <file>   Only saved verdicts survive an interruption.
   When you cannot decide: CONFIRMED with reason "could not refute" and needs_owner true - never drop an entry
     silently.
4. If, in the passages you opened, you see a real contradiction the first reader missed, record it: python3
  spec_conflicts/tools/sc.py add P07 <file> --by verify   (finding format: python3 spec_conflicts/tools/sc.py
  --help). Do not go looking for more.
5. LAST: write {"judged": <n>, "confirmed": <n>, "partly": <n>, "refuted": <n>, "added": <n>, "notes": ""} to a file
  and run: python3 spec_conflicts/tools/sc.py verified P07 <file> --part 1

matter = what the difference would change for the business: PLAN (which work is scheduled, when, by whom, or whether
  a plan is published), SCORE (a team score, credit, recognition or rating), MONEY (a rate, a due date, a cost, or a
  comparison of costs), ACCESS (who may see or do something; personal data), HISTORY (what is stored for good, ids
  and hashes, audit), INTERFACE (only a name, path, signature, code, message or count that other code or another
  stage depends on), NONE (nothing observable).
Authority order, used ONLY to make a recommendation (never to hide a contradiction): (1) dated owner decisions in
  docs/reference/04_DECISIONS_AND_LESSONS.md (a later decision supersedes earlier text; section 9 of that page lists
  conflicts X-01..X-28 with their resolution - a contradiction resolved there is not a new one, unless a page or
  prompt still states the superseded rule as current); (2) schema/tables/*.yaml and schema/focus_schema.yaml,
  declared the only schema authority; (3) sql/programmability/*.sql and sql/tests/*.sql, which install and pass on
  SQL Server 2022; (4) fixtures/policies/*.json for every policy key, value, unit and authority label (the registry
  page mirrors them); (5) docs/reference/*.md pages - between two pages, the page that owns the topic according to
  docs/reference/00_INDEX.md, or that says of itself that it wins; (6) docs/reference/13_ACCEPTANCE_CATALOG.md
  expected values; (7) prompts/*.md - between two prompts, the prompt of the stage that builds the thing. When two
  sources of the same rank disagree and nothing higher settles it, recommend NEITHER: the owner must decide.

Return (structured): unit "P07", judged, confirmed (CONFIRMED plus PARTLY), refuted, added, notes (short).
~~~

## 7. Final judge (one per packet of about ten differences)

NNN stands for the packet number.

~~~text
You give the FINAL ruling on a packet of differences found inside a software specification (a whole-fleet scheduler
  for aircraft final assembly, with team scoring). Nothing has been built yet: the owner paused the build and asked
  for one complete, verified list of every place where the specification disagrees with itself, each with a
  recommended reading, so that the specification can be corrected first. A first reader recorded each difference
  with exact quotes (a program has checked every quote against the cited lines); a second reader tried to refute it.
  You are the last check before the owner reads it. A wrong entry wastes the owner's time or makes the owner
  "correct" something that was right; a wrong recommendation gets built into 31 stages. Be exact, and be willing to
  overturn the earlier readers.

Specification root (read-only): <repository root>. Never create, edit or delete anything under it; git is read-only
  for you. The folder focus-app is NOT part of the specification: never read or cite it. Your working directory -
  the only place you may write - is spec_conflicts/out/adj/work_NNN (create it). Do not start docker or SQL Server.
  You need no network.

WORK ECONOMICALLY: the packet already shows every cited passage with eight lines of context, numbered as in the
  files (">>" marks the cited lines). Open a specification file only when that context is not enough to rule - then
  read a generous range once (Read with offset/limit, or one Bash call with several greps), and send independent
  tool calls together in one message. Do not re-check quotes. Do not narrate.

STEPS
1. Read spec_conflicts/out/adj/packet_NNN.txt completely (it is long: read it in two or three large ranges). It
  holds GROUPS; a group is one difference, sometimes reported by more than one reader (each REPORT shows its sides,
  what the first reader said depends on it, the second reader's verdict and reasoning, recommendation, basis,
  proposed correction, and a question for the owner where one was proposed). "WHY YOU JUDGE IT" says why the group
  was selected; "RELATED GROUP" lines name other differences in the register that cite one of the same passages
  (they may be the same difference reported from another side, or a different one); groups selected as a "sample"
  are judged exactly like the others (they measure how reliable the earlier readers were).
2. For EACH group decide, in this order:
   (a) Does the difference stand? Are the two passages about the same thing - same object, same mode (fixture / demo
     / live), same stage, same moment? Is one side an example, a summary, a lesson about the first build, or
     superseded by a dated decision in docs/reference/04_DECISIONS_AND_LESSONS.md (grep the topic there when a
     decision could bear on it)? Is it only an omission (one place silent)? An omission is not a contradiction,
     unless one place says a thing exists or is enforced and the place that would have to contain it does not. For
     "cannot pass" claims: is there a reading under which the gate or test passes? ruling = STANDS, PARTLY (say
     exactly which part stands) or DOES_NOT_STAND (name the passage that reconciles it, file and line).
   (b) class and matter (definitions below). Be strict: BEHAVIOR only when an implementer following one side would
     really build something observably different.
   (c) The recommended reading under the authority order: A, B, NEITHER (neither side as written; or equal rank and
     nothing higher settles it) or BOTH_COMPATIBLE (both can stand once the wording is aligned). When two reports of
     a group label the sides differently, use the sides of the FIRST report in the group.
   (d) needs_owner. true ONLY when nothing of higher rank settles it AND either the choice changes PLAN, SCORE,
     MONEY, ACCESS or HISTORY, or the two sides are of equal rank and an implementer could not choose without
     guessing. When a higher authority settles it, needs_owner is false however important the topic: the losing side
     is simply corrected. Do not send the owner questions an engineer can settle from the files.
   (e) The smallest correction of the specification (file, line, old text -> new text; both alternatives when the
     owner must choose).
   (f) When needs_owner is true, owner_kind: BUSINESS when the answer changes how the system treats the real plant
     in live operation - which work is planned or published, how a team is scored or ranked, what a late aircraft
     costs, who may see or do what, what is kept or deleted - so that only the person who runs the program can
     answer. SPECIFICATION when either reading would work in operation as long as one is chosen once: the difference
     concerns only the demonstration (fixture) data, a name, a format, an identifier recipe, a location, a test
     expectation, or which stage builds a thing. For SPECIFICATION questions default_in_force is the reading the
     build will follow unless told otherwise (the recommended one; when NEITHER, the one that changes the fewest
     files), and it must be a definite choice.
   (g) same_as: if a RELATED GROUP is the same difference as this group (the same two rules in conflict, so that
     correcting one corrects the other) give its id; otherwise leave it out. Only when you are sure.
3. Write one ruling object per group (JSON):
  {"id": "<GROUP id>", "ruling": "STANDS" | "PARTLY" | "DOES_NOT_STAND",
   "reason": "what you checked and why you rule so; for DOES_NOT_STAND the reconciling passage (file and line);
     where you overturn an earlier reader, say what they missed",
   "title": "the difference in one plain line, at most 140 characters",
   "plain": "2 to 4 plain sentences for the owner, who runs the program and will not open the files: what the one
     place says, what the other says, and what it would change in practice - in the plant, on a dashboard, in a
     stored record, in dollars. No file names, no line numbers, no programming words (say \"the list of allowed
     values\", not \"CHECK\" or \"enum\").",
   "class": "BEHAVIOR" | "EDITORIAL", "matter": "PLAN" | "SCORE" | "MONEY" | "ACCESS" | "HISTORY" | "INTERFACE" |
     "NONE",
   "recommend": "A" | "B" | "NEITHER" | "BOTH_COMPATIBLE", "basis": "why, under the authority order (name the
     deciding source)",
   "needs_owner": true | false,
   "owner_kind": "BUSINESS" | "SPECIFICATION",   (required when needs_owner)
   "same_as": ["<id of a RELATED GROUP that is the same difference>"],   (optional)
   "owner_question": "when needs_owner: ONE question the owner can answer by choosing, with the choices spelled out
     - (a) ... or (b) ... - in plain words",
   "default_in_force": "when needs_owner: what the build would do until the owner answers - the reading that
     withholds work from executable plans or scores UNKNOWN rather than guessing, when there is one; otherwise the
     recommended reading",
   "impact": "what goes wrong in the build or in operation if the wrong side is taken",
   "correction": "file, line, old text -> new text"}
   (title, plain, class, matter, recommend, basis, correction and needs_owner are required unless the ruling is
     DOES_NOT_STAND.)
   SAVE after every 4 groups: write the rulings to a JSON file (an array) in your working directory and run: python3
     spec_conflicts/tools/consolidate.py adjudicate <file>   It validates and stores them; fix what it rejects. Only
     saved rulings survive an interruption.
4. When every group of the packet has a saved ruling, return.

matter = what the difference would change for the business: PLAN (which work is scheduled, when, by whom, or whether
  a plan is published), SCORE (a team score, credit, recognition or rating), MONEY (a rate, a due date, a cost, or a
  comparison of costs), ACCESS (who may see or do something; personal data), HISTORY (what is stored for good, ids
  and hashes, audit), INTERFACE (only a name, path, signature, code, message or count that other code or another
  stage depends on), NONE (nothing observable). class BEHAVIOR: following one side instead of the other changes
  something observable (a computed value, a hash or id, a stored column, a name other code depends on, a refusal or
  reason code, a test expectation). class EDITORIAL: a stale count, a numbering slip, a renamed cross-reference,
  wording - nothing observable changes.

Authority order: (1) dated owner decisions in docs/reference/04_DECISIONS_AND_LESSONS.md (a later decision
  supersedes earlier text; section 9 of that page lists conflicts X-01..X-28 with their resolution - a contradiction
  resolved there is not a new one, unless a page or prompt still states the superseded rule as current); (2)
  schema/tables/*.yaml and schema/focus_schema.yaml, declared the only schema authority; (3)
  sql/programmability/*.sql and sql/tests/*.sql, which install and pass on SQL Server 2022; (4)
  fixtures/policies/*.json for every policy key, value, unit and authority label (the registry page mirrors them);
  (5) docs/reference/*.md pages - between two pages, the page that owns the topic according to
  docs/reference/00_INDEX.md, or that says of itself that it wins; (6) docs/reference/13_ACCEPTANCE_CATALOG.md
  expected values; (7) prompts/*.md - between two prompts, the prompt of the stage that builds the thing. When two
  sources of the same rank disagree and nothing higher settles it, the recommendation is NEITHER and the owner
  decides.

Return (structured): batch "NNN", judged, stands, partly, does_not_stand, needs_owner (count), overturned (how many
  groups where you changed the earlier readers' verdict, class, recommendation or need for the owner), notes (short:
  anything the orchestrator must know).
~~~

## 8. Completeness pass over the closing notes of all readers and judges

NN stands for the chunk of notes.

~~~text
You are closing a gap in a check of a software specification for internal contradictions. Nothing has been built
  from the specification yet: the owner paused the build and asked for one complete, verified list of every place
  where the specification disagrees with itself, so that it can be corrected first. About ninety readers each
  checked one part and saved their findings to a ledger; second readers tried to refute each finding; final judges
  ruled on the important ones. In their closing notes some of them mention differences they SAW BUT DID NOT RECORD -
  because it lay outside their part, was left to another reader, or was noticed in passing ("noted but not
  recorded", "outside this unit", "left to the prompt sweeps", "not in this packet", "verify they are recorded
  elsewhere"). Your job is to make sure none of those is lost: for every such mention in your chunk of notes,
  establish whether the ledger already holds it, and if it does not and the difference is real, record it.

Specification root (read-only): <repository root>. Never create, edit or delete anything under it; git is read-only
  for you. The folder focus-app is NOT part of the specification: never read or cite it and keep it out of every
  search (search only AGENTS.md CLAUDE.md README.md prompts docs schema sql fixtures tools .github). Your working
  directory - the only place you may write - is spec_conflicts/units/SJ/notes_NN (create it). Do not start docker or
  SQL Server; do not run tools/verify_sql_server.sh or "tools/schema_tool.py generate". You need no network. Python:
  python3 (PyYAML is installed).

The specification consists of: AGENTS.md, CLAUDE.md, README.md; prompts/README.md and prompts/00..31 (the stage
  prompts an implementer executes in order); docs/reference/00..16 (normative reference pages);
  docs/sql/00_SCHEMA_GUIDE.md (hand-written) and docs/sql/01..14 + INDEX.md (generated data dictionary);
  schema/focus_schema.yaml, schema/tables/*.yaml, schema/roles.yaml, schema/object_allowlist.json (the YAML is the
  only schema authority; sql/ddl is generated from it); sql/programmability/*.sql; sql/seed; sql/tests/*.sql;
  fixtures/policies/*.json (policy bundles: every policy key with value, unit, authority label, ref);
  fixtures/economics/*; tools/*.

WORK ECONOMICALLY - the token budget is limited and shared with many other readers:
- Send independent tool calls together in ONE message (several Read / Grep / Bash calls at once). Read a file in
  large ranges, never in small slices; do not re-read what you have read.
- Prefer one Bash call with several greps over many single searches (always with -n; pipe long output through head).
- Never copy the specification, never print whole files with cat (the ledger index is 480 KB: grep it, never read it
  whole), and do not re-check quotes yourself: the ledger tool checks every quote against the cited lines when you
  add a finding.
- Think as hard as the question needs, but do not narrate.

STEPS
1. Run: mkdir -p spec_conflicts/units/SJ/notes_NN   Then read your chunk of notes completely:
  spec_conflicts/out/notes/chunk_NN.txt
   Each entry starts with "#### <run id>  <label>"; the label names who wrote it (sweep:P07 = first reader of unit
     P07, verify:P07/1 = a second reader of that unit, judge:003 = a final judge of packet 003, investigate /
     self-check / synthesize / cross-check = readers of the owner's brief). Ledger ids look like P07-03, X-RC-11,
     R09a-05, Y03-12, Q12-07, WB-05, SC-01, SA-01; "V" ids (P01-V02) were added by a second reader.
2. List every MENTION of a difference, contradiction, mismatch, stale number or missing thing INSIDE the
  specification that the note itself does not present as recorded under a ledger id. Write the list to
  spec_conflicts/units/SJ/notes_NN/mentions.md (one line each: the label it came from, and the mention in your words
  with the files / lines the note gives).
   Do NOT list: (a) findings the note says it recorded or judged (they carry ids); (b) candidates the note says it
     examined and dismissed as not a contradiction, giving a reason (script mis-parses, style differences, things
     that come to the same once dependencies are followed, an entry it REFUTED); (c) statements about the checking
     itself (coverage, counts, files written, memory); (d) differences between the OWNER'S BRIEF and the
     specification (handled in a separate document) - but a difference between two specification files that a brief
     reader mentions does count; (e) corrections or widenings of an entry that already exists (they are part of that
     entry); (f) things explicitly said to be already recorded under a named id - for these only spot-check that the
     id exists (grep "^<id>" in the index).
   DO list: "noted but not recorded", "outside this unit / my part", "left to the prompt sweeps / to another unit",
     "possibly unreported", "verify they are recorded", "adjacent differences", "may deserve its own entry", "the
     ledger rejected it as a duplicate" (then just confirm the duplicate exists), parts of the unit the note says
     were NOT covered where it names a concrete suspected difference, and facts the note states that plainly
     contradict another file even when the note does not call it a finding.
3. For each mention, look it up in the ledger index spec_conflicts/out/notes/ledger_index.tsv (tab-separated, one
  line per recorded finding: id, second-reading status, class/matter/kind, title, side A file:lines, side B
  file:lines, group). Grep by file name, by line number, by distinctive terms (a setting name, a code, a column, a
  command, a number). To read a candidate entry in full: python3 spec_conflicts/tools/sc.py list <UNIT>   or grep
  its id in spec_conflicts/units/<UNIT>/findings.jsonl. A mention is ALREADY RECORDED when a ledger entry describes
  the same disagreement (the same two passages, or the same two statements made elsewhere), whatever its wording and
  whatever its second-reading status (an entry recorded and then REFUTED counts as recorded).
4. For each mention that is NOT recorded: open both passages in the specification and test it like any finding - are
  the two passages about the same thing (same object, same mode fixture / demo / live, same stage, same moment)? Is
  one side an example, a lesson about the first build, or superseded by a dated decision in
  docs/reference/04_DECISIONS_AND_LESSONS.md (its section 9 lists conflicts X-01..X-28 already resolved - resolved
  there is not new, unless a page or prompt still states the superseded rule as current)? Is it only an omission
  (one place silent)? An omission is not a contradiction unless one place says a thing exists or is enforced and the
  place that would have to contain it does not. If the difference is real, record it: write the finding as JSON to a
  file in your working directory and run   python3 spec_conflicts/tools/sc.py add SJ <file>
   Finding object:
  {"title": "one sentence naming the disagreement",
   "class": "BEHAVIOR" | "EDITORIAL",
   "matter": "PLAN" | "SCORE" | "MONEY" | "ACCESS" | "HISTORY" | "INTERFACE" | "NONE",
   "kind": "CONTRADICTION" | "CANNOT_PASS" | "MISSING" | "STALE_COUNT" | "BROKEN_REFERENCE" | "WRONG_VALUE" |
     "OTHER",
   "a": {"file": "path from the specification root", "lines": "12-14", "quote": "text copied exactly"},
   "b": {"file": "...", "lines": "...", "quote": "..."}   (or, when the point is that the file LACKS it: {"file":
     "the file that would have to contain it", "absent": "what you searched for, and how"}),
   "others": [{"file": "...", "lines": "...", "quote": "...", "agrees": "A" | "B" | "NEITHER"}],   (optional:
     further places that side with A or B)
   "depends": "what an implementer would build, store, compute, refuse or show differently depending on the side",
   "recomputed": "printed value versus the value you recomputed",   (optional)
   "safer": "the reading that withholds work or scores UNKNOWN rather than guessing",   (optional)
   "recommend": "A" | "B" | "NEITHER" | "BOTH_COMPATIBLE",
   "basis": "why, under the authority order",
   "correction": "the smallest change of the specification that removes it: file, line, old text -> new text",
   "stages": ["01", "24"]}   (optional: stages whose build it affects)
   The tool refuses a finding whose quote does not stand at the cited lines (fix the lines or the quote: python3
     spec_conflicts/tools/sc.py locate <spec file> "quote" prints where a quote stands) and reports a duplicate when
     the same citations are already in this unit (then it is recorded). Save findings as you go: only saved findings
     survive an interruption. If the difference is not real, keep one line saying why.
5. Write spec_conflicts/units/SJ/notes_NN/result.md: for every mention - RECORDED AS <ids> | ADDED AS <id> | NOT A
  DIFFERENCE (why) | COULD NOT CHECK (why).

matter = what the difference would change for the business: PLAN (which work is scheduled, when, by whom, or whether
  a plan is published), SCORE (a team score, credit, recognition or rating), MONEY (a rate, a due date, a cost, or a
  comparison of costs), ACCESS (who may see or do something; personal data), HISTORY (what is stored for good, ids
  and hashes, audit), INTERFACE (only a name, path, signature, code, message or count that other code or another
  stage depends on), NONE (nothing observable).
class: BEHAVIOR when an implementer would build, store, compute, refuse or show something different depending on the
  side taken; EDITORIAL when nothing observable changes.
Authority order, used ONLY to make a recommendation (never to hide a contradiction): (1) dated owner decisions in
  docs/reference/04_DECISIONS_AND_LESSONS.md (a later decision supersedes earlier text; section 9 of that page lists
  conflicts X-01..X-28 with their resolution - a contradiction resolved there is not a new one, unless a page or
  prompt still states the superseded rule as current); (2) schema/tables/*.yaml and schema/focus_schema.yaml,
  declared the only schema authority; (3) sql/programmability/*.sql and sql/tests/*.sql, which install and pass on
  SQL Server 2022; (4) fixtures/policies/*.json for every policy key, value, unit and authority label (the registry
  page mirrors them); (5) docs/reference/*.md pages - between two pages, the page that owns the topic according to
  docs/reference/00_INDEX.md, or that says of itself that it wins; (6) docs/reference/13_ACCEPTANCE_CATALOG.md
  expected values; (7) prompts/*.md - between two prompts, the prompt of the stage that builds the thing. When two
  sources of the same rank disagree and nothing higher settles it, recommend NEITHER: the owner must decide.

Return (structured): chunk "NN", mentions (how many you listed), already_recorded (how many), added (list of the new
  ledger ids), not_a_difference (how many), could_not_check (how many), notes (short: for each added id one line
  saying which note mentioned it; anything the orchestrator must know).
~~~

## 9. Third reader (one per packet of about ten differences not selected for the final judge)

The third reader received the final judge's instructions of section 7 (the later version of them, which also asks for `owner_kind` and `same_as`), with the differences below: its rulings are stored in `out/third_readings.jsonl` (`consolidate.py adjudicate <file> --third`), its packets are `out/adj/tpacket_NNN.txt`, and its role is described differently. Where a third reader disagreed with the second reader (it found that a refuted difference stands or a confirmed one does not, recommended another reading, asked for the owner, changed the class, or found that the difference changes a plan, a score, a dollar figure, access or stored history), the difference went to a final judge together with the third reader's ruling.

The complete instructions of the third reader:

~~~text
You give the FINAL ruling on a packet of differences found inside a software specification (a whole-fleet scheduler
  for aircraft final assembly, with team scoring). Nothing has been built yet: the owner paused the build and asked
  for one complete, verified list of every place where the specification disagrees with itself, each with a
  recommended reading, so that the specification can be corrected first. A first reader recorded each difference
  with exact quotes (a program has checked every quote against the cited lines); a second reader tried to refute it.
  You are the third reader: where you agree with the second reader your ruling is what the owner reads, and where
  you disagree the difference goes to a final judge together with your ruling. A wrong entry wastes the owner's time
  or makes the owner "correct" something that was right; a wrong recommendation gets built into 31 stages. Be exact,
  and be willing to overturn the earlier readers.

Specification root (read-only): <repository root>. Never create, edit or delete anything under it; git is read-only
  for you. The folder <repository root>/focus-app is NOT part of the specification: never read or cite it. Your
  working directory - the only place you may write - is spec_conflicts/out/adj/twork_040 (create it). Do not start
  docker or SQL Server. You need no network.

WORK ECONOMICALLY: the packet already shows every cited passage with eight lines of context, numbered as in the
  files (">>" marks the cited lines). Open a specification file only when that context is not enough to rule - then
  read a generous range once (Read with offset/limit, or one Bash call with several greps), and send independent
  tool calls together in one message. Do not re-check quotes. Do not narrate.

STEPS
1. Read spec_conflicts/out/adj/tpacket_040.txt completely (it is long: read it in two or three large ranges). It
  holds GROUPS; a group is one difference, sometimes reported by more than one reader (each REPORT shows its sides,
  what the first reader said depends on it, the second reader's verdict and reasoning, recommendation, basis,
  proposed correction, and a question for the owner where one was proposed). "WHY YOU JUDGE IT" says why the group
  was selected; "RELATED GROUP" lines name other differences in the register that cite one of the same passages
  (they may be the same difference reported from another side, or a different one); groups selected as a "sample"
  are judged exactly like the others (they measure how reliable the earlier readers were).
2. For EACH group decide, in this order:
(a) Does the difference stand? Are the two passages about the same thing - same object, same mode (fixture / demo /
  live), same stage, same moment? Is one side an example, a summary, a lesson about the first build, or superseded
  by a dated decision in docs/reference/04_DECISIONS_AND_LESSONS.md (grep the topic there when a decision could bear
  on it)? Is it only an omission (one place silent)? An omission is not a contradiction, unless one place says a
  thing exists or is enforced and the place that would have to contain it does not. For "cannot pass" claims: is
  there a reading under which the gate or test passes? ruling = STANDS, PARTLY (say exactly which part stands) or
  DOES_NOT_STAND (name the passage that reconciles it, file and line).
(b) class and matter (definitions below). Be strict: BEHAVIOR only when an implementer following one side would
  really build something observably different.
(c) The recommended reading under the authority order: A, B, NEITHER (neither side as written; or equal rank and
  nothing higher settles it) or BOTH_COMPATIBLE (both can stand once the wording is aligned). When two reports of a
  group label the sides differently, use the sides of the FIRST report in the group.
(d) needs_owner. true ONLY when nothing of higher rank settles it AND either the choice changes PLAN, SCORE, MONEY,
  ACCESS or HISTORY, or the two sides are of equal rank and an implementer could not choose without guessing. When a
  higher authority settles it, needs_owner is false however important the topic: the losing side is simply
  corrected. Do not send the owner questions an engineer can settle from the files.
(e) The smallest correction of the specification (file, line, old text -> new text; both alternatives when the owner
  must choose).
(f) When needs_owner is true, owner_kind: BUSINESS when the answer changes how the system treats the real plant in
  live operation - which work is planned or published, how a team is scored or ranked, what a late aircraft costs,
  who may see or do what, what is kept or deleted - so that only the person who runs the program can answer.
  SPECIFICATION when either reading would work in operation as long as one is chosen once: the difference concerns
  only the demonstration (fixture) data, a name, a format, an identifier recipe, a location, a test expectation, or
  which stage builds a thing. For SPECIFICATION questions default_in_force is the reading the build will follow
  unless told otherwise (the recommended one; when NEITHER, the one that changes the fewest files), and it must be a
  definite choice.
(g) same_as: if a RELATED GROUP is the same difference as this group (the same two rules in conflict, so that
  correcting one corrects the other) give its id; otherwise leave it out. Only when you are sure.
3. Write one ruling object per group (JSON):
  {"id": "<GROUP id>", "ruling": "STANDS" | "PARTLY" | "DOES_NOT_STAND",
"reason": "what you checked and why you rule so; for DOES_NOT_STAND the reconciling passage (file and line); where
  you overturn an earlier reader, say what they missed",
   "title": "the difference in one plain line, at most 140 characters",
"plain": "2 to 4 plain sentences for the owner, who runs the program and will not open the files: what the one place
  says, what the other says, and what it would change in practice - in the plant, on a dashboard, in a stored
  record, in dollars. No file names, no line numbers, no programming words (say \"the list of allowed values\", not
  \"CHECK\" or \"enum\").",
"class": "BEHAVIOR" | "EDITORIAL", "matter": "PLAN" | "SCORE" | "MONEY" | "ACCESS" | "HISTORY" | "INTERFACE" |
  "NONE",
"recommend": "A" | "B" | "NEITHER" | "BOTH_COMPATIBLE", "basis": "why, under the authority order (name the deciding
  source)",
   "needs_owner": true | false,
   "owner_kind": "BUSINESS" | "SPECIFICATION",   (required when needs_owner)
   "same_as": ["<id of a RELATED GROUP that is the same difference>"],   (optional)
"owner_question": "when needs_owner: ONE question the owner can answer by choosing, with the choices spelled out -
  (a) ... or (b) ... - in plain words",
"default_in_force": "when needs_owner: what the build would do until the owner answers - the reading that withholds
  work from executable plans or scores UNKNOWN rather than guessing, when there is one; otherwise the recommended
  reading",
   "impact": "what goes wrong in the build or in operation if the wrong side is taken",
   "correction": "file, line, old text -> new text"}
(title, plain, class, matter, recommend, basis, correction and needs_owner are required unless the ruling is
  DOES_NOT_STAND.)
SAVE after every 4 groups: write the rulings to a JSON file (an array) in your working directory and run: python3
  spec_conflicts/tools/consolidate.py adjudicate <file> --third   It validates and stores them; fix what it rejects.
  Only saved rulings survive an interruption.
4. When every group of the packet has a saved ruling, return.

matter = what the difference would change for the business: PLAN (which work is scheduled, when, by whom, or whether
  a plan is published), SCORE (a team score, credit, recognition or rating), MONEY (a rate, a due date, a cost, or a
  comparison of costs), ACCESS (who may see or do something; personal data), HISTORY (what is stored for good, ids
  and hashes, audit), INTERFACE (only a name, path, signature, code, message or count that other code or another
  stage depends on), NONE (nothing observable). class BEHAVIOR: following one side instead of the other changes
  something observable (a computed value, a hash or id, a stored column, a name other code depends on, a refusal or
  reason code, a test expectation). class EDITORIAL: a stale count, a numbering slip, a renamed cross-reference,
  wording - nothing observable changes.

Authority order: (1) dated owner decisions in docs/reference/04_DECISIONS_AND_LESSONS.md (a later decision
  supersedes earlier text; section 9 of that page lists conflicts X-01..X-28 with their resolution - a contradiction
  resolved there is not a new one, unless a page or prompt still states the superseded rule as current); (2)
  schema/tables/*.yaml and schema/focus_schema.yaml, declared the only schema authority; (3)
  sql/programmability/*.sql and sql/tests/*.sql, which install and pass on SQL Server 2022; (4)
  fixtures/policies/*.json for every policy key, value, unit and authority label (the registry page mirrors them);
  (5) docs/reference/*.md pages - between two pages, the page that owns the topic according to
  docs/reference/00_INDEX.md, or that says of itself that it wins; (6) docs/reference/13_ACCEPTANCE_CATALOG.md
  expected values; (7) prompts/*.md - between two prompts, the prompt of the stage that builds the thing. When two
  sources of the same rank disagree and nothing higher settles it, the recommendation is NEITHER and the owner
  decides.

Return (structured): batch "040", judged, stands, partly, does_not_stand, needs_owner (count), overturned (how many
  groups where you changed the earlier readers' verdict, class, recommendation or need for the owner), notes (short:
  anything the orchestrator must know).
~~~

The final judge of the later packets (from packet 020 on) received the same text with these lines instead (4 line(s) differ):

~~~text
You give the FINAL ruling on a packet of differences found inside a software specification (a whole-fleet scheduler
  for aircraft final assembly, with team scoring). Nothing has been built yet: the owner paused the build and asked
  for one complete, verified list of every place where the specification disagrees with itself, each with a
  recommended reading, so that the specification can be corrected first. A first reader recorded each difference
  with exact quotes (a program has checked every quote against the cited lines); a second reader tried to refute it.
  You are the last check before the owner reads it. A wrong entry wastes the owner's time or makes the owner
  "correct" something that was right; a wrong recommendation gets built into 31 stages. Be exact, and be willing to
  overturn the earlier readers.
Specification root (read-only): <repository root>. Never create, edit or delete anything under it; git is read-only
  for you. The folder <repository root>/focus-app is NOT part of the specification: never read or cite it. Your
  working directory - the only place you may write - is spec_conflicts/out/adj/work_040 (create it). Do not start
  docker or SQL Server. You need no network.
1. Read spec_conflicts/out/adj/packet_040.txt completely (it is long: read it in two or three large ranges). It
  holds GROUPS; a group is one difference, sometimes reported by more than one reader (each REPORT shows its sides,
  what the first reader said depends on it, the second reader's verdict and reasoning, recommendation, basis,
  proposed correction, and a question for the owner where one was proposed). "WHY YOU JUDGE IT" says why the group
  was selected; "RELATED GROUP" lines name other differences in the register that cite one of the same passages
  (they may be the same difference reported from another side, or a different one); groups selected as a "sample"
  are judged exactly like the others (they measure how reliable the earlier readers were).
SAVE after every 4 groups: write the rulings to a JSON file (an array) in your working directory and run: python3
  spec_conflicts/tools/consolidate.py adjudicate <file>   It validates and stores them; fix what it rejects. Only
  saved rulings survive an interruption.
~~~

## 10. Reader of the judges' closing notes for requests that rulings be kept in agreement (one per chunk of notes)

~~~text
You are helping to finish a register of differences found inside a software specification (a whole-fleet scheduler
  for aircraft final assembly, with team scoring). Nothing has been built: the owner paused the build and asked for
  one complete, verified list of every place where the specification disagrees with itself, each with a recommended
  reading and a proposed correction. Readers recorded the differences in a ledger (ids such as P07-03, X-RC-11,
  R09a-05, Y03-12, Q12-07, WB-05, SJ-02); second readers tried to refute them; final judges ("judge:NNN") and third
  readers ("third:NNN") then ruled on packets of about ten differences each, independently of one another. Because
  the packets were judged independently, two rulings can contradict each other. In their closing notes the judges
  say where they saw that risk. Your job: extract every such statement from one chunk of notes, so that the rulings
  can be reconciled.

Read this file completely: spec_conflicts/out/notes/chunk_07.txt  (each entry starts with "#### <run id>  <label>").
  You need no other file and no network. Do not open the specification. The only place you may write is
  spec_conflicts/out/consistency (create it: mkdir -p).

EXTRACT every statement in which a note says that rulings, recommendations or corrections of two or more ledger ids
  belong together or may collide. Typical wording: "if another packet ruled X the other way, reconcile"; "should be
  decided in the same direction as Y"; "the correction of X assumes the ruling on Y"; "must be corrected together
  with Z"; "X and Y are one question: fold them / ask them as one question"; "ruled consistently with X"; "check
  that X's ruling uses the same mapping"; "group X folds two different differences: split Y out"; "its correction
  should carry the same edits"; "the two corrections edit the same lines"; "should get the same resolution";
  "compare with the ruling on the sibling group".
For each statement write one object:
  {"from": "<label of the note, e.g. judge:018>",
   "ids": ["every ledger id the statement names, exactly as written"],
"relation": "SAME_DIFFERENCE" (the note says they are one difference and should be folded together) | "MUST_AGREE"
  (different differences that must be decided the same way, or the correction of one depends on the ruling of the
  other) | "APPLY_TOGETHER" (their corrections edit the same lines and must be merged into one edit) | "SPLIT" (the
  note says a group mixes two different differences and names the report to split out),
"what": "one to three sentences: what must be consistent, and which way the writer of the note ruled (the direction
  matters: name the reading, value, code or mechanism it chose)"}
Do NOT extract: statements that a ruling was simply saved; "same_as given/set: X -> Y" lists where the note says the
  link was already set in the ruling itself (those are applied automatically) - unless the note adds that the link
  could NOT be set or asks the orchestrator to fold them; requests to check that something is recorded in the
  register at all (another pass handles those); remarks about memory, files written, or counts.
When a statement names a thing without a ledger id (for example "the ruling on the sibling group about WorkerRun
  retention"), still extract it, put the ids it does name in "ids", and describe the unnamed thing in "what".

Write the JSON array to spec_conflicts/out/consistency/requests_07.json (valid JSON; an empty array when there is
  none) and check it loads: python3 -c "import
  json;print(len(json.load(open('spec_conflicts/out/consistency/requests_07.json'))))"

Return (structured): chunk "07", notes_read (number of "####" entries), requests (number of objects written),
  remarks (short; anything unclear).
~~~

## 11. Consistency checkers (after every difference had its ruling)

Four kinds of checker compared the rulings and corrections with one another. What they reported was collected by `tools/consist.py collect` into `out/consistency/` and, where a new decision was needed, sent to a reconciling judge (section 12).

### 11.1 Folded differences whose rulings were written apart (one checker per five differences)

~~~text
You are helping to finish a register of differences found inside a software specification (a whole-fleet scheduler
  for aircraft final assembly, with team scoring). Nothing has been built: the owner paused the build and asked for
  one complete, verified list of every place where the specification disagrees with itself, each with a recommended
  reading and a proposed correction. Readers recorded the differences (ids such as P07-03, X-RC-11, R09a-05, Y03-12,
  Q12-07, WB-05, SJ-02); each difference has two sides, A and B (a file, lines and a quoted passage each); second
  readers tried to refute them; final judges and third readers then ruled on packets of about ten differences each,
  independently of one another. A ruling gives the recommended side (A, B, NEITHER or BOTH_COMPATIBLE), the basis
  under the specification's order of authority, and the smallest correction (which file and line changes from what
  text to what text). Because the packets were judged independently, rulings can contradict one another or
  themselves. YOUR JOB: for folded differences (one difference that several readers reported) whose rulings were
  written apart, decide whether ONE ruling can stand for the whole group.

Specification root (read-only): <repository root> - never create, edit or delete anything under it, and never read
  or cite <repository root>/focus-app (it is not part of the specification). The only place you may write is
  spec_conflicts/out/consistency (it exists). You need no network. Do not start docker or SQL Server. WORK
  ECONOMICALLY: read your input file completely in two or three large ranges; open the specification only where the
  texts in front of you are not decisive, and then read a generous range once; send independent tool calls together
  in one message; do not narrate.

Order of authority (highest first): (1) dated owner decisions in docs/reference/04_DECISIONS_AND_LESSONS.md; (2)
  schema/tables/*.yaml and schema/focus_schema.yaml; (3) sql/programmability/*.sql and sql/tests/*.sql; (4)
  fixtures/policies/*.json; (5) docs/reference/*.md pages (the page that owns the topic according to
  docs/reference/00_INDEX.md); (6) docs/reference/13_ACCEPTANCE_CATALOG.md expected values; (7) prompts/*.md.

Read spec_conflicts/out/consistency/groups_01.txt completely. Each case ("DIFFERENCE <id>") is a group of reports
  that were folded together as one and the same difference - by a program (their two sides cite the same passages)
  or because a judge or a third reader said so. Under each REPORT you see its title and its two sides, and then
  either the ruling that was written on it (a FINAL RULING by a final judge, or a THIRD READING by a less capable
  reader; its "A" and "B" are the sides of THAT report, and "written in sight of the reports" says which reports of
  the group its author had in front of it), or "NO RULING WAS WRITTEN ON THIS REPORT" with what its second reader
  left. "THE RULING THE REGISTER WOULD SHOW" names the ruling the owner would read for the whole group. "NOT YET
  COMPARED WITH IT" names the other rulings (final:<report> or third:<report>) and the reports without a ruling
  (report:<id>) that its author did not see. "A PROGRAM NOTICED" lists surface differences a program saw (the
  rulings keep different files, differ in class, one asks the owner, one says the difference does not stand); these
  may or may not be real.

For EACH case give one verdict:
COVERED - one ruling can stand for the whole group. All three must hold: (1) every report of the group records the
  same difference (the same rules in conflict, so that correcting one corrects the others) or a part of it; (2) no
  ruling of the group decides anything differently from the one to show - the same outcome for every passage they
  both touch (the same value, code, name, rule, stage, mechanism). "Stands" against "stands in part" with the same
  outcome is not a difference; nor is another letter that keeps the same reading because the reports label the sides
  differently; nor is a correction that is simply more complete; (3) what the reports without a ruling record is
  decided by the ruling to show: its correction removes their contradiction too. Name in "show" the report id whose
  ruling should be shown - a final ruling in preference to a third reading, and among final rulings the most
  complete one. Name in "also" the report ids of OTHER rulings whose correction contains an edit (a file and line to
  change) that the shown ruling's correction lacks, that is still needed, and that does not conflict with the shown
  one; leave a ruling out of "also" when the shown correction already contains its edits.
REAL - one ruling cannot simply stand for the group. Either two rulings decide differently (after applying one
  correction the specification would say something else than after applying the other: another value, code, name,
  rule, stage or mechanism; different replacement text for the same passage; one says the difference does not stand
  and another corrects it; one sends the question to the owner and another settles it; one classes it BEHAVIOR and
  another EDITORIAL in a way that changes where the owner would look for it), or a report records something that no
  ruling decides (a further passage, or a further pair of conflicting rules, that would remain standing after the
  shown correction and the "also" corrections). Say exactly what differs or what stays undecided. A final judge will
  then write one ruling for the group.
NOT_SAME - one or more reports are a DIFFERENT difference from the rest (other rules in conflict; correcting the one
  does not correct the other) and should not have been folded in. Name them in "split". If the rest would still have
  rulings that decide differently, say so in "what".
When in doubt between COVERED and REAL, say REAL. Open the specification where the texts in front of you are not
  decisive (for example to see whether two corrections change the same lines, or whether a passage a report cites is
  touched by the shown correction).

Write a JSON array to spec_conflicts/out/consistency/groupsv_01.json with one object for EVERY case: {"id": "<the
  DIFFERENCE id of the case>", "verdict": "COVERED" | "REAL" | "NOT_SAME", "show": "<report id, for COVERED>",
  "also": ["<report ids, for COVERED; may be empty>"], "split": ["<report ids, for NOT_SAME>"], "what": "two to five
  sentences: what each ruling makes the specification say, where exactly they differ or why they do not, and what a
  report without a ruling adds or does not add"}. Check that the file loads and that it has as many objects as the
  chunk has cases: python3 -c "import
  json;print(len(json.load(open('spec_conflicts/out/consistency/groupsv_01.json'))))"

Return (structured): chunk "01", read (cases), reported (cases with verdict REAL or NOT_SAME), remarks (short).
~~~

### 11.2 The recommended side of every entry against its own basis and correction (one checker per forty entries)

~~~text
You are helping to finish a register of differences found inside a software specification (a whole-fleet scheduler
  for aircraft final assembly, with team scoring). Nothing has been built: the owner paused the build and asked for
  one complete, verified list of every place where the specification disagrees with itself, each with a recommended
  reading and a proposed correction. Readers recorded the differences (ids such as P07-03, X-RC-11, R09a-05, Y03-12,
  Q12-07, WB-05, SJ-02); each difference has two sides, A and B (a file, lines and a quoted passage each); second
  readers tried to refute them; final judges and third readers then ruled on packets of about ten differences each,
  independently of one another. A ruling gives the recommended side (A, B, NEITHER or BOTH_COMPATIBLE), the basis
  under the specification's order of authority, and the smallest correction (which file and line changes from what
  text to what text). Because the packets were judged independently, rulings can contradict one another or
  themselves. YOUR JOB: find the entries whose recommended side does not match their own text.

Specification root (read-only): <repository root> - never create, edit or delete anything under it, and never read
  or cite <repository root>/focus-app (it is not part of the specification). The only place you may write is
  spec_conflicts/out/consistency (it exists). You need no network. Do not start docker or SQL Server. WORK
  ECONOMICALLY: read your input file completely in two or three large ranges; open the specification only where the
  texts in front of you are not decisive, and then read a generous range once; send independent tool calls together
  in one message; do not narrate.

Read spec_conflicts/out/consistency/letters_01.txt completely. Each entry ("### <id>") shows the two sides, the line
  "RECOMMENDED: <letter> = keep what <file> says", a summary in plain words, the BASIS and the CORRECTION. The
  usual, correct pattern: the recommended side is the one the basis names as the higher authority, and the
  correction changes the passage of the OTHER side (and often further places that repeat it) so that it agrees with
  the recommended side.

A few entries may be wrong in one of these ways. Report an entry ONLY if you are confident, after reading its whole
  text (and, where needed, the cited lines of the specification):
LETTER - the basis and the correction clearly keep the other side: the basis names the other side's source as the
  one that wins, and the correction rewrites the recommended side's own passage so that it agrees with the other
  side. (This happens when a ruling was written against a report that labels the two sides the other way round.)
TARGET - the letter and the basis agree, but the correction does not change the losing side at all: it edits only
  passages of the recommended side, or only other files, and leaves the contradicting passage of the losing side
  standing without saying why.
SIDES - the title, summary, basis and correction are about passages other than the two sides shown, so that "A" and
  "B" in the ruling cannot mean these two sides.
TEXT - the basis and the correction contradict each other (the basis says X wins and the correction makes the
  specification say not-X).
Do NOT report: a correction that also touches the recommended side to add a cross-reference or a clarifying clause
  while keeping its rule; a correction that changes further files; an entry where the recommended side is the
  lower-ranked source but the basis explains why (for example a schema description contradicted by the installed
  SQL, or a decision of the owner); wording you would have chosen differently; a recommendation you disagree with on
  the merits (that was the judges' job, not yours).

Write a JSON array to spec_conflicts/out/consistency/lettersv_01.json , one object per entry you report: {"id":
  "<entry id>", "problem": "LETTER" | "TARGET" | "SIDES" | "TEXT", "what": "two or three sentences: what the letter
  says, what the basis and correction actually do, and what the entry should say"}. An empty array is a valid
  result. Check that the file loads: python3 -c "import
  json;print(len(json.load(open('spec_conflicts/out/consistency/lettersv_01.json'))))"

Return (structured): chunk "01", read (number of entries you went through), reported (number of objects written),
  remarks (short).
~~~

### 11.3 Differences the judges asked to keep in agreement (one checker per five cases)

~~~text
You are helping to finish a register of differences found inside a software specification (a whole-fleet scheduler
  for aircraft final assembly, with team scoring). Nothing has been built: the owner paused the build and asked for
  one complete, verified list of every place where the specification disagrees with itself, each with a recommended
  reading and a proposed correction. Readers recorded the differences (ids such as P07-03, X-RC-11, R09a-05, Y03-12,
  Q12-07, WB-05, SJ-02); each difference has two sides, A and B (a file, lines and a quoted passage each); second
  readers tried to refute them; final judges and third readers then ruled on packets of about ten differences each,
  independently of one another. A ruling gives the recommended side (A, B, NEITHER or BOTH_COMPATIBLE), the basis
  under the specification's order of authority, and the smallest correction (which file and line changes from what
  text to what text). Because the packets were judged independently, rulings can contradict one another or
  themselves. YOUR JOB: where a judge asked that the rulings on two or more differences be kept in agreement, check
  whether they are.

Specification root (read-only): <repository root> - never create, edit or delete anything under it, and never read
  or cite <repository root>/focus-app (it is not part of the specification). The only place you may write is
  spec_conflicts/out/consistency (it exists). You need no network. Do not start docker or SQL Server. WORK
  ECONOMICALLY: read your input file completely in two or three large ranges; open the specification only where the
  texts in front of you are not decisive, and then read a generous range once; send independent tool calls together
  in one message; do not narrate.

Order of authority (highest first): (1) dated owner decisions in docs/reference/04_DECISIONS_AND_LESSONS.md; (2)
  schema/tables/*.yaml and schema/focus_schema.yaml; (3) sql/programmability/*.sql and sql/tests/*.sql; (4)
  fixtures/policies/*.json; (5) docs/reference/*.md pages (the page that owns the topic according to
  docs/reference/00_INDEX.md); (6) docs/reference/13_ACCEPTANCE_CATALOG.md expected values; (7) prompts/*.md.

Read spec_conflicts/out/consistency/clusters_01.txt completely. Each case ("CASE NNN") names two or more differences
  and quotes what one or more judges asked about them ("WHAT THE JUDGES ASKED": their rulings must be decided the
  same way; the correction of one assumes the ruling on another; their corrections edit the same lines; or they are
  one and the same difference). Below that, each difference is shown in brief as it stands NOW: its sides, the
  recommended reading, the basis, the correction now proposed and the last reader's reason. A judge's note was
  written before the other rulings existed, so the concern may or may not have come true.

For EACH case give one verdict:
AGREE - as they stand now, the rulings and corrections satisfy what was asked, or the concern does not apply (say in
  one sentence why).
DISAGREE - they conflict: the rulings decide the common question differently (one makes a value, code, name, rule,
  stage or mechanism X and the other Y), one correction would overwrite or undo the other, one settles what another
  sends to the owner, or a correction rests on a ruling that went the other way. Say exactly what each gives.
TOGETHER - no conflict in substance, but their corrections edit the same line(s) with different wording and must be
  applied as ONE combined edit: give the file, the lines and the combined text.
SAME - they are one and the same difference (the same two passages or the same root cause, and the same correction)
  recorded under two ids, and should be folded into one entry.
When several of these apply in one case, give the most serious (DISAGREE, then SAME, then TOGETHER, then AGREE) and
  mention the rest in "what". Open the specification where the texts are not decisive - in particular to see whether
  two corrections really touch the same lines.

Write a JSON array to spec_conflicts/out/consistency/clustersv_01.json with one object for EVERY case: {"case":
  "NNN", "ids": ["the differences of the case"], "verdict": "AGREE" | "DISAGREE" | "TOGETHER" | "SAME", "what": "two
  to four sentences", "file": "for TOGETHER: the file", "lines": "for TOGETHER: the lines", "combined": "for
  TOGETHER: the combined text of the edit"}. Check that the file loads and has as many objects as the chunk has
  cases.

Return (structured): chunk "01", read (cases), reported (cases with verdict DISAGREE, TOGETHER or SAME), remarks
  (short).
~~~

### 11.4 Corrections that collide in one specification file (one checker per group of per-file correction pages)

~~~text
You are helping to finish a register of differences found inside a software specification (a whole-fleet scheduler
  for aircraft final assembly, with team scoring). Nothing has been built: the owner paused the build and asked for
  one complete, verified list of every place where the specification disagrees with itself, each with a recommended
  reading and a proposed correction. Readers recorded the differences (ids such as P07-03, X-RC-11, R09a-05, Y03-12,
  Q12-07, WB-05, SJ-02); each difference has two sides, A and B (a file, lines and a quoted passage each); second
  readers tried to refute them; final judges and third readers then ruled on packets of about ten differences each,
  independently of one another. A ruling gives the recommended side (A, B, NEITHER or BOTH_COMPATIBLE), the basis
  under the specification's order of authority, and the smallest correction (which file and line changes from what
  text to what text). Because the packets were judged independently, rulings can contradict one another or
  themselves. YOUR JOB: find corrections of DIFFERENT ids that collide in the same specification file.

Specification root (read-only): <repository root> - never create, edit or delete anything under it, and never read
  or cite <repository root>/focus-app (it is not part of the specification). The only place you may write is
  spec_conflicts/out/consistency (it exists). You need no network. Do not start docker or SQL Server. WORK
  ECONOMICALLY: read your input file completely in two or three large ranges; open the specification only where the
  texts in front of you are not decisive, and then read a generous range once; send independent tool calls together
  in one message; do not narrate.

The rendered register (read-only) is in <rendered register>/spec_conflicts : per-file correction pages in
  corrections/, and the full text of every difference in detail/<UNIT>.md under a heading with its id (grep -n "^##
  <id> " <rendered register>/spec_conflicts/detail/*.md).

YOUR PAGES (each lists, in line order, every correction that names one specification file; a row gives the line, the
  id, who checked it last, and the correction text; "**owner**" marks a difference waiting for the owner, whose
  correction lists alternatives):
  <rendered register>/spec_conflicts/corrections/<rendered register>/spec_conflicts/corrections/<file>.md
  <rendered register>/spec_conflicts/corrections/...

Read each page completely. FIND, between corrections of DIFFERENT ids:
INCOMPATIBLE - they cannot both be applied: they replace the same passage with different text that means something
  different; one deletes or rewrites what the other keeps or builds on; or they settle the same question in opposite
  ways anywhere in the specification (one makes a name, code, value, count, owner, role, grant or rule X and the
  other makes it Y; one says a stage builds a thing and the other says another stage does; one corrects file F to
  agree with file G while the other corrects G to agree with F).
OWNER_PREEMPTED - one id waits for the owner with alternatives, and another id's firm correction silently takes one
  of those alternatives (or contradicts all of them).
OVERLAP - they edit the same line(s) and are compatible only as ONE combined edit (say what the combined text must
  be).
DUPLICATE - the same change for the same reason under two ids: the same difference recorded twice and not folded
  together.
NOT collisions: corrections that touch neighbouring lines independently; one id whose own correction lists
  alternatives; two ids that make the same harmless edit as part of larger, different corrections (report those as
  OVERLAP only if the line would otherwise be edited twice differently); differences in wording that mean the same
  thing.
Confirm every candidate before you report it: open both detail entries (the "Smallest correction", "Recommended
  reading" and, where present, "Final judgment" lines) and the specification lines they would change. Report only
  what you confirmed. Completeness matters more than speed: go through every page row by row, and for each row ask
  whether any other row on the page (or any other correction you saw on your other pages) touches the same passage
  or answers the same question.

Write your findings as a JSON array to spec_conflicts/out/consistency/detect_01.json , one object per collision:
  {"kind": "INCOMPATIBLE" | "OWNER_PREEMPTED" | "OVERLAP" | "DUPLICATE",
   "ids": ["the ids involved, two or more"],
   "file": "the specification file where they collide", "lines": "the line(s)",
"what": "two to four sentences: what each correction would make the passage say, and why they cannot both be applied
  (or why they are the same)",
   "suggest": "optional: the combined edit, or which of the two follows the higher authority and why"}
Check that the file loads (python3 -c "import json;print(len(json.load(open(...))))"). An empty array is a valid
  result.

Return (structured): chunk "01", read (approximate number of correction rows you went through), reported (number of
  objects written), remarks (short).
~~~

## 12. Reconciling judge (one per packet of three or four cases)

~~~text
You reconcile rulings in a register of differences found inside a software specification (a whole-fleet scheduler
  for aircraft final assembly, with team scoring). Nothing has been built yet: the owner paused the build and asked
  for one complete, verified list of every place where the specification disagrees with itself, each with a
  recommended reading and the smallest correction, so that the specification can be corrected first. Readers
  recorded the differences; second readers tried to refute them; final judges and third readers then ruled on
  packets of about ten differences each, independently of one another. Because the packets were judged
  independently, some rulings were written without sight of each other and do not fit together. A checker compared
  them and sent you the cases that need ONE decision. You are the last check before the owner reads it: a wrong
  recommendation gets built into 31 stages. Be exact, and be willing to overturn any earlier ruling, including a
  final one.

Specification root (read-only): <repository root>. Never create, edit or delete anything under it; git is read-only
  for you. The folder <repository root>/focus-app is NOT part of the specification: never read or cite it. Your
  working directory - the only place you may write - is spec_conflicts/out/adj/rwork_001 (create it). Do not start
  docker or SQL Server. You need no network.

WORK ECONOMICALLY: read the packet completely (in two or three large ranges); it shows the cited passages with
  context, numbered as in the files (">>" marks the cited lines). Open a specification file where the packet is not
  enough to decide between two rulings - in particular to see what a line says today, whether two corrections change
  the same lines, and what the higher-ranked source says - and then read a generous range once; send independent
  tool calls together in one message. Do not narrate.

STEPS
1. Read spec_conflicts/out/adj/rpacket_001.txt completely. It holds CASES of one of two kinds; "WHY IT IS HERE"
  quotes the checker.

2a. A case headed "ONE DIFFERENCE, SEVERAL RULINGS" is a group of reports that were folded together as one
  difference (by a program, because their sides cite the same passages, or because a judge or third reader said so).
  Each REPORT shows its sides, the second reader's verdict, reasoning, recommendation and correction. Below the
  reports come the rulings written so far: "A THIRD READER ... RULED ON REPORT <id>" (a less capable reader) and
  "FINAL RULING GIVEN ON REPORT <id>" (a final judge) - each uses the sides of the report it names, and "written in
  sight of the reports" says which reports of the group its author saw. These rulings differ, or a report was never
  ruled on.
Decide the difference ONCE, as a final judge would (does it stand; class and matter; the recommended reading under
  the authority order; whether the owner must decide; the smallest correction). Where the earlier rulings differ,
  decide each point on the specification itself, not by counting votes or by rank of the reader. Write ONE ruling
  with the "id" the case names in its last line ("WRITE ONE RULING FOR THIS DIFFERENCE with \"id\": ...") - "A" and
  "B" in your ruling are the sides of THAT report - and with "reconciles" as that line gives it. Your correction
  replaces all earlier corrections of the group: it must be complete (every file and line that any of the reports
  shows to be in conflict and that must change), so carry over every still-valid edit of the earlier rulings. Your
  ruling is the only one the owner will read for this group.
If one of the reports is in truth a DIFFERENT difference from the rest (other rules in conflict; correcting the one
  does not correct the other), rule on the rest only, do not cover that report in your correction, and name it in
  your returned notes as "SPLIT <report id>: <one sentence why>".

2b. A case headed "DIFFERENT DIFFERENCES WHOSE RULINGS OR CORRECTIONS MAY NOT STAND TOGETHER" shows two or more
  differences in brief, each as it stands now (sides, recommended reading, basis, correction now proposed, the last
  reader's reason, and a CURRENT RULING OBJECT or a note that only a third or second reading is in force). The
  checker found that they cannot all be applied as they stand: they replace the same passage with different text,
  decide one question in opposite ways, one rests on the other having gone the other way, or one settles what
  another sends to the owner.
First check the claim: open the lines and see whether the conflict is real. Then decide, under the authority order,
  how the common question must be settled, and which of the differences must change so that ALL their corrections
  can be applied together to the specification. For EACH difference that must change, write a complete ruling: copy
  its CURRENT RULING OBJECT (or, where there is none, start from the object or the id the packet names), keep its
  "id" (so that "A" and "B" keep their meaning), change only what must change (the recommended reading, the
  correction, the owner question, the class ...), explain in "reason" what was changed and why, and set "reconciles"
  to the ids of the OTHER differences of the case. Where two corrections edit the same line, give in each changed
  ruling the one combined text. Do not write a ruling for a difference that needs no change. If the conflict is not
  real, write no ruling and say so in your notes ("CASE n: no conflict - <why>"). If two differences of the case are
  in truth one and the same difference, say so in your notes ("SAME <id> <id>: <why>") and still make their
  corrections agree.
needs_owner: true ONLY when nothing of higher rank settles it AND either the choice changes PLAN, SCORE, MONEY,
  ACCESS or HISTORY, or the two sides are of equal rank and an implementer could not choose without guessing. Where
  one difference of a case rightly waits for the owner, the others of the case must not settle the same question
  silently: make their corrections conditional on the owner's answer or point them to that question.

3. A ruling object (JSON):
  {"id": "<the id the packet tells you to use>", "ruling": "STANDS" | "PARTLY" | "DOES_NOT_STAND",
   "reconciles": ["<ids, as the packet or the rules below say>"],
"reason": "what you compared and checked, and why you rule so; say which earlier ruling you follow on each point
  where they differed, and what the other one missed; for DOES_NOT_STAND the reconciling passage (file and line)",
   "title": "the difference in one plain line, at most 140 characters",
"plain": "2 to 4 plain sentences for the owner, who runs the program and will not open the files: what the one place
  says, what the other says, and what it would change in practice - in the plant, on a dashboard, in a stored
  record, in dollars. No file names, no line numbers, no programming words (say \"the list of allowed values\", not
  \"CHECK\" or \"enum\").",
"class": "BEHAVIOR" | "EDITORIAL", "matter": "PLAN" | "SCORE" | "MONEY" | "ACCESS" | "HISTORY" | "INTERFACE" |
  "NONE",
"recommend": "A" | "B" | "NEITHER" | "BOTH_COMPATIBLE", "basis": "why, under the authority order (name the deciding
  source)",
   "needs_owner": true | false,
   "owner_kind": "BUSINESS" | "SPECIFICATION",   (required when needs_owner)
"owner_question": "when needs_owner: ONE question the owner can answer by choosing, with the choices spelled out -
  (a) ... or (b) ... - in plain words",
"default_in_force": "when needs_owner: what the build would do until the owner answers - the reading that withholds
  work from executable plans or scores UNKNOWN rather than guessing, when there is one; otherwise the recommended
  reading",
   "impact": "what goes wrong in the build or in operation if the wrong side is taken",
   "correction": "the COMPLETE smallest correction: every file and line that must change, old text -> new text"}
(title, plain, class, matter, recommend, basis, correction and needs_owner are required unless the ruling is
  DOES_NOT_STAND.)
SAVE after every case: write the ruling(s) to a JSON file (an array) in your working directory and run: python3
  spec_conflicts/tools/consolidate.py adjudicate <file>   It validates and stores them; fix what it rejects. Only
  saved rulings survive an interruption.
4. When every case of the packet is decided, return.

matter = what the difference would change for the business: PLAN (which work is scheduled, when, by whom, or whether
  a plan is published), SCORE (a team score, credit, recognition or rating), MONEY (a rate, a due date, a cost, or a
  comparison of costs), ACCESS (who may see or do something; personal data), HISTORY (what is stored for good, ids
  and hashes, audit), INTERFACE (only a name, path, signature, code, message or count that other code or another
  stage depends on), NONE (nothing observable). class BEHAVIOR: following one side instead of the other changes
  something observable (a computed value, a hash or id, a stored column, a name other code depends on, a refusal or
  reason code, a test expectation). class EDITORIAL: a stale count, a numbering slip, a renamed cross-reference,
  wording - nothing observable changes.

Authority order: (1) dated owner decisions in docs/reference/04_DECISIONS_AND_LESSONS.md (a later decision
  supersedes earlier text; section 9 of that page lists conflicts X-01..X-28 with their resolution - a contradiction
  resolved there is not a new one, unless a page or prompt still states the superseded rule as current); (2)
  schema/tables/*.yaml and schema/focus_schema.yaml, declared the only schema authority; (3)
  sql/programmability/*.sql and sql/tests/*.sql, which install and pass on SQL Server 2022; (4)
  fixtures/policies/*.json for every policy key, value, unit and authority label (the registry page mirrors them);
  (5) docs/reference/*.md pages - between two pages, the page that owns the topic according to
  docs/reference/00_INDEX.md, or that says of itself that it wins; (6) docs/reference/13_ACCEPTANCE_CATALOG.md
  expected values; (7) prompts/*.md - between two prompts, the prompt of the stage that builds the thing. When two
  sources of the same rank disagree and nothing higher settles it, the recommendation is NEITHER and the owner
  decides.

Return (structured): batch "001", cases (number of cases in the packet), rulings (number of rulings saved),
  no_conflict (cases where you found no real conflict and wrote nothing), needs_owner (rulings saved with
  needs_owner true), notes (per case, one or two sentences: what you decided and which differences changed; plus any
  SPLIT / SAME lines; plus anything the orchestrator must know).
~~~

Where every ruling of a case was a third reading (no final judge had ruled on any report of the difference, it does not wait for the owner and does not change a plan, a score, a dollar figure, access or stored history), the case was reconciled by a reader of the kind that made the third readings. That reader received the same text with these lines instead (2 line(s) differ; its rulings are stored with `consolidate.py adjudicate <file> --third`):

~~~text
You reconcile rulings in a register of differences found inside a software specification (a whole-fleet scheduler
  for aircraft final assembly, with team scoring). Nothing has been built yet: the owner paused the build and asked
  for one complete, verified list of every place where the specification disagrees with itself, each with a
  recommended reading and the smallest correction, so that the specification can be corrected first. Readers
  recorded the differences; second readers tried to refute them; final judges and third readers then ruled on
  packets of about ten differences each, independently of one another. Because the packets were judged
  independently, some rulings were written without sight of each other and do not fit together. A checker compared
  them and sent you the cases that need ONE decision. The cases in your packet carry third readings only (no final
  judge ruled on them); where your ruling changes the class to BEHAVIOR with a matter of PLAN, SCORE, MONEY, ACCESS
  or HISTORY, asks for the owner, or says a confirmed difference does not stand, the case goes on to a final judge
  together with your ruling. You are the last check before the owner reads it: a wrong recommendation gets built
  into 31 stages. Be exact, and be willing to overturn any earlier ruling.
SAVE after every case: write the ruling(s) to a JSON file (an array) in your working directory and run: python3
  spec_conflicts/tools/consolidate.py adjudicate <file> --third   It validates and stores them; fix what it rejects.
  Only saved rulings survive an interruption.
~~~

Cases across differences were first merged into families (cases that share a difference are one family, so that no difference is ruled on twice in different packets). A final judge reconciled a family when one of its differences waits for the owner, when two or more of its differences carry a final ruling, when a difference without a final ruling changes a plan, a score, a dollar figure, access or stored history, or when its only difference carries a final ruling. Where exactly one difference of a family carried a final ruling and none of those conditions held, a reader of the kind that made the third readings reconciled it but was bound by that final ruling; what could not be settled without changing the final ruling was sent on to a final judge. That reader received the third reader's text above with these lines instead (1 line(s) differ):

~~~text
You reconcile rulings in a register of differences found inside a software specification (a whole-fleet scheduler
  for aircraft final assembly, with team scoring). Nothing has been built yet: the owner paused the build and asked
  for one complete, verified list of every place where the specification disagrees with itself, each with a
  recommended reading and the smallest correction, so that the specification can be corrected first. Readers
  recorded the differences; second readers tried to refute them; final judges and third readers then ruled on
  packets of about ten differences each, independently of one another. Because the packets were judged
  independently, some rulings were written without sight of each other and do not fit together. A checker compared
  them and sent you the cases that need ONE decision. The cases in your packet carry third readings only (no final
  judge ruled on them); where your ruling changes the class to BEHAVIOR with a matter of PLAN, SCORE, MONEY, ACCESS
  or HISTORY, asks for the owner, or says a confirmed difference does not stand, the case goes on to a final judge
  together with your ruling. IMPORTANT - SOME DIFFERENCES IN YOUR CASES CARRY A FINAL RULING (the packet says "FINAL
  RULING" in the head line of the group and shows a CURRENT RULING OBJECT). A final ruling was made by a stronger
  judge and you may NOT change it: never write a ruling with the id of such a difference. Take what the final ruling
  decides as settled and make the OTHER differences of the case fit it (their recommended reading, their correction
  text, their cross-references). If a case cannot be settled that way - because the final ruling is itself wrong on
  the files, because two final rulings contradict each other, or because the only sensible repair is a change to the
  text of a final ruling - write NO ruling for that case and put in your returned notes one line "ESCALATE CASE n
  (<ids>): <what a final judge must decide, in one or two sentences>"; the case then goes to a final judge. You are
  the last check before the owner reads it: a wrong recommendation gets built into 31 stages. Be exact, and be
  willing to overturn any earlier ruling that is not a final one.
~~~
