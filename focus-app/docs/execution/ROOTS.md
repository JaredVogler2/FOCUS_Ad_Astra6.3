# Roots

Where the application and its specification live, and what they were built against. Written in stage 00; stage 01 adds the
SHA-256 of every file copied from the specification and the locked package versions.

## Application root (APP_ROOT)

| Item | Value |
| --- | --- |
| Absolute path in the build session of 2026-12-04 | `/home/user/From_Nothing_Focus_Fable2/focus-app` |
| Path relative to the Git repository that carries it | `focus-app/` |
| How code finds it | APP_ROOT is the directory that holds `pyproject.toml`; nothing in the package depends on the absolute path above (it differs on every checkout, CI runner and host) |
| Git repository | `github.com/JaredVogler2/From_Nothing_Focus_Fable2` (private), branch `claude/vigilant-wright-afqh5c` |

**Why the application sits inside the specification repository's working tree** — decision A-01 in
[`DECISIONS.md`](DECISIONS.md). In short: this build session can push to exactly one repository. The application is a
self-contained folder; no file of the specification is edited; the folder can be moved to its own repository (GitHub or
the company GitLab) unchanged, with history, by `git subtree split --prefix=focus-app`.

## Specification root (SPEC_ROOT, read-only)

| Item | Value |
| --- | --- |
| Absolute path in the build session | `/home/user/From_Nothing_Focus_Fable2` |
| Commit | `d6ba4aaa75095ef674f8a3d517666ab5cae02c31` (2026-11-16T01:41:49-05:00) |
| Relative to APP_ROOT | `..` |
| Rule | Read-only. Nothing under `AGENTS.md`, `CLAUDE.md`, `README.md`, `prompts/`, `docs/`, `schema/`, `sql/`, `tools/`, `fixtures/` or `.github/` of the specification is created, edited or deleted by this build. The application owns its own copies from stage 01 on. |

## Verified baseline of the specification (2026-12-04, before any application code)

| Check | Command (run in SPEC_ROOT) | Result |
| --- | --- | --- |
| Schema model | `python tools/schema_tool.py check` | `OK: 186 tables, 2304 columns` |
| Generated files current | `python tools/schema_tool.py generate --check --strict` | clean, exit 0 |
| Economics seed current | `python tools/economics_seed.py --check` | current, exit 0 |
| Full SQL install and tests | `tools/verify_sql_server.sh` on the disposable engine below | every DDL, programmability and seed file applied; test files 01–12 passed; exit 0 |
| Installed inventory | (printed by the script) | `focus`: 105 tables, 19 views, 30 procedures, 50 triggers · `focus_stage`: 24 tables · `gridiron`: 26 tables, 12 views, 9 procedures, 22 triggers · `IE787`: 3 tables · `WEB_APP`: 28 tables |

## Build and verification environment (2026-12-04)

| Item | Value |
| --- | --- |
| Operating system | Ubuntu 24.04.5 LTS, Linux 6.18, x86-64, 4 CPUs, 15 GB memory |
| Interpreter | CPython 3.12.3 (`/usr/bin/python3.12`) — the interpreter the application is developed, locked and tested on (D-15) |
| Disposable SQL Server | SQL Server 2022 `16.0.4325.4` RTM CU28, Developer Edition (64-bit), image `mcr.microsoft.com/mssql/server:2022-latest` (digest `sha256:4525e3efac9f3e241cb003bb2ff2a82818b502f37e12049d788b1a9fa7e13b7f`), container `focus-mssql`, port 14333, throw-away `sa` password, no company data |
| SQL client tools | Microsoft ODBC Driver 18 for SQL Server; `sqlcmd` and `bcp` from mssql-tools18 |
| Other toolchains present | Rust (cargo/rustc) 1.97, Node 22, gcc 13, uv 0.11, Chromium with Playwright |

The disposable engine holds synthetic rows only. It is dropped and recreated by `tools/verify_sql_server.sh`; it is never a
shared or production server. Nothing in this build has been installed, signed, accepted, deployed or run against a company
system (`live_verified` is false everywhere).

## Files copied from the specification

Filled in by stage 01 (`schema/`, `tools/schema_tool.py`, `tools/verify_sql_server.sh`, `sql/`, `fixtures/policies/*.json`,
`fixtures/economics/*.csv`), each with its SHA-256 at the commit above.
