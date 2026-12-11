# Specification conflicts register

Every place where the specification disagrees with itself, found while building. Both sides are quoted by file and line at
specification commit `d6ba4aaa75095ef674f8a3d517666ab5cae02c31`. Nothing here is resolved by guessing (decision A-06 in
[`DECISIONS.md`](DECISIONS.md)):

- **BEHAVIOR** — the two sides would make the system compute, store, refuse or show something different. The affected item
  stops until the owner rules. Status `OPEN — owner` → `RULED (who, date, A-NN)`.
- **EDITORIAL** — a stale count, a numbering slip or a renamed cross-reference, where the policy bundles, the schema YAML,
  the SQL programmability and the test vectors all give one behavior. The reading in force and the reason are stated; work
  continues; the owner can overrule. Status `NOTED`.

Line numbers refer to the specification files (paths from the repository root), never to the application's copies.

## Behavior-changing conflicts

| id | found | side A | side B | what depends on it | status and ruling |
| --- | --- | --- | --- | --- | --- |
| SC-01 | 2026-12-04, before stage 01 | `prompts/01_PROGRAM_SETUP_AND_POLICY_REGISTRY.md` lines 83–85: "`semantic_sha` … SHA-256 of canonical {policy_key, revision, scope, mode, purpose, values:{k:{value,unit,authority}}}" and "`policy_id` … \"POL-\" + semantic_sha"; lines 125–126, 159–161 (same); line 231 (golden semantic document contains `\"revision\":1`; its SHA-256 `29b3c9db…` reproduces only with `revision` inside — recomputed); line 240; line 256: "`PolicyId = policy_id` (semantic)"; lines 259–260: "If the installed schema … describes `PolicyId` as a content hash, stop and report the conflict (file and line) — do not work around it." | `docs/reference/03_POLICY_REGISTRY.md` lines 36–40: "semantic hash = SHA-256 of canonical `{policy_key, scope, mode, purpose, values: {key: {value, unit, authority}}}`" (no revision) and "`PolicyId = POL-<content hash>`, so every revision has its own row, while `focus.Policy.SemanticSha` (no revision number inside) groups revisions"; `schema/tables/03_focus_control.yaml` line 45: "PolicyId … POL-<content sha>", line 55: "ContentSha … (integrity; PolicyId derives from it)", line 56: "SemanticSha … no revision, refs or notes. The PolicySha plans and evaluations bind"; generated `sql/ddl/03_focus_control.sql` line 212 and `docs/sql/03_focus_control.md` line 79 (same); `sql/programmability/03_publication.sql` lines 42 and 73 carry `@PolicySha` beside the policy id. | The id every snapshot, plan, goal and evaluation binds; whether a text-only correction of a policy invalidates the accepted incumbent plan; the golden hash vectors of stage 01; `focus.Policy` rows from stage 04 on. | **RULED — owner, 2026-12-04 (A-04): side B.** `policy_id = \"POL-\" + content_sha`; the semantic hash has no revision and is the `PolicySha`. Prompt 01's semantic golden vectors (`29b3c9db…`, `599685d7…`) are stale; recomputed without `revision` they are `3796a3c091a114b3997e85ef5224999bedbaf6c892d73c3c243ce547237e9161` (base) and `b76d82cd0e00e90b531761de5b4feff85ebd1564678f9fa45c79ac24a4efcc3c` (`score.attainment_weight` = `\"0.75\"`). The content vectors hold as printed (`fddb7074…`, `483a523e…`). |

## Editorial inconsistencies

| id | found | side A | side B | reading in force and why | status |
| --- | --- | --- | --- | --- | --- |
| SC-02 | 2026-12-04, stage 00 | `prompts/00_READ_FIRST.md` line 162: `"spec_repository_commit"` | `prompts/01_PROGRAM_SETUP_AND_POLICY_REGISTRY.md` line 178: `"spec_repository_sha"` | `STATUS.json` carries both names with the same value (A-03); the stage-00 gate validates against the first, `status --init` of stage 01 writes the second. No behavior depends on the name. | NOTED |
