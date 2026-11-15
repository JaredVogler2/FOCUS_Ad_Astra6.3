# CLAUDE.md

Read `AGENTS.md` first, then `prompts/README.md`, then execute `prompts/00_READ_FIRST.md` and the stages in order.

Rules for working in this repository:

- `schema/*.yaml` is the only schema authority. After any schema change run `python tools/schema_tool.py generate` and
  commit the regenerated files; never hand-edit `sql/ddl/`, `docs/sql/` (except `00_SCHEMA_GUIDE.md`),
  `sql/programmability/01_append_only_triggers.sql`, `sql/programmability/90_roles_and_grants.sql` or
  `schema/object_allowlist.json`.
- Verify SQL on a disposable SQL Server 2022 with `tools/verify_sql_server.sh` before calling any schema work done.
- Reference documents in `docs/reference/` are normative; when two disagree, report both (file and line) and stop.
